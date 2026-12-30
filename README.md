# PV Monitor

Home Assistant add-on for a private PV system. The start page shows
today, yesterday and tomorrow: yield and consumption over the day, where the
electricity came from, what it saved and the forecast (optional, from Solcast).
"Historie" does the same for a week, a month, a year or everything; further
pages tell the year and show the battery with its own payback. The
plant page draws the roof with its strings, grid, battery and consumers, live or
for a day, month or year. The economics part covers investments,
tariff history with energy and base price, monthly values, amortisation and
effective price per drawn kWh, plus a forecast of the running billing period.

## Install

In Home Assistant: Settings → Add-ons → Add-on Store → ⋮ → Repositories, add
`https://github.com/azedler/pv-monitor`, then install **PV Monitor** and open it
from the sidebar. The data lives in the add-on's `/data` folder and is part of
its backup.

The add-on also provides a roof card for dashboards: add a card of type
`custom:pv-monitor-roof-card` (optional `battery_entity:` with a battery charge
sensor in % adds a charge bar next to the PV bar). It is installed by the add-on itself (files in
`/config/www/pv-monitor/`, one Lovelace resource) and draws the layout from the
state `sensor.pv_monitor_anlage`. Removal is described in `CHANGELOG.md` 0.11.0.

Further card options (all optional, since 0.11.10):

```yaml
type: custom:pv-monitor-roof-card
roof: false          # hide the roof drawing and its colour scale (default true)
open_button: false   # hide the "PV Monitor öffnen" button (default true)
extra_bars:          # more bars in % after the PV bar (0-100; no value shows "–")
  - entity: sensor.example_share_percent
    name: Ökostrom
    sub: Anteil im Netz
    color: "#2E9E5B"
values:              # more values in the head next to the total (since 0.11.11)
  - entity: sensor.example_yield_today
    name: PV heute
grid_entity: sensor.example_grid_power   # since 0.11.12: W or kW, positive = feed-in
grid_max: 12000      # since 0.11.13: end of the grid bar's scale in W each way (default 12000)
grid_bar: false      # since 0.11.13: hide the grid bar, keep the head value (default true)
grid_head: false     # since 0.11.15: hide the head value, keep the grid bar (default true)
battery_charge_entity: sensor.example_battery_charge_power        # since 0.11.14: W or kW, >= 0
battery_discharge_entity: sensor.example_battery_discharge_power  # since 0.11.14: W or kW, >= 0
grid_import_today_entity: sensor.example_grid_import_today        # since 0.11.16: Wh, kWh or MWh
grid_export_today_entity: sensor.example_grid_export_today        # since 0.11.16: Wh, kWh or MWh
share_line: false    # since 0.11.18: leave out the line of parts below the grid bar (default true)
today_unit: kwh      # since 0.11.19: both of today's grid values in kWh
co2_forecast_entity: sensor.example_co2_forecast  # since 0.11.19: attribute with [{start, end, value}] in g/kWh
co2_forecast_attribute: raw_forecast              # since 0.11.19 (default raw_forecast)
co2_scale: [150, 300, 450]                        # since 0.11.19: green / yellow / red anchors in g/kWh
```

`grid_entity` adds one head value: "Einspeisung" in green or "Bezug" in orange
with the amount, "Netz" below 50 W. Since 0.11.13 it also adds a bar below the
other bars with zero in the middle: feed-in grows to the right in green, grid
draw to the left in orange; beyond `grid_max` the bar ends at the edge with a
small arrow. Since 0.11.14 feed-in is yellow, and with the battery options the
bar is stacked from the middle: battery charging (green) before the feed-in on
the right, battery discharging (blue) before the grid draw on the left, one
scale for the sum of each side, parts below 50 W left out. A line below the
bar names the visible parts in their colours. Since 0.11.15 `grid_head: false`
leaves out the head value; the bar still shows the name and the amount.
Since 0.11.16 the today options show today's grid energy below the bar, "heute
bezogen" left in orange and "eingespeist" right in yellow (below 1 kWh in Wh);
with the battery options the line of parts then follows only when at least two
parts are visible.
Since 0.11.17, with `battery_entity` and the battery power options, the battery
bar says "lädt 1,2 kW" in green or "entlädt 405 W" in blue in place of
"Ladestand" (below 50 W it stays "Ladestand"). Since 0.11.18 `share_line: false`
leaves out the line of battery and grid parts below the bar. Since 0.11.19
`today_unit: kwh` shows both of today's values in kWh (below 1 kWh with two
decimals, e.g. "eingespeist 0,05 kWh").

Since 0.11.19 `co2_forecast_entity` adds a last line "Strom im Netz · 48 h":
a band of the forecast from two hours back up to 48 hours ahead, one part per
interval, coloured without steps between fixed anchors (`co2_scale`, default
150 green, 300 yellow, 450 red g/kWh; not relative to the window, so small
differences look small), a "jetzt" mark, marks at 00 and 12 o'clock, the value
now and the best hour ahead ("am besten Mi 13 Uhr · 262 g (−21 %)", on a narrow
card "best Mi 13 · −21 %"; less than 10 % below now: "jetzt schon günstig").
Without a forecast interval for now the line is left out. Since 0.11.20 the hour
of the low point has a ring in the band and its value ("266 g") below it, in its
colour; a day mark too close to it gives way. The narrow head keeps the value
("best Do 4 · 266 g") in place of the percentage; since 0.11.22 it reads "best
heute 23 Uhr · 113 g", "best morgen 4 Uhr · 113 g" or, for the day after
tomorrow, "best Fr 4 Uhr · 113 g".

Since 0.11.21 `balance: true` (with the battery power options) names the house
balance in the bar's head in place of the grid alone: grid plus battery, i.e. PV
minus consumption, as "Überschuss" (green), "Bedarf" (orange) or below 50 W
"Ausgeglichen"; the bar ends read "Bedarf" / "Überschuss". The stacked bar stays
as it is. `battery_charge_today_entity` adds "heute gespeichert" in green
between today's grid values.

`values` take the entity's unit; energy in Wh from 1.000 on is shown as kWh
with one decimal. On a narrow card they wrap below the total.

Three or more bars sit side by side while there is room and wrap on a narrow
card. Without these options the card looks as before.

## Develop

```
pip install -r pv_monitor/requirements.txt httpx
python tests/fake_ha.py 8123 &   # optional stand-in for Home Assistant
export PVMON_HA_URL=http://127.0.0.1:8123 PVMON_HA_TOKEN=test-token
cd pv_monitor/app && PVMON_DB=/tmp/pv.sqlite python -m uvicorn pvmonitor.server:app --port 8099
```

Tests are standalone scripts:

```
python tests/test_calc_rules.py
python tests/test_api.py
python tests/test_plant.py
python tests/test_migration.py
python tests/test_publish.py
python tests/test_cache.py
python tests/test_investment_categories.py
python tests/test_targets.py
```

Visual probe of the roof card as Home Assistant embeds it (inline, no flex/grid parent;
Node + Playwright, invented layout): `node tools/card_probe.js out.png 320 335 560`.

Captured values (readings, monthly values, tariffs, investments) are stored;
everything derived is recomputed on every request in `pvmonitor/calc.py`.

Changes per version: `CHANGELOG.md`. The fonts Inter and Space Grotesk ship
with the add-on under the SIL Open Font License 1.1
(`pv_monitor/app/pvmonitor/static/fonts/OFL.txt`).
