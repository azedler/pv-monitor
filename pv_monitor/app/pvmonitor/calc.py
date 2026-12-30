"""Pure calculation core.

Everything in here is derived, never stored: it can be recomputed at any time
from readings, monthly values, tariffs and investments.

Months are ``"YYYY-MM"`` strings, dates are ``"YYYY-MM-DD"`` strings.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

GRID = "grid"
HEAT = "heat"
FEED_IN = "feed_in"

MODE_MONTHLY = "monthly"
MODE_DAILY = "daily"


def month_add(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    idx = y * 12 + (m - 1) + n
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def billed_month(reading_date: str) -> str:
    """A reading taken in month N settles month N-1."""
    return month_add(reading_date[:7], -1)


def _month_days(month: str) -> list[str]:
    y, m = int(month[:4]), int(month[5:7])
    return [f"{month}-{d:02d}" for d in range(1, calendar.monthrange(y, m)[1] + 1)]


def _latest(tariffs, kind, field, day, start_key):
    best = None
    for t in tariffs:
        if t["kind"] != kind or t.get(field) is None:
            continue
        start = start_key(t)
        if start <= day and (best is None or start >= start_key(best)):
            best = t
    return None if best is None else best[field]


def tariff_value(tariffs, kind: str, field: str, month: str, mode: str):
    """Value of ``field`` (energy_price or base_price_year) valid in ``month``.

    monthly: the latest tariff whose billing month has begun. daily: weighted by the days each tariff was really in force, using
    ``starts_on`` where the real contract date is known.
    """
    if mode != MODE_DAILY:
        return _latest(tariffs, kind, field, f"{month}-01", lambda t: t["valid_from"])
    values = [
        _latest(tariffs, kind, field, day, lambda t: t.get("starts_on") or t["valid_from"])
        for day in _month_days(month)
    ]
    known = [v for v in values if v is not None]
    if not known:
        return None
    return sum(known) / len(known)


def day_price(tariffs, kind: str, day: str, mode: str):
    """Energy price or feed-in rate in force on one day."""
    if mode != MODE_DAILY:
        return tariff_value(tariffs, kind, "energy_price", day[:7], mode)
    return _latest(tariffs, kind, "energy_price", day, lambda t: t.get("starts_on") or t["valid_from"])


def generation(pv, hut):
    """The one rule for the total yield (Doc 164 §15): meter plus dog house.

    ``hut`` is the hut's yield where the meter does not contain it. A missing
    hut value counts as nothing and never makes a period unknown; without the
    meter's own value there is no total.
    """
    return None if pv is None else pv + (hut or 0.0)


def energy_balance(pv, grid, feed, charged=0.0, discharged=0.0):
    """Consumption and shares of any period (Doc 164 §8.1).

    ``own_share`` is the part of the consumption that did not come from the
    grid. Battery losses count: electricity from the battery is counted when it
    is discharged. Negative intermediate values become 0; ``own_raw`` keeps the
    sign, for sums over several periods. What is not known stays None.
    """
    out = dict.fromkeys(("consumption", "own", "own_raw", "own_share", "used", "used_share"))
    if pv is not None and feed is not None:
        out["used"] = max(pv - feed, 0.0)
        out["used_share"] = out["used"] / pv if pv > 0 else None
        if None not in (grid, charged, discharged):
            raw = pv - feed + discharged - charged
            out["own_raw"] = raw
            out["consumption"] = max(raw + grid, 0.0)
            out["own"] = max(raw, 0.0)
            if out["consumption"] > 1e-9:
                out["own_share"] = min(out["own"] / out["consumption"], 1.0)
    return out


def _balance(rows):
    """Consumption and share from the own roof over derived months."""
    def total(key):
        return sum(r[key] or 0.0 for r in rows)
    return energy_balance(
        total("generation"), total("grid_kwh") + total("heat_kwh"), total("feed_kwh"),
        total("battery_charged"), total("battery_discharged"),
    )


def _diff(cur, prev):
    if cur is None or prev is None:
        return 0.0
    return cur - prev


def _ratio(a, b):
    if a is None or not b:
        return None
    return a / b


def invested_until(investments, month: str) -> float:
    """Investment in force at the end of ``month``; undated items always count."""
    last_day = _month_days(month)[-1]
    return sum(i["amount"] for i in investments if not i.get("date") or i["date"] <= last_day)


def derive_months(months, tariffs, investments, mode: str = MODE_MONTHLY, count_hut: bool = False):
    """Derive all per-month figures.

    ``months`` is a list of dicts with ``month``, ``reading_date``,
    ``grid_reading``, ``feed_reading``, ``heat_reading``, ``pv_yield``,
    ``battery_charged``, ``battery_discharged``. The first entry is the
    baseline: it only anchors the meter differences.

    ``pv_yield`` stays what was entered. ``generation`` is what every figure is
    computed from: with ``count_hut`` it holds the hut's yield as well.
    """
    rows = sorted(months, key=lambda r: r["month"])
    out = []
    cum = 0.0
    prev = None
    for row in rows:
        month = row["month"]
        baseline = prev is None
        grid = 0.0 if baseline else _diff(row.get("grid_reading"), prev.get("grid_reading"))
        heat = 0.0 if baseline else _diff(row.get("heat_reading"), prev.get("heat_reading"))
        feed = 0.0 if baseline else _diff(row.get("feed_reading"), prev.get("feed_reading"))
        pv = row.get("pv_yield") or 0.0
        hut_added = row.get("hut_yield") if count_hut else None
        generated = generation(pv, hut_added)
        self_use = generated - feed
        charged = row.get("battery_charged")
        discharged = row.get("battery_discharged")
        balance = energy_balance(generated, grid + heat, feed, charged or 0.0, discharged or 0.0)

        price = tariff_value(tariffs, GRID, "energy_price", month, mode)
        heat_price = tariff_value(tariffs, HEAT, "energy_price", month, mode)
        feed_price = tariff_value(tariffs, FEED_IN, "energy_price", month, mode)
        base_year = tariff_value(tariffs, GRID, "base_price_year", month, mode)
        base_month = None if base_year is None else base_year / 12

        cost_grid = (price or 0.0) * grid
        cost_heat = (heat_price or 0.0) * heat
        cost_energy = cost_grid + cost_heat if (cost_grid or cost_heat) else None
        if cost_energy is None and base_month is None:
            cost_total = None
        else:
            cost_total = (cost_energy or 0.0) + (base_month or 0.0)
        drawn = grid + heat

        feed_revenue = (feed_price or 0.0) * feed
        saving = (price or 0.0) * self_use
        revenue = saving + feed_revenue
        cum += revenue
        invested = invested_until(investments, month)

        out.append(
            {
                "month": month,
                "reading_date": row.get("reading_date"),
                "baseline": baseline,
                "grid_reading": row.get("grid_reading"),
                "feed_reading": row.get("feed_reading"),
                "heat_reading": row.get("heat_reading"),
                "grid_kwh": grid,
                "heat_kwh": heat,
                "feed_kwh": feed,
                "pv_yield": pv,
                "hut_added": hut_added,
                "generation": generated,
                "self_use": self_use,
                "battery_charged": charged,
                "battery_discharged": discharged,
                "hut_yield": row.get("hut_yield"),
                "battery_efficiency": _ratio(discharged, charged),
                "total_consumption": balance["consumption"],
                "autarky": balance["own_share"],
                "own_consumption_quota": _ratio(self_use, generated),
                "price": price,
                "heat_price": heat_price,
                "feed_price": feed_price,
                "cost_energy": cost_energy,
                "base_month": base_month,
                "cost_total": cost_total,
                "effective_price": None if cost_total is None or not drawn else cost_total / drawn,
                "feed_revenue": feed_revenue,
                "saving": saving,
                "battery_saving": (price or 0.0) * (discharged or 0.0),
                "revenue": revenue,
                "revenue_cum": cum,
                "invested": invested,
                "amortisation": _ratio(cum, invested),
            }
        )
        prev = row

    for i, d in enumerate(out):
        window = [w for w in out[max(0, i - 11) : i + 1] if not w["baseline"]]
        d["rolling12_autarky"] = _balance(window)["own_share"]
        d["rolling12_quota"] = _ratio(
            sum(w["self_use"] for w in window), sum(w["generation"] for w in window)
        )
    return out


def _project_seasonal(history, cost: float, max_years: int = 60):
    """When the cumulated gain of ``history`` reaches ``cost``.

    ``history`` is a list of ``{"month", "gain", "cum"}`` in month order.
    Seasonal, not linear: every future month earns what the most recent
    same calendar month really earned. Returns (month, reached, curve) or
    None; ``curve`` lists (month, cum) for the projected months.
    """
    if not history:
        return None
    for h in history:
        if h["cum"] >= cost:
            return h["month"], True, []
    profile = {}
    for h in history[-12:]:
        profile[h["month"][5:7]] = h["gain"]
    if sum(profile.values()) <= 0:
        return None
    cum, month, curve = history[-1]["cum"], history[-1]["month"], []
    for _ in range(max_years * 12):
        month = month_add(month, 1)
        gain = profile.get(month[5:7])
        if gain is None:
            gain = sum(profile.values()) / len(profile)
        cum += gain
        curve.append((month, cum))
        if cum >= cost:
            return month, False, curve
    return None


def project_break_even(derived, invest_total: float, max_years: int = 60):
    """Month in which cumulated revenue reaches the investment (seasonal)."""
    real = [d for d in derived if not d["baseline"]]
    found = _project_seasonal(
        [{"month": d["month"], "gain": d["revenue"], "cum": d["revenue_cum"]} for d in real], invest_total, max_years
    )
    if found is None:
        return None
    month, reached, curve = found
    return {"month": month, "reached": reached, "curve": [{"month": m, "revenue_cum": c} for m, c in curve]}


def summarize(derived, investments):
    real = [d for d in derived if not d["baseline"]]
    invest_total = sum(i["amount"] for i in investments)
    revenue_total = real[-1]["revenue_cum"] if real else 0.0
    positive = [d["revenue"] / invest_total for d in real if invest_total and d["revenue"] > 0]
    mean_roi_month = sum(positive) / len(positive) if positive else None
    last12 = real[-12:]
    cost12 = [d["cost_total"] for d in last12 if d["cost_total"] is not None]
    return {
        "invest_total": invest_total,
        "revenue_total": revenue_total,
        "remaining": invest_total - revenue_total,
        "amortisation": _ratio(revenue_total, invest_total),
        "mean_roi_month": mean_roi_month,
        "mean_roi_year": None if mean_roi_month is None else mean_roi_month * 12,
        "years_to_roi_linear": None if not mean_roi_month else 1 / (mean_roi_month * 12),
        "break_even": project_break_even(derived, invest_total),
        "last_month": real[-1]["month"] if real else None,
        "rolling12": {
            "months": len(last12),
            "pv_yield": sum(d["pv_yield"] for d in last12),
            "generation": sum(d["generation"] for d in last12),
            "hut_added": sum(d["hut_added"] or 0.0 for d in last12),
            "grid_kwh": sum(d["grid_kwh"] for d in last12),
            "feed_kwh": sum(d["feed_kwh"] for d in last12),
            "self_use": sum(d["self_use"] for d in last12),
            "revenue": sum(d["revenue"] for d in last12),
            "cost_total": sum(cost12) if cost12 else None,
            "autarky": real[-1]["rolling12_autarky"] if real else None,
            "own_consumption_quota": real[-1]["rolling12_quota"] if real else None,
        },
    }


def compare_tariff(derived, energy_price: float, base_price_year: float, months: int = 12):
    """What an alternative tariff would have cost for the real grid draw."""
    window = [d for d in derived if not d["baseline"]][-months:]
    kwh = sum(d["grid_kwh"] for d in window)
    actual = [d for d in window if d["cost_total"] is not None]
    alternative = kwh * energy_price + base_price_year / 12 * len(window)
    actual_cost = sum(
        (d["price"] or 0.0) * d["grid_kwh"] + (d["base_month"] or 0.0) for d in actual
    )
    return {
        "months": len(window),
        "grid_kwh": kwh,
        "actual_cost": actual_cost if len(actual) == len(window) else None,
        "alternative_cost": alternative,
    }


def tariff_break_even_kwh(price_a, base_a, price_b, base_b):
    """Yearly draw at which two tariffs cost the same; None if they never cross."""
    if price_a == price_b:
        return None
    kwh = (base_b - base_a) / (price_a - price_b)
    return kwh if kwh > 0 else None


def check_month(derived, month: str):
    """Plausibility rules for one month's entry."""
    by_month = {d["month"]: d for d in derived}
    d = by_month.get(month)
    if d is None:
        return []
    idx = derived.index(d)
    prev = derived[idx - 1] if idx > 0 else None
    checks = []

    def add(rule, ok, message=None):
        checks.append({"rule": rule, "ok": ok, "message": message})

    def forward(key, rule):
        cur = d.get(key)
        before = prev.get(key) if prev else None
        if cur is None or before is None:
            add(rule, None, "kein Vergleichswert")
        elif cur >= before:
            add(rule, True)
        else:
            add(rule, False, f"{cur:g} ist kleiner als im Vormonat ({before:g})")

    forward("grid_reading", "Zählerstand Hausstrom läuft vorwärts")
    forward("feed_reading", "Zählerstand Einspeisung läuft vorwärts")

    if d["self_use"] >= 0:
        add("Einspeisung passt in den Ertrag", True)
    else:
        add(
            "Einspeisung passt in den Ertrag",
            False,
            f"{d['feed_kwh']:g} kWh eingespeist, aber nur {d['generation']:g} kWh erzeugt",
        )

    charged, discharged = d["battery_charged"], d["battery_discharged"]
    if charged is None or discharged is None:
        add("Batterie: entladen ≤ geladen", None, "keine Batteriewerte")
        add("Batteriewirkungsgrad 70–100 %", None, "keine Batteriewerte")
    else:
        add(
            "Batterie: entladen ≤ geladen",
            discharged <= charged,
            None if discharged <= charged else "mehr entladen als geladen",
        )
        if charged < 10:
            add("Batteriewirkungsgrad 70–100 %", None, "zu wenig Durchsatz")
        else:
            eff = discharged / charged
            ok = 0.7 <= eff <= 1
            add("Batteriewirkungsgrad 70–100 %", ok, None if ok else f"{eff * 100:.0f} %")

    # the entered value on purpose: a hut that is new this year would distort it
    last_year = by_month.get(month_add(month, -12))
    if last_year is None or last_year["baseline"] or not last_year["pv_yield"]:
        add("PV-Ertrag gegen Vorjahresmonat", None, "kein Vorjahreswert")
    else:
        dev = d["pv_yield"] / last_year["pv_yield"] - 1
        ok = abs(dev) <= 0.5
        add(
            "PV-Ertrag gegen Vorjahresmonat",
            ok,
            None
            if ok
            else f"{d['pv_yield']:g} kWh gegen {last_year['pv_yield']:g} kWh im Vorjahr ({dev * 100:+.0f} %)",
        )

    # unclamped and without the battery on purpose: feed-in above the yield
    # must be noticed here
    autarky = _ratio(d["self_use"], d["self_use"] + d["grid_kwh"] + d["heat_kwh"])
    if autarky is None:
        add("Autarkiegrad zwischen 0 und 100 %", None, "kein Verbrauch")
    else:
        ok = 0 <= autarky <= 1
        add("Autarkiegrad zwischen 0 und 100 %", ok, None if ok else f"{autarky * 100:.0f} %")

    add(
        "Strompreis hinterlegt",
        bool(d["price"]),
        None if d["price"] else "für diesen Monat gilt kein Tarif",
    )
    return checks


def _add_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year + 1, day=28)


def _period_months(start: date, end: date):
    """(month, share of that month inside the period) for start..end inclusive."""
    out = []
    cur = start.replace(day=1)
    while cur <= end:
        days = calendar.monthrange(cur.year, cur.month)[1]
        lo, hi = max(start, cur), min(end, cur.replace(day=days))
        out.append((cur.strftime("%Y-%m"), ((hi - lo).days + 1) / days))
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _expected_grid(real, month: str):
    """Expected grid draw of a month without data: what the most recent same
    calendar month drew, with the span of the last two as (kwh, low, high)."""
    same = [d["grid_kwh"] for d in real if d["month"][5:7] == month[5:7]]
    if not same:
        if not real:
            return None
        mean = sum(d["grid_kwh"] for d in real[-12:]) / len(real[-12:])
        return mean, mean, mean
    return same[-1], min(same[-2:]), max(same[-2:])


def _forecast_period(real, start: date, end: date, price: float, base_year):
    by_month = {d["month"]: d for d in real}
    rows = []
    for month, share in _period_months(start, end):
        actual = by_month.get(month)
        if actual is not None:
            kwh = low = high = actual["grid_kwh"] * share
        else:
            expected = _expected_grid(real, month)
            if expected is None:
                return None
            kwh, low, high = (v * share for v in expected)
        rows.append({"month": month, "share": share, "actual": actual is not None, "kwh": kwh, "low": low, "high": high})
    months = sum(r["share"] for r in rows)
    base = (base_year or 0.0) * months / 12

    def cost(key, only=None):
        return sum(r[key] for r in rows if only is None or r["actual"] == only) * price

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "months": months,
        "rows": rows,
        "kwh": sum(r["kwh"] for r in rows),
        "kwh_low": sum(r["low"] for r in rows),
        "kwh_high": sum(r["high"] for r in rows),
        "kwh_so_far": sum(r["kwh"] for r in rows if r["actual"]),
        "cost_energy": cost("kwh"),
        "cost_base": base,
        "cost": cost("kwh") + base,
        "cost_low": cost("low") + base,
        "cost_high": cost("high") + base,
        "cost_so_far": cost("kwh", True) + (base_year or 0.0) * sum(r["share"] for r in rows if r["actual"]) / 12,
    }


def forecast_billing(derived, tariffs, today: str):
    """The running billing period of the current grid tariff and the next one.

    Months with readings count as they were; the rest is filled with the draw
    of the most recent same calendar month. The period runs from the tariff's
    real start to its contract end, the next tariff, or one year.
    """
    real = [d for d in derived if not d["baseline"]]
    start_of = lambda t: t.get("starts_on") or t["valid_from"]  # noqa: E731
    grid = sorted((t for t in tariffs if t["kind"] == GRID), key=start_of)
    running = [t for t in grid if start_of(t) <= today]
    if not running or not real:
        return None
    tariff = running[-1]
    start = date.fromisoformat(start_of(tariff))
    later = [t for t in grid if start_of(t) > start_of(tariff)]
    if later:
        end = date.fromisoformat(start_of(later[0])) - timedelta(days=1)
    elif tariff.get("contract_end"):
        end = date.fromisoformat(tariff["contract_end"])
    else:
        end = _add_year(start) - timedelta(days=1)
    if end < start:
        return None
    current = _forecast_period(real, start, end, tariff["energy_price"], tariff.get("base_price_year"))
    if current is None:
        return None
    payment = tariff.get("monthly_payment")
    count = max(1, round(current["months"]))
    current.update(
        tariff=tariff,
        payment_count=count,
        monthly_payment=payment,
        payments_total=None if payment is None else payment * count,
        # positive: money back, negative: additional payment
        balance=None if payment is None else payment * count - current["cost"],
        recommended_payment=current["cost"] / count,
    )
    next_start = end + timedelta(days=1)
    next_tariff = later[0] if later else tariff
    year_end = _add_year(next_start) - timedelta(days=1)
    # a tariff that is already entered may end before a year is over
    if len(later) > 1:
        next_end = date.fromisoformat(start_of(later[1])) - timedelta(days=1)
    elif later and next_tariff.get("contract_end"):
        next_end = date.fromisoformat(next_tariff["contract_end"])
    else:
        next_end = year_end
    if next_end < next_start:
        next_end = year_end
    price, base = next_tariff["energy_price"], next_tariff.get("base_price_year")
    upcoming = _forecast_period(real, next_start, next_end, price, base)
    count = max(1, round(upcoming["months"]))
    upcoming.update(
        tariff=next_tariff,
        tariff_known=bool(later),
        payment_count=count,
        recommended_payment=upcoming["cost"] / count,
        # the yearly draw a provider asks for, whatever the contract's length
        year_kwh=_forecast_period(real, next_start, year_end, price, base)["kwh"],
    )
    return {"current": current, "next": upcoming}


def feed_in_mix(rate_to_10: float, rate_10_40: float, kwp):
    """Feed-in rate of a plant whose first 10 kWp earn one rate and the part up
    to 40 kWp another, weighted by installed power."""
    if not kwp or kwp <= 10:
        return rate_to_10
    kwp = min(kwp, 40.0)
    return (10 * rate_to_10 + (kwp - 10) * rate_10_40) / kwp


MONTH_NAMES = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
               "September", "Oktober", "November", "Dezember")


def month_span_label(first: str, last: str) -> str:
    """'November 2025 – Oktober 2026' for the months first..last."""
    def name(m):
        return f"{MONTH_NAMES[int(m[5:7]) - 1]} {m[:4]}"
    return name(first) if first == last else f"{name(first)} – {name(last)}"


def aggregate(rows):
    """Sums and shares over derived months (baseline months excluded).

    "Where did the solar energy go": used directly, into the battery, fed in.
    "Where did the consumption come from": directly from the roof, from the
    battery, from the grid. Direct use is yield minus feed-in minus charging;
    a month in which charging exceeds that (timing of meter readings) counts
    as zero direct use rather than a negative one.
    """
    rows = [r for r in rows if not r["baseline"]]
    def total(key):
        return sum(r[key] or 0.0 for r in rows)
    pv, feed, self_use = total("generation"), total("feed_kwh"), total("self_use")
    grid = total("grid_kwh") + total("heat_kwh")
    charged, discharged = total("battery_charged"), total("battery_discharged")
    direct = sum(max(r["generation"] - r["feed_kwh"] - (r["battery_charged"] or 0), 0.0) for r in rows)
    balance = _balance(rows)
    went = direct + charged + feed
    came = direct + discharged + grid
    costs = [r["cost_total"] for r in rows if r["cost_total"] is not None]
    return {
        "months": len(rows),
        "first": rows[0]["month"] if rows else None,
        "last": rows[-1]["month"] if rows else None,
        "pv_yield": total("pv_yield"),
        "generation": pv,
        "hut_added": total("hut_added"),
        "feed_kwh": feed,
        "grid_kwh": grid,
        "self_use": self_use,
        "total_consumption": balance["consumption"],
        "autarky": balance["own_share"],
        "own_consumption_quota": _ratio(self_use, pv),
        "battery_charged": charged,
        "battery_discharged": discharged,
        "battery_loss": charged - discharged,
        "battery_efficiency": _ratio(discharged, charged),
        "direct": direct,
        "went": {"direct": _ratio(direct, went), "battery": _ratio(charged, went), "feed": _ratio(feed, went)},
        "came": {"direct": _ratio(direct, came), "battery": _ratio(discharged, came), "grid": _ratio(grid, came)},
        "saving": total("saving"),
        "feed_revenue": total("feed_revenue"),
        "revenue": total("revenue"),
        "cost_total": sum(costs) if len(costs) == len(rows) and rows else None,
        "peak_yield": max(rows, key=lambda r: r["generation"])["month"] if rows else None,
        "peak_grid": max(rows, key=lambda r: r["grid_kwh"] + r["heat_kwh"])["month"] if rows else None,
    }


def periods(derived):
    """The time ranges the overview pages offer, newest data last.

    Every range carries its first and last month and a written-out label, so
    no figure is shown without the time it belongs to.
    """
    real = [d for d in derived if not d["baseline"]]
    if not real:
        return []
    out = []

    def add(key, label, rows, kind):
        if rows:
            agg = aggregate(rows)
            out.append({"key": key, "label": label, "kind": kind,
                        "span": month_span_label(agg["first"], agg["last"]), **agg})

    add("last12", "Letzte 12 Monate", real[-12:], "rolling")
    last = real[-1]["month"]
    for year in sorted({d["month"][:4] for d in real}):
        rows = [d for d in real if d["month"][:4] == year]
        complete = len(rows) == 12
        if complete:
            label = year
        elif year == last[:4]:
            label = f"{year} bisher"
        else:
            label = f"{year} ab {MONTH_NAMES[int(rows[0]['month'][5:7]) - 1][:3]}."
        add(f"y{year}", label, rows, "year" if complete else "partial")
    add("all", "Seit Start", real, "all")
    return out


STORAGE_CATEGORY = "speicher"
# Offered in the investment list: what a post was built for. Categories already
# in the data stay valid too.
INVESTMENT_CATEGORIES = ("PV-Anlage", "Speicher", "Hundehütte", "Sonstiges")


def category_key(name):
    """One comparison for categories everywhere: trimmed, lower case (no casefold, it turns ß into ss)."""
    return (name or "").strip().lower()


def investment_categories(investments):
    """Choices for the category field and the total per category.

    The same key as the storage page decides which posts belong together, so
    the total shown for "Speicher" is the cost the storage page uses.
    """
    names = {}
    for name in INVESTMENT_CATEGORIES:
        names[category_key(name)] = name
    for i in investments:
        key = category_key(i.get("category"))
        if key and key not in names:
            names[key] = i["category"].strip()
    totals = {}
    for i in investments:
        key = category_key(i.get("category"))
        row = totals.setdefault(key, {"category": names.get(key) if key else None, "total": 0.0, "items": 0})
        row["total"] += i["amount"]
        row["items"] += 1
    order = list(names)
    rows = sorted(totals.items(), key=lambda kv: (kv[0] == "", order.index(kv[0]) if kv[0] in order else len(order)))
    return {
        "options": list(names.values()),
        "totals": [row for _, row in rows],
        "uncategorized": totals.get("", {"items": 0})["items"],
        "total": sum(i["amount"] for i in investments),
    }
STORAGE_AGING = 0.015  # loss of usable capacity per year, an assumption shown on the page
STORAGE_PRICE_GROWTH = (0.0, 0.02, 0.04)


# Build targets of the investment list (Doc 142 §12.8). Their order is the
# order of the switch in "Wirtschaft"; "other" and "none" have no own benefit.
TARGETS = (("pv", "PV-Anlage"), ("storage", "Speicher"), ("hut", "Hundehütte"))
TARGET_OF_CATEGORY = {"pv-anlage": "pv", "speicher": "storage", "hundehütte": "hut", "sonstiges": "other"}
TARGET_NOTE = "Die Aufteilung des Nutzens ist eine Zuordnung, keine Messung."
MIN_PROJECTION_MONTHS = 12


def target_of(investment) -> str:
    """The build target of one post; any other or missing category is "none"."""
    return TARGET_OF_CATEGORY.get(category_key(investment.get("category")), "none")


def targets_economics(derived, investments, storage, hut_in_yield=True):
    """Costs and benefit per build target; the parts add up to the whole.

    Benefit per month: the storage gets what the storage page computes for
    that month; the hut gets the rest of the month's revenue in the share of
    its own yield in the month's PV yield; the PV plant gets what is left.
    So every euro of the revenue is counted exactly once.
    ``hut_in_yield`` says whether the monthly PV yield already contains the
    hut (then its share is hut / yield, otherwise hut / (yield + hut)).
    """
    real = [d for d in derived if not d["baseline"]]
    storage_month = {m["month"]: m["benefit"] for m in (storage or {}).get("monthly", [])}
    gains = {"pv": [], "storage": [], "hut": []}
    hut_months = []
    for d in real:
        st = storage_month.get(d["month"], 0.0)
        rest = d["revenue"] - st
        hut_kwh = d.get("hut_yield") or 0.0
        base = d["pv_yield"] if hut_in_yield else d["pv_yield"] + hut_kwh
        share = min(1.0, max(0.0, hut_kwh / base)) if base > 0 else 0.0
        hut = rest * share
        gains["pv"].append((d["month"], rest - hut))
        gains["storage"].append((d["month"], st))
        gains["hut"].append((d["month"], hut))
        if d.get("hut_yield") is not None:
            hut_months.append({"month": d["month"], "kwh": hut_kwh, "pv_yield": d["pv_yield"], "share": share, "benefit": hut})

    items = {}
    for i in investments:
        items.setdefault(target_of(i), []).append(i)
    first = {
        "pv": real[0]["month"] if real else None,
        "storage": (storage or {}).get("install_month"),
        "hut": next((h["month"] for h in hut_months if h["kwh"] > 0), None),
    }
    out_targets = []
    for key, name in TARGETS:
        own = items.get(key, [])
        cost = sum(i["amount"] for i in own)
        start = first[key]
        history, cum = [], 0.0
        for month, gain in gains[key]:
            cum += gain
            if start and month >= start:
                history.append({"month": month, "gain": gain, "cum": cum, "invested": invested_until(own, month)})
        benefit = cum
        target = {
            "key": key,
            "name": name,
            "cost": cost,
            "items": len(own),
            "benefit_total": benefit,
            "remaining": cost - benefit,
            "amortisation": _ratio(benefit, cost) if cost > 0 else None,
            "since": start,
            "monthly": history,
            "break_even": None,
            "projection_months": len(history),
        }
        if key == "storage":
            # the storage page's own projection, so both pages show one date
            target["scenarios"] = (storage or {}).get("scenarios", [])
        elif cost > 0 and len(history) >= MIN_PROJECTION_MONTHS:
            found = _project_seasonal(history, cost)
            if found:
                month, reached, curve = found
                target["break_even"] = {"month": month, "reached": reached, "curve": [{"month": m, "cum": c} for m, c in curve]}
        if key == "hut":
            target["months"] = hut_months
            target["hut_in_yield"] = bool(hut_in_yield)
        out_targets.append(target)

    rows = [{"key": t["key"], "name": t["name"], "cost": t["cost"], "items": t["items"], "benefit": t["benefit_total"]} for t in out_targets]
    for key, name in (("other", "Sonstiges"), ("none", "ohne Bauziel")):
        own = items.get(key, [])
        if key == "other" or own:
            rows.append({"key": key, "name": name, "cost": sum(i["amount"] for i in own), "items": len(own), "benefit": 0.0})
    invest_total = sum(i["amount"] for i in investments)
    revenue_total = real[-1]["revenue_cum"] if real else 0.0
    cost_parts = sum(r["cost"] for r in rows)
    benefit_parts = sum(r["benefit"] for r in rows)
    return {
        "targets": out_targets,
        "rows": rows,
        "without_target": len(items.get("none", [])),
        "note": TARGET_NOTE,
        "check": {
            "cost_parts": cost_parts,
            "cost_total": invest_total,
            "benefit_parts": benefit_parts,
            "benefit_total": revenue_total,
            "ok": abs(cost_parts - invest_total) < 0.005 and abs(benefit_parts - revenue_total) < 0.005,
        },
    }


def storage_economics(derived, investments, aging=STORAGE_AGING, growth=STORAGE_PRICE_GROWTH, max_years=40):
    """Payback of the battery alone.

    Cost: all investments of category "Speicher". Benefit per month: what the
    discharged energy saved at that month's energy price, minus the feed-in
    tariff the charged energy would otherwise have earned. The projection
    repeats the last twelve months' benefit, shrinking by ``aging`` per year,
    with the energy price rising by each rate in ``growth``.
    """
    real = [d for d in derived if not d["baseline"]]
    items = [i for i in investments if category_key(i.get("category")) == STORAGE_CATEGORY]
    cost = sum(i["amount"] for i in items)
    dated = sorted(i["date"][:7] for i in items if i.get("date"))
    with_battery = [d for d in real if d["battery_charged"]]
    install = dated[0] if dated else (with_battery[0]["month"] if with_battery else None)
    if install is None:
        return None

    def worth(d):
        return (d["battery_discharged"] or 0) * (d["price"] or 0)

    def foregone(d):
        return (d["battery_charged"] or 0) * (d["feed_price"] or 0)

    since = [d for d in real if d["month"] >= install]
    monthly = [{"month": d["month"], "benefit": worth(d) - foregone(d)} for d in since]
    benefit_total = sum(m["benefit"] for m in monthly)
    last12 = since[-12:]
    worth12, foregone12 = sum(worth(d) for d in last12), sum(foregone(d) for d in last12)
    out = {
        "cost": cost,
        "items": len(items),
        "undated_items": len(items) - len(dated),
        "install_month": install,
        "last_month": real[-1]["month"],
        "benefit_total": benefit_total,
        "benefit_12": worth12 - foregone12,
        "benefit_12_months": len(last12),
        "monthly": monthly,
        "share": _ratio(benefit_total, cost) if cost > 0 else None,
        "aging": aging,
        "scenarios": [],
    }
    if cost <= 0 or len(last12) < 12:
        return out
    for g in growth:
        cum, month, reached = benefit_total, real[-1]["month"], None
        if cum >= cost:
            reached = month
        for i in range(max_years * 12):
            if reached:
                break
            month = month_add(month, 1)
            years = i // 12 + 1
            keep = (1 - aging) ** years
            cum += (worth12 * (1 + g) ** years * keep - foregone12 * keep) / 12
            if cum >= cost:
                reached = month
        out["scenarios"].append({"growth": g, "month": reached})
    return out


def today_month() -> str:
    return date.today().strftime("%Y-%m")
