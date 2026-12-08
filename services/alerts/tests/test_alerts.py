from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from app.lifecycle import apply_match, resolve_expired
from app.schemas import MatchMessage

NOW = datetime.now(UTC)
SIGNAL = UUID(int=1)
URL = "/api/v1/alerts"


def at(second):
    return NOW + timedelta(seconds=second)


@pytest.fixture
def match(session):
    """Process a match with one observation per second given."""

    def send(*seconds, signal=SIGNAL, sensor="sensor-03", power=-42.5, arrival=None):
        message = MatchMessage(
            rule_id="rule-1",
            signal_id=signal,
            severity="HIGH",
            resolve_after_s=60,
            frequency_mhz=2437.0,
            observations=[
                {
                    "observation_id": uuid5(signal, f"{sensor}{second}"),
                    "sensor_id": sensor,
                    "timestamp": at(second),
                    "frequency_mhz": 2437.0,
                    "bandwidth_khz": 20000,
                    "power_dbm": power,
                    "lat": 32.08,
                    "lon": 34.78,
                }
                for second in seconds
            ],
        )
        return apply_match(session, message, at(arrival or max(seconds)))

    return send


def test_health_checks_database(client):
    assert client.get("/health").json()["database"] == "ok"


def test_first_match_opens_alert_with_all_observations(client, match):
    match(0, 4, 8, 12)

    (alert,) = client.get(URL).json()
    assert alert["state"] == "OPEN"
    assert alert["occurrences"] == 4
    assert len(client.get(f"{URL}/{alert['alert_id']}").json()["observations"]) == 4


def test_matches_update_the_active_alert(client, match):
    match(0, 12)
    match(14, sensor="sensor-05", power=-30)
    match(13)

    (alert,) = client.get(URL).json()
    assert alert["occurrences"] == 4
    assert alert["sensor_ids"] == ["sensor-03", "sensor-05"]
    assert alert["peak_power_dbm"] == -30
    assert datetime.fromisoformat(alert["last_seen"]) == at(14)


def test_redelivered_message_is_ignored(client, match):
    match(0, 12)

    assert match(0, 12) is None
    assert client.get(URL).json()[0]["occurrences"] == 2


def test_acknowledged_alert_is_still_updated(client, match):
    alert_id = match(0, 12).alert_id
    assert client.post(f"{URL}/{alert_id}/ack").json()["state"] == "ACKNOWLEDGED"

    match(14)
    (alert,) = client.get(URL).json()
    assert (alert["state"], alert["occurrences"]) == ("ACKNOWLEDGED", 3)


def test_auto_resolve_after_silence(session, match):
    alert_id = match(0, 12).alert_id

    assert resolve_expired(session, at(71)) == []
    assert resolve_expired(session, at(72)) == [alert_id]


def test_alert_stays_active_while_delayed_observations_arrive(session, match):
    match(0, 12, arrival=100)

    assert resolve_expired(session, at(110)) == []
    assert len(resolve_expired(session, at(160))) == 1


def test_only_a_match_measured_after_resolution_opens_a_new_alert(
    client, session, match
):
    first = match(0, 12).alert_id
    resolve_expired(session, at(72))

    assert match(70, arrival=75) is None
    assert match(80).alert_id != first
    assert len(client.get(URL).json()) == 2


def test_manual_resolve(client, match):
    alert_id = match(0, 12).alert_id

    assert client.post(f"{URL}/{alert_id}/resolve").json()["state"] == "RESOLVED"
    assert client.post(f"{URL}/{alert_id}/resolve").status_code == 200
    assert client.post(f"{URL}/{alert_id}/ack").status_code == 409


def test_unknown_alert(client):
    assert client.get(f"{URL}/nope").status_code == 404
    assert client.post(f"{URL}/nope/ack").status_code == 404


def test_filters(client, match):
    match(0, 12)
    other = match(0, 12, signal=UUID(int=2), sensor="sensor-05").alert_id
    client.post(f"{URL}/{other}/ack")

    def count(**params):
        return len(client.get(URL, params=params).json())

    assert count() == 2
    assert count(state="OPEN") == 1
    assert count(sensor_id="sensor-05") == 1
    assert count(severity="LOW") == 0
    assert count(min_mhz=2400, max_mhz=2500) == 2
    assert count(min_mhz=2500) == 0
    assert client.get(URL, params={"state": "BAD"}).status_code == 422


def test_metrics(client, match):
    match(0, 12)

    assert 'rf_alerts{state="OPEN"} 1.0' in client.get("/metrics").text
