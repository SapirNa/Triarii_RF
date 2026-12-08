"""Sends simulated RF traffic and checks that the right alerts open and resolve.

Needs only the Python standard library. Example:
    python simulator/simulator.py --url http://rf-alert-manager.mshome.net --rate 10

Scenario, against the default rule in services/ingest/rules.yaml:
  - Background: weak signals from several sensors, all the time. No alert.
  - Burst: a strong signal at 2460 MHz for 3 seconds. No alert.
  - Emitter: a strong signal at 2437 MHz, seen by two sensors. Opens one alert,
    which resolves automatically after the emitter disappears.
"""

import argparse
import json
import random
import sys
import time
import urllib.request
from datetime import datetime, timezone

SENSORS = {
    "sensor-01": (32.08, 34.78),
    "sensor-02": (32.09, 34.80),
    "sensor-03": (32.07, 34.77),
    "sensor-04": (32.11, 34.82),
    "sensor-05": (32.05, 34.76),
}
EMITTER_MHZ = 2437.0
BURST_MHZ = 2460.0
BURST_SECONDS = range(5, 8)


def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def observation(sensor_id, frequency, power, bandwidth=20000):
    lat, lon = SENSORS[sensor_id]
    return {
        "sensor_id": sensor_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "frequency_mhz": round(frequency, 4),
        "bandwidth_khz": bandwidth,
        "power_dbm": round(power, 1),
        "location": {"lat": lat, "lon": lon},
    }


def background():
    frequency = random.choice([random.uniform(88, 108), random.uniform(2400, 2483)])
    sensor_id = random.choice(list(SENSORS))
    return observation(sensor_id, frequency, random.uniform(-100, -75), 200)


def strong(sensor_id, frequency):
    drift = random.uniform(-0.02, 0.02)
    return observation(sensor_id, frequency + drift, random.uniform(-45, -38))


def log(message):
    print(f"{datetime.now():%H:%M:%S}  {message}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="RF traffic simulator")
    parser.add_argument("--url", default="http://localhost")
    parser.add_argument(
        "--rate", type=int, default=10, help="background observations per second"
    )
    parser.add_argument(
        "--emitter-seconds", type=int, default=25, help="how long the emitter transmits"
    )
    parser.add_argument(
        "--timeout", type=int, default=90, help="seconds to wait for auto-resolve"
    )
    args = parser.parse_args()
    url = args.url.rstrip("/")

    existing = {alert["alert_id"] for alert in call(f"{url}/api/v1/alerts?limit=1000")}
    seen = {}
    sent = 0
    start = time.monotonic()
    log(f"Sending to {url}: {args.rate} background observations per second")

    for second in range(args.emitter_seconds + args.timeout):
        batch = [background() for _ in range(args.rate)]
        if second < args.emitter_seconds:
            batch.append(strong("sensor-03", EMITTER_MHZ))
            batch.append(strong("sensor-05", EMITTER_MHZ))
        if second in BURST_SECONDS:
            batch.append(strong("sensor-01", BURST_MHZ))
        if second == 0:
            log(f"Emitter ON at {EMITTER_MHZ} MHz")
        if second == BURST_SECONDS.start:
            log(f"Short burst at {BURST_MHZ} MHz")
        if second == args.emitter_seconds:
            log("Emitter OFF, waiting for auto-resolve")
        if batch:
            sent += call(f"{url}/api/v1/observations", batch)["accepted"]

        for alert in call(f"{url}/api/v1/alerts?limit=1000"):
            alert_id = alert["alert_id"]
            if alert_id in existing:
                continue
            if alert["state"] != seen.get(alert_id, {}).get("state"):
                log(
                    f"ALERT {alert_id} {alert['state']}: {alert['frequency_mhz']} MHz, "
                    f"{alert['occurrences']} occurrences, {alert['sensor_ids']}"
                )
            seen[alert_id] = alert
        if second >= args.emitter_seconds and all(
            alert["state"] == "RESOLVED" for alert in seen.values()
        ):
            break
        time.sleep(max(0, start + second + 1 - time.monotonic()))

    alerts = list(seen.values())
    passed = (
        len(alerts) == 1
        and abs(alerts[0]["frequency_mhz"] - EMITTER_MHZ) < 0.1
        and alerts[0]["occurrences"] == args.emitter_seconds * 2
        and alerts[0]["state"] == "RESOLVED"
    )
    log(f"{sent} observations accepted, {len(alerts)} alert(s)")
    log("PASSED" if passed else "FAILED: expected one resolved alert for the emitter")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
