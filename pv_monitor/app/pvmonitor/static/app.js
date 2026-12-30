"use strict";

// All URLs are relative: behind Home Assistant ingress the app lives under a
// path prefix it does not know.
let state = null;
let pendingMonth = null; // an entry that was checked but not saved yet
let editing = { tariff: null, investment: null };
let chartRange = 24; // months shown in the charts; 0 = all

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const nf = (digits) => new Intl.NumberFormat("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const num = (v, d = 0) => (v == null ? "–" : nf(d).format(v));
const eur = (v, d = 2) => (v == null ? "–" : nf(d).format(v) + " €");
const pct = (v, d = 1) => (v == null ? "–" : nf(d).format(v * 100) + " %");
const monthLabel = (m) => (m ? `${Number(m.slice(5, 7))}/${m.slice(0, 4)}` : "–");
const dateLabel = (d) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(0, 4)}` : "–");
const KINDS = { grid: "Hausstrom", heat: "Wärmestrom", feed_in: "Einspeisung" };

function showError(message) {
  const box = $("#error");
  box.textContent = message || "";
  box.hidden = !message;
}

async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (err) {
    throw new Error("Keine Verbindung zum PV Monitor.");
  }
  let data = null;
  try {
    data = await response.json();
  } catch (err) {
    /* no JSON body */
  }
  if (!response.ok) {
    throw new Error((data && data.error) || `Fehler ${response.status}`);
  }
  return data;
}

async function run(fn) {
  showError("");
  try {
    await fn();
  } catch (err) {
    showError(err.message);
  }
}

function formData(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue; // a field that is not shown is not sent
    if (el.value === "") out[el.name] = null;
    else if (el.type === "number") out[el.name] = Number(el.value);
    else out[el.name] = el.value;
  }
  return out;
}

function checksHtml(checks) {
  if (!checks.length) return '<p class="muted">Noch keine Werte.</p>';
  return (
    '<ul class="checks">' +
    checks
      .map((c) => {
        const cls = c.ok === false ? "bad" : c.ok === null ? "na" : "";
        const mark = c.ok === false ? "!" : c.ok === null ? "–" : "✓";
        return `<li class="${cls}"><span class="mark">${mark}</span><span>${esc(c.rule)}${c.message ? ": " + esc(c.message) : ""}</span></li>`;
      })
      .join("") +
    "</ul>"
  );
}

function tile(label, value, sub, tone) {
  return `<div class="tile${tone ? " tone-" + tone : ""}"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>`;
}

function forecastHtml() {
  const f = state.forecast;
  if (!f) return "";
  const c = f.current;
  const n = f.next;
  const span = (x) => (Math.round(x.kwh_low) === Math.round(x.kwh_high) ? "" : `Spanne ${num(x.kwh_low)} bis ${num(x.kwh_high)} kWh`);
  let verdict;
  let payTiles = "";
  if (c.monthly_payment == null) {
    verdict = `Für diesen Tarif ist noch kein Abschlag eingetragen. Trage ihn unter <b>Tarife</b> ein, dann siehst du hier Guthaben oder Nachzahlung. Rechnerisch passend wären ${eur(c.recommended_payment, 0)} im Monat.`;
  } else {
    const back = c.balance >= 0;
    const small = Math.abs(c.balance) <= 0.05 * c.cost;
    verdict = small
      ? `Der Abschlag passt: Am Ende des Zeitraums bleiben voraussichtlich ${eur(Math.abs(c.balance), 0)} ${back ? "Guthaben" : "Nachzahlung"}.`
      : back
        ? `Der Abschlag ist zu hoch: Am Ende des Zeitraums stehen voraussichtlich ${eur(c.balance, 0)} Guthaben. ${eur(c.recommended_payment, 0)} im Monat würden reichen.`
        : `Der Abschlag ist zu niedrig: Am Ende des Zeitraums droht eine Nachzahlung von voraussichtlich ${eur(-c.balance, 0)}. Passend wären ${eur(c.recommended_payment, 0)} im Monat.`;
    payTiles = `
      ${tile("Abschläge gesamt", eur(c.payments_total, 0), `${c.payment_count} × ${eur(c.monthly_payment)}`)}
      ${tile(back ? "Guthaben" : "Nachzahlung", eur(Math.abs(c.balance), 0), "voraussichtlich", back ? "gain" : "cost")}
      ${tile("Passender Abschlag", eur(c.recommended_payment, 0), "im Monat")}`;
  }
  const t = n.tariff;
  const priced = `${nf(4).format(t.energy_price)} €/kWh` + (t.base_price_year != null ? ` + ${num(t.base_price_year, 0)} €/Jahr` : "");
  return `
    <h2>Abschlag im laufenden Zeitraum</h2>
    <p class="muted chart-note">${esc(c.tariff.provider || "Aktueller Tarif")}, ${dateLabel(c.start)} bis ${dateLabel(c.end)}. Monate ohne Ablesung sind mit dem Netzbezug des gleichen Monats im Vorjahr fortgeschrieben.</p>
    <div class="card"><p class="verdict">${verdict}</p></div>
    <div class="tiles" style="margin-top:10px">
      ${tile("Netzbezug bisher", num(c.kwh_so_far) + " kWh", eur(c.cost_so_far, 0) + " inklusive Grundpreis", "grid")}
      ${tile("Netzbezug bis Ende", num(c.kwh) + " kWh", span(c), "grid")}
      ${tile("Kosten bis Ende", eur(c.cost, 0), `davon Grundpreis ${eur(c.cost_base, 0)}`, "cost")}
      ${payTiles}
    </div>
    <div class="card chart" id="chart-forecast"></div>
    <h2>Nächster Zeitraum: ${dateLabel(n.start)} bis ${dateLabel(n.end)}</h2>
    <p class="muted chart-note">${n.tariff_known ? esc(n.tariff.provider || "Folgetarif") + ", bereits eingetragen. " : ""}Erwarteter Netzbezug aus den letzten zwölf Monaten. Für ein anderes Angebot rechnet der Tarifvergleich unter <b>Tarife</b> den Abschlag aus.</p>
    <div class="tiles">
      ${tile("Erwarteter Netzbezug", num(n.kwh) + " kWh", n.payment_count === 12 ? span(n) : `in ${n.payment_count} Monaten, ${eur(n.cost, 0)}`, "cost")}
      ${tile("Jahresverbrauch", num(Math.ceil(n.year_kwh / 100) * 100) + " kWh", "Angabe für einen Anbieter, aufgerundet")}
      ${tile("Passender Abschlag", eur(n.recommended_payment, 0), `${n.payment_count} Abschläge, ` + (n.tariff_known ? "" : "bei heutigem Preis: ") + priced)}
    </div>`;
}

function drawForecastChart() {
  const el = $("#chart-forecast");
  if (!el || !state.forecast) return;
  const rows = state.forecast.current.rows;
  Charts.draw(el, {
    title: "Netzbezug im Abrechnungszeitraum",
    labels: rows.map((r) => monthLabel(r.month)),
    ticks: (label) => label.split("/")[0],
    format: (v) => num(v) + " kWh",
    series: [
      { name: "abgelesen", type: "bar", stack: "kwh", color: "var(--c-grid)", values: rows.map((r) => (r.actual ? r.kwh : null)) },
      { name: "Prognose", type: "bar", stack: "kwh", color: "color-mix(in oklab, var(--c-grid) 38%, var(--card))", values: rows.map((r) => (r.actual ? null : r.kwh)) },
    ],
  });
}

// "Wirtschaft" per build target (Doc 142 §12.8): the whole plant or one part.
let econTarget = "all";
try { econTarget = localStorage.getItem("pvm-econ") || "all"; } catch (e) { /* no storage: whole plant */ }
const ECON_SWITCH = [["all", "Gesamt"], ["pv", "PV-Anlage"], ["storage", "Speicher"], ["hut", "Hundehütte"]];

/** What the hut's own meter adds to the yield; null where nothing is added. */
const hutPart = (m) => (m.hut_added > 0 ? `davon Hundehütte ${num(m.hut_added, 1)} kWh` : null);

function econSwitchHtml() {
  return `<div class="range" role="group" aria-label="Bauziel">${ECON_SWITCH.map(([k, t]) => `<button data-econ="${k}" class="${econTarget === k ? "active" : ""}" aria-pressed="${econTarget === k}">${t}</button>`).join("")}</div>`;
}

function targetsTableHtml() {
  const T = state.targets;
  const c = T.check;
  return `<h2>Aufteilung je Bauziel <span class="when">${esc(Story.spanShort(state.months.find((m) => !m.baseline).month, state.summary.last_month))}</span></h2>
    <p class="muted">${esc(T.note)} Der Strom im Speicher kommt von der PV-Anlage; die Hundehütte bekommt den Anteil ihres Ertrags an der Erzeugung des Monats, die PV-Anlage den Rest.</p>
    <div class="scroll"><table class="targets">
      <thead><tr><th class="text">Bauziel</th><th>Posten</th><th>Kosten</th><th>Nutzen bisher</th><th>Amortisation</th></tr></thead>
      <tbody>${T.rows.map((r) => `<tr${r.key === "none" ? ' class="no-cat"' : ""}><td class="text">${esc(r.name)}</td><td>${num(r.items)}</td><td>${eur(r.cost)}</td><td>${eur(r.benefit)}</td><td>${r.cost > 0 && r.benefit ? pct(r.benefit / r.cost) : "–"}</td></tr>`).join("")}</tbody>
      <tfoot><tr><th class="text">Summe der Teile</th><th></th><th>${eur(c.cost_parts)}</th><th>${eur(c.benefit_parts)}</th><th></th></tr>
        <tr class="${c.ok ? "check-ok" : "check-bad"}"><th class="text">Gesamtrechnung</th><th></th><th>${eur(c.cost_total)}</th><th>${eur(c.benefit_total)}</th><th>${c.ok ? "stimmt überein" : "weicht ab"}</th></tr></tfoot>
    </table></div>`;
}

function renderTarget(el) {
  const T = state.targets;
  const t = T.targets.find((x) => x.key === econTarget);
  const last = state.summary.last_month;
  const span = t.since ? Story.spanShort(t.since, last) : "";
  const open = T.without_target ? `<p class="cat-missing-note"><b>${T.without_target} Posten ohne Bauziel, Aufteilung unvollständig.</b> Unter <b>Investitionen</b> lässt sich das Bauziel in der Zeile wählen.</p>` : "";
  let be;
  if (t.key === "storage") {
    const sc = t.scenarios || [];
    be = sc.length
      ? tile("Amortisation erwartet", sc.map((x) => (x.month ? monthLabel(x.month) : "–")).join(" · "), "bei " + sc.map((x) => pct(x.growth, 0)).join(" / ") + " Preissteigerung im Jahr, wie Seite Speicher")
      : tile("Amortisation erwartet", "–", "braucht 12 Monate mit Speicher und Kosten");
  } else if (t.break_even) {
    be = tile("Amortisation erwartet", monthLabel(t.break_even.month), t.break_even.reached ? "erreicht" : "saisonal fortgeschrieben");
  } else {
    be = tile("Amortisation erwartet", "–", t.cost <= 0 ? "keine Kosten zugeordnet" : t.projection_months < 12 ? `erst nach 12 Monaten Daten, bisher ${t.projection_months}` : "nicht absehbar");
  }
  let extra = "";
  if (t.key === "hut") {
    const meter = state.targets.hut_meter;
    const missing = state.months.filter((m) => !m.baseline && m.hut_yield == null).length;
    extra = `<h2>Ertrag der Hundehütte je Monat</h2>
      <p class="muted">Aus dem Zählerstand der Hütte${meter ? ` (<code>${esc(meter)}</code>)` : ""}; er zählt auch den Ertrag mit, den er nach einer Verbindungslücke nachgeholt hat. ${t.hut_in_yield ? "Der PV-Ertrag enthält die Hütte (Einrichtung)." : "Der PV-Ertrag enthält die Hütte nicht (Einrichtung); Erzeugung, Verbrauch und Erlös zählen sie dazu."}</p>
      ${meter ? `<p class="actions"><button class="secondary" id="hut-fill">Fehlende Monate aus Home Assistant übernehmen</button><span class="muted" id="hut-fill-note">${missing ? `${missing} Monate ohne Wert` : ""}</span></p>` : '<p class="cat-missing-note">In der <b>Einrichtung</b> ist noch kein Zähler für die Hundehütte gewählt.</p>'}
      ${t.months.length ? `<div class="scroll"><table><thead><tr><th>Monat</th><th>Ertrag Hütte</th><th>PV-Ertrag</th><th>Anteil</th><th>Nutzen</th></tr></thead><tbody>${[...t.months].reverse().map((m) => `<tr><td>${monthLabel(m.month)}</td><td>${num(m.kwh, 1)} kWh</td><td>${num(m.pv_yield)} kWh</td><td>${pct(m.share, 2)}</td><td>${eur(m.benefit)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  } else if (t.key === "storage") {
    extra = '<p class="muted">Nutzen wie auf der Seite <b>Speicher</b>: entladene kWh zum Arbeitspreis, abzüglich der Einspeisevergütung für die geladenen kWh. Dort stehen auch Zyklen und Wirkungsgrad.</p>';
  }
  el.innerHTML = `${econSwitchHtml()}
    <h2>${esc(t.name)}${span ? ` seit Start <span class="when">${esc(span)}</span>` : ""}</h2>
    <p class="target-note">${esc(T.note)}</p>
    ${open}
    <div class="tiles">
      ${tile("Investition", eur(t.cost), `${t.items} Posten`, "cost")}
      ${tile("Nutzen bisher", eur(t.benefit_total), null, "gain")}
      ${tile("Amortisation", t.amortisation == null ? "–" : pct(t.amortisation), t.cost > 0 ? "offen " + eur(Math.max(0, t.remaining), 0) : null, "gain")}
      ${be}
    </div>
    ${t.monthly.length ? `<h2>Erlös gegen Investition <span class="when">${esc(span)}</span></h2><div class="card chart" id="chart-target"></div>` : '<div class="card"><p class="muted">Für dieses Bauziel gibt es noch keine Monate mit Nutzen.</p></div>'}
    ${extra}`;
  const fill = $("#hut-fill");
  if (fill) fill.addEventListener("click", () => run(async () => {
    fill.disabled = true;
    const res = await api("POST", "api/hut/fill");
    state = await api("GET", "api/state");
    render();
    const note = $("#hut-fill-note");
    if (note) note.textContent = `${res.written.length} Monate übernommen` + (res.missing.length ? `, ohne Wert in Home Assistant: ${res.missing.map(monthLabel).join(", ")}` : "");
  }));
}

function drawTargetChart() {
  const t = state.targets && state.targets.targets.find((x) => x.key === econTarget);
  const box = $("#chart-target");
  if (!t || !box) return;
  const future = t.break_even && !t.break_even.reached ? t.break_even.curve : [];
  const h = t.monthly;
  Charts.draw(box, {
    title: `Erlös gegen Investition, ${t.name}`,
    labels: h.map((m) => monthLabel(m.month)).concat(future.map((f) => monthLabel(f.month))),
    ticks: (label) => (h.length + future.length > 14 ? (label.startsWith("1/") ? label.slice(2) : null) : label.split("/")[0]),
    format: (v) => eur(v, 0),
    series: [
      { name: "Nutzen kumuliert", type: "line", color: "var(--c-gain)", values: h.map((m) => m.cum).concat(future.map(() => null)) },
      { name: "Fortschreibung", type: "line", dashed: true, color: "var(--c-gain)", values: h.map((m, i) => (i === h.length - 1 && future.length ? m.cum : null)).concat(future.map((f) => f.cum)) },
      { name: "Investition", type: "line", color: "var(--c-cost)", values: h.map((m) => m.invested).concat(future.map(() => t.cost)) },
    ],
  });
}

function drawOverviewCharts() {
  if (econTarget === "all") drawForecastChart();
  else drawTargetChart();
}

function renderOverview() {
  const s = state.summary;
  const el = $("#overview");
  if (!s.last_month) {
    el.innerHTML =
      '<div class="card"><p>Noch keine Daten. Unter <b>Erfassung</b> trägst du den ersten Monat ein, unter <b>Tarife</b> und <b>Investitionen</b> den Rest.</p></div>';
    return;
  }
  if (!ECON_SWITCH.some(([k]) => k === econTarget)) econTarget = "all";
  if (econTarget !== "all" && state.targets) {
    renderTarget(el);
    bindEconSwitch(el);
    if (!el.hidden) drawTargetChart();
    return;
  }
  const r = s.rolling12;
  const last = state.months[state.months.length - 1];
  const realMonths = state.months.filter((m) => !m.baseline);
  const since = Story.spanShort(realMonths[0].month, s.last_month);
  const twelve = Story.spanShort(realMonths[Math.max(0, realMonths.length - r.months)].month, s.last_month);
  const be = s.break_even;
  const beText = !be ? "–" : monthLabel(be.month);
  const beSub = !be ? "nicht absehbar" : be.reached ? "erreicht" : "saisonal fortgeschrieben";
  el.innerHTML = `
    <h2>Ganze Anlage seit Start <span class="when">${esc(since)}</span></h2>
    <div class="tiles">
      ${tile("Investition", eur(s.invest_total), null, "cost")}
      ${tile("Erlös kumuliert", eur(s.revenue_total), null, "gain")}
      ${tile("Amortisation", pct(s.amortisation), "offen " + eur(s.remaining, 0), "gain")}
      ${tile("Break-even", beText, beSub)}
    </div>
    ${forecastHtml()}
    <h2>Letzte ${r.months} Monate <span class="when">${esc(twelve)}</span></h2>
    <div class="tiles">
      ${tile("Erzeugung", num(r.generation) + " kWh", hutPart(r), "sun")}
      ${tile("Autarkiegrad", pct(r.autarky))}
      ${tile("Eigenverbrauchsquote", pct(r.own_consumption_quota))}
      ${tile("Netzbezug", num(r.grid_kwh) + " kWh", null, "grid")}
      ${tile("Einspeisung", num(r.feed_kwh) + " kWh", null, "sun")}
      ${tile("Erlös", eur(r.revenue), null, "gain")}
      ${tile("Stromkosten", eur(r.cost_total), "inklusive Grundpreis", "cost")}
    </div>
    <h2>Letzter Monat <span class="when">${esc(Story.monthName(last.month))}</span></h2>
    <div class="tiles">
      ${tile("Erzeugung", num(last.generation) + " kWh", hutPart(last), "sun")}
      ${tile("selbst genutzt", num(last.self_use) + " kWh", null, "gain")}
      ${tile("Netzbezug", num(last.grid_kwh) + " kWh", null, "grid")}
      ${tile("Autarkiegrad", pct(last.autarky))}
      ${tile("Erlös", eur(last.revenue), null, "gain")}
      ${tile("Effektivpreis", last.effective_price == null ? "–" : nf(4).format(last.effective_price) + " €", "je bezogener kWh", "cost")}
    </div>
    <h2>Prüfung <span class="when">${esc(Story.monthName(last.month))}</span></h2>
    <div class="card">${checksHtml(state.checks)}</div>
    ${state.targets ? targetsTableHtml() : ""}`;
  el.insertAdjacentHTML("afterbegin", econSwitchHtml());
  bindEconSwitch(el);
  if (!el.hidden) drawForecastChart(); // charts measure their container
}

function bindEconSwitch(el) {
  el.querySelectorAll("[data-econ]").forEach((b) =>
    b.addEventListener("click", () => {
      econTarget = b.dataset.econ;
      try { localStorage.setItem("pvm-econ", econTarget); } catch (e) { /* not remembered */ }
      renderOverview();
    })
  );
}

const MONTH_NAMES = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const kwh = (v) => num(v) + " kWh";
const yearTick = (label) => (label.startsWith("1/") ? label.slice(2) : null);

// One meaning per colour, everywhere in the app.
const COLOR_KEY = `<div class="colorkey" aria-label="Farben">
  <span><i style="--c:var(--c-sun)"></i>Sonne, selbst genutzt</span>
  <span><i style="--c:var(--c-grid)"></i>Netzbezug</span>
  <span><i style="--c:var(--c-feed)"></i>Einspeisung</span>
  <span><i style="--c:var(--c-store)"></i>Speicher</span>
  <span><i style="--c:var(--c-gain)"></i>Erlös, gespart</span>
  <span><i style="--c:var(--c-cost)"></i>Kosten</span>
  <span><i style="--c:var(--c-fix)"></i>Grundpreis</span>
</div>`;

function renderCharts() {
  const el = $("#charts");
  const real = state.months.filter((m) => !m.baseline);
  if (!real.length) {
    el.innerHTML = '<div class="card"><p>Noch keine Daten.</p></div>';
    return;
  }
  const yearTotals = [...new Set(real.map((m) => m.month.slice(0, 4)))]
    .map((yr) => `${yr}: ${num(real.filter((m) => m.month.startsWith(yr)).reduce((n, m) => n + m.grid_kwh + m.heat_kwh, 0))} kWh`)
    .join(" · ");
  const shown = chartRange ? real.slice(-chartRange) : real;
  const chargedSum = shown.reduce((n, m) => n + (m.battery_charged || 0), 0);
  const dischargedSum = shown.reduce((n, m) => n + (m.battery_charged ? m.battery_discharged || 0 : 0), 0);
  const batteryNote = chargedSum > 0 ? `Wirkungsgrad im Zeitraum ${pct(dischargedSum / chargedSum, 0)}.` : "";
  const defs = [
    ["amort", "Erlös gegen Investition", "Kumulierter Erlös, saisonal fortgeschrieben bis zum Break-even."],
    ["quota", "Autarkiegrad und Eigenverbrauchsquote", "Gleitend über 12 Monate, dünn der einzelne Monat."],
    ["cost", "Stromkosten", "Was der Netzbezug im Monat gekostet hat: Arbeitspreis mal kWh, dazu der anteilige Grundpreis."],
    ["price", "Effektivpreis je bezogener kWh", "Kosten inklusive Grundpreis geteilt durch den Netzbezug, über 12 Monate. Ein einzelner Sommermonat sagt hier nichts, weil der Grundpreis auf wenige kWh fällt."],
    ["years", "Netzbezug im Jahresvergleich", "Bezogene kWh je Monat, die Jahre nacheinander. " + yearTotals + "."],
    ["balance", "Energiebilanz", "Eigenverbrauch und Einspeisung ergeben den PV-Ertrag."],
    ["revenue", "Monatserlös", "Ersparnis durch Eigenverbrauch plus Einspeisevergütung."],
    ["battery", "Batteriedurchsatz", "Die ganze Säule ist die geladene Energie: entladen plus Verlust. " + batteryNote],
  ];
  const ranged = new Set(["quota", "cost", "price", "balance", "revenue", "battery"]);
  const shownMonths = chartRange ? real.slice(-chartRange) : real;
  const shownSpan = Story.spanShort(shownMonths[0].month, shownMonths[shownMonths.length - 1].month);
  const wholeSpan = Story.spanShort(real[0].month, real[real.length - 1].month);
  el.innerHTML =
    `<div class="range" role="group" aria-label="Zeitraum">${[[12, "12 Monate"], [24, "24 Monate"], [0, "Alles"]]
      .map(([v, t]) => `<button data-range="${v}" class="${chartRange === v ? "active" : ""}">${t}</button>`)
      .join("")}</div>${COLOR_KEY}` +
    defs
      .map(([id, title, note]) => `<h2>${title} <span class="when">${esc(ranged.has(id) ? shownSpan : wholeSpan)}</span></h2><p class="muted chart-note">${esc(note)}${ranged.has(id) ? "" : " Immer der gesamte Zeitraum."}</p><div class="card chart" id="chart-${id}"></div>`)
      .join("");
  el.querySelectorAll("[data-range]").forEach((b) =>
    b.addEventListener("click", () => {
      chartRange = Number(b.dataset.range);
      renderCharts();
    })
  );

  const win = chartRange ? real.slice(-chartRange) : real;
  const labels = win.map((m) => monthLabel(m.month));
  const ticks = win.length > 14 ? yearTick : (label) => label.split("/")[0];
  const col = (key) => win.map((m) => m[key]);

  // 1 cumulated revenue against investment, with projection
  const be = state.summary.break_even;
  const future = be && !be.reached ? be.curve : [];
  const total = state.summary.invest_total;
  Charts.draw($("#chart-amort"), {
    title: "Erlös gegen Investition",
    labels: real.map((m) => monthLabel(m.month)).concat(future.map((f) => monthLabel(f.month))),
    ticks: (label, i) => (label.startsWith("1/") && Number(label.slice(2)) % 2 === 0 ? label.slice(2) : null),
    format: (v) => eur(v, 0),
    series: [
      { name: "Erlös kumuliert", type: "line", color: "var(--c-gain)", values: real.map((m) => m.revenue_cum).concat(future.map(() => null)) },
      { name: "Fortschreibung", type: "line", dashed: true, color: "var(--c-gain)", values: real.map((m, i) => (i === real.length - 1 && future.length ? m.revenue_cum : null)).concat(future.map((f) => f.revenue_cum)) },
      { name: "Investition", type: "line", color: "var(--c-cost)", values: real.map((m) => m.invested).concat(future.map(() => total)) },
    ],
  });

  // 2 autarky and own-consumption quota
  Charts.draw($("#chart-quota"), {
    title: "Autarkiegrad und Eigenverbrauchsquote",
    labels, ticks,
    format: (v) => pct(v, 0),
    series: [
      { name: "Autarkie 12 Monate", type: "line", color: "var(--c-sun)", values: col("rolling12_autarky") },
      { name: "Eigenverbrauch 12 Monate", type: "line", color: "var(--text)", values: col("rolling12_quota") },
      { name: "Autarkie Monat", type: "line", faint: true, color: "var(--c-sun)", values: col("autarky") },
      { name: "Eigenverbrauch Monat", type: "line", faint: true, color: "var(--text)", values: col("own_consumption_quota") },
    ],
  });

  // 3 monthly electricity cost, energy and base price stacked
  Charts.draw($("#chart-cost"), {
    title: "Stromkosten",
    labels, ticks,
    format: (v) => eur(v, 0),
    series: [
      { name: "Arbeitspreis", type: "bar", stack: "cost", color: "var(--c-cost)", values: col("cost_energy") },
      { name: "Grundpreis", type: "bar", stack: "cost", color: "var(--c-fix)", values: col("base_month") },
    ],
  });

  // 3b effective price over 12 months: a single month divides the base price
  // by almost no draw in summer and explodes
  const eff12 = new Map();
  real.forEach((m, i) => {
    const year = real.slice(Math.max(0, i - 11), i + 1);
    const drawn = year.reduce((n, x) => n + x.grid_kwh + x.heat_kwh, 0);
    const complete = year.length === 12 && year.every((x) => x.cost_total != null && x.base_month != null);
    eff12.set(m.month, complete && drawn > 0 ? year.reduce((n, x) => n + x.cost_total, 0) / drawn : null);
  });
  Charts.draw($("#chart-price"), {
    title: "Effektivpreis je bezogener kWh",
    labels, ticks,
    format: (v, axis) => nf(axis ? 2 : 4).format(v) + " €",
    series: [
      { name: "Effektivpreis 12 Monate", type: "line", color: "var(--c-cost)", values: win.map((m) => eff12.get(m.month)) },
      { name: "Arbeitspreis", type: "line", color: "var(--c-neutral)", values: col("price") },
    ],
  });

  // 4 grid draw per month, the years one after another on a continuous axis
  Charts.draw($("#chart-years"), {
    title: "Netzbezug im Jahresvergleich",
    labels: real.map((m) => monthLabel(m.month)),
    ticks: (label) => {
      const [mon, yr] = label.split("/");
      return mon === "1" ? yr : mon === "7" ? "Jul" : null;
    },
    format: kwh,
    series: [{ name: "Netzbezug", type: "bar", color: "var(--c-grid)", values: real.map((m) => m.grid_kwh + m.heat_kwh) }],
  });

  // 5 energy balance
  Charts.draw($("#chart-balance"), {
    title: "Energiebilanz",
    labels, ticks,
    format: kwh,
    series: [
      { name: "Eigenverbrauch", type: "bar", stack: "pv", color: "var(--c-sun)", values: col("self_use") },
      { name: "Einspeisung", type: "bar", stack: "pv", color: "var(--c-feed)", values: col("feed_kwh") },
      { name: "Gesamtverbrauch", type: "line", color: "var(--c-grid)", values: col("total_consumption") },
    ],
  });

  // 6 monthly revenue
  Charts.draw($("#chart-revenue"), {
    title: "Monatserlös",
    labels, ticks,
    format: (v) => eur(v, 0),
    series: [
      { name: "Ersparnis Eigenverbrauch", type: "bar", stack: "rev", color: "var(--c-gain)", values: col("saving") },
      { name: "Einspeisevergütung", type: "bar", stack: "rev", color: "var(--c-feed)", values: col("feed_revenue") },
    ],
  });

  // 7 battery throughput: what came back plus the loss adds up to what went in
  const loss = win.map((m) => (m.battery_charged == null || m.battery_discharged == null ? null : Math.max(m.battery_charged - m.battery_discharged, 0)));
  Charts.draw($("#chart-battery"), {
    title: "Batteriedurchsatz",
    labels, ticks,
    format: kwh,
    series: [
      { name: "entladen", type: "bar", stack: "bat", color: "var(--c-store)", values: col("battery_discharged") },
      { name: "Verlust", type: "bar", stack: "bat", color: "var(--c-cost-soft)", values: loss },
      { name: "geladen", type: "info", values: col("battery_charged") },
      { name: "Wirkungsgrad", type: "info", format: (v) => pct(v, 0), values: col("battery_efficiency") },
    ],
  });
}

function renderMonths() {
  const el = $("#months");
  const hasHeat = state.meters.some((m) => m.kind === "heat" && !m.active_to);
  const rows = [...state.months].reverse();
  const today = new Date().toISOString().slice(0, 10);
  el.innerHTML = `
    <h2>Monat erfassen</h2>
    <div class="card">
      <form id="month-form">
        <label>Abrechnungsmonat<input name="month" type="month" required value="${esc(state.next_month)}"></label>
        <label>Abgelesen am<input name="reading_date" type="date" value="${today}"></label>
        <label>Zählerstand Hausstrom<input name="grid_reading" type="number" step="any" inputmode="decimal" required></label>
        <label>Zählerstand Einspeisung<input name="feed_reading" type="number" step="any" inputmode="decimal" required></label>
        <label id="heat-field" hidden>Zählerstand Wärmestrom<input name="heat_reading" type="number" step="any" inputmode="decimal" disabled></label>
        <label>PV-Ertrag (kWh)<input name="pv_yield" type="number" step="any" inputmode="decimal" required></label>
        <label>Batterie geladen (kWh)<input name="battery_charged" type="number" step="any" inputmode="decimal"></label>
        <label>Batterie entladen (kWh)<input name="battery_discharged" type="number" step="any" inputmode="decimal"></label>
        <label>Ertrag Hundehütte (kWh)<input name="hut_yield" type="number" step="any" inputmode="decimal"></label>
        <div class="actions"><button class="primary" type="submit">Prüfen</button></div>
      </form>
      <p class="muted">Zählerstand eintragen, nicht die Differenz. Gespeichert wird erst nach der Prüfung.</p>
      <p class="muted" id="month-auto"></p>
      <div id="month-confirm"></div>
    </div>
    <h2>Monatswerte</h2>
    <div class="scroll tall"><table>
      <thead><tr>
        <th>Monat</th><th>PV-Ertrag</th><th>Einspeisung</th><th>Eigennutzung</th><th>Netzbezug</th>
        <th>Verbrauch</th><th>Autarkie</th><th>Eigenverbrauchsquote</th><th>Batterie-Wirkungsgrad</th><th>Arbeitspreis</th>
        <th>Erlös</th><th>Erlös kumuliert</th><th>Amortisation</th><th>Effektivpreis</th><th></th>
      </tr></thead>
      <tbody>${rows
        .map((m) =>
          m.baseline
            ? `<tr><td>${monthLabel(m.month)}</td><td colspan="13" class="text muted">Startwert der Zähler (${num(m.grid_reading)} / ${num(m.feed_reading)})</td><td><button class="link" data-edit-month="${m.month}">ändern</button></td></tr>`
            : `<tr class="${state.settings.eeg_date && m.month < state.settings.eeg_date.slice(0, 7) ? "pre" : ""}">
          <td>${monthLabel(m.month)}</td><td>${num(m.pv_yield)}${m.hut_added > 0 ? `<br><small class="muted">+ ${num(m.hut_added, 1)} Hütte</small>` : ""}</td><td>${num(m.feed_kwh)}</td>
          <td class="${m.self_use < 0 ? "neg" : ""}">${num(m.self_use)}</td><td>${num(m.grid_kwh + m.heat_kwh)}</td>
          <td>${num(m.total_consumption)}</td><td>${pct(m.autarky)}</td><td>${pct(m.own_consumption_quota)}</td>
          <td>${pct(m.battery_efficiency, 0)}</td><td>${m.price == null ? "–" : nf(4).format(m.price)}</td>
          <td>${eur(m.revenue)}</td><td>${eur(m.revenue_cum)}</td><td>${pct(m.amortisation)}</td>
          <td>${m.effective_price == null ? "–" : nf(4).format(m.effective_price)}</td>
          <td><button class="link" data-edit-month="${m.month}">ändern</button></td></tr>`
        )
        .join("")}</tbody>
    </table></div>`;

  const form = $("#month-form");
  // PV yield and battery values come from Home Assistant; they stay editable
  // and a value typed by hand is never overwritten.
  const AUTO = { pv_yield: "PV-Ertrag", battery_charged: "Batterie geladen", battery_discharged: "Batterie entladen", hut_yield: "Ertrag Hundehütte" };
  for (const input of form.elements)
    input.addEventListener("input", () => {
      delete input.dataset.auto;
      delete input.dataset.stored;
    });
  const FIELDS = ["reading_date", "grid_reading", "feed_reading", "heat_reading", "pv_yield", "battery_charged", "battery_discharged", "hut_yield"];
  // The heat meter's field shows while the meter is in use, and for an older
  // month that has a reading, so that the reading can be seen and corrected.
  const showHeat = (m) => {
    const show = hasHeat || (m && m.heat_reading != null);
    $("#heat-field").hidden = !show;
    form.elements.heat_reading.disabled = !show;
  };
  /** Puts a stored month into the form; what was typed by hand stays unless ``all``. */
  const fillStored = (m, all) => {
    showHeat(m);
    for (const key of FIELDS) {
      const input = form.elements[key];
      if (!all && input.value !== "" && !input.dataset.auto && !input.dataset.stored) continue;
      if (!m && !input.dataset.stored) continue; // a suggestion: suggest() renews it
      input.value = (m && m[key]) ?? "";
      delete input.dataset.auto;
      delete input.dataset.stored;
      if (m && m[key] != null) input.dataset.stored = "1";
    }
  };
  showHeat(null);
  const suggest = async () => {
    const month = form.elements.month.value;
    const note = $("#month-auto");
    if (!/^\d{4}-\d{2}$/.test(month)) return;
    let res;
    try {
      res = await api("GET", `api/months/${month}/suggest`);
    } catch (err) {
      note.textContent = "";
      return; // no Home Assistant: the fields are simply typed by hand
    }
    if (form.elements.month.value !== month || !note.isConnected) return;
    const filled = [];
    for (const [key, label] of Object.entries(AUTO)) {
      const input = form.elements[key];
      if (input.value !== "" && !input.dataset.auto) continue;
      const value = res.values[key];
      input.value = value == null ? "" : value;
      if (value == null) delete input.dataset.auto;
      else {
        input.dataset.auto = "1";
        filled.push(label);
      }
    }
    note.textContent = filled.length
      ? `${filled.join(", ")} für ${monthLabel(month)} aus Home Assistant übernommen.` + (res.complete ? "" : " Der Monat läuft noch, die Werte sind ein Zwischenstand.")
      : "";
  };
  form.elements.month.addEventListener("change", () => {
    // a month that exists already is changed, not entered anew
    fillStored(state.months.find((x) => x.month === form.elements.month.value), false);
    suggest();
  });
  suggest();
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    run(async () => {
      const data = formData(form);
      const month = data.month;
      delete data.month;
      const result = await api("POST", `api/months/${month}/check`, data);
      pendingMonth = { month, data };
      renderConfirm(result);
    });
  });
  el.querySelectorAll("[data-edit-month]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = state.months.find((x) => x.month === btn.dataset.editMonth);
      form.elements.month.value = m.month;
      fillStored(m, true);
      $("#month-confirm").innerHTML = "";
      form.scrollIntoView({ behavior: "smooth" });
    })
  );
}

function renderConfirm(result) {
  const m = result.month;
  const bad = result.checks.filter((c) => c.ok === false).length;
  const exists = state.months.some((x) => x.month === m.month);
  $("#month-confirm").innerHTML = `
    <h2>${monthLabel(m.month)} bestätigen</h2>
    <div class="tiles">
      ${tile("Zählerstand Hausstrom", num(m.grid_reading, 0), m.baseline ? "Startwert" : `Bezug ${num(m.grid_kwh + m.heat_kwh)} kWh${m.heat_kwh ? `, davon Wärmestrom ${num(m.heat_kwh)}` : ""}`)}
      ${tile("Zählerstand Einspeisung", num(m.feed_reading, 0), m.baseline ? "Startwert" : `Einspeisung ${num(m.feed_kwh)} kWh`)}
      ${tile("PV-Ertrag", num(m.pv_yield) + " kWh", `selbst genutzt ${num(m.self_use)} kWh${m.hut_added > 0 ? `, mit ${num(m.hut_added, 1)} kWh der Hundehütte` : ""}`, "sun")}
      ${tile("Erlös", eur(m.revenue), `Autarkie ${pct(m.autarky)}`, "gain")}
    </div>
    <div class="card">${checksHtml(result.checks)}</div>
    <p class="actions">
      <button class="primary" id="month-save">${bad ? `Trotz ${bad} Warnung${bad > 1 ? "en" : ""} speichern` : "Speichern"}</button>
      ${exists ? '<button class="secondary" id="month-delete">Monat löschen</button>' : ""}
    </p>`;
  $("#month-save").addEventListener("click", () =>
    run(async () => {
      state = await api("PUT", `api/months/${pendingMonth.month}`, pendingMonth.data);
      pendingMonth = null;
      render();
    })
  );
  const del = $("#month-delete");
  if (del)
    del.addEventListener("click", () =>
      run(async () => {
        if (!confirm(`Monat ${monthLabel(m.month)} wirklich löschen?`)) return;
        state = await api("DELETE", `api/months/${m.month}`);
        render();
      })
    );
}

function renderTariffs() {
  const el = $("#tariffs");
  const t = editing.tariff || {};
  const mode = state.settings.tariff_mode;
  el.innerHTML = `
    <h2>Tarife</h2>
    <div class="scroll"><table>
      <thead><tr><th>gilt ab Monat</th><th>Art</th><th>Vertragsbeginn</th><th>Arbeitspreis €/kWh</th><th>Grundpreis €/Jahr</th><th>Abschlag €/Monat</th><th class="text">Anbieter / Notiz</th><th></th></tr></thead>
      <tbody>${[...state.tariffs]
        .sort((a, b) => b.valid_from.localeCompare(a.valid_from) || a.kind.localeCompare(b.kind)) // newest first
        .map(
          (x) => `<tr><td>${monthLabel(x.valid_from.slice(0, 7))}</td><td>${KINDS[x.kind]}</td><td>${dateLabel(x.starts_on)}</td>
          <td>${nf(4).format(x.energy_price)}</td><td>${num(x.base_price_year, 2)}</td><td>${num(x.monthly_payment, 2)}</td>
          <td class="text">${esc(x.provider || x.note || "")}${x.computed ? ` <span class="muted">Mischsatz aus ${nf(4).format(x.rate_to_10)} bis 10 kWp und ${nf(4).format(x.rate_10_40)} darüber</span>` : ""}</td>
          <td><button class="link" data-edit-tariff="${x.id}">ändern</button><button class="link danger" data-del-tariff="${x.id}">löschen</button></td></tr>`
        )
        .join("")}</tbody>
    </table></div>
    <h2>${t.id ? "Tarif ändern" : "Neuer Tarif"}</h2>
    <div class="card"><form id="tariff-form">
      <label>Art<select name="kind">${Object.entries(KINDS)
        .map(([k, v]) => `<option value="${k}" ${t.kind === k ? "selected" : ""}>${v}</option>`)
        .join("")}</select></label>
      <label>gilt ab Abrechnungsmonat<input name="valid_from" type="month" required placeholder="JJJJ-MM" pattern="\\d{4}-\\d{2}" value="${esc((t.valid_from || "").slice(0, 7))}"></label>
      <label>Vertragsbeginn (tagesgenau)<input name="starts_on" type="date" value="${esc(t.starts_on || "")}"></label>
      <label>Arbeitspreis brutto €/kWh<input name="energy_price" type="number" step="any" inputmode="decimal" value="${t.computed ? "" : t.energy_price ?? ""}"></label>
      <label>Grundpreis brutto €/Jahr<input name="base_price_year" type="number" step="any" inputmode="decimal" value="${t.base_price_year ?? ""}"></label>
      <label>Abschlag €/Monat<input name="monthly_payment" type="number" step="any" inputmode="decimal" value="${t.monthly_payment ?? ""}"></label>
      <label>Einspeisung: Satz bis 10 kWp €/kWh<input name="rate_to_10" type="number" step="any" inputmode="decimal" value="${t.rate_to_10 ?? ""}"></label>
      <label>Einspeisung: Satz 10–40 kWp €/kWh<input name="rate_10_40" type="number" step="any" inputmode="decimal" value="${t.rate_10_40 ?? ""}"></label>
      <label>Anbieter<input name="provider" value="${esc(t.provider || "")}"></label>
      <label>Notiz<input name="note" value="${esc(t.note || "")}"></label>
      <label>Vertragsende<input name="contract_end" type="date" value="${esc(t.contract_end || "")}"></label>
      <label>Preisgarantie bis<input name="price_guarantee_until" type="date" value="${esc(t.price_guarantee_until || "")}"></label>
      <div class="actions"><button class="primary" type="submit">Speichern</button>${t.id ? '<button class="secondary" type="button" id="tariff-cancel">Abbrechen</button>' : ""}</div>
    </form></div>
    <h2>Anlage</h2>
    <div class="card"><form id="kwp-form" onsubmit="return false">
      <label>Anlagenleistung laut Marktstammdatenregister (kWp)<input name="plant_kwp" type="number" step="any" inputmode="decimal" value="${state.settings.plant_kwp ?? ""}"></label>
      <label>EEG-Inbetriebnahme<input name="eeg_date" type="date" value="${esc(state.settings.eeg_date || "")}"></label>
    </form><p class="muted">Trägst du bei einem Einspeisetarif beide Staffelsätze ein, rechnet die App den Mischsatz aus der Anlagenleistung: die ersten 10 kWp zum ersten Satz, der Rest zum zweiten. Der Arbeitspreis bleibt dann leer. Monate vor der EEG-Inbetriebnahme liegen auf den Seiten Monate und Erfassung auf einem grauen Band.</p></div>
    <h2>Tarifwechsel mitten im Monat</h2>
    <div class="card"><form id="mode-form">
      <label>Bewertung<select name="tariff_mode">
        <option value="daily" ${mode === "daily" ? "selected" : ""}>tagesgenau nach Vertragsbeginn</option>
        <option value="monthly" ${mode === "monthly" ? "selected" : ""}>monatsweise ab dem Abrechnungsmonat</option>
      </select></label>
    </form><p class="muted">Tagesgenau gewichtet den Monat des Wechsels nach den Tagen je Tarif. Monatsweise gilt der neue Preis für den ganzen Abrechnungsmonat.</p></div>
    <h2>Tarifvergleich</h2>
    <div class="card"><form id="compare-form">
      <label>Arbeitspreis €/kWh<input name="energy_price" type="number" step="any" inputmode="decimal" required></label>
      <label>Grundpreis €/Jahr<input name="base_price_year" type="number" step="any" inputmode="decimal" required></label>
      <div class="actions"><button class="primary" type="submit">Vergleichen</button></div>
    </form><div id="compare-result"></div></div>`;

  $("#tariff-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    run(async () => {
      const data = formData(ev.target);
      if (data.valid_from && data.valid_from.length === 7) data.valid_from += "-01"; // month field -> first of the month
      state = t.id ? await api("PUT", `api/tariffs/${t.id}`, data) : await api("POST", "api/tariffs", data);
      editing.tariff = null;
      render();
    });
  });
  const cancel = $("#tariff-cancel");
  if (cancel) cancel.addEventListener("click", () => { editing.tariff = null; renderTariffs(); });
  el.querySelectorAll("[data-edit-tariff]").forEach((b) =>
    b.addEventListener("click", () => {
      editing.tariff = state.tariffs.find((x) => x.id === Number(b.dataset.editTariff));
      renderTariffs();
      $("#tariff-form").scrollIntoView({ behavior: "smooth" });
    })
  );
  el.querySelectorAll("[data-del-tariff]").forEach((b) =>
    b.addEventListener("click", () =>
      run(async () => {
        if (!confirm("Tarif wirklich löschen? Alle Monate werden neu bewertet.")) return;
        state = await api("DELETE", `api/tariffs/${b.dataset.delTariff}`);
        render();
      })
    )
  );
  $("#kwp-form").addEventListener("change", (ev) =>
    run(async () => {
      const field = ev.target.name;
      const value = ev.target.value === "" ? null : field === "plant_kwp" ? Number(ev.target.value) : ev.target.value;
      state = await api("PUT", "api/settings", { [field]: value });
      render();
    })
  );
  $("#mode-form").addEventListener("change", (ev) =>
    run(async () => {
      state = await api("PUT", "api/settings", { tariff_mode: ev.target.value });
      render();
    })
  );
  $("#compare-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    run(async () => {
      const r = await api("POST", "api/tariffs/compare", formData(ev.target));
      const diff = r.actual_cost == null ? null : r.alternative_cost - r.actual_cost;
      $("#compare-result").innerHTML = `<div class="tiles" style="margin-top:12px">
        ${tile("Netzbezug", num(r.grid_kwh) + " kWh", `letzte ${r.months} Monate`)}
        ${tile("tatsächlich gezahlt", eur(r.actual_cost), null, "cost")}
        ${tile("mit diesem Tarif", eur(r.alternative_cost), diff == null ? "" : (diff > 0 ? "teurer um " : "günstiger um ") + eur(Math.abs(diff)))}
        ${tile("Gleichstand bei", r.break_even_kwh == null ? "–" : num(r.break_even_kwh) + " kWh/Jahr", "gegen den aktuellen Tarif")}
        ${r.next_period ? tile("Abschlag ab " + dateLabel(r.next_period.start), eur(r.next_period.recommended_payment, 0), `im Monat, bei ${num(r.next_period.kwh)} kWh und ${eur(r.next_period.cost, 0)} im Jahr`) : ""}
      </div>`;
    });
  });
}

const catKey = (c) => (c || "").trim().toLowerCase(); // same rule as calc.category_key

function categorySelect(x, options) {
  const key = catKey(x.category);
  const known = options.some((o) => catKey(o) === key);
  const opts = [`<option value=""${key ? "" : " selected"}>ohne Kategorie</option>`]
    .concat(options.map((o) => `<option value="${esc(o)}"${key && catKey(o) === key ? " selected" : ""}>${esc(o)}</option>`))
    .concat(key && !known ? [`<option value="${esc(x.category)}" selected>${esc(x.category)}</option>`] : []);
  return `<select class="cat${key ? "" : " missing"}" data-cat-inv="${x.id}" aria-label="Kategorie von ${esc(x.label)}">${opts.join("")}</select>`;
}

function renderInvestments() {
  const el = $("#investments");
  const i = editing.investment || {};
  const cats = state.investment_categories || { options: [], totals: [], uncategorized: 0, total: 0 };
  el.innerHTML = `
    <h2>Investitionen: ${eur(state.summary.invest_total)}</h2>
    ${cats.uncategorized ? `<p class="cat-missing-note"><b>${cats.uncategorized} Posten ohne Kategorie.</b> Die Kategorie lässt sich direkt in der Zeile wählen und wird sofort gespeichert.</p>` : ""}
    <div class="scroll"><table class="inv">
      <thead><tr><th>Datum</th><th>Anzahl</th><th class="text">Posten</th><th class="text">Kategorie</th><th>Betrag</th><th></th></tr></thead>
      <tbody>${state.investments
        .map(
          (x) => `<tr data-inv-row="${x.id}"${catKey(x.category) ? "" : ' class="no-cat"'}><td>${dateLabel(x.date)}</td><td>${num(x.quantity)}</td><td class="text">${esc(x.label)}</td>
          <td class="text cat-cell">${categorySelect(x, cats.options)}<span class="row-status" role="status"></span></td>
          <td class="${x.amount < 0 ? "neg" : ""}">${eur(x.amount)}</td>
          <td><button class="link" data-edit-inv="${x.id}">ändern</button><button class="link danger" data-del-inv="${x.id}">löschen</button></td></tr>`
        )
        .join("")}</tbody>
    </table></div>
    <h3>Summe je Kategorie</h3>
    <div class="scroll"><table class="cat-totals">
      <thead><tr><th class="text">Kategorie</th><th>Posten</th><th>Summe</th></tr></thead>
      <tbody>${cats.totals
        .map((t) => `<tr${t.category ? "" : ' class="no-cat"'}><td class="text">${t.category ? esc(t.category) : "ohne Kategorie"}${catKey(t.category) === "speicher" ? ' <span class="muted">· zählt auf der Seite Speicher</span>' : ""}</td><td>${num(t.items)}</td><td class="${t.total < 0 ? "neg" : ""}">${eur(t.total)}</td></tr>`)
        .join("")}</tbody>
      <tfoot><tr><th class="text">Gesamt</th><th>${num(state.investments.length)}</th><th>${eur(cats.total)}</th></tr></tfoot>
    </table></div>
    <p class="muted">Ein Posten ohne Datum zählt von Anfang an. Mit Datum verändert er die Amortisation erst ab diesem Monat. Verkäufe als negativen Betrag eintragen.</p>
    <h2>${i.id ? "Posten ändern" : "Neuer Posten"}</h2>
    <div class="card"><form id="inv-form">
      <label>Datum<input name="date" type="date" value="${esc(i.date || "")}"></label>
      <label>Anzahl<input name="quantity" type="number" step="any" inputmode="decimal" value="${i.quantity ?? ""}"></label>
      <label>Posten<input name="label" required value="${esc(i.label || "")}"></label>
      <label>Betrag €<input name="amount" type="number" step="any" inputmode="decimal" required value="${i.amount ?? ""}"></label>
      <label>Kategorie<input name="category" list="inv-cats" value="${esc(i.category || "")}"></label>
      <datalist id="inv-cats">${cats.options.map((o) => `<option value="${esc(o)}"></option>`).join("")}</datalist>
      <div class="actions"><button class="primary" type="submit">Speichern</button>${i.id ? '<button class="secondary" type="button" id="inv-cancel">Abbrechen</button>' : ""}</div>
    </form></div>`;
  el.querySelectorAll("[data-cat-inv]").forEach((sel) => {
    const before = sel.value;
    sel.addEventListener("change", async () => {
      const id = Number(sel.dataset.catInv);
      const status = sel.parentElement.querySelector(".row-status");
      sel.disabled = true;
      status.textContent = "speichert …";
      status.className = "row-status";
      try {
        state = await api("PUT", `api/investments/${id}/category`, { category: sel.value || null });
        render();
        const row = $(`#investments [data-inv-row="${id}"] .row-status`);
        if (row) {
          row.textContent = "gespeichert";
          row.className = "row-status ok";
          setTimeout(() => { if (row.isConnected) row.textContent = ""; }, 2500);
        }
      } catch (err) {
        sel.value = before; // the stored value stays
        sel.disabled = false;
        status.textContent = `nicht gespeichert: ${err.message}`;
        status.className = "row-status err";
      }
    });
  });
  $("#inv-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    run(async () => {
      const data = formData(ev.target);
      state = i.id ? await api("PUT", `api/investments/${i.id}`, data) : await api("POST", "api/investments", data);
      editing.investment = null;
      render();
    });
  });
  const cancel = $("#inv-cancel");
  if (cancel) cancel.addEventListener("click", () => { editing.investment = null; renderInvestments(); });
  el.querySelectorAll("[data-edit-inv]").forEach((b) =>
    b.addEventListener("click", () => {
      editing.investment = state.investments.find((x) => x.id === Number(b.dataset.editInv));
      renderInvestments();
      $("#inv-form").scrollIntoView({ behavior: "smooth" });
    })
  );
  el.querySelectorAll("[data-del-inv]").forEach((b) =>
    b.addEventListener("click", () =>
      run(async () => {
        if (!confirm("Posten wirklich löschen?")) return;
        state = await api("DELETE", `api/investments/${b.dataset.delInv}`);
        render();
      })
    )
  );
}

function chartsVisible() {
  return !$("#charts").hidden;
}

// Wide tables scroll inside their own box. Scroll bars are hidden on tablets
// and Macs, so a fade at the edge shows that there is more to the side.
function edgeHint(box) {
  if (box.dataset.edge) return;
  box.dataset.edge = "1";
  const frame = document.createElement("div");
  frame.className = "scroll-frame";
  box.replaceWith(frame);
  frame.appendChild(box);
  const update = () => {
    const first = box.querySelector("th:first-child, td:first-child");
    frame.style.setProperty("--sticky-w", `${first ? first.offsetWidth : 0}px`);
    const max = box.scrollWidth - box.clientWidth;
    frame.classList.toggle("more-right", max > 1 && box.scrollLeft < max - 1);
    frame.classList.toggle("more-left", box.scrollLeft > 1);
  };
  box.addEventListener("scroll", update, { passive: true });
  new ResizeObserver(update).observe(box);
  update();
}

new MutationObserver(() => document.querySelectorAll("main .scroll:not([data-edge])").forEach(edgeHint))
  .observe(document.querySelector("main"), { childList: true, subtree: true });

function render() {
  Story.render();
  Energy.refresh();
  renderOverview();
  if (chartsVisible()) renderCharts();
  renderMonths();
  renderTariffs();
  renderInvestments();
}

// On narrow screens the rarely used pages sit behind "Mehr" (style.css).
function openMore(open) {
  $("#more-list").classList.toggle("open", open);
  $("#more").setAttribute("aria-expanded", String(open));
}
$("#more").addEventListener("click", () => openMore(!$("#more-list").classList.contains("open")));
document.addEventListener("click", (ev) => ev.target.closest("#tabs") || openMore(false));
document.addEventListener("keydown", (ev) => ev.key === "Escape" && openMore(false));

document.querySelectorAll("#tabs [data-tab]").forEach((btn) =>
  btn.addEventListener("click", () => {
    openMore(false);
    document.querySelectorAll("#tabs [data-tab]").forEach((b) => b.classList.toggle("active", b === btn));
    $("#more").classList.toggle("active", $("#more-list").contains(btn));
    document.querySelectorAll("main > section").forEach((s) => (s.hidden = s.id !== btn.dataset.tab));
    // charts measure their container, so they are drawn once it is visible
    if (state && chartsVisible()) renderCharts();
    if (state && btn.dataset.tab === "overview") drawOverviewCharts();
    Plant.onTab(btn.dataset.tab);
    Energy.onTab(btn.dataset.tab);
  })
);

// Only once all scripts have run: a quick answer must not find half the app.
document.addEventListener("DOMContentLoaded", () =>
  run(async () => {
    state = await api("GET", "api/state");
    render();
  })
);

let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (!state) return;
    if (chartsVisible()) renderCharts();
    if (!$("#overview").hidden) drawOverviewCharts();
  }, 150);
});
