"""Doc 143: the state sensor.pv_monitor_anlage, the roof card file and its
Lovelace resource, against a stand-in Home Assistant.

B'1: below the Home Assistant configuration only www/pv-monitor/ is written.
B'2: only the card's own Lovelace resource is created or changed.

Run: python3 tests/test_publish.py
"""

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "pv_monitor" / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(ROOT / "tests"))

import fake_ha  # noqa: E402

PORT = 18124
CONFIG = Path(tempfile.mkdtemp()) / "homeassistant"
os.environ.update(
    PVMON_DB=str(Path(tempfile.mkdtemp()) / "pub.sqlite"),
    PVMON_HA_URL=f"http://127.0.0.1:{PORT}",
    PVMON_HA_TOKEN=fake_ha.TOKEN,
    PVMON_HA_CONFIG=str(CONFIG),
    PVMON_VERSION="0.11.0",
    PVMON_SLUG="2cf783c6_pv_monitor",
)
os.environ.pop("SUPERVISOR_TOKEN", None)

from pvmonitor import plant, publish  # noqa: E402

N = lambda n, s: [s] * n  # noqa: E731
# the real roof: north 28 modules with a gap, south 18 + 18, hut 2 x 1
LAYOUT = plant.validate_layout({
    "strings": [
        {"id": "s11", "name": "1.1", "module_watts": 390, "power_entity": "sensor.string_a_power"},
        {"id": "s12", "name": "1.2", "module_watts": 390, "power_entity": "sensor.string_b_power"},
        {"id": "s13", "name": "1.3", "module_watts": 390, "power_entity": "sensor.string_c_power"},
        {"id": "h1", "name": "H1", "module_watts": 200, "power_entity": "sensor.hut_1_power"},
        {"id": "h2", "name": "H2", "module_watts": 200, "power_entity": "sensor.hut_2_power"},
    ],
    "areas": [
        {"id": "nord", "name": "Nord", "azimuth": 333, "cols": 4, "rows": 9, "cells": N(4, "s11") + N(4, None) + [None, None, "s11", "s11"] * 2 + N(20, "s11")},
        {"id": "sued", "name": "Süd", "azimuth": 153, "cols": 4, "rows": 9, "cells": N(18, "s12") + N(18, "s13")},
        {"id": "huette", "name": "Hütte", "cols": 1, "rows": 2, "cells": ["h1", "h2"]},
    ],
    "devices": [],
})


def files_under(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_card_source():
    """Doc 145: 0 W has no colour, the total is DC and never wraps, the battery bar is optional."""
    js = publish.CARD_SOURCE.read_text(encoding="utf-8")
    assert "s.spec == null || s.spec <= 0 ? t.none" in js
    assert "jetzt · DC" in js and ".total { white-space: nowrap; }" in js
    assert 'battery_entity: ""' in js  # named in the stub config
    assert "hass.states[battery]?.state" in js  # its state redraws the card
    assert "kwp * 1000" in js  # PV bar: DC power against installed kWp
    # B1: the empty track is a faint tint of the bar colour, the fill the bar colour itself
    assert "color-mix(in srgb, var(--bar) 14%, transparent)" in js and "background: var(--bar)" in js
    assert "t.track" not in js
    # B2: the roof is drawn at the card's real width (1 unit = 1 px), roof text at least 11 px
    assert "new ResizeObserver" in js and "(this._width || 556) - 40" in js
    assert "Math.max(11, Math.min(17, W / 30))" in js
    # H5: the host is a block (a ResizeObserver reports 0 for inline elements), and without
    # an observed width the rendered card is measured before the 516 fallback is used
    assert ":host { display: block; }" in js
    assert 'querySelector("ha-card")?.getBoundingClientRect().width' in js
    # Doc 153 A8: roof, open_button and extra_bars, all named in the stub config
    assert "roof: true, open_button: true, extra_bars: [], values: [], grid_entity: \"\", grid_head: true, grid_bar: true, grid_max: GRID_MAX, battery_charge_entity: \"\", battery_discharge_entity: \"\", grid_import_today_entity: \"\", grid_export_today_entity: \"\", share_line: true, today_unit: \"\", co2_forecast_entity: \"\", co2_forecast_attribute: \"raw_forecast\", co2_scale: CO2_SCALE, balance: false, battery_charge_today_entity: \"\"" in js
    # Doc 155 §13: battery stacked in the centre bar (charge green then feed-in yellow to the right,
    # discharge blue then grid draw orange to the left), parts below 50 W not drawn, one scale per side,
    # a line of the visible parts; its CSS only with the battery options; battery states redraw the card
    assert 'label: "Akku lädt"' in js and 'label: "Akku entlädt"' in js and "c: t.batt" in js and "c: t.store" in js
    assert "segs.filter((s) => s.w >= GRID_DEADBAND)" in js and "sum > max ? max / sum : 1" in js
    assert '["discharge", "draw", "charge", "feed"]' in js and '<div class="gparts">' in js
    assert "this._style(t, !!gridBar, !!gridBar && this._battery()," in js and "${battery ? `" in js
    assert "[this._config.battery_charge_entity, this._config.battery_discharge_entity].map((e) => (e ? hass.states[e]?.state : null))" in js
    # Doc 155 §11: centre bar only with grid_entity and not grid_bar: false; its CSS only when it is drawn,
    # so without it the card stays byte-identical; scale grid_max (default 12 kW), arrow beyond it
    assert "const GRID_MAX = 12000;" in js and 'if (this._config.grid_bar !== false) gridBar = this._gridBar(' in js
    assert "${gridBar ? `" in js and "</div>${gridBar}${showRoof ?" in js
    assert "Math.min(1, Math.abs(g) / max) * 50" in js and "Math.abs(g) > max" in js
    assert '<span>${bal ? "Bedarf" : "Bezug"}</span><span>${bal ? "Überschuss" : "Einspeisung"}</span>' in js and 'dir === "feed" ? "left" : "right"' in js
    # Doc 155 §9: grid flow named and coloured by direction, amount without sign, its state redraws the card
    assert "const GRID_DEADBAND = 50;" in js and 'feed: "Einspeisung", draw: "Bezug"' in js and '|| "Netz"' in js
    assert "fmt(value == null ? null : Math.abs(value))" in js and "hass.states[this._config.grid_entity]?.state" in js
    # Doc 155 §18: today's grid energy below the bar, parts only from two on, its CSS only when shown
    assert 'heute bezogen' in js and '`eingespeist ${this._energy(exp)}`' in js and "parts.length >= 2 ? partsLine" in js
    assert "!!gridBar && this._daily()" in js and "${daily ? `" in js
    # Doc 155 §21: battery bar says "lädt" / "entlädt" with the battery power options, else "Ladestand"
    assert 'let bSub = "Ladestand", bSubColor = "";' in js and "if (batteryEntity && this._battery())" in js
    assert "[`lädt ${fmt(ch)}`, t.store]" in js and "[`entlädt ${fmt(dis)}`, t.batt]" in js
    assert '<span class="bar-sub"${subColor ? ` style="color:${subColor}"` : ""}>' in js
    # Doc 155 §25: share_line: false leaves out the line of parts, with and without daily values
    assert 'const share = this._config.share_line !== false;' in js
    assert 'share && parts.length >= 2 ? partsLine' in js and 'share && parts.length ? `${partsLine}</div>`' in js
    # Doc 155 §27: CO2 band as the last line, colours without steps on fixed anchors, nothing without
    # an interval for now, its CSS only when shown, the forecast redraws the card
    assert "const CO2_SCALE = [150, 300, 450];" in js and "if (!cur) return \"\";" in js
    assert "mix(g, y, (v - s[0]) / (s[1] - s[0])) : mix(y, r, (v - s[1]) / (s[2] - s[1]))" in js
    assert '"jetzt schon günstig"' in js and "best.v > cur.v * 0.9" in js and "Strom im Netz · 48 h" in js
    assert "${co2}</div></ha-card>" in js and "${co2 ? `" in js
    assert "hass.states[this._config.co2_forecast_entity]?.last_updated" in js
    # Doc 155 §31: ring and value at the low point, kept inside the card, a clashing day mark gives way;
    # the short head keeps the value; none of it when it is cheap already
    # Doc 155 §37: it names the day as heute/morgen and the hour with "Uhr"
    assert '`best ${dayWord(bd, new Date(now))} ${bd.getHours()} Uhr · ${Math.round(best.v)} g`' in js
    assert 'same(0) ? "heute" : same(1) ? "morgen" : weekday(d)' in js
    assert '!cheap && e === best ? ` class="co2low"`' in js and 'class="co2lowv"' in js
    assert "Math.max(lowW / 2, Math.min(W - lowW / 2," in js and "&& !clash) marks.push(" in js
    # Doc 155 §36: balance: true names the house balance (grid plus battery), only with the battery
    # options; the stacked bar is unchanged; today's battery charge sits between the grid values
    assert 'return this._config.balance === true && this._battery();' in js
    assert "return g + p(this._config.battery_charge_entity) - p(this._config.battery_discharge_entity);" in js
    assert '{ feed: "Überschuss", draw: "Bedarf" }[vdir] || "Ausgeglichen"' in js
    assert "this._gridBar(g, dir, name, color, t, value)" in js and '`${bal ? "Hausbilanz" : "Netz"}: ${name}`' in js
    assert '${narrow ? "gespeichert" : "heute gespeichert"} ${this._energy(stored)}' in js and "</span>${mid}<span" in js
    # Doc 155 §27.1: today_unit: kwh, below 1 kWh two decimals
    assert 'if (this._config.today_unit === "kwh")' in js and "Math.abs(v) < 1000 ? 2 : 1" in js
    # Doc 155 §15: grid_head: false leaves out the head value only
    assert 'if (this._config.grid_head !== false) vals += `<div class="val grid-' in js
    # Doc 155 §13: feed-in yellow, battery discharge blue
    assert 'feed: "#F2C94C", draw: "#F08A5D", batt: "#5AA9F0"' in js and 'feed: "#B08900", draw: "#C9541E", batt: "#2D74C4"' in js
    # Doc 155: values in the head next to the total, their states redraw the card,
    # Wh from 1000 on as kWh with one decimal, no value = "–", never wrapped inside a value
    assert "${valsHtml}${panel && showOpen ?" in js
    assert 'this._list("values").map((b) => hass.states[b.entity]?.state)' in js
    assert 'unit === "Wh" && Math.abs(v) >= 1000' in js and 'if (!Number.isFinite(v)) return "–";' in js
    assert ".head > .vals { flex-direction: row; flex-wrap: wrap;" in js and ".val-v { font-size: 28px;" in js
    assert 'this._config.roof !== false' in js and 'this._config.open_button !== false' in js
    assert "panel && showOpen ?" in js and "${showRoof ? `" in js
    # extra bars: in % like the battery (0-100, no value = "–"), their states redraw the card
    assert "this._percent(b.entity)" in js and "this._extras().map((b) => hass.states[b.entity]?.state)" in js
    # 1 bar full width, 2 side by side as before, 3+ wrap on a narrow card without cutting the value
    assert 'nBars === 1 ? " one" : nBars === 2 ? "" : " many"' in js
    assert "repeat(auto-fit, minmax(80px, 1fr))" in js and ".bars.many .bar-head { flex-direction: column;" in js


def test_schema():
    state, attrs = publish.anlage(LAYOUT)
    assert re.fullmatch(r"[0-9a-f]{10}", state)
    assert attrs["schema"] == 1 and attrs["addon_version"] == "0.11.0" and attrs["panel"] == "/2cf783c6_pv_monitor"
    by = {s["id"]: s for s in attrs["strings"]}
    assert (by["s11"]["modules"], by["s11"]["kwp"]) == (28, 10.92) and by["s12"]["kwp"] == 7.02 and by["h1"]["kwp"] == 0.2
    assert by["s11"]["power_entity"] == "sensor.string_a_power"
    nord = attrs["areas"][0]
    assert nord["cells"] == "0000" + "...." + "..00" * 2 + "0" * 20 and len(nord["cells"]) == 36
    assert attrs["areas"][2]["cells"] == "34"
    size = publish.attribute_bytes(attrs)
    assert size < publish.MAX_ATTRIBUTE_BYTES, size
    print("  attributes:", size, "bytes")
    # the fingerprint follows the layout, not the add-on version
    os.environ["PVMON_VERSION"] = "0.11.1"
    assert publish.anlage(LAYOUT)[0] == state
    os.environ["PVMON_VERSION"] = "0.11.0"
    moved = json.loads(json.dumps(LAYOUT))
    moved["areas"][2]["cells"] = ["h2", "h1"]
    assert publish.anlage(plant.validate_layout(moved))[0] != state


def test_card_files_only_in_their_folder():
    CONFIG.mkdir(parents=True)
    (CONFIG / "secrets.yaml").write_text("x: y\n")
    (CONFIG / "www").mkdir()
    (CONFIG / "www" / "other.js").write_text("// someone else's")
    before = files_under(CONFIG)
    written = publish.install_card_files()
    after = files_under(CONFIG)
    new = {k for k in after if k not in before}
    assert new == {"www/pv-monitor/pv-monitor-card.js", "www/pv-monitor/space-grotesk.woff2"}, new
    assert all(after[k] == v for k, v in before.items())  # nothing else changed
    assert len(written) == 2 and publish.install_card_files() == []  # unchanged files are left alone
    for bad in ("../secrets.yaml", "../../configuration.yaml", "sub/x.js", "/etc/passwd"):
        try:
            publish._write_card_file(bad, b"x")
        except PermissionError:
            continue
        raise AssertionError(f"wrote outside the card folder: {bad}")
    assert files_under(CONFIG).keys() == after.keys()


def test_single_write_path_in_code():
    """B'1 in the code: the configuration folder appears in one module, and in it
    every file operation goes through _write_card_file."""
    pkg = APP / "pvmonitor"
    hits = [p.name for p in pkg.glob("*.py") if "homeassistant\"" in p.read_text() or "HA_CONFIG" in p.read_text()]
    assert hits == ["publish.py"], hits
    src = (pkg / "publish.py").read_text()
    body = src[src.index("def _write_card_file"):src.index("def install_card_files")]
    rest = src.replace(body, "")
    for op in ("write_bytes(", "write_text(", "open(", "mkdir(", ".replace(target", "unlink(", "rmtree(", "rename("):
        assert op not in rest, f"file operation {op} outside _write_card_file"
    for other in pkg.glob("*.py"):
        if other.name != "publish.py":
            assert "CARD_DIR" not in other.read_text(), other.name


async def run_against_ha():
    fake_ha.POSTED.clear()
    # state: missing -> written, unchanged -> left, after a restart -> written again
    assert await publish.ensure_state(LAYOUT) is True
    posted = fake_ha.POSTED[publish.ENTITY_ID]
    assert posted["state"] == publish.anlage(LAYOUT)[0] and posted["attributes"]["areas"][1]["name"] == "Süd"
    assert await publish.ensure_state(LAYOUT) is False
    fake_ha.POSTED.clear()  # Home Assistant restarted
    assert await publish.ensure_state(LAYOUT) is True
    assert await publish.ensure_state({"strings": [], "areas": [], "devices": []}) is False

    # resource: created once, then unchanged, then moved to the new version; others untouched
    others = [dict(r) for r in fake_ha.RESOURCES]
    assert await publish.ensure_resource() == "created"
    own = [r for r in fake_ha.RESOURCES if publish.is_own_resource(r)]
    assert len(own) == 1 and own[0]["url"] == "/local/pv-monitor/pv-monitor-card.js?v=0.11.0" and own[0]["type"] == "module"
    assert await publish.ensure_resource() == "unchanged"
    os.environ["PVMON_VERSION"] = "0.11.1"
    assert await publish.ensure_resource() == "updated"
    os.environ["PVMON_VERSION"] = "0.11.0"
    assert len([r for r in fake_ha.RESOURCES if publish.is_own_resource(r)]) == 1
    assert [r for r in fake_ha.RESOURCES if not publish.is_own_resource(r)] == others
    writes = [c for c in fake_ha.resource_calls if c["type"] != "lovelace/resources"]
    assert all(c["type"] == "lovelace/resources/create" or c["resource_id"] == own[0]["id"] for c in writes)
    assert not publish.is_own_resource({"url": "/local/pv-monitor/pv-monitor-card.js.bak"})
    assert not publish.is_own_resource({"url": "/local/pv-monitor-card.js"})

    # the keeper repairs a restart within one interval and stops cleanly
    fake_ha.POSTED.clear()
    stop = asyncio.Event()
    task = asyncio.create_task(publish.keep(lambda: LAYOUT, stop, interval=0.05))
    for _ in range(100):
        if publish.ENTITY_ID in fake_ha.POSTED:
            break
        await asyncio.sleep(0.02)
    assert publish.ENTITY_ID in fake_ha.POSTED
    fake_ha.POSTED.clear()
    for _ in range(100):
        if publish.ENTITY_ID in fake_ha.POSTED:
            break
        await asyncio.sleep(0.02)
    assert publish.ENTITY_ID in fake_ha.POSTED, "not repaired after a restart"
    stop.set()
    await asyncio.wait_for(task, 2)


def test_against_ha():
    asyncio.run(run_against_ha())


def test_layout_save_publishes():
    from starlette.testclient import TestClient

    from pvmonitor.server import app

    fake_ha.POSTED.clear()
    os.environ["PVMON_PUBLISH"] = "0"  # no keeper here: the save itself must publish
    with TestClient(app) as c:
        doc = json.loads(json.dumps(LAYOUT))
        assert c.put("/api/plant/layout", json=doc).status_code == 200
        for _ in range(100):
            if publish.ENTITY_ID in fake_ha.POSTED:
                break
            import time

            time.sleep(0.02)
    assert fake_ha.POSTED[publish.ENTITY_ID]["state"] == publish.anlage(LAYOUT)[0]


if __name__ == "__main__":
    fake_ha.start_in_thread(PORT)
    for name, fn in [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]:
        fn()
        print("ok", name)
