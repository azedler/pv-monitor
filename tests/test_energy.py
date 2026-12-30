"""The pages "Heute" and "Historie": the calculation rules and both endpoints
against a stand-in Home Assistant.

Run: python3 tests/test_energy.py
"""

import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pv_monitor" / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import fake_ha  # noqa: E402
import sample_data as fx  # noqa: E402

PORT = 18127
os.environ["PVMON_DB"] = os.path.join(tempfile.mkdtemp(), "energy.sqlite")
os.environ.pop("SUPERVISOR_TOKEN", None)
os.environ["PVMON_PUBLISH"] = "0"
os.environ["PVMON_HA_URL"] = f"http://127.0.0.1:{PORT}"
os.environ["PVMON_HA_TOKEN"] = fake_ha.TOKEN

from starlette.testclient import TestClient  # noqa: E402

from pvmonitor import calc, db, energy, server  # noqa: E402

TZ = ZoneInfo("Europe/Berlin")
LAYOUT = {
    "yield_entity": "sensor.pv_total_energy",
    "hut_entity": "sensor.hut_energy_total",
    "hut_in_yield": True,  # so nothing here may differ from a setup without a hut
    "devices": [
        {"id": "grid", "kind": "grid", "name": "Grid", "energy_entity": "sensor.grid_import_energy", "energy_entity_2": "sensor.grid_export_energy"},
        {"id": "bat", "kind": "battery", "name": "Battery", "energy_entity": "sensor.battery_charge_energy", "energy_entity_2": "sensor.battery_discharge_energy", "soc_entity": "sensor.battery_soc"},
    ],
}
METERS = ["sensor.pv_total_energy", "sensor.grid_import_energy", "sensor.grid_export_energy", "sensor.battery_charge_energy", "sensor.battery_discharge_energy"]
PV, GRID, FEED, CHARGED, DISCHARGED = (fake_ha.DAILY_KWH[e] for e in METERS)
USE = PV + GRID - FEED + DISCHARGED - CHARGED
HUT_METER = "sensor.hut_energy_total"
HUT = fake_ha.DAILY_KWH[HUT_METER]


def near(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def pin(text):
    """Set the clock; also forgets what the server remembers about the meters."""
    os.environ["PVMON_NOW"] = datetime.fromisoformat(text).replace(tzinfo=TZ).isoformat()
    server._since_cache.clear()
    server._yield_cache.clear()


def layout(c, **change):
    assert c.put("/api/plant/layout", json={**LAYOUT, **change}).status_code == 200
    server._since_cache.clear()


def get(c, path):
    r = c.get(path)
    assert r.status_code == 200, r.text
    return r.json()


def test_rules(c):
    b = calc.energy_balance(pv=10, grid=20, feed=1, charged=3, discharged=2)
    assert near(b["consumption"], 28) and near(b["own"], 8) and near(b["own_share"], 8 / 28)
    assert near(b["used"], 9) and near(b["used_share"], 0.9)
    # a dull day: the battery took more than the roof gave; nothing goes below 0
    b = calc.energy_balance(pv=1, grid=5, feed=0, charged=2, discharged=0.5)
    assert b["own"] == 0 and b["own_share"] == 0 and near(b["consumption"], 4.5) and near(b["own_raw"], -0.5)
    b = calc.energy_balance(pv=1, grid=0, feed=2)
    assert b["consumption"] == 0 and b["own_share"] is None and b["used"] == 0
    # no yield, no consumption: no share instead of 0 %
    b = calc.energy_balance(0, 0, 0)
    assert b["own_share"] is None and b["used_share"] is None
    # what is not known makes the result unknown, not 0
    assert calc.energy_balance(10, None, 1)["consumption"] is None and calc.energy_balance(10, None, 1)["used"] == 9
    assert calc.energy_balance(10, 5, 1, None, 2)["own_share"] is None
    assert calc.energy_balance(None, 5, 1)["used"] is None


def test_saving(c):
    day = {"pv": 10, "grid": 20, "feed": 1, "charged": 3, "discharged": 2}
    m = energy.money([(day, 0.30, 0.08), (day, 0.20, 0.08)])
    assert near(m["eur"], 8 * 0.30 + 8 * 0.20 + 2 * 0.08) and m["price"] == [0.20, 0.30] and m["rate"] == [0.08, 0.08]
    # energy that went into the battery on one day and came out on the next
    full = {"pv": 5, "grid": 0, "feed": 0, "charged": 6, "discharged": 0}
    empty = {"pv": 5, "grid": 0, "feed": 0, "charged": 0, "discharged": 5}
    assert near(energy.money([(full, 0.30, 0.08), (empty, 0.30, 0.08)])["eur"], 9 * 0.30)
    assert energy.money([(day, None, 0.08)])["eur"] is None
    assert energy.money([(dict(day, grid=None, charged=None), 0.3, 0.08)]) is None
    tariffs = [{"kind": "grid", "valid_from": "2024-02-01", "starts_on": "2024-02-24", "energy_price": 0.28},
               {"kind": "grid", "valid_from": "2023-10-01", "starts_on": None, "energy_price": 0.30}]
    assert calc.day_price(tariffs, "grid", "2024-02-23", "daily") == 0.30
    assert calc.day_price(tariffs, "grid", "2024-02-24", "daily") == 0.28
    assert calc.day_price(tariffs, "grid", "2024-02-01", "monthly") == 0.28
    assert calc.day_price(tariffs, "feed_in", "2024-02-01", "daily") is None


def test_economics_unchanged(c):
    """The new share of own electricity leaves revenue and payback alone (D3).

    The figures are those of 0.11.23 for the sample data.
    """
    con = db.connect(":memory:")
    fx.fill(con)
    months, tariffs, items = db.month_rows(con), db.rows(con, "SELECT * FROM tariffs"), db.rows(con, "SELECT * FROM investments")
    for mode, revenue, month, amortisation in GOLD:
        s = calc.summarize(calc.derive_months(months, tariffs, items, mode), items)
        assert near(s["revenue_total"], revenue, 1e-5) and s["break_even"]["month"] == month and near(s["amortisation"], amortisation, 1e-7), s
    derived = calc.derive_months(months, tariffs, items, "daily")
    last = derived[-1]
    own = last["self_use"] - 200 + 172
    assert near(last["autarky"], own / (own + last["grid_kwh"]))
    window = derived[-12:]
    own = sum(d["self_use"] - 28 for d in window)
    assert near(last["rolling12_autarky"], own / (own + sum(d["grid_kwh"] for d in window)))
    # feed-in above the yield is still noticed, although the share stops at 0
    broken = [dict(m, pv_yield=1.0) if m["month"] == "2025-06" else m for m in months]
    derived = calc.derive_months(broken, tariffs, items, "daily")
    check = next(x for x in calc.check_month(derived, "2025-06") if x["rule"] == "Autarkiegrad zwischen 0 und 100 %")
    assert check["ok"] is False and check["message"] == f"{(1 - 1560) / (1 - 1560 + 300) * 100:.0f} %"


def test_consumption_everywhere(c):
    """"Erfassung" and "Auswertungen" compute consumption like "Heute"."""
    rows = [m for m in get(c, "/api/state")["months"] if not m["baseline"]]
    assert any(m["heat_kwh"] for m in rows) and any(m["battery_charged"] for m in rows)
    for m in rows:
        grid, own = m["grid_kwh"] + m["heat_kwh"], m["pv_yield"] - m["feed_kwh"] + (m["battery_discharged"] or 0) - (m["battery_charged"] or 0)
        assert near(m["total_consumption"], own + grid), m["month"]
        assert near(m["autarky"] * m["total_consumption"] + grid, m["total_consumption"]), m["month"]  # one row, one truth
    total = calc.aggregate(rows)
    assert near(total["total_consumption"], sum(m["total_consumption"] for m in rows))
    assert near(total["autarky"] * total["total_consumption"] + total["grid_kwh"], total["total_consumption"])


GOLD = [("monthly", 5036.16, "2031-08", 0.26646349), ("daily", 5041.020591, "2031-08", 0.26672067)]


def whole_day(view, slots):
    """The state of charge covers exactly the shown day, without a gap."""
    soc = view["battery"]["curve"]
    assert len(soc) == slots and soc[0][0] == view["start"] and soc[-1][1] == view["end"]
    assert all(a[1] == b[0] for a, b in zip(soc, soc[1:]))


def test_day(c):
    layout(c)
    pin("2025-06-16T18:30:00")
    y = get(c, "/api/day?day=yesterday")
    assert y["date"] == "2025-06-15" and len(y["curve"]) == 288 and y["step"] == "5minute"
    s = y["sums"]
    # the sample's bell adds up to a whole day
    k = sum(r[2] * (r[1] - r[0]) / 3_600_000 for r in y["curve"]) / PV
    assert near(k, 1, 0.01)
    assert near(s["pv"], PV * k) and near(s["grid"], GRID * k) and near(s["consumption"], USE * k)
    assert near(s["own_share"], (USE - GRID) / USE) and near(s["used_share"], (PV - FEED) / PV)
    assert near(sum(r[3] * (r[1] - r[0]) / 3_600_000 for r in y["curve"]), USE * k)  # curve and sums agree
    assert near(y["saving"]["eur"], (USE - GRID) * k * 0.25 + FEED * k * 0.08) and y["saving"]["price"] == [0.25, 0.25]
    whole_day(y, 288)
    assert y["battery"]["max"] == 64 and "forecast" not in y
    t = get(c, "/api/day?day=today")
    assert t["date"] == "2025-06-16" and t["curve"][-1][1] <= t["now"] and t["asof"] == t["curve"][-1][1]
    assert t["battery"]["now"] == 64
    assert c.get("/api/day?day=monday").status_code == 400
    # the yield contains the hut already: its meter is never asked for
    asked = {e for m in fake_ha.requests_seen for e in m.get("statistic_ids", [])}
    assert "sensor.hut_energy_total" not in asked
    # no 5-minute rows any more: hourly ones
    fake_ha.FIVE_MINUTES_SINCE["all"] = datetime(2025, 6, 16, tzinfo=TZ)
    try:
        y = get(c, "/api/day?day=yesterday")
        assert y["step"] == "hour" and len(y["curve"]) == 24 and near(y["sums"]["pv"], PV * k)
        whole_day(y, 24)
    finally:
        fake_ha.FIVE_MINUTES_SINCE.clear()


def test_clock_change(c):
    layout(c)
    for now, day, hours in (("2026-03-30T12:00:00", "2026-03-29", 23), ("2026-10-26T12:00:00", "2026-10-25", 25)):
        pin(now)
        y = get(c, "/api/day?day=yesterday")
        assert y["date"] == day and (y["end"] - y["start"]) == hours * 3_600_000 and len(y["curve"]) == hours * 12
        whole_day(y, hours * 12)
        noon = next(ms for ms, h in y["ticks"] if h == 12)
        assert datetime.fromtimestamp(noon / 1000, TZ).hour == 12 and [h for _, h in y["ticks"]] == [0, 6, 12, 18, 24]
        assert y["ticks"][-1][0] == y["end"]
        # the month keeps one bar per calendar day
        h = get(c, f"/api/history?range=month&at={day}")
        assert [i["date"] for i in h["items"]] == [f"{day[:8]}{n:02d}" for n in range(1, 32)] and not h["gaps"]


def test_midnight(c):
    layout(c)
    pin("2026-06-16T00:00:00")
    t = get(c, "/api/day?day=today")
    assert t["date"] == "2026-06-16" and t["curve"] == [] and t["asof"] is None
    assert all(v is None for v in t["sums"].values()) and t["saving"] is None and t["battery"] is None
    y = get(c, "/api/day?day=yesterday")
    assert y["date"] == "2026-06-15" and len(y["curve"]) == 288
    h = get(c, "/api/history?range=month")
    assert h["running"] and len([i for i in h["items"] if i["source"]]) == 15 and h["gaps"] == ["2026-06-16"]
    pin("2026-06-15T23:59:00")
    assert get(c, "/api/day?day=tomorrow")["date"] == "2026-06-16"


def half_hours(day, peak):
    start = datetime.fromisoformat(day).replace(tzinfo=TZ)
    end = (start + timedelta(days=1)).timestamp()
    out, moment = [], start.timestamp()
    while moment < end:
        local = datetime.fromtimestamp(moment, TZ)
        out.append({"period_start": local.isoformat(), "pv_estimate": peak if 10 <= local.hour < 14 else 0.0})
        moment += 1800
    return {"detailedForecast": out}


def test_forecast(c):
    pin("2026-06-15T12:00:00")
    layout(c)
    # nothing chosen: a sentence, and the day itself works
    t = get(c, "/api/day?day=today")
    assert "Einrichtung" in t["forecast"]["hint"] and t["curve"]
    assert "hint" in get(c, "/api/day?day=tomorrow")["forecast"]
    # the setup page is offered the sensors that carry a course
    assert get(c, "/api/plant/entities")["suggestion"] == {"forecast_curve_today_entity": None, "forecast_curve_tomorrow_entity": None}
    fake_ha.ATTRIBUTES["sensor.forecast_today"] = half_hours("2026-06-15", 2.0)
    fake_ha.ATTRIBUTES["sensor.forecast_tomorrow"] = half_hours("2026-06-16", 3.0)
    try:
        found = get(c, "/api/plant/entities")
        assert found["suggestion"] == {"forecast_curve_today_entity": "sensor.forecast_today", "forecast_curve_tomorrow_entity": "sensor.forecast_tomorrow"}
        assert all(set(e) == {"entity_id", "name", "unit"} for e in found["entities"])
        layout(c, **found["suggestion"])
        t = get(c, "/api/day?day=today")
        assert near(t["forecast"]["total"], 8.0) and len(t["forecast"]["points"]) == 24
        assert all(p[0] > t["now"] for p in t["forecast"]["points"])  # only what is still to come
        m = get(c, "/api/day?day=tomorrow")
        assert near(m["forecast"]["total"], 12.0) and len(m["forecast"]["points"]) == 48 and m["today_pv"] is not None
        # yesterday's course left in the sensor is not shown as today's
        pin("2026-06-17T08:00:00")
        assert "hint" in get(c, "/api/day?day=today")["forecast"]
        # 23 hours have 46 half hours
        fake_ha.ATTRIBUTES["sensor.forecast_tomorrow"] = half_hours("2026-03-29", 1.0)
        pin("2026-03-28T08:00:00")
        m = get(c, "/api/day?day=tomorrow")
        assert len(m["forecast"]["points"]) == 46 and near(m["forecast"]["total"], 4.0)
        # a source that is gone, or one without half hours
        for entity in ("sensor.not_there", "sensor.pv_total_energy"):
            layout(c, forecast_curve_today_entity=entity)
            t = get(c, "/api/day?day=today")
            assert t["forecast"]["hint"] and t["curve"], entity
        fake_ha.ATTRIBUTES["sensor.forecast_today"] = {"detailedForecast": [{"period_start": "x"}, None]}
        layout(c, forecast_curve_today_entity="sensor.forecast_today")
        assert get(c, "/api/day?day=today")["forecast"]["hint"]
    finally:
        fake_ha.ATTRIBUTES.clear()


def test_missing_meters(c):
    pin("2026-06-15T18:00:00")
    grid, battery = LAYOUT["devices"]
    layout(c, devices=[dict(grid, energy_entity_2=None), battery])
    t = get(c, "/api/day?day=today")
    assert t["sums"]["feed"] is None and t["sums"]["consumption"] is None and t["sums"]["used"] is None and t["saving"] is None
    assert t["sums"]["pv"] > 0 and t["curve"][150][3] is None
    h = get(c, "/api/history?range=month")
    assert h["items"] == [] and h["missing_meters"] == ["Einspeisung"]
    # a meter without statistics counts as missing, not as 0
    layout(c, devices=[grid, dict(battery, energy_entity="sensor.unknown_meter")])
    t = get(c, "/api/day?day=today")
    assert t["sums"]["charged"] is None and t["sums"]["consumption"] is None and near(t["sums"]["used_share"], 0.5)
    h = get(c, "/api/history?range=all")
    assert h["missing_meters"] == ["Akku laden"] and h["items"][-1]["date"] == "2025-11-01" and h["readings_until"] == "2025-11"
    # no state of charge: none is shown, the sums stay
    layout(c, devices=[grid, dict(battery, soc_entity=None)])
    for which in ("yesterday", "today"):
        t = get(c, f"/api/day?day={which}")
        assert t["battery"] is None and t["battery_expected"] and t["sums"]["consumption"] > 0
    # without a battery its two flows are 0 and nothing is missing
    layout(c, devices=[grid])
    t = get(c, "/api/day?day=today")
    assert near(t["sums"]["consumption"], t["sums"]["pv"] + t["sums"]["grid"] - t["sums"]["feed"]) and not t["battery_expected"]
    # nothing set up at all
    assert c.put("/api/plant/layout", json={}).status_code == 200
    assert get(c, "/api/day?day=today")["configured"] is False


def test_history(c):
    layout(c)
    pin("2026-06-15T18:00:00")
    # a finished month: 30 bars, no first day of the next month
    h = get(c, "/api/history?range=month&at=2026-04-10")
    assert len(h["items"]) == 30 and not h["running"] and near(h["sums"]["pv"], 30 * PV) and near(h["sums"]["consumption"], 30 * USE)
    assert near(h["sums"]["own_share"], (USE - GRID) / USE) and h["prev"] == "2026-03-31" and h["next"] == "2026-05-01"
    assert near(h["saving"]["eur"], 30 * ((USE - GRID) * 0.25 + FEED * 0.08))
    # a finished year: twelve bars, no January of the next one
    h = get(c, "/api/history?range=year&at=2025-05-05")
    assert [i["date"][:7] for i in h["items"]] == [f"2025-{n:02d}" for n in range(1, 13)] and near(h["sums"]["pv"], 365 * PV)
    assert h["next"] == "2026-01-01" and near(sum(i["pv"] for i in h["items"]), h["sums"]["pv"])
    # "Anlage" shows the same yield and consumption
    for query, at in (("month", "2026-04-10"), ("year", "2025-05-05")):
        h, p = get(c, f"/api/history?range={query}&at={at}"), get(c, f"/api/plant/history?period={query}&date={at}")
        assert near(p["pv"], h["sums"]["pv"], 1e-4) and near(p["house"], h["sums"]["consumption"], 1e-4), query
    # leap year
    h = get(c, "/api/history?range=month&at=2024-02-01")
    assert len(h["items"]) == 29 and near(h["sums"]["grid"], 29 * GRID)
    assert near(get(c, "/api/history?range=year&at=2024-02-29")["sums"]["pv"], 366 * PV)
    # seven days that end today; paging is seamless
    h = get(c, "/api/history?range=week")
    assert (h["start"], h["end"], h["next"]) == ("2026-06-09", "2026-06-15", None)
    back = get(c, f"/api/history?range=week&at={h['prev']}")
    assert (back["start"], back["end"], back["next"]) == ("2026-06-02", "2026-06-08", "2026-06-15") and near(back["sums"]["pv"], 7 * PV)
    # the running month: days still to come are neither 0 nor missing
    h = get(c, "/api/history")
    assert h["tz"] == "Europe/Berlin" == get(c, "/api/day")["tz"] and h["asof"] == datetime(2026, 6, 15, 18, tzinfo=TZ).timestamp() * 1000
    assert h["running"] and h["next"] is None and len(h["items"]) == 30 and h["gaps"] == []
    assert [i["future"] for i in h["items"]] == [False] * 15 + [True] * 15 and "pv" not in h["items"][20]
    h = get(c, "/api/history?range=month&at=2030-01-01")  # never beyond today
    assert h["start"] == "2026-06-01"
    assert c.get("/api/history?range=decade").status_code == 400
    assert c.get("/api/history?range=month&at=2026-13-01").status_code == 400


def test_handover(c):
    """Months from "Erfassung" up to the first complete month in Home Assistant."""
    layout(c)
    for entity in METERS:
        fake_ha.STATS_SINCE[entity] = datetime(2025, 1, 20, 9, tzinfo=TZ)
    fake_ha.STATS_SINCE[METERS[3]] = fake_ha.STATS_SINCE[METERS[4]] = datetime(2025, 3, 7, 15, tzinfo=TZ)
    try:
        pin("2026-06-15T18:00:00")
        h = get(c, "/api/history?range=all")
        months = [i["date"][:7] for i in h["items"]]
        assert months == energy.month_list("2023-11", "2026-06")  # none twice, none missing
        source = {i["date"][:7]: i["source"] for i in h["items"]}
        assert h["ha_from"] == "2025-04" and source["2025-03"] == "readings" and source["2025-04"] == "ha" and h["readings_until"] == "2025-03"
        assert not h["gaps"] and h["running"]
        by = {i["date"][:7]: i for i in h["items"]}
        # the draw from "Erfassung" includes the heat meter: 300 + 100
        assert by["2024-05"]["grid"] == 400 and by["2024-05"]["charged"] == 0
        assert by["2025-03"]["charged"] == 200 and near(by["2025-04"]["pv"], 30 * PV)
        assert near(h["sums"]["pv"], sum(i["pv"] for i in h["items"]))
        h = get(c, "/api/history?range=year&at=2025-01-01")
        assert [i["source"] for i in h["items"]] == ["readings"] * 3 + ["ha"] * 9 and h["prev"] == "2024-12-31"
        # the tariff changed on 24 February 2025: both prices are named
        assert h["saving"]["price"][0] == 0.25 and h["saving"]["price"][1] > 0.25
        h = get(c, "/api/history?range=year&at=2023-01-01")
        assert h["prev"] is None and h["gaps"] == [] and [i["source"] for i in h["items"]] == [None] * 10 + ["readings"] * 2
        # days exist only from the meters' start on
        h = get(c, "/api/history?range=month&at=2024-01-01")
        assert h["start"] == "2025-04-01" and h["prev"] is None
        h = get(c, "/api/history?range=week&at=2025-01-01")
        assert h["end"] == "2025-03-08" and h["prev"] is None and [i["source"] for i in h["items"]][-1] == "ha"
        # meters that start on the first of a month at midnight: that month counts
        for entity in METERS:
            fake_ha.STATS_SINCE[entity] = datetime(2025, 5, 1, tzinfo=TZ)
        server._since_cache.clear()
        assert get(c, "/api/history?range=all")["ha_from"] == "2025-05"
        # a gap between both is named
        for entity in METERS:
            fake_ha.STATS_SINCE[entity] = datetime(2026, 2, 1, tzinfo=TZ)
        server._since_cache.clear()
        h = get(c, "/api/history?range=all")
        assert h["gaps"] == ["2025-12-01", "2026-01-01"] and [i["date"][:7] for i in h["items"]] == energy.month_list("2023-11", "2026-06")
    finally:
        fake_ha.STATS_SINCE.clear()


def test_hut_on_top(c):
    """The yield does not contain the hut: its meter counts everywhere (Doc 164 §15)."""
    pin("2026-06-15T18:00:00")
    paths = ["/api/day?day=yesterday", "/api/day?day=today", "/api/day?day=tomorrow", "/api/history?range=week", "/api/history?range=month&at=2025-11-10", "/api/history?range=year&at=2025-05-01"]
    paths += [f"/api/plant/history?period={p}&date=2025-11-10" for p in ("day", "month", "year")]
    layout(c)
    ticked = {p: get(c, p) for p in paths}
    layout(c, hut_entity=None, hut_in_yield=False)
    assert {p: get(c, p) for p in paths} == ticked  # no meter chosen: the same as with the box ticked
    layout(c, hut_in_yield=False)
    server._yield_cache.clear()
    on = {p: get(c, p) for p in paths}

    def grown(new, old, kwh, tol=1e-6):
        assert near(new["hut"], kwh, tol) and near(new["pv"], old["pv"] + kwh, tol) and near(new["consumption"], old["consumption"] + kwh, tol)
        assert near(new["used"], old["used"] + kwh, tol) and near(new["own"], old["own"] + kwh, tol)
        assert all(new[k] == old[k] for k in ("grid", "feed", "charged", "discharged"))
        assert near(new["own_share"], new["own"] / new["consumption"]) and new["own_share"] > old["own_share"]
        assert "hut" not in old

    a, b = on[paths[0]], ticked[paths[0]]
    day = b["sums"]["pv"] / PV * HUT
    grown(a["sums"], b["sums"], day)
    assert near(a["saving"]["eur"], b["saving"]["eur"] + day * a["saving"]["price"][0])
    for column, key in ((2, "pv"), (3, "consumption")):  # curve and sums agree
        assert near(sum(r[column] * (r[1] - r[0]) / 3_600_000 for r in a["curve"]), a["sums"][key])
    assert near(on[paths[2]]["today_pv"], on[paths[1]]["sums"]["pv"], 0.01)  # one figure for today on every page
    for path, days in ((paths[4], 30), (paths[5], 365)):
        a, b = on[path], ticked[path]
        grown(a["sums"], b["sums"], days * HUT)
        assert a["ha_from"] == b["ha_from"] and a["gaps"] == b["gaps"] == []
        assert all(near(x["pv"], y["pv"] + x["hut"]) for x, y in zip(a["items"], b["items"]))
    for path in paths[6:]:  # "Anlage" agrees with "Historie"
        a, b = on[path], ticked[path]
        kwh = b["pv"] / PV * HUT
        assert near(a["hut"], kwh) and near(a["pv"], b["pv"] + kwh) and near(a["house"], b["house"] + kwh)
        assert a["strings"] == b["strings"] and a["steps"] == b["steps"] and b["hut"] is None
    assert near(on[paths[7]]["pv"], on[paths[4]]["sums"]["pv"]) and near(on[paths[7]]["house"], on[paths[4]]["sums"]["consumption"])
    # "Live" shows the strings as before
    live = get(c, "/api/plant/live")
    assert live["hut"] is None
    layout(c)


def test_hut_missing(c):
    """A young or silent hut meter never makes a period incomplete (H3)."""
    pin("2026-06-15T18:00:00")
    layout(c)
    before = {r: get(c, f"/api/history?range={r}&at=2025-06-20") for r in ("month", "year", "all")}
    layout(c, hut_in_yield=False)
    fake_ha.STATS_SINCE[HUT_METER] = datetime(2025, 6, 13, tzinfo=TZ)
    try:
        for r, old in before.items():
            new = get(c, f"/api/history?range={r}&at=2025-06-20")
            assert new["ha_from"] == old["ha_from"] and new["missing_meters"] == [] and new["gaps"] == old["gaps"]
            assert [i["source"] for i in new["items"]] == [i["source"] for i in old["items"]]
        month = get(c, "/api/history?range=month&at=2025-06-20")
        assert near(month["sums"]["hut"], 18 * HUT) and near(month["sums"]["pv"], 30 * PV + 18 * HUT)
        assert month["items"][11]["hut"] is None and near(month["items"][11]["pv"], PV) and near(month["items"][12]["pv"], PV + HUT)
        fake_ha.STATS_SINCE[HUT_METER] = datetime(2027, 1, 1, tzinfo=TZ)
        pin("2026-06-15T18:00:00")
        today, tomorrow = get(c, "/api/day?day=today"), get(c, "/api/day?day=tomorrow")
        assert today["sums"]["hut"] is None and today["sums"]["consumption"] > 0 and tomorrow["today_pv"] > 0
    finally:
        fake_ha.STATS_SINCE.pop(HUT_METER, None)
    # the other way round: without the yield meter the hut alone is no total
    assert energy.figures({**dict.fromkeys(energy.PARTS, 1.0), "pv": None, "hut": 2.0})["pv"] is None
    layout(c)


def test_hut_catches_up(c):
    """After a radio gap the meter counts everything at once (H4)."""
    lay = server.plant.validate_layout({**LAYOUT, "hut_in_yield": False})
    slot = 300_000

    def view(hut, bright=range(96, 192)):  # 8 to 16 o'clock, 0.5 kWh each
        row = lambda i, v: {"start": i * slot, "end": (i + 1) * slot, "change": v}
        rows = {e: [row(i, (0.5 if i in bright else 0.0) if e == METERS[0] else 0.01) for i in range(288)] for e in METERS}
        return energy.day_view(lay, rows, [], [row(i, hut.get(i, 0.0)) for i in range(288)])

    def extra(v):
        return [round(r[2] - (6 if 96 <= i < 192 else 0), 6) for i, r in enumerate(v["curve"])]

    calm = {i: 0.02 for i in range(96, 192)}
    assert extra(view(calm)) == [0.24 if i in calm else 0 for i in range(288)]
    # an hour without radio at noon: the step fills exactly the hour
    gap = {**{i: v for i, v in calm.items() if not 140 <= i < 152}, 151: 0.24}
    assert extra(view(gap)) == extra(view(calm)) and near(view(gap)["flows"]["hut"], view(calm)["flows"]["hut"])
    # days without radio, back at noon: the sums count it all, the curve stays at the day's own level
    v = view({144: 9.0, **{i: 0.02 for i in range(145, 192)}})
    assert near(v["flows"]["hut"], 9.0 + 47 * 0.02) and near(energy.figures(v["flows"])["pv"], 48 + 9.0 + 47 * 0.02)
    assert max(extra(v)) <= 0.24 and extra(v)[100] == 0.24
    # nothing to compare with, or back only after dark: no peak either
    assert max(extra(view({144: 9.0}))) == 0 and near(view({144: 9.0})["flows"]["hut"], 9.0)
    v = view({**{i: 0.02 for i in range(96, 140)}, 230: 1.04})
    assert max(extra(v)) == 0.24 and extra(v)[230] == 0 and near(v["flows"]["hut"], 96 * 0.02)


def test_hut_in_months(c):
    """The monthly pages use the stored hut yield; stored values stay (H1, H2)."""
    layout(c)
    old = get(c, "/api/state")
    con = db.connect(os.environ["PVMON_DB"])
    chosen = [m["month"] for m in old["months"] if not m["baseline"]][-3:]
    con.executemany("UPDATE monthly_values SET hut_yield = 40 WHERE month = ?", [(m,) for m in chosen])
    con.commit()
    try:
        assert get(c, "/api/state")["summary"] == old["summary"]
        layout(c, hut_in_yield=False)
        new = get(c, "/api/state")
        for a, b in zip(new["months"], old["months"]):
            kwh = 40 if a["month"] in chosen else 0
            assert a["pv_yield"] == b["pv_yield"] and near(a["generation"], b["pv_yield"] + kwh) and near(a["self_use"], b["self_use"] + kwh)
            assert near(a["revenue"], b["revenue"] + kwh * (a["price"] or 0)) and a["cost_total"] == b["cost_total"]
            if not a["baseline"]:
                assert near(a["total_consumption"], b["total_consumption"] + kwh)
        gain = sum(40 * m["price"] for m in new["months"] if m["month"] in chosen)
        assert near(new["summary"]["revenue_total"], old["summary"]["revenue_total"] + gain) and new["targets"]["check"]["ok"]
        assert new["storage"] == old["storage"]
        assert new["summary"]["break_even"]["month"] <= old["summary"]["break_even"]["month"]
        for a, b in zip(new["periods"], old["periods"]):
            assert near(a["generation"], b["pv_yield"] + a["hut_added"]) and near(sum(a["went"].values()), 1)
        # against last year the entered value counts
        rule = "PV-Ertrag gegen Vorjahresmonat"
        assert [x for x in new["checks"] if x["rule"] == rule] == [x for x in old["checks"] if x["rule"] == rule]
        # "Historie" takes the same month from "Erfassung"
        row = next(m for m in new["months"] if m["month"] == chosen[-1])
        assert near(energy.figures(energy.reading_flows(row))["consumption"], row["total_consumption"])
    finally:
        con.execute("UPDATE monthly_values SET hut_yield = NULL")
        con.commit()
        con.close()
        layout(c)


def test_unreachable(c):
    layout(c)
    pin("2026-06-15T18:00:00")
    os.environ["PVMON_HA_URL"] = "http://127.0.0.1:9"
    try:
        for path in ("/api/day?day=today", "/api/day?day=tomorrow", "/api/history?range=month", "/api/history?range=all"):
            r = c.get(path)
            assert r.status_code == 502 and "nicht erreichbar" in r.json()["error"], path
        assert c.get("/api/state").status_code == 200  # the stored months stay available
    finally:
        os.environ["PVMON_HA_URL"] = f"http://127.0.0.1:{PORT}"


if __name__ == "__main__":
    fake_ha.start_in_thread(PORT)
    con = db.connect(os.environ["PVMON_DB"])
    fx.fill(con)
    con.close()
    client = TestClient(server.app)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(client)
            print("ok", name)
