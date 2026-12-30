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
    "hut_in_yield": False,
    "devices": [
        {"id": "grid", "kind": "grid", "name": "Grid", "energy_entity": "sensor.grid_import_energy", "energy_entity_2": "sensor.grid_export_energy"},
        {"id": "bat", "kind": "battery", "name": "Battery", "energy_entity": "sensor.battery_charge_energy", "energy_entity_2": "sensor.battery_discharge_energy", "soc_entity": "sensor.battery_soc"},
    ],
}
METERS = ["sensor.pv_total_energy", "sensor.grid_import_energy", "sensor.grid_export_energy", "sensor.battery_charge_energy", "sensor.battery_discharge_energy"]
PV, GRID, FEED, CHARGED, DISCHARGED = (fake_ha.DAILY_KWH[e] for e in METERS)
USE = PV + GRID - FEED + DISCHARGED - CHARGED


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
    # the hut's meter is never asked for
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
