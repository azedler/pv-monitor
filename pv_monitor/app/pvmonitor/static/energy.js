"use strict";

// The pages "Heute" (yesterday, today, tomorrow) and "Historie" (week, month,
// year, everything). Both take their figures from Home Assistant's statistics;
// months before those begin come from "Erfassung". A figure that is missing is
// named as missing and never shown as 0.
// Uses $, esc, nf, api from app.js and Story from story.js.

const Energy = (() => {
  const MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
  const SHORT = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
  const WEEKDAYS = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
  const f1 = (n) => n.toFixed(1);
  const dec = (v, d) => nf(d).format(v);
  const share = (v) => (v == null ? "–" : dec(v * 100, 0) + " %");
  const tick = (v) => new Intl.NumberFormat("de-DE", { maximumFractionDigits: 2 }).format(v);
  const noon = (iso) => new Date(iso + "T12:00:00");
  const dayMonth = (iso) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;
  const clock = (ms, tz) => new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: tz }).format(ms);
  const active = (id) => !$("#" + id).hidden;

  // ----------------------------------------------------------- shared pieces

  function segment(items, current, attr, label) {
    return `<div class="seg even" role="group" aria-label="${label}">${items
      .map(([key, text]) => `<button type="button" ${attr}="${key}" aria-pressed="${key === current}">${text}</button>`)
      .join("")}</div>`;
  }

  const big = (value, unit, tone) => `<div class="figure${tone ? " " + tone : ""}"><b>${esc(value)}</b><span>${unit}</span></div>`;

  function splitCard(title, total, parts, missing, note) {
    if (missing) return `<section class="panel slim"><h2>${title}</h2><p class="lack">${esc(missing)}</p></section>`;
    const [a, b] = parts;
    const width = a.share == null ? 0 : Math.max(0, Math.min(100, a.share * 100));
    const bar = a.share == null
      ? '<div class="duo" aria-hidden="true"><i style="flex:1;background:var(--track)"></i></div>'
      : `<div class="duo" aria-hidden="true">${width > 0 ? `<i style="flex:${f1(width)};background:${a.color}"></i>` : ""}${width < 100 ? `<i style="flex:${f1(100 - width)};background:${b.color}"></i>` : ""}</div>`;
    return `<section class="panel slim"><h2>${title}</h2>${big(total, "kWh")}${note ? `<p class="sub">${esc(note)}</p>` : ""}${bar}
      <div class="duo-legend"><div><span>${esc(a.label)} · ${share(a.share)}</span><b>${esc(a.value)} kWh</b></div><div><span>${esc(b.label)}</span><b>${esc(b.value)} kWh</b></div></div></section>`;
  }

  /** "27,93 ct", or "27,93 bis 31,20 ct" when the price changed in the period. */
  function cents(range) {
    const [lo, hi] = range.map((v) => dec(v * 100, 2));
    return lo === hi ? `${lo} ct` : `${lo} bis ${hi} ct`;
  }

  function sumCards(sums, saving, digits, battery) {
    const n = (v) => dec(v, digits(v));
    const came = sums.consumption == null ? "Für den Verbrauch fehlen Werte von Netz oder Akku." : null;
    const went = sums.used == null ? "Für diese Aufteilung fehlen Werte von Erzeugung oder Einspeisung." : null;
    let money;
    if (!saving) money = '<p class="lack">Lässt sich ohne die fehlenden Werte nicht rechnen.</p>';
    else if (saving.eur == null) money = '<p class="lack">Für diesen Zeitraum fehlt ein Preis unter Tarife.</p>';
    else
      money = `${big(dec(saving.eur, saving.eur < 100 ? 2 : 0), "€", "sun")}<p class="sub">Selbst genutzter Strom zu ${cents(saving.price)}${saving.rate ? ` plus Einspeisung zu ${cents(saving.rate)}` : ""}</p>`;
    return `<div class="cards3">
      ${splitCard("Woher kam der Strom?", came ? "" : n(sums.consumption), came ? [] : [
        { label: battery ? "Dach und Akku" : "Dach", share: sums.own_share, value: n(sums.own), color: "var(--sun)" },
        { label: "Netz", value: n(sums.grid), color: "var(--grid)" }], came)}
      ${splitCard("Wohin ging der Solarstrom?", went ? "" : n(sums.pv), went ? [] : [
        { label: "selbst genutzt", share: sums.used_share, value: n(sums.used), color: "var(--sun)" },
        { label: "eingespeist", value: n(sums.feed), color: "var(--feed)" }], went, sums.hut > 0 ? `davon Hundehütte ${n(sums.hut)} kWh` : "")}
      <section class="panel slim"><h2>Gespart</h2>${money}</section></div>`;
  }

  /** A round step that puts at most four lines on the axis. */
  function niceStep(max, lines) {
    const raw = max / (lines || 4);
    const pow = Math.pow(10, Math.floor(Math.log10(raw)));
    return [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw * 0.999);
  }

  /** Pointer and arrow keys pick a position; a tap keeps it, the mouse lets go. */
  function pickable(svg, pick, move, clear) {
    const at = (ev) => {
      const box = svg.getBoundingClientRect();
      pick(ev.clientX - box.left);
    };
    svg.addEventListener("pointerdown", at);
    svg.addEventListener("pointermove", at);
    if (clear) svg.addEventListener("pointerleave", (ev) => ev.pointerType === "mouse" && clear());
    svg.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
      ev.preventDefault();
      move(ev.key === "ArrowLeft" ? -1 : 1);
    });
  }

  function failure(id, title, picker, text) {
    $("#" + id).innerHTML = `<div class="pagehead tight"><div class="lead"><h1>${title}</h1></div>${picker}</div><div class="hint">${esc(text)}</div>`;
  }

  // ------------------------------------------------------------------ Heute

  const DAYS = [["yesterday", "Gestern"], ["today", "Heute"], ["tomorrow", "Morgen"]];
  let day = "today";
  let data = null;
  let at = null; // picked moment in ms
  let timer = null;
  let loaded = 0;
  let seq = 0;
  let dayWidth = 0;

  const dayPicker = () => segment(DAYS, day, "data-day", "Tag");
  const longDate = (iso) => noon(iso).toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });

  async function loadDay() {
    const mine = ++seq;
    try {
      const fresh = await api("GET", `api/day?day=${day}`);
      if (mine !== seq) return;
      data = fresh;
      loaded = Date.now();
      renderDay();
    } catch (err) {
      if (mine !== seq) return;
      data = null;
      failure("today", "Heute", dayPicker(), err.message.replace(/\.?$/, ".") + " Die Seite versucht es jede Minute erneut.");
      bindDay();
    }
  }

  function dayTitle() {
    if (day === "tomorrow") {
      const total = data.forecast.total;
      return total == null ? "Morgen" : `Morgen rund ${dec(total, total < 1 ? 1 : 0)} kWh Sonne`;
    }
    if (!data.curve.length) return "Noch keine Werte";
    return `${share(data.sums.own_share)} vom eigenen Dach`;
  }

  function daySub() {
    const what = day === "tomorrow" ? "Prognose" : day === "yesterday" ? "ganzer Tag" : data.asof ? `bis ${clock(data.asof, data.tz)} Uhr` : "";
    return longDate(data.date) + (what ? " · " + what : "");
  }

  function renderDay() {
    const el = $("#today");
    const tomorrow = day === "tomorrow";
    const fc = data.forecast || {};
    let html = `<div class="pagehead tight"><div class="lead"><h1>${esc(dayTitle())}</h1><span class="day">${esc(daySub())}</span></div>${dayPicker()}</div>`;
    if (!data.configured) html += '<div class="hint">Welche Zähler zählen, legst du unter <b>Einrichtung</b> fest. Danach erscheint hier der Tag.</div>';
    else if (tomorrow && !fc.points) html += `<div class="hint">${esc(fc.hint)}</div>`;
    else if (!tomorrow && !data.curve.length)
      html += `<div class="hint">${day === "today" ? "Für heute gibt es noch keine Werte. Home Assistant liefert sie alle fünf Minuten." : "Für diesen Tag hat Home Assistant keine Werte."}</div>`;
    if (tomorrow ? fc.points : data.curve.length || fc.points) {
      html += `<section class="panel slim"><div class="head"><h2>${tomorrow ? "Erzeugung" : "Erzeugung und Verbrauch"}</h2><span class="read" id="day-read" aria-live="polite"></span></div>
        <div id="day-chart"></div>
        <div class="legend-inline"><span><i style="background:var(--sun)"></i>Erzeugung</span>${tomorrow ? "" : '<span><i class="line" style="background:var(--text2)"></i>Verbrauch</span>'}${fc.points && fc.points.length ? '<span class="muted">gestrichelt = Prognose Solcast</span>' : ""}</div>
        ${fc.hint && !tomorrow ? `<p class="sub">${esc(fc.hint)}</p>` : ""}${data.step === "hour" ? '<p class="sub">Für diesen Tag gibt es nur noch Stundenwerte.</p>' : ""}</section>`;
    }
    if (!tomorrow && data.curve.length) {
      html += sumCards(data.sums, data.saving, () => 1, data.battery_expected);
      if (data.battery)
        html += `<section class="panel slim"><div class="head"><h2>Akku</h2><span class="read">${day === "today" ? `jetzt ${dec(data.battery.now, 0)} % · ` : ""}höchstens ${dec(data.battery.max, 0)} %</span></div><div id="soc-chart"></div></section>`;
      else if (data.battery_expected)
        html += `<section class="panel slim"><h2>Akku</h2><p class="lack">${day === "today" ? "Für den Ladestand liefert Home Assistant heute keine Werte." : "Für den Ladestand hat Home Assistant von gestern keine Werte."}</p></section>`;
    }
    if (tomorrow && fc.points)
      html += `<div class="cards3"><section class="panel slim"><h2>Erwartete Erzeugung</h2>${big(dec(fc.total, 1), "kWh", "sun")}
        <p class="sub">${data.today_pv == null ? "" : `Heute sind es bisher ${dec(data.today_pv, 1)} kWh. `}Eine Prognose für den Verbrauch gibt es nicht.</p></section></div>`;
    html += tomorrow
      ? fc.points ? '<p class="source">Quelle: Solcast über Home Assistant, Halbstundenwerte.</p>' : ""
      : `<p class="source">Quelle: Zähler aus Home Assistant, neu alle fünf Minuten. Verbrauch = Erzeugung + Netzbezug − Einspeisung + Entladen − Laden.</p>`;
    el.innerHTML = html;
    bindDay();
    drawDay();
  }

  function bindDay() {
    $("#today").querySelectorAll("[data-day]").forEach((b) =>
      b.addEventListener("click", () => {
        day = b.dataset.day;
        at = null;
        loadDay();
      })
    );
  }

  /** SVG paths of one column of the curve; a missing slot leaves a gap. */
  function curvePaths(rows, column, X, Y, base) {
    const runs = [];
    let run = null;
    let end = null;
    for (const r of rows) {
      if (r[column] == null) {
        run = null;
        continue;
      }
      if (!run || r[0] - end > 1000) runs.push((run = []));
      run.push(r);
      end = r[1];
    }
    let line = "";
    let area = "";
    for (const part of runs) {
      const first = part[0], last = part[part.length - 1];
      const pts = [[first[0], first[column]], ...part.map((r) => [(r[0] + r[1]) / 2, r[column]]), [last[1], last[column]]].map(([t, v]) => `${f1(X(t))} ${f1(Y(v))}`);
      line += "M" + pts.join(" L");
      area += `M${f1(X(first[0]))} ${base} L${pts.join(" L")} L${f1(X(last[1]))} ${base} Z`;
    }
    return { line, area };
  }

  const hourTexts = (X, y) =>
    data.ticks.map(([ms, h]) => `<text class="ax" x="${f1(X(ms))}" y="${y}" text-anchor="${h === 0 ? "start" : h === 24 ? "end" : "middle"}">${h}${h === 12 ? " Uhr" : ""}</text>`).join("");

  /** ``again``: the chart itself brought a scroll bar, so the width shrank. */
  function drawDay(again) {
    const box = $("#day-chart");
    if (!box) return;
    const w = (dayWidth = Math.round(box.clientWidth));
    if (!w) return;
    const h = w > 620 ? 300 : 230, y0 = h - 24, x1 = w - 40;
    const rows = data.curve || [];
    const fc = (data.forecast && data.forecast.points) || [];
    const top = Math.max(1, ...rows.map((r) => Math.max(r[2] || 0, r[3] || 0)), ...fc.map((p) => p[1]));
    const step = niceStep(top);
    const max = Math.ceil(top / step - 1e-9) * step;
    const X = (t) => (x1 * (t - data.start)) / (data.end - data.start);
    const Y = (v) => y0 - ((y0 - 12) * v) / max;
    let svg = "";
    for (let i = 0; i * step <= max + 1e-9; i++) {
      const v = i * step, last = v + step > max + 1e-9;
      svg += `<line class="gl" x1="0" x2="${x1}" y1="${f1(Y(v))}" y2="${f1(Y(v))}"></line><text class="ax" x="${w}" y="${f1(Y(v) + 4)}" text-anchor="end">${tick(v)}${last ? " kW" : ""}</text>`;
    }
    const pv = curvePaths(rows, 2, X, Y, y0), use = curvePaths(rows, 3, X, Y, y0);
    svg += `<path d="${pv.area}" fill="var(--sun)" fill-opacity=".35"></path><path d="${pv.line}" class="ln" stroke="var(--sun)"></path>`;
    if (fc.length) {
      const pts = fc.map((p) => `${f1(X(p[0]))} ${f1(Y(p[1]))}`).join(" L");
      if (day === "tomorrow") svg += `<path d="M${f1(X(fc[0][0]))} ${y0} L${pts} L${f1(X(fc[fc.length - 1][0]))} ${y0} Z" fill="var(--sun)" fill-opacity=".35"></path>`;
      svg += `<path d="M${pts}" class="ln" stroke="var(--sun)" stroke-dasharray="4 5"></path>`;
    }
    svg += `<path d="${use.line}" class="ln" stroke="var(--text2)"></path>`;
    if (day === "today") {
      const nx = X(data.now), right = nx < 46;
      svg += `<line x1="${f1(nx)}" x2="${f1(nx)}" y1="4" y2="${y0}" stroke="var(--text)" stroke-width="1.5"></line><text x="${f1(nx + (right ? 6 : -6))}" y="16" fill="var(--text)" font-size="12" font-weight="600" text-anchor="${right ? "start" : "end"}">jetzt</text>`;
    }
    svg += `<line id="day-cross" y1="4" y2="${y0}" stroke="var(--muted)" stroke-dasharray="2 4" visibility="hidden"></line>${hourTexts(X, h - 6)}`;
    const alt = day === "tomorrow" ? "Erwartete Erzeugung morgen über den Tag" : "Erzeugung als Fläche, Verbrauch als Linie über den Tag";
    box.innerHTML = `<svg class="scrub" tabindex="0" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${alt}. Pfeiltasten wählen eine Uhrzeit.">${svg}</svg>`;

    const slots = [...rows.map((r) => ({ from: r[0], to: r[1], pv: r[2], use: r[3] })), ...fc.map((p) => ({ from: p[0] - 900000, to: p[0] + 900000, fc: p[1] }))];
    const say = (s, label) => {
      const parts = [label];
      if (s.fc != null) parts.push(`Prognose ${dec(s.fc, 1)} kW`);
      else {
        parts.push(`Sonne ${s.pv == null ? "–" : dec(s.pv, 1) + " kW"}`);
        parts.push(`Verbrauch ${s.use == null ? "–" : dec(s.use, 1) + " kW"}`);
      }
      return parts.join(" · ");
    };
    const show = () => {
      const read = $("#day-read"), cross = $("#day-cross");
      const i = at == null ? -1 : nearest(slots, at);
      cross.setAttribute("visibility", i < 0 ? "hidden" : "visible");
      if (i >= 0) {
        const s = slots[i], x = X((s.from + s.to) / 2);
        cross.setAttribute("x1", f1(x));
        cross.setAttribute("x2", f1(x));
        read.textContent = say(s, clock(s.fc != null ? (s.from + s.to) / 2 : s.from, data.tz));
      } else if (day === "today" && rows.length) {
        const s = slots[rows.length - 1];
        read.textContent = say(s, data.now - s.to < 15 * 60000 ? "jetzt" : clock(s.to, data.tz));
      } else read.textContent = "Antippen zeigt Uhrzeit und Leistung";
    };
    pickable(
      box.firstChild,
      (x) => {
        at = data.start + (Math.max(0, Math.min(x1, x)) / x1) * (data.end - data.start);
        show();
      },
      (n) => {
        const from = at == null ? (day === "today" && rows.length ? rows.length - 1 : 0) : nearest(slots, at);
        const s = slots[Math.max(0, Math.min(slots.length - 1, from + n))];
        at = (s.from + s.to) / 2;
        show();
      },
      () => {
        at = null;
        show();
      }
    );
    show();
    drawSoc(w, x1);
    if (!again && Math.round(box.clientWidth) !== w) drawDay(true);
  }

  function nearest(slots, t) {
    let best = -1, dist = Infinity;
    slots.forEach((s, i) => {
      const d = Math.abs((s.from + s.to) / 2 - t);
      if (d < dist) [best, dist] = [i, d];
    });
    return best;
  }

  function drawSoc(w, x1) {
    const box = $("#soc-chart");
    if (!box) return;
    const top = data.battery.max > 50 ? 100 : 50;
    const X = (t) => (x1 * (t - data.start)) / (data.end - data.start);
    const Y = (v) => 88 - (80 * v) / top;
    const p = curvePaths(data.battery.curve, 2, X, Y, 88);
    const most = `höchstens ${dec(data.battery.max, 0)} Prozent`;
    const alt = data.day === "today" ? `Akku-Ladestand heute: jetzt ${dec(data.battery.now, 0)} Prozent, ${most}` : `Akku-Ladestand gestern: ${most}`;
    box.innerHTML = `<svg width="${w}" height="110" viewBox="0 0 ${w} 110" role="img" aria-label="${alt}">
      <line class="gl" x1="0" x2="${x1}" y1="8" y2="8"></line><text class="ax" x="${w}" y="12" text-anchor="end">${top} %</text><line class="gl" x1="0" x2="${x1}" y1="88" y2="88"></line>
      <path d="${p.area}" fill="var(--store)" fill-opacity=".35"></path><path d="${p.line}" class="ln" stroke="var(--store)"></path>${hourTexts(X, 106)}</svg>`;
  }

  function schedule() {
    clearInterval(timer);
    timer = null;
    if (active("today") && !document.hidden) timer = setInterval(loadDay, 60000);
  }

  // --------------------------------------------------------------- Historie

  const RANGES = [["week", "Woche"], ["month", "Monat"], ["year", "Jahr"], ["all", "Gesamt"]];
  let range = "month";
  let anchor = {}; // range -> a day inside the shown period; none = the current one
  let hist = null;
  let picked = null;
  let histSeq = 0;
  let histWidth = 0;
  let histNarrow = false; // how the long-term part was laid out

  const histPicker = () => segment(RANGES, range, "data-range", "Zeitraum");
  const monthShort = (iso) => `${SHORT[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
  const digits = (v) => (Math.abs(v) < 100 ? 1 : 0);

  async function loadHistory() {
    const mine = ++histSeq;
    try {
      const fresh = await api("GET", `api/history?range=${range}` + (anchor[range] ? `&at=${anchor[range]}` : ""));
      if (mine !== histSeq) return;
      hist = fresh;
      picked = null;
      renderHistory();
    } catch (err) {
      if (mine !== histSeq) return;
      hist = null;
      failure("history", "Historie", histPicker(), err.message);
      if (range === "all") $("#history").insertAdjacentHTML("beforeend", longTerm());
      bindHistory();
    }
  }

  function periodLabel() {
    const { start: a, end: b } = hist;
    if (range === "week") {
      if (a.slice(0, 7) === b.slice(0, 7)) return `${a.slice(8, 10)}. – ${dayMonth(b)}${b.slice(0, 4)}`;
      return `${dayMonth(a)}${a.slice(0, 4) === b.slice(0, 4) ? "" : a.slice(0, 4)} – ${dayMonth(b)}${b.slice(0, 4)}`;
    }
    if (range === "month") return `${MONTHS[Number(a.slice(5, 7)) - 1]} ${a.slice(0, 4)}`;
    if (range === "year") return a.slice(0, 4);
    return `${monthShort(a)} – ${monthShort(b)}`;
  }

  const longTerm = () => {
    const width = $("#history").clientWidth;
    histNarrow = width < 900;
    return width ? Story.longTerm(histNarrow) : "";
  };

  function notes() {
    const out = [];
    const many = hist.unit === "day" ? ["Tag", "Tage"] : ["Monat", "Monate"];
    const n = (hist.gaps || []).length;
    if (n) out.push(`Für ${n} ${many[n === 1 ? 0 : 1]} fehlen Werte; ${n === 1 ? "er ist" : "sie sind"} in den Summen nicht enthalten.`);
    if (hist.missing_meters.length) out.push(`Diese Zähler fehlen in der Einrichtung oder liefern keine Statistik: ${hist.missing_meters.join(", ")}. Deshalb zeigt die Historie nur Monate aus der Erfassung.`);
    return out;
  }

  function sourceText() {
    const parts = [];
    const until = hist.readings_until;
    const allReadings = until && hist.items.every((i) => i.source !== "ha");
    if (allReadings) parts.push("Quelle: Monatswerte aus der Erfassung, je Abrechnungsmonat.");
    else if (until) parts.push(`Quelle: bis ${MONTHS[Number(until.slice(5, 7)) - 1]} ${until.slice(0, 4)} die Erfassung (je Abrechnungsmonat), danach die Zähler aus Home Assistant.`);
    else parts.push("Quelle: Zähler aus Home Assistant.");
    parts.push("„Gespart“ zählt Akkustrom erst beim Entladen und liegt deshalb leicht unter dem Erlös in „Wirtschaft“.");
    return parts.join(" ");
  }

  function renderHistory() {
    const el = $("#history");
    const h = hist;
    if (!h.items.length) {
      const why = h.missing_meters.length ? notes()[0] : "Es gibt noch keinen vollständigen Zeitraum.";
      failure("history", "Historie", histPicker(), why);
      if (range === "all") el.insertAdjacentHTML("beforeend", longTerm());
      return bindHistory();
    }
    const arrow = (dir, to, label, d) => `<button type="button" data-to="${to || ""}" aria-label="${label}" ${to ? "" : "disabled"}><svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg></button>`;
    const label = `<span><b>${esc(periodLabel())}</b>${h.running ? `<small>läuft noch, Stand ${dayMonth(h.today)}, ${clock(h.asof, h.tz)} Uhr</small>` : ""}</span>`;
    const nav = range === "all" ? `<div class="pager">${label}</div>` : `<div class="pager">${arrow(-1, h.prev, "Zeitraum davor", "M11 4 L6 9 L11 14")}${label}${arrow(1, h.next, "Zeitraum danach", "M7 4 L12 9 L7 14")}</div>`;
    let html = `<div class="pagehead tight"><div class="lead"><h1>${h.sums ? esc(share(h.sums.own_share)) + " vom eigenen Dach" : "Keine Werte"}</h1></div>${histPicker()}</div>${nav}`;
    html += notes().map((t) => `<div class="hint">${esc(t)}</div>`).join("");
    if (h.sums) {
      html += `<section class="panel slim"><div class="head"><h2>Erzeugung und Netzbezug, ${h.unit === "day" ? "kWh je Tag" : "kWh je Monat"}</h2><span class="read" id="hist-read" aria-live="polite"></span></div><div id="hist-chart"></div>
        <div class="legend-inline"><span><i style="background:var(--sun)"></i>Erzeugung</span><span><i style="background:var(--grid)"></i>Netzbezug</span></div></section>`;
      html += sumCards(h.sums, h.saving, digits, h.sums.charged > 0 || h.sums.discharged > 0);
    }
    html += `<p class="source">${esc(sourceText())}</p>`;
    el.innerHTML = html + (range === "all" ? longTerm() : "");
    bindHistory();
    drawHistory();
  }

  function bindHistory() {
    const el = $("#history");
    el.querySelectorAll("[data-range]").forEach((b) => b.addEventListener("click", () => { range = b.dataset.range; loadHistory(); }));
    el.querySelectorAll("[data-to]").forEach((b) =>
      b.addEventListener("click", () => {
        // back in the current period: follow the calendar again
        anchor[range] = b.dataset.to === hist.today ? null : b.dataset.to;
        loadHistory();
      })
    );
  }

  function barLabel(item, i, w) {
    const d = noon(item.date), n = hist.items.length;
    if (range === "week") return WEEKDAYS[d.getDay()];
    if (range === "month") return [1, 7, 14, 21, 28].includes(d.getDate()) ? d.getDate() + "." : null;
    if (range === "year") return w > 620 ? SHORT[d.getMonth()] : SHORT[d.getMonth()][0];
    if (d.getMonth() === 0) return String(d.getFullYear());
    return d.getMonth() === 6 && n < 40 && i > 1 && i < n - 1 ? "Jul" : null;
  }

  function drawHistory(again) {
    const box = $("#hist-chart");
    if (!box) return;
    const w = (histWidth = Math.round(box.clientWidth));
    if (!w) return;
    const items = hist.items, n = items.length;
    const h = w > 620 ? 340 : 270, ph = h - 22, x1 = w - 44;
    const up = Math.max(0.1, ...items.map((i) => i.pv || 0)), down = Math.max(0.1, ...items.map((i) => i.grid || 0));
    const k = (ph - 14) / (up + down), axis = 8 + k * up, stepX = x1 / n, bw = Math.max(3, Math.min(34, stepX * 0.68));
    const step = niceStep(Math.max(up, down));
    let svg = `<rect id="hist-mark" y="0" width="${f1(stepX)}" height="${ph}" rx="4" fill="var(--track)" visibility="hidden"></rect>`;
    const gridLine = (y, v) => `<line class="gl" x1="0" x2="${x1}" y1="${f1(y)}" y2="${f1(y)}"></line><text class="ax" x="${w}" y="${f1(y + 4)}" text-anchor="end">${tick(v)}</text>`;
    if (k * step > 18) {
      for (let v = step; v <= up; v += step) svg += gridLine(axis - k * v, v);
      for (let v = step; v <= down; v += step) svg += gridLine(axis + k * v, v);
    }
    items.forEach((it, i) => {
      const x = f1(i * stepX + (stepX - bw) / 2);
      if (it.source) {
        const a = k * it.pv, b = k * it.grid;
        svg += `<rect x="${x}" y="${f1(axis - 1 - a)}" width="${f1(bw)}" height="${f1(a)}" rx="2" fill="var(--sun)"></rect><rect x="${x}" y="${f1(axis + 1)}" width="${f1(bw)}" height="${f1(b)}" rx="2" fill="var(--grid)"></rect>`;
      } else if (!it.future) svg += `<text class="ax" x="${f1((i + 0.5) * stepX)}" y="${f1(axis - 6)}" text-anchor="middle">?</text>`;
      const text = barLabel(it, i, w);
      if (text) svg += `<text class="ax" x="${f1(Math.max(12, Math.min(x1 - 12, (i + 0.5) * stepX)))}" y="${h - 5}" text-anchor="middle">${text}</text>`;
    });
    svg += `<line x1="0" x2="${x1}" y1="${f1(axis)}" y2="${f1(axis)}" stroke="var(--muted)"></line><text class="ax" x="${w}" y="${f1(axis + 4)}" text-anchor="end">0</text>`;
    box.innerHTML = `<svg class="scrub" tabindex="0" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Balken: Erzeugung nach oben, Netzbezug nach unten, gleicher Maßstab. Pfeiltasten wählen einen Balken.">${svg}</svg>`;

    const usable = items.map((it, i) => (it.source ? i : -1)).filter((i) => i >= 0);
    const show = () => {
      const i = picked == null ? usable[usable.length - 1] : picked;
      const it = items[i], d = noon(it.date), mark = $("#hist-mark");
      mark.setAttribute("x", f1(i * stepX));
      mark.setAttribute("visibility", "visible");
      const name = hist.unit === "day" ? `${WEEKDAYS[d.getDay()]} ${dayMonth(it.date)}` : monthShort(it.date);
      const v = (x) => dec(x, digits(x));
      $("#hist-read").textContent = it.source ? `${name}: ${v(it.pv)} erzeugt, ${v(it.grid)} bezogen, ${v(it.consumption)} verbraucht` : `${name}: ${it.future ? "noch keine Werte" : "Werte fehlen"}`;
    };
    pickable(
      box.firstChild,
      (x) => {
        picked = Math.max(0, Math.min(n - 1, Math.floor(x / stepX)));
        show();
      },
      (by) => {
        picked = Math.max(0, Math.min(n - 1, (picked == null ? usable[usable.length - 1] : picked) + by));
        show();
      }
    );
    show();
    if (!again && Math.round(box.clientWidth) !== w) drawHistory(true);
  }

  // ----------------------------------------------------------------- wiring

  function onTab(tab) {
    schedule();
    if (tab === "today") loadDay();
    if (tab === "history") loadHistory();
  }

  /** The stored months or tariffs changed: refresh the part taken from them. */
  function refresh() {
    if (active("history") && range === "all" && hist) loadHistory();
  }

  document.addEventListener("visibilitychange", () => {
    schedule();
    if (!document.hidden && active("today") && Date.now() - loaded > 60000) loadDay();
  });

  new ResizeObserver(() => {
    const dayBox = $("#day-chart"), histBox = $("#hist-chart");
    if (active("today") && data && dayBox && Math.round(dayBox.clientWidth) !== dayWidth) drawDay();
    if (!active("history") || !hist || !histBox) return;
    if (range === "all" && $("#history").clientWidth < 900 !== histNarrow) renderHistory();
    else if (Math.round(histBox.clientWidth) !== histWidth) drawHistory();
  }).observe($("main"));

  return { onTab, refresh };
})();
