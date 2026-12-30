"""Energy balance of a day, week, month or year: the pages "Heute" and "Historie".

Pure functions over statistics rows; the server fetches the rows. One rule
holds everywhere (Doc 164 §8.1):

    consumption = PV + grid draw - feed-in + battery discharge - battery charge

A quantity that is not known stays None and is never shown as 0.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import calc, ha, plant

PARTS = ("pv", "grid", "feed", "charged", "discharged")
RANGES = ("week", "month", "year", "all")
SUN_ATTRIBUTE = "detailedForecast"


def _device(layout, kind):
    return next((d for d in layout["devices"] if d["kind"] == kind), None)


def sources(layout, meters_only=False):
    """part -> entity ids. Without a battery its two parts are missing.

    ``meters_only`` leaves out power sensors for grid and battery: over a whole
    day or month a signed power sensor cannot be split into its two directions.
    """
    out = {"pv": plant.month_sources(layout)["pv_yield"]}
    keys = [("energy_entity",), ("energy_entity_2",)] if meters_only else plant._keys(plant.ENERGY)
    for kind, parts in (("grid", ("grid", "feed")), ("battery", ("charged", "discharged"))):
        dev = _device(layout, kind)
        if dev is None:
            if kind == "grid":
                out.update(grid=[], feed=[])
            continue
        for part, key in zip(parts, keys):
            entity = plant._pick(dev, key)
            out[part] = [entity] if entity else []
        # one signed power sensor serves both directions
        if not meters_only and not out[parts[1]] and dev.get("power_entity") and not dev.get("energy_entity"):
            out[parts[1]] = list(out[parts[0]])
    return out


def entity_ids(parts):
    return {e for ids in parts.values() for e in ids}


def split(layout, values):
    """The five flows of one bucket from ``values`` (entity -> kWh)."""
    pv = plant._sum(values.get(e) for e in plant.month_sources(layout)["pv_yield"])
    grid = feed = None
    charged = discharged = 0.0
    if _device(layout, "grid"):
        grid, feed = plant._two_way(_device(layout, "grid"), values, plant.ENERGY)
    if _device(layout, "battery"):
        charged, discharged = plant._two_way(_device(layout, "battery"), values, plant.ENERGY)
    return {"pv": pv, "grid": grid, "feed": feed, "charged": charged, "discharged": discharged}


def add_up(flows):
    """Sum of several buckets; a part no bucket knows stays None."""
    return {part: plant._sum(f[part] for f in flows) for part in PARTS}


def buckets(rows):
    """start (ms) -> (end, {entity: kWh})"""
    out = {}
    for entity, entity_rows in rows.items():
        for row in entity_rows:
            value = ha.row_energy_kwh(row)
            if value is not None:
                out.setdefault(row["start"], (row["end"], {}))[1][entity] = value
    return out


def _known(layout, rows, flows):
    """Drop a sum to which one of its sources did not contribute at all."""
    parts = sources(layout)
    for part, ids in parts.items():
        if not ids or any(not rows.get(e) for e in ids):
            flows[part] = None
    return flows


def money(items):
    """Saving over ``items`` = (flows, grid price, feed-in rate).

    Own electricity counts at the price of its time, plus the feed-in revenue.
    None when a price or a quantity is missing.
    """
    own_eur = feed_eur = 0.0
    prices, rates = set(), set()
    for flows, price, rate in items:
        b = calc.energy_balance(**flows)
        if b["own_raw"] is None or flows["feed"] is None:
            return None
        if price is None or (rate is None and flows["feed"] > 0):
            return {"eur": None, "price": None, "rate": None}
        own_eur += price * b["own_raw"]
        prices.add(price)
        if rate is not None:
            feed_eur += rate * flows["feed"]
            rates.add(rate)
    if not prices:
        return None
    return {
        "eur": max(own_eur, 0.0) + feed_eur,
        "price": [min(prices), max(prices)],
        "rate": [min(rates), max(rates)] if rates else None,
    }


def figures(flows):
    """What the cards show for one period."""
    balance = calc.energy_balance(**flows)
    balance.pop("own_raw")
    return {**flows, **balance}


# -------------------------------------------------------------------- Heute


def day_ticks(start, end):
    """Local 0, 6, 12, 18 and 24 o'clock; right on days with 23 or 25 hours."""
    out = [[_ms(start.replace(hour=h)), h] for h in (0, 6, 12, 18)]
    return out + [[_ms(end), 24]]


def _ms(moment):
    return int(moment.timestamp() * 1000)


def day_view(layout, rows, soc_rows):
    """Curve in kW, sums in kWh and the battery's state of charge."""
    found = buckets(rows)
    curve, flows = [], []
    for start in sorted(found):
        end, values = found[start]
        part = split(layout, values)
        flows.append(part)
        hours = (end - start) / 3_600_000
        use = calc.energy_balance(**part)["consumption"]
        curve.append([start, end, None if part["pv"] is None else max(part["pv"], 0.0) / hours, None if use is None else use / hours])
    sums = _known(layout, rows, add_up(flows)) if flows else dict.fromkeys(PARTS)
    soc = [[r["start"], r["end"], r["mean"]] for r in soc_rows if r.get("mean") is not None]
    return {
        "curve": curve,
        "asof": curve[-1][1] if curve else None,
        "flows": sums,
        "battery": {"curve": soc, "now": soc[-1][2], "max": max(s[2] for s in soc)} if soc else None,
    }


def forecast(state, start, end, now=None):
    """Solcast's half hours of one day, or a plain sentence why there are none."""
    if state is None:
        return {"hint": "Die gewählte Prognosequelle gibt es in Home Assistant nicht. Unter Einrichtung lässt sie sich neu wählen."}
    raw = (state.get("attributes") or {}).get(SUN_ATTRIBUTE)
    if not isinstance(raw, list):
        return {"hint": "Die gewählte Prognosequelle liefert keinen Verlauf über den Tag."}
    slots = []
    for item in raw:
        try:
            begin = datetime.fromisoformat(str(item["period_start"]))
            kw = float(item["pv_estimate"])
        except (KeyError, TypeError, ValueError):
            continue
        if begin.tzinfo is None:
            begin = begin.replace(tzinfo=start.tzinfo)
        slots.append((begin, kw))
    slots.sort(key=lambda s: s[0])
    points, total = [], 0.0
    for i, (begin, kw) in enumerate(slots):
        if not start <= begin < end:
            continue
        gap = slots[i + 1][0] - begin if i + 1 < len(slots) else timedelta(minutes=30)
        gap = min(gap, timedelta(hours=1))
        middle = begin + gap / 2
        total += kw * gap.total_seconds() / 3600
        if now is None or middle > now:
            points.append([_ms(middle), kw])
    if not total and not points:
        return {"hint": "Die Prognosequelle hat für diesen Tag noch keine Werte."}
    return {"points": points, "total": total}


def curve_day(state_attributes, tz):
    """The local date a forecast sensor's half hours belong to, or None."""
    raw = state_attributes.get(SUN_ATTRIBUTE)
    if not isinstance(raw, list) or not raw:
        return None
    try:
        moment = datetime.fromisoformat(str(raw[len(raw) // 2]["period_start"]))
        float(raw[len(raw) // 2]["pv_estimate"])
    except (KeyError, TypeError, ValueError):
        return None
    return (moment if moment.tzinfo is None else moment.astimezone(tz)).date().isoformat()


# ------------------------------------------------------------------ Historie


def window(kind, day, today):
    """(first day, day after the last) of the range that contains ``day``.

    A week is the seven days that end on ``day``.
    """
    if kind == "week":
        return day - timedelta(days=6), day + timedelta(days=1)
    if kind == "month":
        first = day.replace(day=1)
        return first, (first + timedelta(days=32)).replace(day=1)
    if kind == "year":
        return day.replace(month=1, day=1), day.replace(year=day.year + 1, month=1, day=1)
    raise plant.Invalid("Zeitraum muss week, month, year oder all sein")


def month_list(first, last):
    out = [first]
    while out[-1] < last:
        out.append(calc.month_add(out[-1], 1))
    return out


def by_date(rows, zone):
    """local date of a bucket's start -> {entity: kWh}"""
    return {datetime.fromtimestamp(start / 1000, zone).strftime("%Y-%m-%d"): values for start, (_, values) in buckets(rows).items()}


def complete_flows(layout, values):
    """Flows of one bucket, or None when a source is missing in it."""
    parts = sources(layout, meters_only=True)
    if any(not ids or any(values.get(e) is None for e in ids) for ids in parts.values()):
        return None
    return split(layout, values)


def reading_flows(row):
    """The same five flows from a month in "Erfassung"; no battery counts as 0."""
    return {
        "pv": row["pv_yield"],
        "grid": row["grid_kwh"] + row["heat_kwh"],
        "feed": row["feed_kwh"],
        "charged": row["battery_charged"] or 0.0,
        "discharged": row["battery_discharged"] or 0.0,
    }
