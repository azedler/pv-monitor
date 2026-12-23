// PV Monitor roof card for Home Assistant (Doc 143).
//
// The layout comes from sensor.pv_monitor_anlage, which the PV Monitor add-on
// keeps up to date; the live values come straight from Home Assistant, so the
// card keeps showing power while the add-on is stopped. No library, no
// outside requests. Configuration: `type: custom:pv-monitor-roof-card`,
// optionally `entity:` for another layout sensor and `battery_entity:` for a
// battery charge sensor in % (then a charge bar is shown next to the PV bar).
// Since 0.11.10 (Doc 153 A8): `roof: false` hides the roof drawing and its
// colour scale, `open_button: false` hides "PV Monitor öffnen", and
// `extra_bars:` adds bars in % after the PV bar ({entity, name, sub, color}).
// Since 0.11.11 (Doc 155 A1): `values:` shows further values ({entity, name}),
// e.g. today's yields, in the head next to the total.
// Since 0.11.12 (Doc 155 §9): `grid_entity:` (W or kW, positive = feed-in)
// adds one head value "Einspeisung" (green) or "Bezug" (orange) with the amount.
// Since 0.11.13 (Doc 155 §11): with `grid_entity` a centre bar below the other
// bars shows the same value, feed-in to the right, grid draw to the left, on a
// scale of `grid_max` W each way (default 12000); `grid_bar: false` hides it.
// Since 0.11.14 (Doc 155 §13): feed-in is yellow; `battery_charge_entity` /
// `battery_discharge_entity` (W or kW, >= 0) stack battery charging (green)
// before the feed-in and discharging (blue) before the grid draw, with a line
// of the visible parts below the bar.
// Since 0.11.15 (Doc 155 §15): `grid_head: false` leaves out the grid value in
// the head; the centre bar still shows it.
// Since 0.11.16 (Doc 155 §18): `grid_import_today_entity` /
// `grid_export_today_entity` (Wh, kWh or MWh) show today's grid energy below
// the centre bar, drawn left in orange, fed in right in yellow; the line of
// battery parts then follows only when at least two parts are visible.
// Since 0.11.17 (Doc 155 §21): with `battery_entity` and the battery power
// options the battery bar says "lädt X kW" (green) or "entlädt X kW" (blue)
// in place of "Ladestand"; below 50 W it stays "Ladestand".
// Since 0.11.18 (Doc 155 §25): `share_line: false` leaves out the line of
// battery and grid parts below the centre bar.
// Since 0.11.19 (Doc 155 §27): `co2_forecast_entity` (attribute
// `co2_forecast_attribute`, default raw_forecast: [{start, end, value}] in
// g/kWh) adds a last line "Strom im Netz · 48 h": a band of the forecast,
// coloured without steps on fixed anchors `co2_scale` (default [150, 300, 450]:
// green, yellow, red), a "jetzt" mark, day and hour marks, the value now and
// the best hour ahead. Without a forecast interval for now the line is left out.
// `today_unit: kwh` shows both of today's grid values in kWh (below 1 kWh with
// two decimals).
// Since 0.11.20 (Doc 155 §31): the hour of the low point has a ring in the band
// and its value below it; the short head keeps the value ("best Do 4 · 266 g").
// Since 0.11.21 (Doc 155 §36): `balance: true` (with the battery power options)
// names the house balance in place of the grid alone: grid plus battery, i.e. PV
// minus consumption, as "Überschuss" (green), "Bedarf" (orange) or below 50 W
// "Ausgeglichen"; the stacked bar stays. `battery_charge_today_entity` (Wh, kWh
// or MWh) adds "heute gespeichert" in green between today's grid values.
// Without these options the card looks exactly as before.
// Since 0.11.22 (Doc 155 §37): the short CO2 head names the hour as such ("best
// heute 23 Uhr · 113 g", "best morgen 4 Uhr", later "best Fr 4 Uhr"): "best Mi 23"
// read like a date.

// the add-on registers this file with ?v=<add-on version>; no second copy of the number
const CARD_VERSION = new URL(import.meta.url).searchParams.get("v") || "dev";
const CODES = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
const POWER = { W: 1, kW: 1000, MW: 1e6 };
const GRID_DEADBAND = 50; // W: below this the grid counts as balanced ("Netz")
const GRID_MAX = 12000; // W: default end of the centre bar's scale on each side

// One font file ships next to this script; @font-face must live in the document.
(() => {
  if (document.getElementById("pv-monitor-card-font")) return;
  const style = document.createElement("style");
  style.id = "pv-monitor-card-font";
  style.textContent = `@font-face { font-family: "PVM Space Grotesk"; src: url("${new URL("space-grotesk.woff2", import.meta.url)}") format("woff2"); font-weight: 300 700; font-display: swap; }`;
  document.head.appendChild(style);
})();

const THEMES = {
  dark: { text: "#EEF1F7", muted: "#9AA6C2", accent: "#F5B342", roof: "#1B2440", ridge: "#3A4870", cell: "#0B1020", pill: "#0B1020", lo: [52, 46, 40], hi: [245, 179, 66], none: "#2A3350", store: "#4CC38A", feed: "#F2C94C", draw: "#F08A5D", batt: "#5AA9F0", red: "#E5534B" },
  light: { text: "#141A2E", muted: "#5A6683", accent: "#9A6200", roof: "#E6E9F1", ridge: "#B9C2D6", cell: "#FFFFFF", pill: "#FFFFFF", lo: [232, 226, 214], hi: [242, 169, 59], none: "#D5DAE5", store: "#2FB277", feed: "#B08900", draw: "#C9541E", batt: "#2D74C4", red: "#C8372D" },
};
const CO2_SCALE = [150, 300, 450]; // g/kWh: green up to the first, yellow at the second, red from the third
const rgb = (hex) => [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16));
const weekday = (d) => d.toLocaleDateString("de-DE", { weekday: "short" }).replace(".", "");
// "heute", "morgen", from the day after on the weekday ("Fr")
const dayWord = (d, now = new Date()) => {
  const same = (n) => d.toDateString() === new Date(now.getFullYear(), now.getMonth(), now.getDate() + n).toDateString();
  return same(0) ? "heute" : same(1) ? "morgen" : weekday(d);
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (w) => (w == null ? "–" : Math.abs(w) >= 1000 ? `${(w / 1000).toLocaleString("de-DE", { maximumFractionDigits: 1, minimumFractionDigits: 1 })} kW` : `${Math.round(w).toLocaleString("de-DE")} W`);
const mix = (a, b, t) => `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(",")})`;
const niceTop = (v) => [100, 200, 300, 500, 800, 1000, 1200].find((s) => s >= v) || Math.ceil(v / 500) * 500;

class PvMonitorRoofCard extends HTMLElement {
  setConfig(config) {
    this._config = { entity: "sensor.pv_monitor_anlage", ...(config || {}) };
    this._key = null;
  }

  static getStubConfig() {
    // battery_entity is optional: a battery charge sensor in %, shown as a bar.
    // roof / open_button default to true; extra_bars: [{ entity, name, sub, color }] in %;
    // values: [{ entity, name }] shown in the head next to the total;
    // grid_entity: grid power in W or kW, positive = feed-in, shown as "Einspeisung" / "Bezug"
    // and as a centre bar (grid_bar: false hides the bar; grid_max: end of its scale in W;
    // grid_head: false hides the value in the head);
    // battery_charge_entity / battery_discharge_entity: battery power (W or kW, >= 0) stacked in that bar;
    // grid_import_today_entity / grid_export_today_entity: today's grid energy shown below that bar;
    // share_line: false leaves out the line of battery and grid parts below that bar;
    // today_unit: kwh shows both of today's values in kWh;
    // co2_forecast_entity: a sensor whose attribute (co2_forecast_attribute) holds [{start, end, value}]
    // in g/kWh, shown as a band in the last line, coloured on the anchors co2_scale;
    // balance: true names the house balance (grid plus battery) in place of the grid alone;
    // battery_charge_today_entity: today's battery charge energy, "heute gespeichert"
    return { entity: "sensor.pv_monitor_anlage", battery_entity: "", roof: true, open_button: true, extra_bars: [], values: [], grid_entity: "", grid_head: true, grid_bar: true, grid_max: GRID_MAX, battery_charge_entity: "", battery_discharge_entity: "", grid_import_today_entity: "", grid_export_today_entity: "", share_line: true, today_unit: "", co2_forecast_entity: "", co2_forecast_attribute: "raw_forecast", co2_scale: CO2_SCALE, balance: false, battery_charge_today_entity: "" };
  }

  _list(key) {
    const list = this._config[key];
    return Array.isArray(list) ? list.filter((b) => b && typeof b.entity === "string" && b.entity) : [];
  }

  _extras() {
    return this._list("extra_bars");
  }

  // a value with the entity's unit; energy in Wh from 1.000 on as kWh with one decimal
  _value(entityId) {
    const st = this._hass.states[entityId];
    let v = st ? Number.parseFloat(st.state) : Number.NaN;
    if (!Number.isFinite(v)) return "–";
    let unit = st.attributes?.unit_of_measurement || "";
    if (unit === "Wh" && Math.abs(v) >= 1000) { v /= 1000; unit = "kWh"; }
    const digits = unit === "kWh" || unit === "MWh" ? { minimumFractionDigits: 1, maximumFractionDigits: 1 } : { maximumFractionDigits: 1 };
    return `${v.toLocaleString("de-DE", digits)}${unit ? ` ${unit}` : ""}`;
  }

  getCardSize() {
    return 6;
  }

  // The roof is drawn in pixels of the real card width, so its text stays
  // readable in a narrow column (Doc 145 B2); a new width redraws the card.
  connectedCallback() {
    if (this._resize || typeof ResizeObserver === "undefined") return;
    this._resize = new ResizeObserver(([entry]) => {
      const width = Math.floor(entry.contentRect.width / 10) * 10;  // round down: text never below its minimum
      if (width && width !== this._width) {
        this._width = width;
        if (this._hass) { this._key = null; this.hass = this._hass; }
      }
    });
    this._resize.observe(this);
  }

  disconnectedCallback() {
    if (this._resize) this._resize.disconnect();
    this._resize = null;
  }

  set hass(hass) {
    this._hass = hass;
    const layout = hass.states[this._config.entity];
    const strings = layout?.attributes?.strings || [];
    // redraw only when something on the card changes
    const battery = this._config.battery_entity;
    const key = JSON.stringify([this._width || 0, layout?.state, layout?.attributes?.panel, hass.themes?.darkMode, strings.map((s) => hass.states[s.power_entity]?.state), battery || null, battery ? hass.states[battery]?.state : null, this._extras().map((b) => hass.states[b.entity]?.state), this._list("values").map((b) => hass.states[b.entity]?.state), this._config.grid_entity ? hass.states[this._config.grid_entity]?.state : null, ...[this._config.battery_charge_entity, this._config.battery_discharge_entity].map((e) => (e ? hass.states[e]?.state : null)), ...(this._daily() ? [this._config.grid_import_today_entity, this._config.grid_export_today_entity, ...(this._config.battery_charge_today_entity ? [this._config.battery_charge_today_entity] : [])].map((e) => (e ? hass.states[e]?.state : null)) : []), ...(this._config.co2_forecast_entity ? [hass.states[this._config.co2_forecast_entity]?.last_updated, Math.floor(Date.now() / 300000)] : [])]);
    if (key === this._key) return;
    this._key = key;
    this._render(layout);
  }

  _power(entityId) {
    const st = entityId && this._hass.states[entityId];
    if (!st) return null;
    const v = Number.parseFloat(st.state);
    if (!Number.isFinite(v)) return null;
    return v * (POWER[st.attributes?.unit_of_measurement] ?? 1);
  }

  _percent(entityId) {
    const st = entityId && this._hass.states[entityId];
    const v = st ? Number.parseFloat(st.state) : Number.NaN;
    return Number.isFinite(v) ? Math.max(0, Math.min(100, v)) : null;
  }

  _bar(label, pct, sub, color, t, subColor) {
    const width = pct == null ? 0 : pct;
    const value = pct == null ? "–" : `${Math.round(pct).toLocaleString("de-DE")} %`;
    return `<div class="bar"><div class="bar-head"><span class="k">${esc(label)}</span><span class="num bar-v">${value}</span></div>
      <div class="track" style="--bar:${color}" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100"${pct == null ? "" : ` aria-valuenow="${Math.round(pct)}"`}><i style="width:${width.toFixed(1)}%"></i></div>
      <span class="bar-sub"${subColor ? ` style="color:${subColor}"` : ""}>${esc(sub)}</span></div>`;
  }

  // centre bar for the grid (Doc 155 §11): zero in the middle, feed-in grows to the right,
  // grid draw to the left; beyond grid_max the bar ends at the edge with a small arrow
  // value: the amount in the head, the grid itself or with balance: true the house balance (Doc 155 §36)
  _gridBar(g, dir, name, color, t, value = g) {
    const max = Number(this._config.grid_max) > 0 ? Number(this._config.grid_max) : GRID_MAX;
    const bal = this._balance();
    const now = value == null ? "" : ` aria-valuenow="${Math.round(value)}"`;
    const head = `<div class="gbar"><div class="bar-head"><span class="k">${name}</span><span class="num bar-v" style="color:${color}">${fmt(value == null ? null : Math.abs(value))}</span></div>`;
    const ends = `<div class="gends"><span>${bal ? "Bedarf" : "Bezug"}</span><span>${bal ? "Überschuss" : "Einspeisung"}</span></div></div>`;
    const label = `${bal ? "Hausbilanz" : "Netz"}: ${name}`;
    if (this._battery()) {
      // Doc 155 §13: stacked from the middle; right battery charge then feed-in,
      // left battery discharge then grid draw; one scale for the sum of each side
      const p = (e) => Math.max(0, this._power(e) ?? 0);
      const right = [{ key: "charge", label: "Akku lädt", w: p(this._config.battery_charge_entity), c: t.store },
        { key: "feed", label: "Einspeisung", w: dir === "feed" ? g : 0, c: t.feed }];
      const left = [{ key: "discharge", label: "Akku entlädt", w: p(this._config.battery_discharge_entity), c: t.batt },
        { key: "draw", label: "Netz", w: dir === "draw" ? -g : 0, c: t.draw }];
      let fill = "";
      const parts = [];
      for (const [side, segs] of [["feed", right], ["draw", left]]) {
        const shown = segs.filter((s) => s.w >= GRID_DEADBAND);
        const sum = shown.reduce((n, s) => n + s.w, 0);
        const k = sum > max ? max / sum : 1;
        let pos = 50;
        shown.forEach((s, i) => {
          const width = s.w / max * k * 50;
          const outer = i === shown.length - 1;
          const cls = outer ? `gfill ${side}${sum > max ? " over" : ""}` : "gfill";
          fill += `<i class="${cls} ${s.key}" style="${side === "feed" ? "left" : "right"}:${pos.toFixed(1)}%;width:${width.toFixed(1)}%;background:${s.c}"></i>`;
          pos += width;
        });
        parts.push(...shown);
      }
      const order = ["discharge", "draw", "charge", "feed"];
      parts.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
      const partsLine = `<div class="gparts">${parts.map((s) => `<span style="color:${s.c}">${s.label} ${fmt(s.w)}</span>`).join("")}</div>`;
      // Doc 155 §18: with daily values the parts follow only when at least two are visible
      // Doc 155 §25: share_line: false leaves the line of parts out altogether
      const share = this._config.share_line !== false;
      const line = this._daily()
        ? `${this._dayLine(t)}${share && parts.length >= 2 ? partsLine : ""}</div>`
        : share && parts.length ? `${partsLine}</div>` : ends;
      return `${head}
      <div class="gtrack" role="meter" aria-label="${label}" aria-valuemin="${-max}" aria-valuemax="${max}"${now}>${fill}<b class="gzero"></b></div>
      ${line}`;
    }
    const moving = dir === "feed" || dir === "draw";
    const half = moving ? Math.min(1, Math.abs(g) / max) * 50 : 0;
    const over = moving && Math.abs(g) > max;
    const fill = moving ? `<i class="gfill ${dir}${over ? " over" : ""}" style="${dir === "feed" ? "left" : "right"}:50%;width:${half.toFixed(1)}%;background:${color}"></i>` : "";
    return `${head}
      <div class="gtrack" role="meter" aria-label="${label}" aria-valuemin="${-max}" aria-valuemax="${max}"${now}>${fill}<b class="gzero"></b></div>
      ${this._daily() ? `${this._dayLine(t)}</div>` : ends}`;
  }

  // battery power for the centre bar (Doc 155 §13), either option on its own is enough
  _battery() {
    return !!(this._config.battery_charge_entity || this._config.battery_discharge_entity);
  }

  // house balance in place of the grid (Doc 155 §36): only with the battery power options
  _balance() {
    return this._config.balance === true && this._battery();
  }

  // grid (positive = feed-in) plus battery charge minus discharge = PV minus consumption
  _houseBalance(g) {
    if (g == null) return null;
    const p = (e) => Math.max(0, this._power(e) ?? 0);
    return g + p(this._config.battery_charge_entity) - p(this._config.battery_discharge_entity);
  }

  // today's grid energy below the centre bar (Doc 155 §18), either option on its own is enough
  _daily() {
    return !!(this._config.grid_import_today_entity || this._config.grid_export_today_entity || this._config.battery_charge_today_entity);
  }

  // energy in Wh, kWh or MWh: below 1 kWh in Wh, otherwise kWh with one decimal
  _energy(entityId) {
    const st = this._hass.states[entityId];
    const v = st ? Number.parseFloat(st.state) * ({ Wh: 1, kWh: 1000, MWh: 1e6 }[st.attributes?.unit_of_measurement] ?? 1000) : Number.NaN;
    if (!Number.isFinite(v)) return "–";
    // Doc 155 §27.1: today_unit: kwh keeps both values in kWh, below 1 kWh with two decimals
    if (this._config.today_unit === "kwh") {
      const d = Math.abs(v) < 1000 ? 2 : 1;
      return `${(v / 1000).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d })} kWh`;
    }
    return Math.abs(v) < 1000 ? `${Math.round(v).toLocaleString("de-DE")} Wh` : `${(v / 1000).toLocaleString("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} kWh`;
  }

  // left orange "heute bezogen", right yellow "eingespeist"; shorter on a narrow card
  _dayLine(t) {
    const imp = this._config.grid_import_today_entity, exp = this._config.grid_export_today_entity;
    const narrow = (this._width || 556) - 40 < 320;
    // Doc 155 §36: today's battery charge in green between the two grid values
    const stored = this._config.battery_charge_today_entity;
    const mid = stored ? `<span style="color:${t.store}">${narrow ? "gespeichert" : "heute gespeichert"} ${this._energy(stored)}</span>` : "";
    return `<div class="gday"><span style="color:${t.draw}">${imp ? `${narrow ? "bezogen" : "heute bezogen"} ${this._energy(imp)}` : ""}</span>${mid}<span style="color:${t.feed}">${exp ? `eingespeist ${this._energy(exp)}` : ""}</span></div>`;
  }

  // colour of a CO2 value without steps between the anchors green / yellow / red (Doc 155 §27.2 F1)
  _co2Color(v, t) {
    const s = Array.isArray(this._config.co2_scale) && this._config.co2_scale.length === 3 && this._config.co2_scale.every(Number.isFinite) ? this._config.co2_scale : CO2_SCALE;
    const [g, y, r] = [t.store, t.feed, t.red].map(rgb);
    if (v <= s[0]) return mix(g, g, 0);
    if (v >= s[2]) return mix(r, r, 0);
    return v <= s[1] ? mix(g, y, (v - s[0]) / (s[1] - s[0])) : mix(y, r, (v - s[1]) / (s[2] - s[1]));
  }

  // last line (Doc 155 §27): CO2 forecast of the grid as a band over the next 48 h; without an
  // interval for now the line is left out, nothing is made up
  _co2Line(t) {
    const st = this._hass.states[this._config.co2_forecast_entity];
    const raw = st?.attributes?.[this._config.co2_forecast_attribute || "raw_forecast"];
    if (!Array.isArray(raw)) return "";
    const now = Date.now();
    // up to two hours back, so the "jetzt" mark stands clear of the band's left end
    const list = raw.map((e) => ({ a: Date.parse(e?.start), b: Date.parse(e?.end), v: Number(e?.value) }))
      .filter((e) => Number.isFinite(e.a) && Number.isFinite(e.b) && Number.isFinite(e.v) && e.b > e.a && e.b > now - 2 * 3600000 && e.a < now + 48 * 3600000)
      .sort((p, q) => p.a - q.a);
    const cur = list.find((e) => e.a <= now && now < e.b);
    if (!cur) return "";
    const from = list[0].a, to = list[list.length - 1].b, span = to - from;
    const pos = (x) => ((x - from) / span * 100).toFixed(2);
    const narrow = (this._width || 556) - 40 < 320;
    const best = list.filter((e) => e.a >= cur.a).reduce((x, e) => (e.v < x.v ? e : x), cur);
    const cheap = best === cur || best.v > cur.v * 0.9;
    const pct = Math.round((best.v - cur.v) / cur.v * 100);
    const bd = new Date(best.a);
    // Doc 155 §31 T2: the short form keeps the value of the low point, the percentage goes
    const bestText = cheap ? "jetzt schon günstig"
      : narrow ? `best ${dayWord(bd, new Date(now))} ${bd.getHours()} Uhr · ${Math.round(best.v)} g`
        : `am besten ${weekday(bd)} ${bd.getHours()} Uhr · ${Math.round(best.v)} g (−${Math.abs(pct)} %)`;
    // Doc 155 §31 T1: the hour of the low point gets a ring in the card colour
    const band = list.map((e) => `<i${!cheap && e === best ? ` class="co2low"` : ""} style="left:${pos(e.a)}%;width:${(Number(pos(e.b)) - Number(pos(e.a)) + 0.05).toFixed(2)}%;background:${this._co2Color(e.v, t)}"></i>`).join("");
    // its value in the mark line, kept inside the card; a day mark too close to it gives way
    const W = Math.max(1, (this._width || 556) - 40);
    let low = "", lowPx = null, lowW = 0;
    if (!cheap) {
      const text = `${Math.round(best.v)} g`;
      lowW = text.length * 7 + 4;
      lowPx = Math.max(lowW / 2, Math.min(W - lowW / 2, ((best.a + best.b) / 2 - from) / span * W));
      low = `<span class="co2lowv" style="left:${(lowPx / W * 100).toFixed(2)}%;color:${this._co2Color(best.v, t)}">${text}</span>`;
    }
    // day and hour marks at 00 and 12 o'clock, not too close to either end
    const marks = [];
    const m = new Date(from); m.setMinutes(0, 0, 0); m.setHours(m.getHours() < 12 ? 12 : 24);
    for (; m.getTime() < to; m.setHours(m.getHours() + 12)) {
      const p = (m.getTime() - from) / span * 100;
      const clash = lowPx != null && Math.abs(p / 100 * W - lowPx) < lowW / 2 + 22;
      if (p > 6 && p < 94 && !clash) marks.push(`<span style="left:${p.toFixed(2)}%">${weekday(m)} ${String(m.getHours()).padStart(2, "0")}</span>`);
    }
    if (low) marks.push(low);
    const nowColor = this._co2Color(cur.v, t);
    return `<div class="co2"><div class="co2-head"><span class="k">Strom im Netz · 48 h</span><span class="co2-v"><span style="color:${nowColor}">jetzt ${Math.round(cur.v)} g</span><span class="co2-best">${bestText}</span></span></div>
      <div class="co2bar"><div class="co2track" role="img" aria-label="CO2 im Netz, jetzt ${Math.round(cur.v)} g/kWh, ${esc(bestText)}">${band}</div><b class="co2now" style="left:${pos(now)}%"></b></div>
      <div class="co2marks">${marks.join("")}</div></div>`;
  }

  _render(layout) {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const t = this._hass.themes?.darkMode ? THEMES.dark : THEMES.light;
    const a = layout?.attributes;
    if (!layout || !a?.areas?.length || layout.state === "unavailable") {
      this.shadowRoot.innerHTML = `${this._style(t)}<ha-card><div class="wrap"><div class="head"><div><span class="k">PV-Anlage</span></div></div>
        <p class="hint">Anordnung nicht verfügbar. Der PV Monitor setzt sie beim Start und spätestens eine Minute nach einem Neustart von Home Assistant.</p></div></ha-card>`;
      return;
    }
    const strings = a.strings.map((s) => {
      const w = this._power(s.power_entity);
      return { ...s, w, spec: w != null && s.kwp ? w / s.kwp : null };
    });
    const known = strings.filter((s) => s.w != null);
    const total = known.length ? known.reduce((n, s) => n + s.w, 0) : null;
    // PV bar: DC power of the strings against the installed power of the layout (DC to DC)
    const kwp = strings.reduce((n, s) => n + (s.kwp || 0), 0);
    const pvPct = total != null && kwp > 0 ? Math.max(0, Math.min(100, total / (kwp * 1000) * 100)) : null;
    const kwpText = `der ${kwp.toLocaleString("de-DE", { maximumFractionDigits: 2 })} kWp`;
    const batteryEntity = this._config.battery_entity;
    // Doc 155 §21: with battery power the battery bar says what the battery does right now
    // ("lädt" green, "entlädt" blue); below GRID_DEADBAND it stays "Ladestand"
    let bSub = "Ladestand", bSubColor = "";
    if (batteryEntity && this._battery()) {
      const p = (e) => Math.max(0, this._power(e) ?? 0);
      const ch = p(this._config.battery_charge_entity), dis = p(this._config.battery_discharge_entity);
      if (ch >= GRID_DEADBAND && ch >= dis) [bSub, bSubColor] = [`lädt ${fmt(ch)}`, t.store];
      else if (dis >= GRID_DEADBAND) [bSub, bSubColor] = [`entlädt ${fmt(dis)}`, t.batt];
    }
    const bars = (batteryEntity ? this._bar("Batterie", this._percent(batteryEntity), bSub, t.store, t, bSubColor) : "")
      + this._bar("PV", pvPct, kwpText, t.accent, t)
      + this._extras().map((b) => this._bar(b.name || this._hass.states[b.entity]?.attributes?.friendly_name || b.entity, this._percent(b.entity), b.sub || "", b.color || t.store, t)).join("");
    const nBars = (batteryEntity ? 2 : 1) + this._extras().length;
    // 1 bar: full width, 2: side by side as before, 3 and more: as many as fit, wrapping on a narrow card
    const barsClass = nBars === 1 ? " one" : nBars === 2 ? "" : " many";
    const showRoof = this._config.roof !== false;
    const showOpen = this._config.open_button !== false;
    // further values in the head, right of the total; on a narrow card they wrap below it
    const values = this._list("values");
    let vals = values.map((b) => `<div class="val"><span class="k">${esc(b.name || this._hass.states[b.entity]?.attributes?.friendly_name || b.entity)}</span><span class="num val-v">${this._value(b.entity)}</span></div>`).join("");
    // grid flow (Doc 155 §9): one value, named and coloured by direction; positive = feed-in
    const gridEntity = this._config.grid_entity;
    let gridBar = "";
    if (gridEntity) {
      const g = this._power(gridEntity);
      const side = (w) => (w == null ? null : w >= GRID_DEADBAND ? "feed" : w <= -GRID_DEADBAND ? "draw" : "even");
      const dir = side(g);
      // Doc 155 §36: balance: true names the house balance (grid plus battery), the bar stays
      const bal = this._balance();
      const value = bal ? this._houseBalance(g) : g;
      const vdir = bal ? side(value) : dir;
      const name = bal ? { feed: "Überschuss", draw: "Bedarf" }[vdir] || "Ausgeglichen" : { feed: "Einspeisung", draw: "Bezug" }[dir] || "Netz";
      const color = bal ? { feed: t.store, draw: t.draw }[vdir] || t.text : { feed: t.feed, draw: t.draw }[dir] || t.text;
      // grid_head: false leaves this head value out, the centre bar keeps name and amount (Doc 155 §15)
      if (this._config.grid_head !== false) vals += `<div class="val grid-${vdir || "none"}"><span class="k">${name}</span><span class="num val-v" style="color:${color}">${fmt(value == null ? null : Math.abs(value))}</span></div>`;
      if (this._config.grid_bar !== false) gridBar = this._gridBar(g, dir, name, color, t, value);
    }
    const valsHtml = vals ? `<div class="vals">${vals}</div>` : "";
    const top = niceTop(Math.max(1, ...strings.map((s) => s.spec || 0)));
    // no value and 0 W look the same: a module that produces nothing has no colour
    const fill = (s) => (s.spec == null || s.spec <= 0 ? t.none : mix(t.lo, t.hi, 0.2 + 0.8 * Math.min(1, s.spec / top)));

    // areas side by side on one base line, as in the add-on's "Anlage" page
    // drawing width = content width of the card (padding 20 px on each side)
    const W = Math.max(280, Math.min(560, (this._width || 556) - 40));
    // roof text: at least 11 px, growing with the card up to about 1,4 times the former size
    const f = Math.max(11, Math.min(17, W / 30));
    const gap = Math.round(W / 20);
    const cols = a.areas.reduce((n, ar) => n + ar.cols, 0);
    const maxRows = Math.max(...a.areas.map((ar) => ar.rows));
    const c = Math.max(8, Math.min(34, (W - 8 - gap * (a.areas.length - 1)) / cols, 280 / maxRows));
    let x = (W - (cols * c + gap * (a.areas.length - 1))) / 2;
    const y0 = Math.round(f * 1.9), H = y0 + maxRows * c + Math.round(f * 2.6);
    let svg = "";
    const labels = [];
    for (const ar of a.areas) {
      const w = ar.cols * c, top_ = y0 + (maxRows - ar.rows) * c;
      svg += `<rect x="${(x - 5).toFixed(1)}" y="${(top_ - 5).toFixed(1)}" width="${(w + 10).toFixed(1)}" height="${(ar.rows * c + 10).toFixed(1)}" rx="8" fill="${t.roof}"></rect>`;
      svg += `<text x="${(x + w / 2).toFixed(1)}" y="${(top_ - f * 0.7).toFixed(1)}" fill="${t.muted}" font-size="${f.toFixed(1)}" text-anchor="middle">${esc(ar.name)}${ar.azimuth != null ? ` · ${Math.round(ar.azimuth)}°` : ""}</text>`;
      const centers = {};
      [...ar.cells].forEach((code, i) => {
        if (code === ".") return;
        const s = strings[CODES.indexOf(code)];
        if (!s) return;
        const cx = x + (i % ar.cols) * c, cy = top_ + Math.floor(i / ar.cols) * c;
        svg += `<rect x="${(cx + 1).toFixed(1)}" y="${(cy + 1).toFixed(1)}" width="${(c - 2).toFixed(1)}" height="${(c - 2).toFixed(1)}" rx="2" fill="${fill(s)}" stroke="${t.cell}" stroke-width="1"><title>${esc(s.name)}: ${fmt(s.w)}</title></rect>`;
        const m = (centers[s.id] = centers[s.id] || { x: 0, y: 0, n: 0, s });
        m.x += cx + c / 2; m.y += cy + c / 2; m.n += 1;
      });
      const small = [];
      for (const m of Object.values(centers)) {
        if (m.n >= 6) labels.push({ x: m.x / m.n, y: m.y / m.n, s: m.s, sub: `${ar.name} · ${m.s.name}` });
        else small.push(`${m.s.name} ${fmt(m.s.w)}`);
      }
      // strings of a few modules get their value below the area instead of a plaque
      // the line stays inside the drawing even when the area sits at its right edge
      const smallText = small.join(" · ");
      const half = smallText.length * f * 0.3;
      const sx = Math.max(half + 2, Math.min(W - half - 2, x + w / 2));
      if (small.length) svg += `<text x="${sx.toFixed(1)}" y="${(top_ + ar.rows * c + f * 1.8).toFixed(1)}" fill="${t.text}" font-size="${f.toFixed(1)}" font-weight="600" text-anchor="middle" class="num">${esc(smallText)}</text>`;
      x += w + gap;
    }
    // value plaques on top of the modules, one per string
    for (const l of labels) {
      // value bolder and larger than its label; the plaque covers only part of the modules
      const pw = Math.round(f * 7.4), ph = Math.round(f * 3.5);
      svg += `<rect x="${(l.x - pw / 2).toFixed(1)}" y="${(l.y - ph / 2).toFixed(1)}" width="${pw}" height="${ph}" rx="${Math.round(f * 0.8)}" fill="${t.pill}" fill-opacity="0.94"></rect>`;
      svg += `<text x="${l.x.toFixed(1)}" y="${(l.y - f * 0.22).toFixed(1)}" fill="${t.text}" font-size="${(f * 1.35).toFixed(1)}" font-weight="700" text-anchor="middle" class="num">${fmt(l.s.w)}</text>`;
      svg += `<text x="${l.x.toFixed(1)}" y="${(l.y + f * 0.98).toFixed(1)}" fill="${t.muted}" font-size="${f.toFixed(1)}" text-anchor="middle">${esc(l.sub)}</text>`;
    }
    const aria = `Dach von oben: ${strings.map((s) => `${s.name} ${fmt(s.w)}`).join(", ")}`;
    const panel = a.panel;
    const co2 = this._config.co2_forecast_entity ? this._co2Line(t) : "";
    this.shadowRoot.innerHTML = `${this._style(t, !!gridBar, !!gridBar && this._battery(), !!gridBar && this._daily(), !!co2)}<ha-card><div class="wrap">
      <div class="head"><div class="sum"><span class="k" title="Summe der Strings vor dem Wechselrichter (Gleichstrom). Die Einspeiseleistung (AC) liegt um den Wechselrichterverlust niedriger.">PV-Anlage · jetzt · DC</span><span class="total num">${fmt(total)}</span></div>
        ${valsHtml}${panel && showOpen ? `<button type="button" class="open">PV Monitor öffnen</button>` : ""}</div>
      <div class="bars${barsClass}">${bars}</div>${gridBar}${showRoof ? `
      <svg viewBox="0 0 ${W} ${H.toFixed(0)}" role="img" aria-label="${esc(aria)}">${svg}</svg>
      <div class="foot"><span class="scale"><span>0</span><i style="background:linear-gradient(90deg, ${mix(t.lo, t.hi, 0.2)}, ${mix(t.lo, t.hi, 1)})"></i><span>${top.toLocaleString("de-DE")} W/kWp</span></span>
        <span>Farbe je String nach Leistung pro kWp</span></div>` : ""}${co2}</div></ha-card>`;
    // No width from the observer (e.g. no ResizeObserver, or not laid out as a block):
    // take it from the rendered card itself and draw once more, before ever relying on 516.
    if (!this._width) {
      const measured = this.shadowRoot.querySelector("ha-card")?.getBoundingClientRect().width || 0;
      if (measured > 0) {
        this._width = Math.floor(measured / 10) * 10;
        this._key = null;
        this.hass = this._hass;
        return;
      }
    }
    const open = this.shadowRoot.querySelector(".open");
    if (open) open.addEventListener("click", () => {
      history.pushState(null, "", panel);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    });
  }

  _style(t, gridBar, battery, daily, co2) {
    return `<style>
      /* a custom element is inline by default, and a ResizeObserver reports 0 for it (Doc 145 H5) */
      :host { display: block; }
      .wrap { padding: 20px; display: flex; flex-direction: column; gap: 12px; color: ${t.text}; font-family: var(--paper-font-body1_-_font-family, Inter, system-ui, sans-serif); }
      .head { display: flex; justify-content: space-between; align-items: flex-end; gap: 8px 12px; flex-wrap: wrap; }
      .head > div { display: flex; flex-direction: column; gap: 2px; }
      .sum { flex: 1 0 auto; }
      .total { white-space: nowrap; }
      /* values next to the total (Doc 155): name small like the total's label, value readable from 2 m */
      .head > .vals { flex-direction: row; flex-wrap: wrap; align-items: flex-end; gap: 8px 24px; }
      .val { display: flex; flex-direction: column; gap: 2px; }
      .val-v { font-size: 28px; font-weight: 700; line-height: 1.1; white-space: nowrap; color: ${t.text}; }
      .k { font-size: 14px; font-weight: 500; color: ${t.muted}; }
      .num { font-family: "PVM Space Grotesk", var(--paper-font-body1_-_font-family, sans-serif); font-variant-numeric: tabular-nums; }
      .total { font-size: 44px; font-weight: 700; line-height: 1; color: ${t.accent}; }
      .open { flex: 0 1 auto; min-height: 44px; padding: 0 14px; white-space: nowrap; border-radius: 12px; border: 1px solid var(--divider-color, ${t.ridge}); background: none; color: ${t.text}; font-family: inherit; font-size: 14px; font-weight: 500; cursor: pointer; }
      svg { width: 100%; height: auto; display: block; }
      svg text { font-family: var(--paper-font-body1_-_font-family, Inter, system-ui, sans-serif); text-rendering: geometricPrecision; }
      .foot { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; font-size: 12px; color: ${t.muted}; }
      .scale { display: flex; align-items: center; gap: 8px; }
      .scale i { width: 140px; height: 8px; border-radius: 999px; display: inline-block; }
      .hint { margin: 0; color: ${t.muted}; }
      .bars { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
      .bars.one { grid-template-columns: 1fr; }
      /* 3 and more bars: side by side while each gets 80 px (3 fit a phone card), otherwise they wrap;
         label above value in every bar, so no value is cut and all bars stay on one line */
      .bars.many { grid-template-columns: repeat(auto-fit, minmax(80px, 1fr)); gap: 12px; }
      .bars.many .bar-head { flex-direction: column; align-items: flex-start; gap: 0; }
      .bar { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
      .bar-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; white-space: nowrap; }
      .bar-v { font-size: 20px; font-weight: 700; color: ${t.text}; white-space: nowrap; }
      /* the empty track is a faint tint of the bar's own colour, so 0 % never reads as full (Doc 145 B1) */
      .track { height: 10px; border-radius: 999px; background: rgba(128, 128, 128, 0.16); background: color-mix(in srgb, var(--bar) 14%, transparent); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--bar) 22%, transparent); overflow: hidden; }
      .track i { display: block; height: 100%; border-radius: 999px; background: var(--bar); }
      .bar-sub { font-size: 12px; color: ${t.muted}; }${gridBar ? `
      /* grid centre bar (Doc 155 §11): faint track tinted orange on the draw side, green on the feed side */
      .gbar { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
      .gtrack { position: relative; height: 10px; border-radius: 999px; background: rgba(128, 128, 128, 0.16); background: linear-gradient(90deg, color-mix(in srgb, ${t.draw} 14%, transparent) 50%, color-mix(in srgb, ${t.feed} 14%, transparent) 50%); box-shadow: inset 0 0 0 1px rgba(128, 128, 128, 0.22); overflow: hidden; }
      .gfill { position: absolute; top: 0; bottom: 0; }
      .gfill.feed { border-radius: 0 999px 999px 0; }
      .gfill.draw { border-radius: 999px 0 0 999px; }
      /* beyond grid_max: a small arrow at the outer end */
      .gfill.over::after { content: ""; position: absolute; top: 2px; border: 3px solid transparent; }
      .gfill.feed.over::after { right: 3px; border-left: 5px solid ${t.cell}; border-right: 0; }
      .gfill.draw.over::after { left: 3px; border-right: 5px solid ${t.cell}; border-left: 0; }
      .gzero { position: absolute; top: 0; bottom: 0; left: calc(50% - 1px); width: 2px; background: ${t.muted}; }
      .gends { display: flex; justify-content: space-between; font-size: 12px; color: ${t.muted}; }` : ""}${battery ? `
      /* the visible parts of the stacked bar in their colours, wrapping on a narrow card (Doc 155 §13) */
      .gparts { display: flex; flex-wrap: wrap; gap: 2px 14px; font-size: 13px; font-weight: 600; }
      .gparts span { white-space: nowrap; }` : ""}${daily ? `
      /* today's grid energy below the centre bar (Doc 155 §18) */
      .gday { display: flex; justify-content: space-between; gap: 2px 12px; font-size: 13px; font-weight: 600; }
      .gday span { white-space: nowrap; }${this._config.battery_charge_today_entity ? `
      /* three daily values (Doc 155 §36) wrap on a narrow card */
      .gday { flex-wrap: wrap; }` : ""}` : ""}${co2 ? `
      /* CO2 forecast band as the last line (Doc 155 §27), as high as the bars above */
      .co2 { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
      .co2-head { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 2px 12px; }
      .co2-head .k { white-space: nowrap; }
      .co2-v { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 2px 10px; font-size: 13px; font-weight: 600; }
      .co2-v span { white-space: nowrap; }
      .co2-best { color: ${t.muted}; font-weight: 500; }
      .co2track { position: relative; height: 10px; border-radius: 999px; overflow: hidden; background: rgba(128, 128, 128, 0.16); }
      .co2track i { position: absolute; top: 0; bottom: 0; }
      .co2bar { position: relative; }
      .co2now { position: absolute; top: -3px; bottom: -3px; width: 3px; margin-left: -1.5px; border-radius: 2px; background: ${t.text}; box-shadow: 0 0 0 1px ${t.cell}; }
      .co2marks { position: relative; height: 14px; font-size: 12px; color: ${t.muted}; }
      .co2marks span { position: absolute; top: 0; transform: translateX(-50%); white-space: nowrap; }
      /* low point (Doc 155 §31): a ring in the card colour around its hour, its value below */
      .co2track i.co2low { box-shadow: inset 0 0 0 2px ${t.cell}; }
      .co2marks .co2lowv { font-weight: 700; }` : ""}
    </style>`;
  }
}

if (!customElements.get("pv-monitor-roof-card")) customElements.define("pv-monitor-roof-card", PvMonitorRoofCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "pv-monitor-roof-card")) {
  window.customCards.push({ type: "pv-monitor-roof-card", name: "PV Monitor Dach", description: "Module an ihrem Platz, gefärbt nach Leistung je String (aus dem PV Monitor)", preview: false });
}
console.info(`%c PV-MONITOR-ROOF-CARD %c ${CARD_VERSION} `, "background:#F5B342;color:#0B1020;font-weight:700", "");
