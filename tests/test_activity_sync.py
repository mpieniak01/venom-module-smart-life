from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from venom_module_smart_home import activity_diagnostics
from venom_module_smart_home.activity_store import activity_data
from venom_module_smart_home.api import activity_sync

TEST_SECRET = "test activity signing key " * 2 + "local"
PATH = activity_sync.SYNC_PATH


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    file = tmp_path / "secret"
    file.write_text(TEST_SECRET + "\n", encoding="utf-8")
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE", str(file))
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_TIMEZONE", "  ")
    monkeypatch.delenv("VENOM_SMART_HOME_ACTIVITY_SYNC_GENERATION", raising=False)
    db = tmp_path / "activity.sqlite3"
    monkeypatch.setattr(activity_sync, "resolve_module_state_path", lambda **_: db)
    return TestClient(activity_sync.create_app(), base_url="https://testserver"), db


def _signed(body: bytes) -> dict[str, str]:
    signature = hmac.new(TEST_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Signature": f"sha256={signature}", "Content-Type": "application/json"}


def _post(client, payload, **kwargs):
    body = json.dumps(payload).encode()
    return client.post(PATH, content=body, headers=_signed(body), **kwargs)


def _envelope(at, sequence, *totals):
    return {
        "timestamp": at,
        "source": "health_connect",
        "sequence": sequence,
        "daily_totals": totals,
    }


def test_persists_idempotent_daily_totals_and_keeps_source(receiver):
    client, db = receiver
    first = _envelope(
        "2026-01-03T11:00:00Z",
        5,
        {"date": "2026-01-03", "distance_meters": 1813.5, "steps": 3012},
    )
    first["distance"] = [{"meters": 999999, "source": "other"}]
    accepted = _post(client, first)
    assert accepted.status_code == 204
    assert accepted.headers["Cache-Control"] == "no-store"
    with closing(sqlite3.connect(db)) as db_connection:
        before = db_connection.execute(
            "SELECT COUNT(*), MAX(imported_at) FROM activity_records"
        ).fetchone()
    assert _post(client, first).status_code == 204
    with closing(sqlite3.connect(db)) as db_connection:
        assert (
            db_connection.execute(
                "SELECT COUNT(*), MAX(imported_at) FROM activity_records"
            ).fetchone()
            == before
        )
    assert before[0] == 2

    at = datetime(2026, 1, 3, 12, tzinfo=UTC)
    result = activity_data(db, "7d", "Europe/Warsaw", now=at)
    series = {s["metric"]: s for s in result["series"]}
    assert result["last_imported_at"] is None
    assert result["last_synced_at"] == "2026-01-03T11:00:00.000000+00:00"
    assert series["distance"]["source"] == "health_connect"
    assert series["distance"]["latest"]["value"] == 1813.5
    assert series["distance"]["latest"]["partial"] is True
    assert series["steps"]["latest"]["value"] == 3012
    assert activity_data(db, "24h", "Europe/Warsaw", now=at)["series"] == []



def test_short_view_uses_todays_sync_total_and_fresh_source_intervals(receiver):
    client, db = receiver
    payload = _envelope(
        "2026-01-03T19:42:00Z",
        5,
        {"date": "2026-01-02", "steps": 9999},
        {"date": "2026-01-03", "steps": 1295, "distance_meters": 460},
    )
    payload["steps"] = [
        {"uuid": "xiaomi", "source": "com.xiaomi.wearable", "count": 10,
         "start_time": "2026-01-03T18:00:00Z", "end_time": "2026-01-03T18:29:59Z"},
        {"uuid": "phone", "source": "com.android.healthconnect.phone.test", "count": 28,
         "start_time": "2026-01-03T15:26:00Z", "end_time": "2026-01-03T15:26:36Z"},
    ]
    assert _post(client, payload).status_code == 204
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executemany(
            """
            INSERT INTO activity_records
                (metric, source, external_id, start_at, end_at, value, details)
            VALUES ('steps', 'mi_fitness', ?, ?, ?, ?, '{}')
            """,
            [
                (record_id, f"2026-01-03T{start}.000000+00:00",
                 f"2026-01-03T{end}.000000+00:00", value)
                for record_id, start, end, value in [
                    ("manual", "07:00:00", "07:30:00", 547),
                    ("overlap", "17:55:00", "18:05:00", 600),
                    ("adjacent", "18:29:59", "18:30:00", 2),
                ]
            ],
        )

    now = datetime(2026, 1, 3, 20, 47, tzinfo=UTC)
    result = activity_data(db, "24h", "Europe/Warsaw", now=now)
    assert result["today_totals"]["steps"] == {
        "value": 1295, "unit": "steps", "at": "2026-01-03T19:42:00.000000+00:00",
    }
    assert result["today_totals"]["distance"]["value"] == 460
    steps = [series for series in result["series"] if series["metric"] == "steps"]
    assert {series["source"]: series["latest"]["value"] for series in steps} == {
        "android": 28,
        "mi_fitness": 12,
    }
    xiaomi = next(series for series in steps if series["source"] == "mi_fitness")
    assert [point["value"] for point in xiaomi["points"]] == [547, *([None] * 10), 12]
    assert all(series["synced"] for series in steps)
    assert result["last_measurement_at"] == "2026-01-03T18:30:00.000000+00:00"

    after_midnight = activity_data(
        db, "24h", "Europe/Warsaw", now=datetime(2026, 1, 3, 23, 1, tzinfo=UTC)
    )
    assert after_midnight["today_totals"] == {}
    assert after_midnight["series"] == result["series"]

def test_retains_raw_intervals_and_new_health_metrics_without_changing_daily_total(receiver):
    client, db = receiver
    sample = {"uuid": "sample", "source": "com.xiaomi.wearable", "time": "2026-01-03T08:00:00Z"}
    payload = _envelope("2026-01-03T11:00:00Z", 5, {"date": "2026-01-03", "steps": 30})
    payload.update({
        "steps": [{"uuid": "interval", "source": sample["source"], "count": 60,
                   "start_time": sample["time"], "end_time": "2026-01-03T08:01:00Z"}],
        "skin_temperature": [{**sample, "delta_celsius": -0.5, "baseline_celsius": 32}],
        "blood_pressure": [{**sample, "systolic": 119, "diastolic": 79}],
        "resting_heart_rate": [{**sample, "bpm": 53}],
    })
    assert _post(client, payload).status_code == 204
    assert _post(client, payload).status_code == 204
    with closing(sqlite3.connect(db)) as connection:
        records = {metric: (value, json.loads(details)) for metric, value, details
                   in connection.execute("SELECT metric, value, details FROM activity_records")}
    assert set(records) == {
        "steps", "steps_sample", "skin_temperature_delta", "blood_pressure", "resting_heart_rate",
    }
    assert records["steps_sample"][0] == 60
    assert records["steps_sample"][1]["origin"] == sample["source"]
    assert records["skin_temperature_delta"][0] == -0.5
    assert records["skin_temperature_delta"][1]["baseline_celsius"] == 32
    assert records["blood_pressure"][1]["diastolic"] == 79
    at = datetime(2026, 1, 3, 12, tzinfo=UTC)
    result = activity_data(db, "7d", "Europe/Warsaw", now=at)
    assert {series["metric"]: series["latest"]["value"] for series in result["series"]} == {
        "steps": 30, "resting_heart_rate": 53,
    }
    later = _envelope("2026-01-03T12:00:00Z", 6)
    later["deleted_records"] = [{"type": "steps", "uuid": "interval"}]
    assert _post(client, later).status_code == 204
    assert _post(client, payload).status_code == 204
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute(
            "SELECT metric, value FROM activity_records WHERE metric LIKE 'steps%'"
        ).fetchall() == [("steps", 30)]


def test_keeps_open_phone_intervals_without_blocking_complete_records(receiver):
    client, db = receiver
    payload = _envelope("2026-01-03T11:00:00Z", 6, {"date": "2026-01-03", "steps": 30})
    payload["steps"] = [{
        "uuid": "phone-interval", "count": 30,
        "start_time": "2026-01-03T09:00:00Z", "end_time": "2026-01-03T12:30:00Z",
    }]
    assert _post(client, payload).status_code == 204
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute(
            "SELECT end_at, json_extract(details, '$.partial') FROM activity_records "
            "WHERE metric = 'steps_sample'"
        ).fetchone() == ("2026-01-03T12:30:00.000000+00:00", 1)
    at = datetime(2026, 1, 3, 14, tzinfo=UTC)
    result = activity_data(db, "7d", "Europe/Warsaw", now=at)
    assert result["series"][0]["latest"]["value"] == 30
    assert result["last_measurement_at"] is None


def test_invalid_research_group_is_rejected(receiver):
    client, _ = receiver
    payload = _envelope("2026-01-03T11:00:00Z", 5)
    payload["body_temperature"] = None
    assert _post(client, payload).status_code == 422


def test_reorders_snapshots_by_sequence_without_losing_backfill(receiver):
    client, db = receiver
    for at, sequence, days in [
        ("2026-01-03T11:00:00Z", 40, [{"date": "2026-01-03", "distance_meters": 500}]),
        ("2026-01-03T10:59:00Z", 41, [{"date": "2026-01-03", "distance_meters": 900}]),
        ("2026-01-03T12:00:00Z", 40, [{"date": "2026-01-03", "distance_meters": 300}]),
        (
            "2026-01-03T10:00:00Z",
            39,
            [
                {"date": "2026-01-03", "distance_meters": 100},
                {"date": "2026-01-02", "distance_meters": 0},
            ],
        ),
        ("2026-01-04T08:00:00Z", 1, [{"date": "2026-01-03", "distance_meters": 999}]),
    ]:
        assert _post(client, _envelope(at, sequence, *days)).status_code == 204
    result = activity_data(db, "7d", "Europe/Warsaw", now=datetime(2026, 1, 4, 12, tzinfo=UTC))
    points = result["series"][0]["points"]
    assert [(p["day"], p["value"], p["partial"]) for p in points] == [
        ("2026-01-02", 0, False),
        ("2026-01-03", 900, True),
    ]


def test_uses_the_senders_local_day_at_midnight(receiver):
    client, db = receiver
    payload = _envelope("2026-01-03T22:15:00Z", 5, {"date": "2026-01-04", "distance_meters": 500})
    assert _post(client, {**payload, "timezone": "Venom/Invalid"}).status_code == 422
    assert _post(client, {**payload, "timezone": "Europe/Athens"}).status_code == 204
    result = activity_data(db, "7d", "Europe/Warsaw", now=datetime(2026, 1, 5, 12, tzinfo=UTC))
    point = result["series"][0]["points"][-1]
    assert (point["day"], point["partial"]) == ("2026-01-04", True)


def test_refuses_unsigned_tampered_and_plain_http_requests(receiver):
    client, db = receiver
    data = b'{"test":true,"source":"health_connect"}'
    assert client.post(PATH, content=data).status_code == 401
    assert client.post(PATH, content=data + b" ", headers=_signed(data)).status_code == 401
    assert (
        client.post("http://testserver" + PATH, content=data, headers=_signed(data)).status_code
        == 403
    )
    assert client.post(PATH, content=data, headers=_signed(data)).status_code == 204
    assert not db.exists()


@pytest.mark.parametrize(
    "totals",
    [
        [{"date": "2026-01-04", "distance_meters": 1}],
        [{"date": "2026-01-03", "distance_meters": -10}],
        [{"date": "2026-01-03", "steps": True}],
        [{"date": "2026-01-03", "steps": 2**64}],
        [{"date": "2026-01-03", "distance_meters": 1e100}],
        [{"date": "2026-01-03"}, {"date": "2026-01-03", "distance_meters": 1}],
    ],
)
def test_bad_daily_totals_fail_without_persisting(receiver, totals):
    client, db = receiver
    response = _post(client, _envelope("2026-01-03T11:00:00Z", 1, *totals))
    assert response.status_code == 422
    assert response.json() == {"detail": "invalid_activity_snapshot"}
    assert not db.exists()


def test_enforces_size_limit_for_declared_and_streamed_bodies(receiver, monkeypatch):
    client, db = receiver
    monkeypatch.setattr(activity_sync, "_MAX_BYTES", 10)
    data = b'{"test":true,"source":"health_connect"}'
    assert client.post(PATH, content=data, headers=_signed(data)).status_code == 413
    parts = iter([data[:8], data[8:]])
    assert client.post(PATH, content=parts, headers=_signed(data)).status_code == 413
    assert not db.exists()


def test_retry_can_succeed_after_storage_failure(receiver, monkeypatch):
    client, db = receiver
    payload = _envelope(
        "2026-01-03T11:00:00Z",
        1,
        {"date": "2026-01-03", "distance_meters": 1500},
    )
    original = activity_diagnostics.upsert_records

    def fail(connection, records):
        original(connection, records)
        raise sqlite3.OperationalError("storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(activity_diagnostics, "upsert_records", fail)
        assert _post(client, payload).status_code == 503
    assert activity_data(db, "all", "Europe/Warsaw")["series"] == []
    assert _post(client, payload).status_code == 204


def test_receiver_requires_a_signing_secret(monkeypatch, tmp_path):
    monkeypatch.delenv("VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_FILE"):
        activity_sync.create_app()
    file = tmp_path / "short"
    file.write_text("too short", encoding="utf-8")
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE", str(file))
    with pytest.raises(RuntimeError, match="32"):
        activity_sync.create_app()


@pytest.mark.parametrize("version", [1, 2])
def test_receives_life_dashboard_health_data_in_a_legacy_store(receiver, version):
    client, db = receiver
    assert (
        _post(
            client,
            _envelope("2026-01-03T08:00:00Z", 5, {"date": "2026-01-02", "distance_meters": 1200}),
        ).status_code
        == 204
    )
    with closing(sqlite3.connect(db)) as connection, connection:
        if version == 1:
            connection.execute("DROP TABLE activity_health_deletions")
            connection.execute("PRAGMA user_version=1")
        else:
            connection.execute("ALTER TABLE activity_health_deletions DROP COLUMN generation")
            connection.execute("PRAGMA user_version=2")
        connection.execute(
            "UPDATE activity_records SET details = json_remove(details, '$.generation')"
        )
    assert activity_data(db, "all", "Europe/Warsaw")["series"][0]["latest"]["value"] == 1200

    payload = _envelope(
        "2026-01-03T12:00:00Z",
        6,
        {
            "date": "2026-01-03",
            "steps": 3200,
            "active_calories": 217.5,
            "total_calories": 1250,
        },
    )
    payload.update(
        {
            "steps": [{"count": 999999, "source": "other"}],
            "active_calories": [{"calories": 999999, "source": "other"}],
            "heart_rate": [
                {
                    "time": "2026-01-03T08:00:00Z",
                    "bpm": 65,
                    "uuid": "pulse#1",
                    "source": "com.xiaomi.wearable",
                },
                {
                    "time": "2026-01-03T08:00:30Z",
                    "bpm": 83,
                    "uuid": "pulse#2",
                    "source": "com.xiaomi.wearable",
                },
            ],
            "oxygen_saturation": [
                {
                    "time": "2026-01-03T07:15:00Z",
                    "percentage": 96.5,
                    "uuid": "oxygen",
                    "source": "com.xiaomi.wearable",
                },
            ],
            "sleep": [
                {
                    "uuid": "night",
                    "source": "com.xiaomi.wearable",
                    "session_end_time": "2026-01-03T07:00:00Z",
                    "duration_seconds": 28800,
                    "stages": [
                        {
                            "stage": "light",
                            "start_time": "2026-01-02T23:00:00Z",
                            "end_time": "2026-01-03T03:00:00Z",
                        },
                        {
                            "stage": "awake_in_bed",
                            "start_time": "2026-01-03T03:00:00Z",
                            "end_time": "2026-01-03T03:30:00Z",
                        },
                        {
                            "stage": "rem",
                            "start_time": "2026-01-03T03:30:00Z",
                            "end_time": "2026-01-03T07:00:00Z",
                        },
                    ],
                }
            ],
            "exercise": [
                {
                    "uuid": "workout",
                    "source": "com.xiaomi.wearable",
                    "start_time": "2026-01-03T09:00:00Z",
                    "end_time": "2026-01-03T09:40:00Z",
                    "type": "79",
                    "name": "walking",
                    "title": "Poranny spacer",
                    "duration_seconds": 2400,
                    "meters": 2200.5,
                    "kcal": 105.3,
                }
            ],
        }
    )
    assert _post(client, payload).status_code == 204
    assert _post(client, payload).status_code == 204
    result = activity_data(db, "7d", "Europe/Warsaw", now=datetime(2026, 1, 3, 13, tzinfo=UTC))
    series = {row["metric"]: row for row in result["series"]}
    assert {metric: row["latest"]["value"] for metric, row in series.items()} == {
        "steps": 3200,
        "distance": 1200,
        "active_calories": 217.5,
        "total_calories": 1250,
        "heart_rate": 74,
        "spo2": 96.5,
        "sleep": 450,
    }
    assert series["heart_rate"]["writer"] == "mi_fitness"
    assert series["sleep"]["writer"] == "mi_fitness"
    assert "writer" not in series["steps"]
    assert result["sleep_sessions"][0]["writer"] == "mi_fitness"
    assert series["heart_rate"]["points"][-1]["count"] == 2
    assert series["heart_rate"]["points"][-1]["low"] == 65
    assert series["heart_rate"]["points"][-1]["high"] == 83
    assert [item["stage"] for item in result["sleep_sessions"][0]["stages"]] == [
        "light",
        "awake_in_bed",
        "rem",
    ]
    workout = result["workouts"][0]
    assert workout["writer"] == "mi_fitness"
    assert (
        workout["label"],
        workout["title"],
        workout["minutes"],
        workout["meters"],
        workout["kcal"],
    ) == (
        "walking",
        "Poranny spacer",
        40,
        2200.5,
        105.3,
    )
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        origin = connection.execute(
            "SELECT DISTINCT json_extract(details, '$.origin') FROM activity_records "
            "WHERE day IS NULL"
        ).fetchall()
        assert origin == [("com.xiaomi.wearable",)]


def test_series_with_unattributed_measurements_does_not_claim_a_single_writer(receiver):
    client, db = receiver
    payload = _envelope("2026-01-03T11:00:00Z", 5)
    payload["heart_rate"] = [
        {
            "time": "2026-01-03T08:00:00Z",
            "bpm": 65,
            "uuid": "xiaomi#1",
            "source": "com.xiaomi.wearable",
        },
        {"time": "2026-01-03T08:01:00Z", "bpm": 70, "uuid": "other#1"},
    ]
    assert _post(client, payload).status_code == 204
    result = activity_data(db, "7d", "Europe/Warsaw", now=datetime(2026, 1, 3, 13, tzinfo=UTC))
    assert "writer" not in result["series"][0]


def test_deletions_handle_sample_groups_delayed_messages_and_restoration(receiver):
    client, db = receiver
    now = datetime(2026, 1, 3, 13, tzinfo=UTC)
    first = {
        "source": "health_connect",
        "timestamp": "2026-01-03T10:00:00Z",
        "sequence": 4,
        "heart_rate": [
            {"time": "2026-01-03T08:00:00Z", "bpm": 65, "uuid": "pulse#1"},
            {"time": "2026-01-03T08:00:30Z", "bpm": 83, "uuid": "pulse#2"},
        ],
    }
    deletion = {
        "source": "health_connect",
        "timestamp": "2026-01-03T09:00:00Z",
        "sequence": 5,
        "deleted_records": [{"type": "heart_rate", "uuid": "pulse"}],
    }
    assert _post(client, first).status_code == 204
    assert _post(client, deletion).status_code == 204
    delayed_deletion = {**deletion, "sequence": 3, "timestamp": "2026-01-03T11:00:00Z"}
    assert _post(client, delayed_deletion).status_code == 204
    assert _post(client, first).status_code == 204
    removed = activity_data(db, "24h", "Europe/Warsaw", now=now)
    assert removed["series"] == []
    assert removed["last_synced_at"] == "2026-01-03T09:00:00.000000+00:00"
    revived = {
        **first,
        "timestamp": "2026-01-03T08:30:00Z",
        "sequence": 6,
        "heart_rate": [{"time": "2026-01-03T08:00:00Z", "bpm": 72, "uuid": "pulse#1"}],
    }
    assert _post(client, revived).status_code == 204
    assert _post(client, {**deletion, "timestamp": "2026-01-03T12:00:00Z"}).status_code == 204
    assert activity_data(db, "24h", "Europe/Warsaw", now=now)["series"][0]["latest"]["value"] == 72


@pytest.mark.parametrize(("wire_type", "field", "stored_metric"), [
    ("skin_temperature", "delta_celsius", "skin_temperature_delta"),
    ("speed", "meters_per_second", "speed"),
    ("power", "watts", "power"),
    ("steps_cadence", "steps_per_minute", "steps_cadence"),
    ("cycling_pedaling_cadence", "rpm", "cycling_pedaling_cadence"),
])
def test_parent_deletion_prevents_sample_replay(receiver, wire_type, field, stored_metric):
    client, db = receiver
    sample = {"uuid": "parent#12", "time": "2026-01-03T08:00:00Z", field: 10}
    first = _envelope("2026-01-03T10:00:00Z", 4) | {wire_type: [sample]}
    deletion = _envelope("2026-01-03T10:10:00Z", 5) | {
        "deleted_records": [{"type": wire_type, "uuid": "parent"}],
    }
    assert _post(client, first).status_code == 204
    assert _post(client, deletion).status_code == 204
    assert _post(client, first).status_code == 204
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("SELECT metric FROM activity_records").fetchall() == []
    revived = _envelope("2026-01-03T10:20:00Z", 6) | {wire_type: [{**sample, field: 12}]}
    assert _post(client, revived).status_code == 204
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("SELECT metric, value FROM activity_records").fetchall() == [
            (stored_metric, 12),
        ]


def test_new_install_can_sync_with_a_reset_counter(receiver, monkeypatch):
    client, db = receiver
    old = _envelope(
        "2026-01-03T12:00:00Z", 80,
        {"date": "2026-01-02", "steps": 800}, {"date": "2026-01-03", "steps": 800},
    )
    old["deleted_records"] = [{"type": "heart_rate", "uuid": "pulse"}]
    assert _post(client, old).status_code == 204
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("ALTER TABLE activity_health_deletions DROP COLUMN generation")
        connection.execute("PRAGMA user_version=2")
        connection.execute(
            "UPDATE activity_records SET details = json_remove(details, '$.generation')"
        )

    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_SYNC_GENERATION", "1")
    with TestClient(activity_sync.create_app(), base_url="https://testserver") as replacement:
        new = _envelope("2026-01-03T11:00:00Z", 1, {"date": "2026-01-03", "steps": 1200})
        new["heart_rate"] = [{"time": "2026-01-03T08:00:00Z", "bpm": 65, "uuid": "pulse#1"}]
        assert _post(replacement, new).status_code == 204

    result = activity_data(db, "7d", "Europe/Warsaw", now=datetime(2026, 1, 3, 13, tzinfo=UTC))
    series = {row["metric"]: row for row in result["series"]}
    steps = [point["value"] for point in series["steps"]["points"] if point["value"] is not None]
    assert steps == [800, 1200]
    assert series["heart_rate"]["latest"]["value"] == 65


def test_empty_wait_and_out_of_scope_health_data_are_not_stored(receiver):
    client, db = receiver
    assert _post(client, {"source": "health_connect", "writeback": {}}).status_code == 204
    assert _post(client, {"source": "health_connect", "nutrition": [{}]}).status_code == 204
    assert not db.exists()


def test_heart_delivery_diagnostics_log_safe_metadata(receiver, caplog):
    client, db = receiver
    caplog.set_level("INFO", logger="uvicorn.error")
    payload = _envelope("2026-01-03T11:00:00Z", 20)
    payload["_diagnostics"] = {"heart_rate": {
        "permission_granted": True, "raw_record_count": 8, "filtered_record_count": 0,
        "raw_max_time": "2026-01-03T09:00:00+01:00",
        "raw_latest_modified_time": "2026-01-03T08:03:00Z",
        "last_sync": "2026-01-03T10:00:00Z",
        "error": "private text",
    }}
    assert _post(client, payload).status_code == 204
    assert "heart_rate_present=False samples=None" in caplog.text
    assert "permission=True raw=8 filtered=0 read_error=True" in caplog.text
    assert "raw_max_time=2026-01-03T08:00:00+00:00" in caplog.text
    assert "raw_latest_modified_time=2026-01-03T08:03:00+00:00" in caplog.text
    assert "last_sync=2026-01-03T10:00:00+00:00" in caplog.text
    assert activity_data(db, "24h", "UTC")["sync_reports"][0]["rows"][0]["raw"] == 8
    caplog.clear()
    payload["_diagnostics"] = {"heart_rate": {
        "raw_record_count": "private text", "raw_max_time": "private text",
        "last_sync": "2026-01-03T10:00:00",
    }}
    payload["heart_rate"] = [{"time": "2026-01-03T08:00:00Z", "bpm": 76, "uuid": "private id"}]
    assert _post(client, payload).status_code == 204
    assert "heart_rate_present=True samples=1" in caplog.text
    assert "raw_max_time=None raw_latest_modified_time=None last_sync=None" in caplog.text
    assert "private" not in caplog.text
    assert "bpm" not in caplog.text


def test_delivery_reports_format_sources_skips_and_retention(receiver):
    client, db = receiver
    moment = "2026-01-03T11:00:00Z"
    payload = _envelope(moment, 7, {"date": "2026-01-03", "distance_meters": 10, "new": 1})
    payload.update({
        "heart_rate": [{"time": moment, "bpm": 83, "uuid": "privateUUID",
                        "source": "com.xiaomi.wearable", "extra": "privateValue"}],
        "backfill": True, "window_start": moment, "window_end": moment, "window_complete": True,
        "pulseV2": [{"timestamp": moment, "samples": [{"value": 999}],
                     "source": "android", "private key": None}],
        "weight": [{"no_uuid": 1}],
        "_diagnostics": {"heart_rate": {"raw_record_count": 8, "filtered_record_count": 1,
                         "raw_max_time": moment}, "speed": {"error": "privateError",
                         "permission_granted": False, "raw_max_time": "invalid"}},
    })
    for saved in (1, 0):
        assert _post(client, payload).status_code == 204
        report = activity_data(db, "24h", "UTC")["sync_reports"][0]
        assert "private" not in json.dumps(report)
        rows = {r["key"]: r for r in report["rows"]}
        heart = rows["heart_rate"]
        assert heart["saved"] == saved and heart["recognized"] == heart["received"] == 1
        assert heart["origins"] == {"mi_fitness": 1} and "?" in heart["fields"]
        assert heart["first"] == heart["last"] == heart["raw_latest"]
        assert not {"backfill", "window_start", "window_end", "window_complete"}.intersection(rows)
        assert not any(
            k in json.dumps(report) for k in ("pulseV2", "extra", "samples", "daily_totals.new")
        )
        assert rows["?"]["metric"] is None
        assert rows["?"]["origins"] == {"android": 1}
        assert "?[]" in rows["?"]["fields"]
        assert rows["weight"]["recognized"] == 0
        assert rows["daily_totals.distance_meters"]["saved"] == saved
        assert rows["daily_totals.?"]["metric"] is None
        assert rows["speed"]["denied"] and rows["speed"]["error"]
    for seq in range(8, 41):
        assert _post(client, {"source": "health_connect", "timestamp": moment,
                              "sequence": seq, "future": [{}]}).status_code == 204
    reports = activity_data(db, "24h", "UTC")["sync_reports"]
    assert len(reports) == 32 and reports[0]["sequence"] == 40
    assert reports[-1]["sequence"] == 9
