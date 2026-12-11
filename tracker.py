import json
import os
import urllib.request
from datetime import datetime, timezone

# --- CONFIGURATION ---
VATSIM_DATA_URL = "https://data.vatsim.net/v3/vatsim-data.json"
DATA_FILE = "data/stats.json"

# Add the ICAO prefixes for the division(s) or FIRs you want to track
DIVISION_PREFIXES = ("VV",)  # Example: ("VV",) for Vietnam, ("RJ", "RO") for Japan

# Ignore observers (facility == 0) and non-ATC suffixes
EXCLUDED_SUFFIXES = ("_OBS", "_SUP", "_ADM")

FACILITY_MAP = {
    0: "OBS",
    1: "FSS",
    2: "DEL",
    3: "GND",
    4: "TWR",
    5: "APP",
    6: "CTR",
}


def load_data():
    default_db = {
        "last_updated": None,
        "online_now": [],
        "controllers": {},
        "sessions": {},
    }
    if not os.path.exists(DATA_FILE):
        return default_db
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return default_db
            return json.loads(content)
    except (json.JSONDecodeError, OSError):
        return default_db


def save_data(data):
    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def parse_iso(ts_str):
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))


def main():
    req = urllib.request.Request(
        VATSIM_DATA_URL,
        headers={"User-Agent": "VATSIM-Division-Tracker/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        feed = json.loads(resp.read().decode("utf-8"))

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    db = load_data()

    online_now = []

    for ctrl in feed.get("controllers", []):
        callsign = ctrl.get("callsign", "").upper()
        facility = ctrl.get("facility", 0)

        # Filter by prefix and exclude observers/supervisors
        if not callsign.startswith(DIVISION_PREFIXES):
            continue
        if facility == 0 or callsign.endswith(EXCLUDED_SUFFIXES):
            continue

        cid = str(ctrl["cid"])
        name = ctrl.get("name", "Unknown")
        logon_time_str = ctrl["logon_time"]
        logon_dt = parse_iso(logon_time_str)

        # Unique key per continuous connection session
        session_key = f"{cid}_{logon_time_str}"
        duration_hours = max(0.0, (now - logon_dt).total_seconds() / 3600.0)

        # Initialize controller profile if new
        if cid not in db["controllers"]:
            db["controllers"][cid] = {
                "name": name,
                "total_hours": 0.0,
                "sessions_count": 0,
                "by_facility": {},
                "last_seen": now_iso,
            }

        c_record = db["controllers"][cid]
        c_record["name"] = name
        c_record["last_seen"] = now_iso

        fac_code = FACILITY_MAP.get(facility, "ATC")

        # Calculate delta since last poll so we never double-count
        if session_key not in db["sessions"]:
            db["sessions"][session_key] = {
                "cid": cid,
                "callsign": callsign,
                "facility": fac_code,
                "logon_time": logon_time_str,
                "last_seen": now_iso,
                "logged_hours": 0.0,
            }
            c_record["sessions_count"] += 1

        sess = db["sessions"][session_key]
        delta_hours = max(0.0, duration_hours - sess["logged_hours"])

        sess["logged_hours"] = round(duration_hours, 4)
        sess["last_seen"] = now_iso

        c_record["total_hours"] = round(c_record["total_hours"] + delta_hours, 4)
        c_record["by_facility"][fac_code] = round(
            c_record["by_facility"].get(fac_code, 0.0) + delta_hours, 4
        )

        online_now.append(
            {
                "cid": cid,
                "name": name,
                "callsign": callsign,
                "frequency": ctrl.get("frequency", ""),
                "facility": fac_code,
                "logon_time": logon_time_str,
                "duration_hours": round(duration_hours, 2),
            }
        )

    db["online_now"] = online_now
    db["last_updated"] = now_iso

    # Keep only the 200 most recent sessions in JSON to prevent file bloat
    if len(db["sessions"]) > 200:
        sorted_keys = sorted(
            db["sessions"].keys(),
            key=lambda k: db["sessions"][k]["last_seen"],
            reverse=True,
        )
        db["sessions"] = {k: db["sessions"][k] for k in sorted_keys[:200]}

    save_data(db)
    print(f"[{now_iso}] Updated {len(online_now)} active ATC positions.")


if __name__ == "__main__":
    main()
