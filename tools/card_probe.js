// Visual probe of the roof card, embedded as Home Assistant embeds it (Doc 145).
//
// The card element sits inline in a plain block element, once directly and once
// inside an unstyled <hui-card> wrapper - no flex or grid parent, because those
// hid the width bug of 0.11.8. Layout and sensor values are invented.
//
// Needs Node and Playwright (Chromium). Usage:
//   node tools/card_probe.js [out.png] [width ...]
// Prints the measured drawing width, scale and roof text sizes per case and
// writes a screenshot at device scale 2.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const CARD = path.join(__dirname, "..", "pv_monitor", "app", "pvmonitor", "static", "pv-monitor-card.js");
const out = process.argv[2] || "card_probe.png";
const widths = (process.argv.slice(3).length ? process.argv.slice(3) : ["320", "335", "560"]).map(Number);

// invented layout in the shape of sensor.pv_monitor_anlage (schema 1)
const row = (s, n) => s.repeat(n);
const LAYOUT = {
  state: "probe",
  attributes: {
    schema: 1,
    strings: [
      { id: "a", name: "1.1", modules: 28, kwp: 10.92, power_entity: "sensor.probe_a" },
      { id: "b", name: "1.2", modules: 18, kwp: 7.02, power_entity: "sensor.probe_b" },
      { id: "c", name: "1.3", modules: 18, kwp: 7.02, power_entity: "sensor.probe_c" },
      { id: "h1", name: "H1", modules: 1, kwp: 0.2, power_entity: "sensor.probe_h1" },
      { id: "h2", name: "H2", modules: 1, kwp: 0.2, power_entity: "sensor.probe_h2" },
    ],
    areas: [
      { id: "n", name: "Nord", azimuth: 333, cols: 4, rows: 9, cells: row("0", 4) + row(".", 6) + "00" + "..00" + row("0", 4 * 6) },
      { id: "s", name: "Süd", azimuth: 153, cols: 4, rows: 9, cells: row("1", 18) + row("2", 18) },
      { id: "h", name: "Hütte", azimuth: 180, cols: 1, rows: 2, cells: "34" },
    ],
    panel: "/probe_pv_monitor",
  },
};
const st = (v, u = "W") => ({ state: String(v), attributes: { unit_of_measurement: u } });
const STATES = {
  "sensor.pv_monitor_anlage": LAYOUT,
  "sensor.probe_a": st(2400), "sensor.probe_b": st(4.1, "kW"), "sensor.probe_c": st(3900),
  "sensor.probe_h1": st(0), "sensor.probe_h2": st(0), "sensor.probe_bat": st(37, "%"),
};

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1300, height: 1800 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route("http://probe.local/**", (r) => {
    if (r.request().url().includes("pv-monitor-card.js")) return r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(CARD, "utf8") });
    return r.fulfill({ status: 404, body: "" }); // the font is optional
  });
  await page.goto("http://probe.local/");
  await page.setContent("<html><body></body></html>");
  const result = await page.evaluate(async ([states, widths]) => {
    document.body.innerHTML = "<style>body{margin:0;padding:20px;background:#E9ECF3;font-family:system-ui} .col{margin:0 20px 20px 0;display:inline-block;vertical-align:top}</style>";
    customElements.define("ha-card", class extends HTMLElement {
      connectedCallback() { const dark = this.getRootNode().host.dataset.dark === "1"; Object.assign(this.style, { display: "block", borderRadius: "12px", background: dark ? "#1c1c1e" : "#fff" }); }
    });
    customElements.define("hui-card", class extends HTMLElement {}); // unstyled = inline, like the HA wrapper
    await import("http://probe.local/pv-monitor-card.js?v=probe");
    const cases = [];
    for (const dark of [true, false]) for (const w of widths) for (const wrap of [false, true]) {
      const col = document.createElement("div"); col.className = "col"; col.style.width = `${w}px`; document.body.appendChild(col);
      const card = document.createElement("pv-monitor-roof-card"); card.dataset.dark = dark ? "1" : "0";
      card.setConfig({ battery_entity: "sensor.probe_bat" });
      if (wrap) { const h = document.createElement("hui-card"); col.appendChild(h); h.appendChild(card); } else col.appendChild(card);
      card.hass = { states, themes: { darkMode: dark } };
      cases.push({ dark, w, wrap, card });
    }
    await new Promise((r) => setTimeout(r, 600));
    return cases.map(({ dark, w, wrap, card }) => {
      const svg = card.shadowRoot.querySelector("svg");
      const vb = svg.viewBox.baseVal.width, shown = svg.getBoundingClientRect().width;
      const px = [...svg.querySelectorAll("text")].map((t) => Number(t.getAttribute("font-size")) * shown / vb);
      return { mode: dark ? "dunkel" : "hell", width: w, huiCard: wrap, host: getComputedStyle(card).display, drawing: vb,
        scale: +(shown / vb).toFixed(2), textMin: +Math.min(...px).toFixed(1), textMax: +Math.max(...px).toFixed(1) };
    });
  }, [STATES, widths]);
  result.forEach((r) => console.log(JSON.stringify(r)));
  await page.screenshot({ path: out, fullPage: true });
  console.log("screenshot:", out, "| page errors:", errors.length ? errors : "none");
  await browser.close();
})();
