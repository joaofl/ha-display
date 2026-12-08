#!/usr/bin/env python3
"""Render the panel's three pages to PNG files on this PC.

The display code, fonts, colours and globals are taken unchanged from the device config
(and the packages it includes); only the hardware is swapped: an ESPHome "host" build with a
headless SDL display of the same size, the PC's clock, and template sensors holding the
values. The values are either made up (--demo, the default) or read from Home Assistant:
current states plus the same recorder statistics the panel asks for.

Usage (from the repo root; needs SDL2 development files and ImageMagick):
    .venv/bin/python tools/screenshots.py                      # demo data, example.yaml
    HA_TOKEN=... .venv/bin/python tools/screenshots.py my.yaml --ha http://homeassistant.local:8123
    .venv/bin/python tools/screenshots.py my.yaml --ssh root@homeassistant.local   # HA OS + SSH app
Writes docs/screen-rooms.png, docs/screen-temperature.png, docs/screen-energy.png
(or to --out).
"""
import argparse
import datetime as dt
import json
import math
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from esphome import yaml_util

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["rooms", "temperature", "energy"]
LIVE = ["room1_temp", "room1_hum", "room2_temp", "room2_hum", "room3_temp", "room3_hum", "pm25", "voc", "power"]
HISTORY = {"h_room1": "room1_temp", "h_room2": "room2_temp", "h_room3": "room3_temp", "h_power": "power"}
WEEK = {"w_room1": "room1_temp", "w_room2": "room2_temp", "w_room3": "room3_temp"}

# Asks HA for the current states and the statistics the panel uses; prints JSON. Runs here
# (--ha) or, through ssh, on the HA host with the Supervisor's token (--ssh).
FETCH = r"""
import datetime as dt, json, os, sys, urllib.request
base, ids = sys.argv[1], json.loads(sys.argv[2])
token = os.environ.get('HA_TOKEN') or os.environ['SUPERVISOR_TOKEN']
H = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
def call(path, body=None):
    r = urllib.request.Request(base + '/api/' + path,
                               data=None if body is None else json.dumps(body).encode(), headers=H)
    return json.load(urllib.request.urlopen(r))
states = {e: call('states/' + e)['state'] for e in ids['live']}
now = dt.datetime.now(dt.timezone.utc).astimezone()
hist = call('services/recorder/get_statistics?return_response', {
    'statistic_ids': ids['history'], 'start_time': (now - dt.timedelta(hours=24)).isoformat(),
    'period': '5minute', 'types': ['mean']})['service_response']['statistics']
week = call('services/recorder/get_statistics?return_response', {
    'statistic_ids': ids['week'], 'start_time': (now - dt.timedelta(days=7)).isoformat(),
    'period': 'hour', 'types': ['mean']})['service_response']['statistics']
midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=6)
days = call('services/recorder/get_statistics?return_response', {
    'statistic_ids': [ids['energy']], 'start_time': midnight.isoformat(),
    'period': 'day', 'types': ['change']})['service_response']['statistics']
print(json.dumps({
    'states': states,
    'history': {e: [round(p['mean'], 1) for p in hist.get(e, []) if p.get('mean') is not None][::3]
                for e in ids['history']},
    'week': {e: [round(p['mean'], 1) for p in week.get(e, []) if p.get('mean') is not None]
             for e in ids['week']},
    'days': [round(p['change'], 2) for p in days.get(ids['energy'], []) if p.get('change') is not None],
}))
"""


def load_config(path: Path) -> tuple[dict, dict]:
    """The device config with its packages merged in (shallowly), and the final substitutions."""
    # Secrets (Wi-Fi, API key) are not needed for the pictures, nor is a secrets.yaml
    for loader in (yaml_util.ESPHomeLoader, yaml_util.ESPHomePurePythonLoader):
        loader.add_constructor("!secret", lambda self, node: "unused")
    config = yaml_util.load_yaml(path)
    merged, subs = {}, {}
    packages = config.get("packages", {})
    for pkg in packages.values() if isinstance(packages, dict) else packages:
        if isinstance(pkg, yaml_util.IncludeFile):   # !include is loaded lazily
            pkg = pkg.load()
        subs.update(pkg.get("substitutions", {}))
        merged.update(pkg)
    subs.update(config.get("substitutions", {}))
    merged.update({k: v for k, v in config.items() if k != "packages"})
    return merged, subs


def fetch_ha(subs: dict, ha: str | None, ssh: str | None) -> dict:
    ids = {
        "live": [subs[k] for k in LIVE],
        "history": [subs[k] for k in HISTORY.values()],
        "week": [subs[k] for k in WEEK.values()],
        "energy": subs["energy"],
    }
    if ssh:
        cmd = shlex.join(["python3", "-", "http://supervisor/core", json.dumps(ids)])
        out = subprocess.run(["ssh", ssh, cmd], input=FETCH, capture_output=True, text=True, check=True).stdout
    else:
        if "HA_TOKEN" not in os.environ:
            sys.exit("--ha needs a long-lived access token in $HA_TOKEN")
        out = subprocess.run([sys.executable, "-", ha.rstrip("/"), json.dumps(ids)], input=FETCH,
                             capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return {
        "live": {k: data["states"][subs[k]] for k in LIVE},
        "history": {g: data["history"][subs[k]] for g, k in HISTORY.items()},
        "week": {g: data["week"][subs[k]] for g, k in WEEK.items()},
        "days": data["days"],
    }


def demo_data() -> dict:
    """A plausible winter week: three rooms, a TV that was on in the evenings."""
    rnd = random.Random(7)
    hour = dt.datetime.now().hour + dt.datetime.now().minute / 60
    hours = [hour - 24 + i / 4 for i in range(96)]   # one point per 15 min, oldest first
    week_hours = [hour - 168 + i for i in range(168)]   # one per hour

    def temp(base, swing, peak, noise, at=hours):
        # a slow drift over the days on top of the daily swing
        return [round(base + 0.6 * math.sin(h / 60) + swing * math.cos((h - peak) / 24 * 2 * math.pi)
                      + rnd.uniform(-noise, noise), 1) for h in at]

    def watts(h):
        h %= 24
        return rnd.uniform(110, 160) if 19 <= h < 23.5 else rnd.uniform(6, 9)

    hist = {
        "h_room1": temp(21.0, 1.2, 19, 0.1),
        "h_room2": temp(19.5, 0.8, 22, 0.1),
        "h_room3": temp(8.0, 4.0, 15, 0.3),
        "h_power": [round(watts(h)) for h in hours],
    }
    week = {
        "w_room1": temp(21.0, 1.2, 19, 0.1, week_hours),
        "w_room2": temp(19.5, 0.8, 22, 0.1, week_hours),
        "w_room3": temp(8.0, 4.0, 15, 0.3, week_hours),
    }
    live = {
        "room1_temp": hist["h_room1"][-1], "room1_hum": 48, "room2_temp": hist["h_room2"][-1], "room2_hum": 55,
        "room3_temp": hist["h_room3"][-1], "room3_hum": 81, "pm25": 6, "voc": 92, "power": hist["h_power"][-1],
    }
    today = sum(w for h, w in zip(hours, hist["h_power"]) if h >= 0) / 4 / 1000   # since midnight
    return {"live": live, "history": hist, "week": week, "days": [0.62, 0.48, 0.71, 0.55, 0.83, 0.67, round(today, 2)]}


def cpp_vector(values: list) -> str:
    return "std::vector<float>{" + ", ".join(f"{float(v)}f" for v in values) + "}"


def build_config(panel: dict, subs: dict, data: dict) -> dict:
    values = {**data["history"], **data["week"], "e_days": data["days"]}
    globals_ = []
    for g in panel["globals"]:
        g = dict(g)
        if g["id"] in values:
            g["initial_value"] = cpp_vector(values[g["id"]])
        globals_.append(g)

    def number(v) -> str:
        try:
            return f"{float(v)}f"
        except ValueError:
            return "NAN"

    sensors = [{"platform": "template", "id": k, "lambda": f"return {number(v)};", "update_interval": "1s"}
               for k, v in data["live"].items()]

    dwell = [subs["dwell_first"], subs["dwell_other"], subs["dwell_other"]]
    shots = []
    for i, name in enumerate(PAGES):
        shots += [
            # freeze each page 60 % through its time, so the indicator shows a partial fill
            {"lambda": f"id(page) = {i}; id(pinned) = false; id(page_since) = millis() - (uint32_t) (0.6f * {dwell[i]});"},
            {"component.update": "screen"},
            {"delay": "200ms"},
            {"snapshot.take": {"id": "screen", "filename": f"screen-{name}"}},
            {"delay": "1s"},
        ]
    shots.append({"lambda": "exit(0);"})

    return {
        "substitutions": {k: v for k, v in subs.items() if k not in ("name", "friendly_name")},
        "esphome": {"name": "panel-screenshots", "on_boot": {"priority": -100, "then": [{"delay": "3s"}, *shots]}},
        "host": {},
        "logger": {"level": "INFO"},
        "time": [{"platform": "host", "id": "ha_time"}],
        "globals": globals_,
        "sensor": sensors,
        "binary_sensor": [{"platform": "template", "id": "ha_connected", "lambda": "return true;"}],
        "color": panel["color"],
        "font": panel["font"],
        "display": [{
            "platform": "sdl", "id": "screen", "headless": True,
            "dimensions": {"width": 320, "height": 240},
            "update_interval": "never", "lambda": panel["display"][0]["lambda"],
        }],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", nargs="?", default=ROOT / "example.yaml", type=Path)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--demo", action="store_true", help="made-up data (the default)")
    src.add_argument("--ha", metavar="URL", help="read HA's REST API; the token comes from $HA_TOKEN")
    src.add_argument("--ssh", metavar="HOST", help="read HA from its host, over ssh (HA OS with the SSH app)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs")
    args = ap.parse_args()

    panel, subs = load_config(args.config.resolve())
    data = fetch_ha(subs, args.ha, args.ssh) if args.ha or args.ssh else demo_data()
    config = build_config(panel, subs, data)

    work = Path(tempfile.mkdtemp(prefix="panel-screens-"))
    try:
        cfg = work / "screens.yaml"
        cfg.write_text(yaml_util.dump(config))
        esphome = ROOT / ".venv/bin/esphome"
        subprocess.run([esphome, "compile", cfg], check=True, stdout=subprocess.DEVNULL)
        binary = next(work.glob(".esphome/build/**/program"))
        shots = work / "shots"
        shots.mkdir()
        subprocess.run([binary], env={**os.environ, "ESPHOME_SNAPSHOT_DIR": str(shots)},
                       check=True, timeout=60, stdout=subprocess.DEVNULL)
        args.out.mkdir(parents=True, exist_ok=True)
        for name in PAGES:
            dst = args.out / f"screen-{name}.png"
            subprocess.run(["magick", next(shots.glob(f"screen-{name}*")), dst], check=True)
            print("wrote", dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
