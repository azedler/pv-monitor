# Changelog

## 0.12.4 (30.12.2026)

- The dog house counts in full. Where "Einrichtung" says that the PV yield does
  not contain it, its own meter is added to the yield on "Heute", "Historie",
  "Jahr", "Auswertungen", "Anlage" (day, month, year) and "Wirtschaft". So
  yield, consumption, own share, savings, revenue and the break-even include
  it; before, its costs counted but most of its benefit did not. A small line
  shows its part. With the box ticked, or without a meter for it, every figure
  stays as it was.
- A missing value of the hut counts as nothing and never makes a day or month
  incomplete. After a radio gap its meter counts everything at once: the sums
  include that, the curve on "Heute" spreads it out and shows no peak.
- "PV-Ertrag" in "Erfassung" and the check against last year stay the value of
  the yield meter. The split per target in "Wirtschaft" works as before.
- No new permissions, no change to stored data. The roof card is unchanged.

## 0.12.3 (30.12.2026)

- "Anlage" takes the total yield of a day, month or year from the yield meter
  chosen in "Einrichtung", and computes the consumption from it, so both agree
  with "Heute" and "Historie". The strings keep their own values; they are
  measured before the inverter and add up to a few percent more, a sentence on
  the page says so. A dog house that the meter does not contain is shown as
  its string, but is no longer part of the total. "Live" is unchanged, and so
  is everything in setups without a yield meter.
- No new permissions, no change to stored data. The roof card is unchanged.

## 0.12.2 (30.12.2026)

- Fix: "Anlage" showed too much energy per string for a month and a year when a
  string only has a power sensor. An inverter reports nothing at night, and the
  mean of the bright hours was counted for the whole day, in winter about twice
  the real figure. Power sensors are now summed up from their hourly values.
  This also corrects the total and the house consumption shown there. "Live"
  and the view of a day were right. The strings stay a few percent above the
  yield meter, because they are measured before the inverter.
- The same applies to the suggested monthly yield and to "Historie" in setups
  without a yield meter.
- No new permissions, no change to stored data. The roof card is unchanged.

## 0.12.1 (30.12.2026)

- "Verbrauch" in "Erfassung" and "Gesamtverbrauch" in "Auswertungen" are
  computed like on "Heute" and "Historie" (Doc 164): yield + grid draw
  (including the heat meter) - feed-in + battery discharge - battery charge.
  Battery losses no longer count as consumption, so consumption and autarky of
  a row match. Months with a battery show a slightly lower figure than before;
  autarky, revenue, payback and break-even are unchanged.
- "Heute" shows the battery's state of charge for yesterday, too.
- "Historie" shows the time of its figures in Home Assistant's time zone, like
  "Heute", instead of the device's.
- No new permissions, no change to stored data. The roof card is unchanged.

## 0.12.0 (30.12.2026)

- New start page "Heute" (Doc 164): yesterday, today and tomorrow. Yield as an
  area and consumption as a line in five-minute values; tapping shows time and
  kW. Below it: where the electricity came from, where the solar power went,
  what it saved, and the battery's state of charge. Renewed every minute while
  the page is visible. Consumption is computed as yield + grid draw - feed-in +
  battery discharge - battery charge, from the meters chosen in "Einrichtung".
- The rest of today and "Morgen" show Solcast's half-hour forecast as a dashed
  line. **To do once:** in "Einrichtung", section "Ertrag und Prognose", press
  "Vorschlag übernehmen" and save. Without a source the page says so and works
  without the forecast.
- New page "Historie": seven days, month, year or everything, with paging.
  From the first month Home Assistant has completely its statistics are used,
  before that the months from "Erfassung" (including the heat meter). The page
  "Monate" is gone; its band of monthly autarky and the yearly comparison are
  now below "Gesamt".
- Autarky is computed the same way on all pages: electricity from the battery
  counts when it is discharged, so battery losses no longer count as own use.
  Months with a battery show a slightly lower figure than before. Revenue,
  payback and break-even in "Wirtschaft" are unchanged.
- Fix: saving an older month deleted its heat meter reading, because the form
  does not show a retired meter. A field that is not sent now stays as stored;
  only a field that is emptied is cleared. The field is shown again for months
  that have such a reading, typing an existing month loads its stored values,
  and the check shows the grid draw including the heat meter, like the table.
- Fix: a quick answer could arrive before all scripts had run ("Story is not
  defined").
- On narrow screens the rarely used pages are behind "Mehr", so the tab bar is
  no longer cut off.
- No new permissions, no change to stored data. The roof card is unchanged.

## 0.11.23 (30.12.2026)

- Fix (Doc 162 §5.8): month and year figures no longer include the first day of
  the next month or the first month of the next year. Home Assistant rounds the
  end of such a query up, so a finished period came back with one bucket too
  many. This affected the plant picture for a month or a year and the suggested
  monthly values (PV yield, battery) when entering a month. The day view and the
  hut's monthly yield were not affected.
- Values that were already saved are not changed by the update.

## 0.11.22 (23.12.2026)

- Roof card (Doc 155 §37): on a narrow card the best hour of the CO2 line now
  reads "best heute 23 Uhr · 113 g", "best morgen 4 Uhr · 113 g" or, for the day
  after tomorrow, "best Fr 4 Uhr · 113 g". Before it was "best Mi 23 · 113 g",
  which looked like a date. The wide form ("am besten Mi 23 Uhr · ...") and
  everything else are unchanged.

## 0.11.21 (17.12.2026)

- Roof card (Doc 155 §36): new option `balance: true` (with
  `battery_charge_entity` / `battery_discharge_entity`): the centre bar's head
  names the house balance in place of the grid alone, i.e. grid plus battery
  (PV minus consumption): "Überschuss 280 W" in green when the house has power
  left (into the battery or the grid), "Bedarf 390 W" in orange when it needs
  power (from the battery or the grid), below 50 W "Ausgeglichen". The bar ends
  then read "Bedarf" / "Überschuss". The stacked bar itself is unchanged.
- Roof card (Doc 155 §36): new option `battery_charge_today_entity` (Wh, kWh or
  MWh) adds "heute gespeichert 0,58 kWh" in green between "heute bezogen" and
  "eingespeist"; the three values wrap on a narrow card.
- Without the new options the card is byte-identical to 0.11.20 (HTML
  compared, ten cases).

## 0.11.20 (11.12.2026)

- Roof card (Doc 155 §31): the CO2 band marks the hour of the low point with a
  ring in the card colour and shows its value below it in its colour, kept
  inside the card; a day mark too close to it gives way. The narrow head keeps
  the value: "best Do 4 · 266 g" (no percentage). With "jetzt schon günstig"
  there is no low-point mark. The card keeps its height.
- Without the CO2 options the card is byte-identical to 0.11.19 (HTML and
  images compared).

## 0.11.19 (08.12.2026)

- Roof card (Doc 155 §27): new option `co2_forecast_entity` (with
  `co2_forecast_attribute`, default `raw_forecast`, and `co2_scale`, default
  `[150, 300, 450]`): a last line "Strom im Netz · 48 h" with a band of the grid's
  CO2 forecast, coloured without steps on fixed anchors (green, yellow, red), a
  "jetzt" mark, day and hour marks, the value now and the best hour ahead with
  its distance in percent. Without a forecast interval for now the line is left
  out.
- Roof card (Doc 155 §27.1): new option `today_unit: kwh` shows both of today's
  grid values in kWh, below 1 kWh with two decimals.
- Without the new options the card is byte-identical to 0.11.18 (HTML and
  images compared).

## 0.11.18 (07.12.2026)

- Roof card (Doc 155 §25): new option `share_line: false` leaves out the line
  of battery and grid parts below the centre bar ("Akku entlädt 1,9 kW · Netz
  742 W"); the bar, its head, the daily values and the battery bar's line stay.
  The card gets one line lower.
- Without the option the card is byte-identical to 0.11.17 (HTML and images
  compared).

## 0.11.17 (07.12.2026)

- Roof card (Doc 155 §21): with `battery_entity` and
  `battery_charge_entity` / `battery_discharge_entity` the line below the
  battery bar shows what the battery does right now: "lädt 1,2 kW" in green
  or "entlädt 405 W" in blue in place of "Ladestand"; below 50 W it stays
  "Ladestand". No new line, the card keeps its height.
- Without the battery power options the card is byte-identical to 0.11.16
  (HTML and images compared).

## 0.11.16 (06.12.2026)

- Roof card (Doc 155 §18): new options `grid_import_today_entity` /
  `grid_export_today_entity` (Wh, kWh or MWh, e.g. daily utility meters). Below
  the centre bar the card shows "heute bezogen 7,2 kWh" left in orange and
  "eingespeist 850 Wh" right in yellow, in place of "Bezug ... Einspeisung";
  on a narrow card "bezogen". With the battery options the line of parts
  follows as a second line only when at least two parts are visible.
- Without the new options the card is byte-identical to 0.11.15 (HTML and
  images compared).

## 0.11.15 (06.12.2026)

- Roof card (Doc 155 §15): new option `grid_head: false` leaves out the grid
  value ("Einspeisung" / "Bezug" / "Netz") in the head; the centre bar keeps
  its name, amount and line of parts. Without the option the card is
  byte-identical to 0.11.14 (HTML and images compared).

## 0.11.14 (06.12.2026)

- Roof card (Doc 155 §13): feed-in is shown in yellow (head value and bar).
- New options `battery_charge_entity` / `battery_discharge_entity` (W or kW,
  values >= 0): the centre bar is stacked from the middle, battery charging
  (green) then feed-in (yellow) to the right, battery discharging (blue) then
  grid draw (orange) to the left. One scale `grid_max` for the sum of each
  side, arrow beyond it, parts below 50 W not drawn. Below the bar a line of
  the visible parts in their colours, e.g. "Akku lädt 2,0 kW · Einspeisung
  1,0 kW", wrapping on a narrow card.
- Without the battery options the card is as 0.11.13 with only the feed-in
  colour changed; without `grid_entity` it is byte-identical (HTML and images
  compared).

## 0.11.13 (06.12.2026)

- Roof card (Doc 155 §11): with `grid_entity` a centre bar below the other
  bars, full width. Zero in the middle with a fine mark, feed-in grows to the
  right in green, grid draw to the left in orange (colours as the head value),
  label and amount above it, "Bezug" / "Einspeisung" at the ends. Scale
  `grid_max` in W each way (default 12000); beyond it the bar ends at the edge
  with a small arrow; below 50 W no deflection. `grid_bar: false` hides only
  the bar. Without `grid_entity` the card is byte-identical to 0.11.12, and
  with `grid_bar: false` too (HTML and images compared).

## 0.11.12 (06.12.2026)

- Roof card option `grid_entity:` (Doc 155 §9): grid power in W or kW,
  positive = feed-in. Shown as one head value after `values`: "Einspeisung"
  (green) or "Bezug" (orange) with the amount, "Netz" in the text colour
  below 50 W, "–" without a value. Without the option the card is unchanged.

## 0.11.11 (06.12.2026)

- Roof card option `values:` (Doc 155 A1): further values such as today's
  yields (`entity`, `name`) in the head, right of the total where the button
  used to be. Name small, value large enough to read from a wall tablet, with
  the entity's unit; Wh from 1.000 on as kWh with one decimal, no value = "–".
  On a narrow card the values wrap below the total. Without `values` the card
  is unchanged. See README.

## 0.11.10 (06.12.2026)

- Setup (Doc 153 O1): after "Einrichtung speichern" the economics are loaded
  again, so Wirtschaft -> Hundehütte (with the "Fehlende Monate ..." button) is
  current without reloading the page. A failed save loads nothing and keeps
  its error message.
- Setup (Doc 153 O2): a new, empty layout starts with "PV-Ertrag enthält die
  Hundehütte" switched off. A stored layout keeps its meaning: `true` and
  `false` are read as they are, a layout stored without the key still means
  `true` (as before). No data migration.
- Roof card options (Doc 153 A8): `roof: false` hides the roof drawing and the
  colour scale, `open_button: false` hides "PV Monitor öffnen", `extra_bars:`
  adds bars in % (`entity`, `name`, `sub`, `color`). Three or more bars wrap
  on a narrow card instead of cutting values. Without the options the card is
  unchanged. See README.
- Tests (Doc 153 O3): `test_publish` compares paths with `as_posix()`, so it
  also passes on Windows.

## 0.11.9 (05.12.2026)

- Roof card width (Doc 145 H5): the card element is now a block
  (`:host { display: block }`). As an inline element in Home Assistant its
  ResizeObserver reported a width of 0, so 0.11.8 fell back to the old fixed
  516-unit drawing and the roof stayed small (about 190 px in a 335 px card).
  If no width is observed, the card now measures itself after drawing and
  draws once more at that width; 516 is only the last resort. The width is
  rounded down, so roof text never falls below 11 px.

## 0.11.8 (05.12.2026)

- Roof card text (Doc 145 B2): the roof is now drawn at the card's real width
  (one drawing unit = one screen pixel) instead of a fixed 516-unit drawing
  scaled down. In a 320 px card the roof text was only about 6 px high and
  looked blurred; it is now at least 11 px and grows with the card up to 17 px
  (values in the plaques 15-23 px, bolder than their labels). The hut's line
  stays inside the drawing at the right edge.
- Contains 0.11.7 (faint bar track).

## 0.11.7 (05.12.2026)

- Roof card bars (Doc 145 B1): the empty track is now a faint, see-through tint
  of the bar's own colour instead of a solid dark blue, so 0 % no longer looks
  like a full bar in dark mode. The fill keeps the bar colour (battery green, PV
  sun colour).

## 0.11.6 (05.12.2026)

Roof card improvements (Doc 145). Nothing else changes.

- Modules that produce 0 W are grey like modules without a value (at night the
  hut had a pale colour).
- The total is marked as DC ("PV-Anlage · jetzt · DC", with an explanation on
  hover): it adds the strings before the inverter, so it is a few percent above
  the AC feed-in power shown elsewhere.
- The total never wraps; in a narrow column the button "PV Monitor öffnen"
  moves below it.
- Two bars under the total: **PV** = DC power of the strings against the
  installed power of the layout (e.g. 25,36 kWp), and **Batterie** = charge in %
  from the new optional option `battery_entity:` (without it, only the PV bar).
  A missing value shows "–" and an empty bar.
- Card configuration: `type: custom:pv-monitor-roof-card`, optional
  `entity:` (layout sensor) and `battery_entity:` (battery charge in %).

## 0.11.5 (24.11.2026)

Payback per build target (Doc 142 §12.8). The whole-plant figures are
unchanged.

- **"Wirtschaft" has a switch Gesamt | PV-Anlage | Speicher | Hundehütte.**
  "Gesamt" is the page as before, plus a table "Aufteilung je Bauziel" with a
  check row: the parts add up to the investment total and to the cumulated
  revenue. Each build target shows its cost, its benefit so far, payback in
  percent, "Erlös gegen Investition" and the expected payback (seasonal, once
  it has 12 months of data; for the storage the storage page's own scenarios).
  The switch is remembered per device.
- **How the benefit is split** (an allocation, not a measurement, and the page
  says so): the storage gets exactly the storage page's monthly benefit; the
  hut gets the rest of the month's revenue in the share of its own yield in the
  month's PV yield; the PV plant gets what is left. "Sonstiges" has cost but no
  benefit and is no view of its own. Posts without a build target count only in
  "Gesamt" and every view says how many there are.
- **Hut yield from its meter**: "Einrichtung" takes the hut's energy meter
  (a total, not a power sensor) and whether the monthly PV yield already
  contains the hut. "Erfassung" has a field "Ertrag Hundehütte", filled from the
  meter like the PV yield. The hut view has a button that takes the missing
  months from Home Assistant's statistics (the meter's change per month, so
  energy counted during a connection gap is included); values typed by hand
  are never overwritten.
- Database: new column `hut_yield` in the monthly values (added on start).

## 0.11.4 (24.11.2026)

- Investment category **Sonstiges** added next to PV-Anlage, Speicher and
  Hundehütte.

## 0.11.3 (24.11.2026)

- Investment categories are the build targets: **PV-Anlage, Speicher,
  Hundehütte**. Categories already in the data stay choosable; nothing is
  renamed. "Speicher" still feeds the storage page.

## 0.11.2 (24.11.2026)

Wide tables and categories in the investment list (Doc 142 §12.3 B1, B3). No
change to stored data or to how figures are computed.

- **Wide tables**: every table scrolls sideways inside its own box, never the
  page; the first column stays in place. A fade at the edge shows that there
  are more columns (scroll bars are hidden on tablets and Macs). The monthly
  table ("Erfassung") also scrolls vertically inside its box with a fixed
  header, so its sideways scroll bar is on screen instead of below 30 rows.
  Headers are written out ("Eigenverbrauchsquote", "Batterie-Wirkungsgrad",
  "Erlös kumuliert").
- **Investments**: a column "Kategorie" with a choice field in each row. A
  change is saved at once for that post only (just the category) and the row
  says "gespeichert"; if saving fails, the old value stays and the row shows
  why. Posts without a category are marked and counted above the list. Below
  the list: the sum per category; the sum "Speicher" is the cost the storage
  page uses. Offered categories: see 0.11.3, plus every
  category already in the data (nothing is renamed). The form keeps free text with these as
  suggestions.
- New API: `PUT api/investments/<id>/category` with `{"category": ...}`.

## 0.11.1 (24.11.2026)

Cache protection after updates (Doc 142 §11.1). No change to data, figures or
the roof card.

- The page (`index.html`) is sent with `Cache-Control: no-cache`, so the
  browser asks for it again on every load.
- The page names every script and style sheet with the add-on version
  (`app.js?v=0.11.1` …). After an update the browser therefore fetches the new
  files instead of running cached ones; a mix of new page and old scripts (which
  leaves pages empty) can no longer happen.
- Once only: a browser that still holds the page of 0.9.2 or 0.10.0/0.11.0 may
  keep it until its cache is cleared one more time (F12 → right-click on reload →
  "Empty cache and hard reload", or delete the site data of Home Assistant).
  From 0.11.1 on this is not needed after updates.

## 0.11.0 (24.11.2026)

Roof card for Home Assistant dashboards (Doc 143). The add-on's own pages and
figures are unchanged.

- **New state `sensor.pv_monitor_anlage`**: the roof layout from "Einrichtung"
  (strings with module count, kWp and power sensor; areas with their cells),
  about 1 KB. Set at start, immediately when the layout is saved, and checked
  every 60 seconds, so it is back at most one minute after Home Assistant
  restarts. It is a plain state: no entity in the registry, no history needed.
- **New card `custom:pv-monitor-roof-card`**: modules at their place, coloured
  per string by power per kWp, total power, light/dark following Home
  Assistant, a button that opens the PV Monitor panel. Live values come
  straight from the power sensors, so the card keeps working while the add-on
  is stopped. Without the state it says "Anordnung nicht verfügbar".
- **The add-on now writes into the Home Assistant configuration**, and only
  there: the folder `www/pv-monitor/` (the card and its font). Home Assistant
  offers no narrower mapping than the whole configuration folder, so the code
  allows exactly one write function, which refuses every other path.
- **One Lovelace resource** `/local/pv-monitor/pv-monitor-card.js?v=<version>`
  is created, or updated on a new version. Other resources are not touched.
- Removal: stopping or uninstalling the add-on leaves the card, the resource
  and (until the next restart of Home Assistant) the state in place. To remove
  them, delete the folder `/config/www/pv-monitor/` and the resource under
  Settings → Dashboards → ⋮ → Resources, and take the card off the dashboards.

## 0.10.0 (24.11.2026)

New design (Doc 142 Teil B). The figures are computed exactly as before; only
the presentation and three new overview pages are new.

- **Start page "Jahr"**: the year as a sun (yield outwards, grid draw inwards,
  one segment per month), autarky, own-consumption quota and value, plus "where
  did the solar energy go" and "where did the consumption come from". Ranges:
  last 12 months, every calendar year, since start.
- **"Monate"**: yield against grid draw for the whole history, months before
  the EEG commissioning on a grey band, autarky per month, year comparison.
- **"Speicher"**: charged, discharged, loss and efficiency per month, and the
  battery's own payback from the investments of category "Speicher" (benefit =
  discharged kWh at that month's energy price minus charged kWh at the feed-in
  tariff; projection with 1.5 %/year ageing and 0/2/4 %/year price rise).
- Every page names the time range of its figures.
- Dark and light theme, following the device automatically, with a switch
  Auto / Hell / Dunkel stored per device.
- All other pages (Anlage, Wirtschaft, Auswertungen, Erfassung, Tarife,
  Investitionen, Einrichtung) in the new style; "Monate" (entry) is now
  "Erfassung".
- Fonts Inter and Space Grotesk ship with the add-on; the page loads nothing
  from outside.
- New setting "EEG-Inbetriebnahme" under Tarife → Anlage.

Before updating: tick "create backup" in the update dialog. That backup is the
way back to 0.9.2, because Home Assistant cannot install an older add-on version.

## 0.9.2 (15.11.2026)

Date and month fields and the pinned table corner fixed on iOS.
