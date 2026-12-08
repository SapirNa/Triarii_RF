from datetime import UTC, datetime, timedelta

import pytest
from kombu.exceptions import OperationalError

from app import publisher

START = datetime(2026, 10, 6, 10, 15, 30, tzinfo=UTC)
URL = "/api/v1/observations"
RULE_URL = "/api/v1/rules/rule-ism-high-power"


def observation(second=0, **changes):
    return {
        "sensor_id": "sensor-03",
        "timestamp": (START + timedelta(seconds=second)).isoformat(),
        "frequency_mhz": 2437.0,
        "bandwidth_khz": 20000,
        "power_dbm": -42.5,
        "location": {"lat": 32.08, "lon": 34.78},
    } | changes


def send(client, *seconds, **changes):
    for second in seconds:
        response = client.post(URL, json=observation(second, **changes))
        assert response.status_code == 201


def test_health_checks_database(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["database"] == "ok"


@pytest.mark.parametrize(
    "changes",
    [
        {"frequency_mhz": 0.5},
        {"frequency_mhz": 6001},
        {"frequency_mhz": "2437"},
        {"bandwidth_khz": 0},
        {"power_dbm": -151},
        {"power_dbm": 31},
        {"timestamp": "2026-10-06T10:15:30"},
        {"timestamp": "2026-10-06T10:15:30+03:00"},
        {"timestamp": 1791281730},
        {"location": {"lat": 32.08}},
        {"sensor_id": None},
    ],
)
def test_invalid_observation_is_rejected(client, changes):
    response = client.post(URL, json=observation(**changes))

    assert response.status_code == 422
    assert next(iter(changes)) in response.json()["rejected"][0]["errors"][0]


def test_batch_keeps_valid_items(client):
    batch = [observation(0), observation(1, power_dbm=99), "junk", observation(2)]
    response = client.post(URL, json=batch)

    assert response.status_code == 207
    assert response.json()["accepted"] == 2
    assert [item["index"] for item in response.json()["rejected"]] == [1, 2]


def test_resent_observation_is_stored_once(client):
    send(client, 0)
    response = client.post(URL, json=observation(0))

    assert response.json() == {"accepted": 0, "duplicates": 1, "rejected": []}
    assert len(client.get(URL).json()) == 1


def test_persistent_signal_is_published_with_its_whole_run(client, published):
    send(client, 0, 4, 8)
    assert published == []

    send(client, 10, 12)
    assert [len(message["observations"]) for message in published] == [4, 1]
    assert published[0]["signal_id"] == published[1]["signal_id"]


def test_persistent_signal_in_one_batch(client, published):
    client.post(URL, json=[observation(second) for second in (0, 4, 8, 12)])

    assert len({message["signal_id"] for message in published}) == 1


def test_short_burst_is_not_published(client, published):
    send(client, 0, 1, 2, 3)

    assert published == []


def test_gap_restarts_the_duration(client, published):
    send(client, 0, 10, 14)

    assert published == []


def test_out_of_order_observation_completes_the_run(client, published):
    send(client, 0, 4, 12)
    assert published == []

    send(client, 8)
    assert len(published[0]["observations"]) == 4


def test_weak_or_out_of_band_signal_is_not_published(client, published):
    send(client, 0, 4, 8, 12, power_dbm=-50.0)
    send(client, 0, 4, 8, 12, frequency_mhz=2500.0)

    assert published == []


def test_signal_identity_uses_frequency_not_sensor(client, published):
    send(client, 0, 4, 8, 12)
    send(client, 13, sensor_id="sensor-05", frequency_mhz=2437.05)
    assert published[-1]["signal_id"] == published[0]["signal_id"]

    count = len(published)
    send(client, 14, frequency_mhz=2460.0)
    assert len(published) == count


def test_signal_that_returns_after_resolve_time_is_new(client, published):
    send(client, 0, 4, 8, 12)
    first = published[-1]["signal_id"]
    count = len(published)

    send(client, 73)
    assert len(published) == count

    send(client, 77, 81, 85)
    assert published[-1]["signal_id"] != first


def test_broker_failure_rolls_back_so_the_sensor_can_retry(
    client, published, monkeypatch
):
    send(client, 0, 4, 8)

    def fail(_):
        raise OperationalError("down")

    with monkeypatch.context() as patch:
        patch.setattr(publisher, "publish_match", fail)
        assert client.post(URL, json=observation(12)).status_code == 503

    send(client, 12)
    assert len(published[0]["observations"]) == 4


def test_query_observations_and_sensors(client):
    send(client, 0, 10)
    send(client, 5, sensor_id="sensor-05", frequency_mhz=100.0)

    def query(**params):
        return len(client.get(URL, params=params).json())

    assert query() == 3
    assert query(sensor_id="sensor-05") == 1
    assert query(min_mhz=2400, max_mhz=2500) == 2
    assert query(**{"from": "2026-10-06T10:15:33Z", "to": "2026-10-06T10:15:36Z"}) == 1

    send(client, 3)
    assert client.get("/api/v1/sensors").json() == [
        {"sensor_id": "sensor-03", "last_seen": "2026-10-06T10:15:40Z"},
        {"sensor_id": "sensor-05", "last_seen": "2026-10-06T10:15:35Z"},
    ]


def test_rule_management(client, published):
    (rule,) = client.get("/api/v1/rules").json()
    assert client.post("/api/v1/rules", json=rule).status_code == 409
    assert (
        client.post("/api/v1/rules", json=rule | {"rule_id": "copy"}).status_code == 201
    )
    assert client.delete("/api/v1/rules/copy").status_code == 204
    assert client.delete("/api/v1/rules/copy").status_code == 404

    response = client.put(RULE_URL, json=rule | {"enabled": False})
    assert response.json()["enabled"] is False
    send(client, 0, 4, 8, 12)
    assert published == []


def test_rule_with_active_signal_can_be_deleted(client, published):
    send(client, 0, 4, 8, 12)
    assert published

    assert client.delete(RULE_URL).status_code == 204


def test_metrics(client):
    send(client, 0)

    assert 'rf_observations_total{result="accepted"}' in client.get("/metrics").text
