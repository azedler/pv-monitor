"""HTTP API and static frontend. Runs behind Home Assistant ingress."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import calc, db, energy, ha, plant, publish

STATIC = Path(__file__).parent / "static"
INGRESS_PROXY = "172.30.32.2"
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DATE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
MODES = (calc.MODE_MONTHLY, calc.MODE_DAILY)
DEFAULT_MODE = calc.MODE_DAILY


class Invalid(ValueError):
    pass


def _today() -> str:
    """Today as YYYY-MM-DD; PVMON_TODAY pins it for tests."""
    return os.environ.get("PVMON_TODAY") or date.today().isoformat()


def _now(tz) -> datetime:
    """The current moment in ``tz``; PVMON_NOW pins it for tests."""
    pinned = os.environ.get("PVMON_NOW")
    return datetime.fromisoformat(pinned).astimezone(tz) if pinned else datetime.now(tz)


def db_path() -> str:
    return os.environ.get("PVMON_DB", "/data/pvmonitor.sqlite")


class IngressOnly(BaseHTTPMiddleware):
    """Inside the add-on only the supervisor's ingress proxy may connect."""

    async def dispatch(self, request, call_next):
        if os.environ.get("SUPERVISOR_TOKEN") and (
            request.client is None or request.client.host != INGRESS_PROXY
        ):
            return PlainTextResponse("Forbidden", status_code=403)
        return await call_next(request)


def _number(data, key, required=False):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise Invalid(f"„{key}“ fehlt")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(f"„{key}“ muss eine Zahl sein")
    return float(value)


def _date(data, key, required=False):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise Invalid(f"„{key}“ fehlt")
        return None
    if not isinstance(value, str) or not DATE.match(value):
        raise Invalid(f"„{key}“ muss ein Datum JJJJ-MM-TT sein")
    return value


def _text(data, key, required=False):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise Invalid(f"„{key}“ fehlt")
        return None
    if not isinstance(value, str):
        raise Invalid(f"„{key}“ muss Text sein")
    return value.strip()[:500]


def clean_investment(data):
    return {
        "date": _date(data, "date"),
        "quantity": _number(data, "quantity"),
        "label": _text(data, "label", required=True),
        "amount": _number(data, "amount", required=True),
        "category": _text(data, "category"),
    }


def _plant_kwp(con):
    try:
        return float(db.get_setting(con, "plant_kwp") or 0) or None
    except ValueError:
        return None


def clean_tariff(data, plant_kwp=None):
    kind = data.get("kind") or calc.GRID
    if kind not in (calc.GRID, calc.HEAT, calc.FEED_IN):
        raise Invalid("unbekannte Tarifart")
    valid_from = _date(data, "valid_from", required=True)
    rates = [_number(data, "rate_to_10"), _number(data, "rate_10_40")]
    staged = kind == calc.FEED_IN and None not in rates
    if rates != [None, None] and not staged:
        raise Invalid("die Staffelsätze gehören zur Einspeisung und brauchen beide Werte")
    # with both stage rates the price is computed from the plant's power
    price = _number(data, "energy_price", required=not staged)
    if staged:
        price = calc.feed_in_mix(rates[0], rates[1], plant_kwp)
    if price < 0:
        raise Invalid("der Arbeitspreis darf nicht negativ sein")
    return {
        "kind": kind,
        "valid_from": valid_from[:7] + "-01",
        "starts_on": _date(data, "starts_on"),
        "energy_price": price,
        "base_price_year": _number(data, "base_price_year"),
        "provider": _text(data, "provider"),
        "note": _text(data, "note"),
        "contract_end": _date(data, "contract_end"),
        "price_guarantee_until": _date(data, "price_guarantee_until"),
        "monthly_payment": _number(data, "monthly_payment"),
        "rate_to_10": rates[0],
        "rate_10_40": rates[1],
    }


def clean_month(data, stored=None):
    """A month's entry, checked. Fields the request does not contain keep the
    value that is ``stored``; only a field sent empty is cleared."""
    data = {**(stored or {}), **data}
    return {
        "reading_date": _date(data, "reading_date"),
        "grid_reading": _number(data, "grid_reading", required=True),
        "feed_reading": _number(data, "feed_reading", required=True),
        "heat_reading": _number(data, "heat_reading"),
        "pv_yield": _number(data, "pv_yield", required=True),
        "battery_charged": _number(data, "battery_charged"),
        "battery_discharged": _number(data, "battery_discharged"),
        "hut_yield": _number(data, "hut_yield"),
    }


def _tariffs(con):
    """Tariffs with the staged feed-in rate worked out, and the pricing mode."""
    tariffs = db.rows(con, "SELECT * FROM tariffs ORDER BY kind, valid_from")
    kwp = _plant_kwp(con)
    for t in tariffs:
        # a staged feed-in rate is a formula: it follows the plant's power
        t["computed"] = t["kind"] == calc.FEED_IN and t["rate_to_10"] is not None and t["rate_10_40"] is not None
        if t["computed"]:
            t["energy_price"] = calc.feed_in_mix(t["rate_to_10"], t["rate_10_40"], kwp)
    return tariffs, db.get_setting(con, "tariff_mode", DEFAULT_MODE)


def build_state(con, candidate=None):
    """Everything the frontend shows, freshly derived.

    ``candidate`` is an unsaved month laid over the stored ones, so an entry
    can be checked before it is written.
    """
    months = db.month_rows(con)
    if candidate is not None:
        months = [m for m in months if m["month"] != candidate["month"]] + [candidate]
    tariffs, mode = _tariffs(con)
    investments = db.rows(con, "SELECT * FROM investments ORDER BY date IS NULL, date, id")
    kwp = _plant_kwp(con)
    layout = load_layout(con)
    derived = calc.derive_months(months, tariffs, investments, mode, count_hut=plant.hut_extra(layout) is not None)
    summary = calc.summarize(derived, investments)
    storage = calc.storage_economics(derived, investments)
    targets = calc.targets_economics(derived, investments, storage, layout.get("hut_in_yield", True))
    targets["hut_meter"] = layout.get("hut_entity")
    last = derived[-1]["month"] if derived else None
    return {
        "settings": {"tariff_mode": mode, "plant_kwp": kwp, "eeg_date": db.get_setting(con, "eeg_date") or None},
        "investments": investments,
        "tariffs": tariffs,
        "meters": db.rows(con, "SELECT * FROM meters ORDER BY id"),
        "months": derived,
        "summary": summary,
        "next_month": calc.month_add(last, 1) if last else calc.month_add(calc.today_month(), -1),
        "forecast": calc.forecast_billing(derived, tariffs, _today()),
        "periods": calc.periods(derived),
        "storage": storage,
        "targets": targets,
        "investment_categories": calc.investment_categories(investments),
        "checks": calc.check_month(derived, summary["last_month"]) if summary["last_month"] else [],
    }


def _json_error(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


def endpoint(fn):
    """Open a connection, run ``fn(con, request, body)``, return the fresh state."""

    async def handler(request):
        body = None
        if request.method in ("POST", "PUT"):
            try:
                body = await request.json()
            except ValueError:
                return _json_error("ungültiges JSON")
            if not isinstance(body, dict):
                return _json_error("ein JSON-Objekt wird erwartet")
        with closing(db.connect(db_path())) as con:
            try:
                result = fn(con, request, body)
            except Invalid as exc:
                return _json_error(str(exc))
            except LookupError:
                return _json_error("nicht gefunden", 404)
            con.commit()
            return JSONResponse(result if result is not None else build_state(con))

    return handler


def get_state(con, request, body):
    return build_state(con)


def create_investment(con, request, body):
    db.insert(con, "investments", db.INVESTMENT_FIELDS, clean_investment(body))


def update_investment(con, request, body):
    if not db.update(
        con, "investments", db.INVESTMENT_FIELDS, request.path_params["id"], clean_investment(body)
    ):
        raise LookupError


def set_investment_category(con, request, body):
    """Change only the category of one post (the list's inline field)."""
    if "category" not in body:
        raise Invalid("„category“ fehlt")
    data = {"category": _text(body, "category")}
    if not db.update(con, "investments", ("category",), request.path_params["id"], data):
        raise LookupError


def create_tariff(con, request, body):
    db.insert(con, "tariffs", db.TARIFF_FIELDS, clean_tariff(body, _plant_kwp(con)))


def update_tariff(con, request, body):
    if not db.update(con, "tariffs", db.TARIFF_FIELDS, request.path_params["id"], clean_tariff(body, _plant_kwp(con))):
        raise LookupError


def delete_row(table):
    def fn(con, request, body):
        cur = con.execute(f"DELETE FROM {table} WHERE id = ?", (request.path_params["id"],))
        if cur.rowcount == 0:
            raise LookupError

    return fn


def _month_param(request):
    month = request.path_params["month"]
    if not MONTH.match(month):
        raise Invalid("Monat muss JJJJ-MM sein")
    return month


def _stored_month(con, month):
    return next((m for m in db.month_rows(con) if m["month"] == month), None)


def save_month(con, request, body):
    month = _month_param(request)
    entry = clean_month(body, _stored_month(con, month))
    db.save_month(con, month, {k: v for k, v in entry.items() if k in body})


def check_month(con, request, body):
    """Plausibility of an entry that is not saved yet."""
    month = _month_param(request)
    candidate = dict(clean_month(body, _stored_month(con, month)), month=month)
    state = build_state(con, candidate)
    row = next(m for m in state["months"] if m["month"] == month)
    con.rollback()
    return {"month": row, "checks": calc.check_month(state["months"], month)}


def delete_month(con, request, body):
    db.delete_month(con, _month_param(request))


def save_settings(con, request, body):
    if "tariff_mode" in body:
        if body["tariff_mode"] not in MODES:
            raise Invalid("unbekannter Tarifmodus")
        db.set_setting(con, "tariff_mode", body["tariff_mode"])
    if "plant_kwp" in body:
        kwp = _number(body, "plant_kwp")
        if kwp is not None and not 0 < kwp <= 1000:
            raise Invalid("die Anlagenleistung muss zwischen 0 und 1000 kWp liegen")
        db.set_setting(con, "plant_kwp", "" if kwp is None else repr(kwp))
    if "eeg_date" in body:
        db.set_setting(con, "eeg_date", _date(body, "eeg_date") or "")
    if not {"tariff_mode", "plant_kwp", "eeg_date"} & set(body):
        raise Invalid("keine Einstellung übergeben")


def compare_tariff(con, request, body):
    price = _number(body, "energy_price", required=True)
    base = _number(body, "base_price_year", required=True)
    state = build_state(con)
    result = calc.compare_tariff(state["months"], price, base)
    current = [t for t in state["tariffs"] if t["kind"] == calc.GRID]
    upcoming = (state["forecast"] or {}).get("next")
    if upcoming:
        # the same expected draw, priced with the tariff that is being considered
        cost = upcoming["year_kwh"] * price + base  # a full year from the switch
        result["next_period"] = {
            "start": upcoming["start"],
            "kwh": upcoming["year_kwh"],
            "cost": cost,
            "recommended_payment": cost / 12,
        }
    result["break_even_kwh"] = None
    if current and current[-1].get("base_price_year") is not None:
        result["break_even_kwh"] = calc.tariff_break_even_kwh(
            current[-1]["energy_price"], current[-1]["base_price_year"], price, base
        )
        result["current"] = current[-1]
    return result


def load_layout(con):
    raw = db.get_setting(con, "plant_layout")
    if not raw:
        return dict(plant.EMPTY)
    try:
        return plant.validate_layout(json.loads(raw))
    except (ValueError, plant.Invalid):
        return dict(plant.EMPTY)


def _layout():
    with closing(db.connect(db_path())) as con:
        return load_layout(con)


async def get_layout(request):
    return JSONResponse({"layout": _layout(), "ha": ha.available()})


async def put_layout(request):
    try:
        layout = plant.validate_layout(await request.json())
    except ValueError as exc:  # plant.Invalid and malformed JSON
        return _json_error(str(exc) if isinstance(exc, plant.Invalid) else "ungültiges JSON")
    with closing(db.connect(db_path())) as con:
        db.set_setting(con, "plant_layout", json.dumps(layout))
        con.commit()
    if ha.available():
        _background(publish.publish_state(layout))  # the roof card follows at once
    return JSONResponse({"layout": layout, "ha": ha.available()})


_tasks = set()


def _background(coro):
    async def guarded():
        try:
            await coro
        except (ha.HaError, ValueError) as exc:
            logging.getLogger("pvmonitor.publish").warning("%s nicht gesetzt: %s", publish.ENTITY_ID, exc)

    task = asyncio.create_task(guarded())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def ha_endpoint(fn):
    """Run ``fn(request)`` and turn Home Assistant failures into a 502."""

    async def handler(request):
        try:
            return JSONResponse(await fn(request))
        except ha.HaError as exc:
            return _json_error(str(exc), 502)
        except plant.Invalid as exc:
            return _json_error(str(exc))

    return handler


async def plant_entities(request):
    """The sensors to pick from, and a suggestion for the forecast's course."""
    tz = plant.zone(await ha.time_zone())
    found = await ha.entities(lambda attrs: {"curve": energy.curve_day(attrs, tz)})
    today = _now(tz).date()
    days = dict(zip(plant.CURVE_KEYS, (today.isoformat(), (today + timedelta(days=1)).isoformat())))
    suggestion = {key: next((e["entity_id"] for e in found if e["curve"] == day), None) for key, day in days.items()}
    return {"entities": [{k: v for k, v in e.items() if k != "curve"} for e in found], "suggestion": suggestion}


async def plant_live(request):
    layout = _layout()
    values = await ha.states(plant.entities(layout, plant.LIVE))
    # An inverter asleep at night reports "unavailable". After sunset that is
    # 0 W; by day a missing value stays missing, because then it is a fault.
    night = any(values.get(s["power_entity"]) is None for s in layout["strings"] if s["power_entity"]) and await ha.sun_is_down()
    if night:
        for s in layout["strings"]:
            if s["power_entity"] and values.get(s["power_entity"]) is None:
                values[s["power_entity"]] = 0.0
    result = plant.compose(layout, values, plant.LIVE)
    result["night"] = night
    today, tomorrow = (layout.get(key) for key in plant.FORECAST_KEYS)
    if today or tomorrow:
        result["forecast"] = {
            "today": values.get(today) if today else None,
            "tomorrow": values.get(tomorrow) if tomorrow else None,
            "so_far": await _yield_today(layout),
        }
    return result


_yield_cache = {}  # sources -> (monotonic time, kWh); the page polls every few seconds


async def _yield_today(layout):
    """Energy produced since local midnight, from the 5-minute statistics."""
    sources = tuple(plant.month_sources(layout)["pv_yield"])
    if not sources:
        return None
    hut = plant.hut_extra(layout)
    cached = _yield_cache.get((sources, hut))
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    tz = await ha.time_zone()
    now = _now(plant.zone(tz))
    start, _ = plant.period_range("day", now.strftime("%Y-%m-%d"), tz)
    rows = await ha.statistics({*sources, *([hut] if hut else [])}, start.isoformat(), now.isoformat(), "5minute")
    hut_kwh = plant._sum(ha.row_energy_kwh(r) for r in rows.pop(hut, [])) if hut and hut not in sources else None
    parts = [ha.row_energy_kwh(r) for e in sources for r in rows.get(e, [])]
    parts = [p for p in parts if p is not None]
    if not rows:
        value = 0.0  # early in the day there is no row yet: nothing produced, not unknown
    elif all(rows.get(e) for e in sources):
        value = round(calc.generation(sum(parts), hut_kwh), 2)
    else:
        value = None  # one source is missing: no figure rather than one that is too small
    _yield_cache[(sources, hut)] = (time.monotonic(), value)
    return value


async def plant_history(request):
    """Energy per element for a day, month or year from the long-term statistics."""
    period = request.query_params.get("period", "day")
    day = request.query_params.get("date", "")
    layout = _layout()
    start, end = plant.period_range(period, day, await ha.time_zone())
    ids = plant.entities(layout, plant.ENERGY)
    rows = await ha.energy_statistics(ids, start.isoformat(), end.isoformat(), plant.PERIODS[period])
    values, buckets = {}, {}
    for entity, entity_rows in rows.items():
        total = None
        for row in entity_rows:
            energy = ha.row_energy_kwh(row)
            if energy is None:
                continue
            total = (total or 0.0) + energy
            if entity == plant.hut_extra(layout):
                continue  # its meter only counts in the total, not in the strings' steps
            buckets.setdefault(row["start"], {})[entity] = energy
        values[entity] = total
    result = plant.compose(layout, values, plant.ENERGY)
    result.update(period=period, start=start.isoformat(), end=end.isoformat())
    # the same picture per statistics bucket, for the time slider and the curves
    result["steps"] = [
        {
            "start": start_ms,
            "strings": {
                s["id"]: s["value"]
                for s in plant.compose(layout, buckets[start_ms], plant.ENERGY)["strings"]
            },
        }
        for start_ms in sorted(buckets)
    ]
    return result


# ------------------------------------------------------------ Heute, Historie

DAYS = {"yesterday": -1, "today": 0, "tomorrow": 1}


async def day_page(request):
    """Curve, sums and forecast of yesterday, today or tomorrow."""
    which = request.query_params.get("day", "today")
    if which not in DAYS:
        raise plant.Invalid("Tag muss yesterday, today oder tomorrow sein")
    with closing(db.connect(db_path())) as con:
        layout = load_layout(con)
        tariffs, mode = _tariffs(con)
    tz_name = await ha.time_zone()
    now = _now(plant.zone(tz_name))
    day = (now.date() + timedelta(days=DAYS[which])).isoformat()
    start, end = plant.period_range("day", day, tz_name)
    result = {
        "day": which, "date": day, "tz": tz_name, "start": energy._ms(start), "end": energy._ms(end),
        "now": energy._ms(now), "ticks": energy.day_ticks(start, end), "configured": bool(plant.month_sources(layout)["pv_yield"]),
    }
    if which != "yesterday":
        entity = layout.get(plant.CURVE_KEYS[DAYS[which]])
        if entity:
            result["forecast"] = energy.forecast(await ha.get_state(entity), start, end, now if which == "today" else None)
        else:
            result["forecast"] = {"hint": "Für die Prognose ist noch keine Quelle gewählt. Unter Einrichtung, Abschnitt „Ertrag und Prognose“, „Vorschlag übernehmen“ antippen und speichern."}
    if which == "tomorrow":
        result["today_pv"] = await _yield_today(layout)
        return result
    parts = energy.sources(layout)
    ids = energy.entity_ids(parts)
    soc = (energy._device(layout, "battery") or {}).get("soc_entity")
    until = min(end, now)
    hut = plant.hut_extra(layout)
    wanted = ids | {e for e in (soc, hut) if e}
    rows = await ha.statistics(wanted, start.isoformat(), until.isoformat(), "5minute")
    result["step"] = "5minute"
    if which == "yesterday" and not any(rows.get(e) for e in ids):
        # five-minute values are kept for about ten days, hourly ones for good
        rows = await ha.statistics(wanted, start.isoformat(), until.isoformat(), "hour")
        result["step"] = "hour"
    view = energy.day_view(layout, {e: rows.get(e, []) for e in ids}, rows.get(soc, []) if soc else [], rows.get(hut, []) if hut else [])
    flows = view.pop("flows")
    prices = [calc.day_price(tariffs, kind, day, mode) for kind in (calc.GRID, calc.FEED_IN)]
    result.update(view, sums=energy.figures(flows), saving=energy.money([(flows, *prices)]))
    result["battery_expected"] = energy._device(layout, "battery") is not None
    return result


_since_cache = {}  # sources -> (monotonic time, first complete day or None, missing parts)
PART_NAMES = {"pv": "Erzeugung", "grid": "Netzbezug", "feed": "Einspeisung", "charged": "Akku laden", "discharged": "Akku entladen"}


async def _ha_since(layout, tz_name, now):
    """The first day for which Home Assistant has every meter from 0 o'clock on."""
    parts = energy.sources(layout, meters_only=True)
    key = json.dumps(parts, sort_keys=True)
    cached = _since_cache.get(key)
    if cached and time.monotonic() - cached[0] < 3600:
        return cached[1:]
    tz = plant.zone(tz_name)
    ids = energy.entity_ids(parts)
    months = await ha.statistics(ids, datetime(2000, 1, 1, tzinfo=tz).isoformat(), now.isoformat(), "month")
    missing = [PART_NAMES[p] for p, group in parts.items() if not group or any(not months.get(e) for e in group)]
    first = None
    if not missing:
        latest = max(min(r["start"] for r in months[e]) for e in ids)
        begin = datetime.fromtimestamp(latest / 1000, tz)
        days = await ha.statistics(ids, begin.isoformat(), min(now, begin + timedelta(days=32)).isoformat(), "day")
        latest = max(min((r["start"] for r in days.get(e, [])), default=latest) for e in ids)
        begin = datetime.fromtimestamp(latest / 1000, tz)
        begin, end = plant.period_range("day", begin.strftime("%Y-%m-%d"), tz_name)
        hours = await ha.statistics(ids, begin.isoformat(), min(now, end).isoformat(), "hour")
        whole = all(hours.get(e) and hours[e][0]["start"] == energy._ms(begin) for e in ids)
        first = (begin if whole else end).date()
    _since_cache[key] = (time.monotonic(), first, missing)
    return first, missing


async def history_page(request):
    """Bars and sums for seven days, a month, a year or everything."""
    kind = request.query_params.get("range", "month")
    if kind not in energy.RANGES:
        raise plant.Invalid("Zeitraum muss week, month, year oder all sein")
    with closing(db.connect(db_path())) as con:
        state = build_state(con)
        layout = load_layout(con)
    tariffs, mode = state["tariffs"], state["settings"]["tariff_mode"]
    tz_name = await ha.time_zone()
    tz = plant.zone(tz_name)
    now = _now(tz)
    today = now.date()
    asked = request.query_params.get("at") or today.isoformat()
    try:
        at = min(datetime.strptime(asked, "%Y-%m-%d").date(), today)
    except ValueError:
        raise plant.Invalid("Datum muss JJJJ-MM-TT sein") from None
    since, missing = await _ha_since(layout, tz_name, now)
    ids = energy.entity_ids(energy.sources(layout, meters_only=True))
    # the hut is asked for as well, but never decides where the values begin
    ids |= {e for e in [plant.hut_extra(layout)] if e}
    readings = {m["month"]: m for m in state["months"] if not m["baseline"]}
    # from the first month Home Assistant has completely, its statistics count
    ha_month = None
    if since:
        ha_month = since.strftime("%Y-%m") if since.day == 1 else calc.month_add(since.strftime("%Y-%m"), 1)
        if ha_month > today.strftime("%Y-%m"):
            ha_month = None
    result = {"range": kind, "today": today.isoformat(), "tz": tz_name, "asof": energy._ms(now), "missing_meters": missing, "ha_from": ha_month, "prev": None, "next": None}

    async def fetch(first, last, period):
        begin = datetime(first.year, first.month, first.day, tzinfo=tz)
        until = min(datetime(last.year, last.month, last.day, tzinfo=tz), now)
        if begin >= until:
            return {}
        return energy.by_date(await ha.energy_statistics(ids, begin.isoformat(), until.isoformat(), period), tz)

    items, priced = [], []
    if kind in ("week", "month"):
        result["unit"] = "day"
        first_day = since if kind == "week" else (date.fromisoformat(ha_month + "-01") if ha_month else None)
        if first_day is None:
            return {**result, "items": []}
        at = max(at, first_day)
        first, last = energy.window(kind, at, today)
        found = await fetch(max(first, since), last, "day")
        for n in range((last - first).days):
            day = (first + timedelta(days=n)).isoformat()
            flows = energy.complete_flows(layout, found.get(day, {}))
            items.append({"date": day, "source": "ha" if flows else None, "flows": flows, "future": day > today.isoformat()})
            if flows:
                priced.append((flows, *(calc.day_price(tariffs, k, day, mode) for k in (calc.GRID, calc.FEED_IN))))
        if first > first_day:
            result["prev"] = (first - timedelta(days=1)).isoformat()
    else:
        result["unit"] = "month"
        known = [m for m in (min(readings, default=None), ha_month) if m]
        if not known:
            return {**result, "items": []}
        this_month = today.strftime("%Y-%m")
        first_month, last_month = min(known), max([this_month if ha_month else "", *readings])
        if kind == "year":
            at = max(at, date.fromisoformat(first_month + "-01"))
            first, last = energy.window("year", at, today)
            months = energy.month_list(f"{at.year}-01", f"{at.year}-12")
            if f"{at.year}-01" > first_month:
                result["prev"] = f"{at.year - 1}-12-31"
        else:
            months = energy.month_list(first_month, last_month)
            first = date.fromisoformat(first_month + "-01")
            last = date.fromisoformat(calc.month_add(last_month, 1) + "-01")
        found = await fetch(max(first, date.fromisoformat(ha_month + "-01")), last, "month") if ha_month else {}
        for month in months:
            flows, source = None, None
            if ha_month and month >= ha_month:
                flows = energy.complete_flows(layout, found.get(month + "-01", {}))
                source = "ha" if flows else None
            if flows is None and month in readings:
                flows, source = energy.reading_flows(readings[month]), "readings"
            outside = month > last_month or month < first_month
            items.append({"date": month + "-01", "source": source, "flows": flows, "future": outside})
            if flows:
                priced.append((flows, *(calc.tariff_value(tariffs, k, "energy_price", month, mode) for k in (calc.GRID, calc.FEED_IN))))
    if last <= today:
        result["next"] = min(today, last + timedelta(days=6) if kind == "week" else last).isoformat()
    have = [i for i in items if i["flows"]]
    result.update(
        start=first.isoformat(), end=(last - timedelta(days=1)).isoformat(), running=last > today,
        sums=energy.figures(energy.add_up([i["flows"] for i in have])) if have else None,
        saving=energy.money(priced),
        gaps=[i["date"] for i in items if not i["flows"] and not i["future"]],
        readings_until=max((i["date"][:7] for i in have if i["source"] == "readings"), default=None),
        items=[{"date": i["date"], "source": i["source"], "future": i["future"], **(energy.figures(i["flows"]) if i["flows"] else {})} for i in items],
    )
    return result


async def month_suggest(request):
    """PV yield and battery throughput of a month from the long-term statistics."""
    month = request.path_params["month"]
    if not MONTH.match(month):
        raise plant.Invalid("Monat muss JJJJ-MM sein")
    sources = plant.month_sources(_layout())
    ids = {e for entities in sources.values() for e in entities}
    values = dict.fromkeys(sources)
    if not ids:
        return {"month": month, "values": values, "complete": False}
    start, end = plant.period_range("month", f"{month}-01", await ha.time_zone())
    rows = await ha.energy_statistics(ids, start.isoformat(), end.isoformat(), "day")
    for key, entities in sources.items():
        parts = [ha.row_energy_kwh(r) for e in entities for r in rows.get(e, [])]
        parts = [p for p in parts if p is not None]
        # every source must have delivered, or the sum would silently be too small
        if entities and parts and all(rows.get(e) for e in entities):
            values[key] = round(sum(parts), 1)
    return {"month": month, "values": values, "complete": end.isoformat() <= datetime.now(start.tzinfo).isoformat()}


async def hut_fill(request):
    """Take the hut's monthly yield from its meter's statistics (Doc 142 §12.8).

    Only months that are captured and have no hut value yet are filled; a
    value typed by hand is never overwritten. The meter's change per month
    also holds energy it counted while its connection was down.
    """
    layout = _layout()
    entity = layout.get("hut_entity")
    if not entity:
        raise plant.Invalid("In der Einrichtung ist kein Zähler für die Hundehütte gewählt")
    with closing(db.connect(db_path())) as con:
        # the first month only anchors the meter readings and has no yield of its own
        months = [m["month"] for m in db.month_rows(con)[1:] if m.get("hut_yield") is None]
    if not months:
        return {"written": [], "missing": []}
    tz = await ha.time_zone()
    start, _ = plant.period_range("month", f"{months[0]}-01", tz)
    _, end = plant.period_range("month", f"{months[-1]}-01", tz)
    rows = (await ha.energy_statistics([entity], start.isoformat(), end.isoformat(), "month")).get(entity, [])
    zone = plant.zone(tz)
    values = {}
    for row in rows:
        energy = ha.row_energy_kwh(row)
        # the bucket's middle names its month even if a boundary is off by an hour (summer time)
        month = datetime.fromtimestamp((row["start"] + row["end"]) / 2000, zone).strftime("%Y-%m")
        if energy is not None and month in months:
            values[month] = round(energy, 1)
    with closing(db.connect(db_path())) as con:
        written = db.fill_hut_yields(con, values)
        con.commit()
    return {"written": written, "missing": [m for m in months if m not in values]}


# ------------------------------------------------------------------ page

# Script and style references in index.html; each gets ?v=<asset version>.
ASSET_REF = re.compile(r'(<(?:script|link)\b[^>]*\b(?:src|href)=")([\w.-]+\.(?:js|css))(")')


def asset_version() -> str:
    """The add-on version; without one (development) a hash of the files."""
    v = publish.version()
    if v != "dev":
        return v
    digest = hashlib.sha1()
    for path in sorted(STATIC.glob("*.js")) + sorted(STATIC.glob("*.css")):
        digest.update(path.read_bytes())
    return "dev-" + digest.hexdigest()[:8]


def index_html() -> str:
    v = asset_version()
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    return ASSET_REF.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={v}{m.group(3)}", page)


async def index(request):
    # After an update the browser must ask again for the page, which then
    # names the new script and style addresses (no mixed old/new state).
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})


routes = [
    Route("/", index),
    Route("/index.html", index),
    Route("/api/months/{month}/suggest", ha_endpoint(month_suggest)),
    Route("/api/plant/layout", get_layout),
    Route("/api/plant/layout", put_layout, methods=["PUT"]),
    Route("/api/plant/entities", ha_endpoint(plant_entities)),
    Route("/api/plant/live", ha_endpoint(plant_live)),
    Route("/api/plant/history", ha_endpoint(plant_history)),
    Route("/api/day", ha_endpoint(day_page)),
    Route("/api/history", ha_endpoint(history_page)),
    Route("/api/state", endpoint(get_state)),
    Route("/api/investments", endpoint(create_investment), methods=["POST"]),
    Route("/api/investments/{id:int}", endpoint(update_investment), methods=["PUT"]),
    Route("/api/investments/{id:int}", endpoint(delete_row("investments")), methods=["DELETE"]),
    Route("/api/investments/{id:int}/category", endpoint(set_investment_category), methods=["PUT"]),
    Route("/api/tariffs", endpoint(create_tariff), methods=["POST"]),
    Route("/api/tariffs/{id:int}", endpoint(update_tariff), methods=["PUT"]),
    Route("/api/tariffs/{id:int}", endpoint(delete_row("tariffs")), methods=["DELETE"]),
    Route("/api/tariffs/compare", endpoint(compare_tariff), methods=["POST"]),
    Route("/api/months/{month}", endpoint(save_month), methods=["PUT"]),
    Route("/api/months/{month}", endpoint(delete_month), methods=["DELETE"]),
    Route("/api/months/{month}/check", endpoint(check_month), methods=["POST"]),
    Route("/api/settings", endpoint(save_settings), methods=["PUT"]),
    Route("/api/hut/fill", ha_endpoint(hut_fill), methods=["POST"]),
    Mount("/", StaticFiles(directory=STATIC, html=True)),
]

@contextlib.asynccontextmanager
async def lifespan(app):
    """Keep the roof card, its resource and sensor.pv_monitor_anlage in place."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = asyncio.Event()
    keeper = None
    if os.environ.get("PVMON_PUBLISH", "1") != "0":
        keeper = asyncio.create_task(publish.keep(_layout, stop))
    yield
    stop.set()
    if keeper:
        await keeper


app = Starlette(routes=routes, middleware=[Middleware(IngressOnly)], lifespan=lifespan)
