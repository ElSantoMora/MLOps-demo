import io
import json

import pytest

import handler
from incident import build_incident

BASE = {"correlation_id": "booking_events-2026-12-14-s1-abc", "dataset": "booking_events",
        "batch_date": "2026-12-14", "scenario": "S1", "job_run_id": "jr_1", "row_count": 1200,
        "quarantined": False, "model": None,
        "rules": [{"rule": 'IsComplete "event_id"', "kind": "rule", "outcome": "Passed"}]}
MODEL = {"source": "isolation_forest", "model_version": 1, "anomalous_windows": ["13:00", "14:00"],
         "reason": "unav_count", "top_route": "JFK-LAX", "sample": [{"event_id": "x"}]}


def with_(**kw):
    return {**BASE, **kw}


def test_s0_no_incident():
    assert build_incident(BASE, "t") is None


def test_anomaly_only_is_medium():
    s = with_(rules=BASE["rules"] + [{"rule": 'DetectAnomalies "RowCount"', "kind": "anomaly",
                                      "outcome": "Failed", "message": "RowCount 1200 fuera de rango"}])
    inc = build_incident(s, "2026-12-15T10:00:00Z")
    assert inc["severity"] == "medium"
    assert inc["findings"] == [{"source": "glue_dq_anomaly", "rule": 'DetectAnomalies "RowCount"',
                                "message": "RowCount 1200 fuera de rango"}]
    assert inc["correlation_id"] == BASE["correlation_id"]
    assert inc["schema_version"] == "1.0"


def test_model_only_is_medium():
    inc = build_incident(with_(model=MODEL), "t")
    assert inc["severity"] == "medium" and inc["findings"] == [MODEL]


def test_static_rule_failure_is_high():
    s = with_(quarantined=True, model=MODEL,
              rules=[{"rule": 'Completeness "flight_id" > 0.95', "kind": "rule", "outcome": "Failed"}])
    inc = build_incident(s, "t")
    assert inc["severity"] == "high" and inc["quarantined"] is True
    assert [f["source"] for f in inc["findings"]] == ["glue_dq_rule", "isolation_forest"]


class FakeS3:
    def __init__(self, summary):
        self.summary, self.puts = summary, {}

    def get_object(self, Bucket, Key):
        assert Key == "results/jr_1.json"
        return {"Body": io.BytesIO(json.dumps(self.summary).encode())}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.puts[Key] = json.loads(Body)


EVENT = {"detail": {"jobName": "demo", "jobRunId": "jr_1", "state": "SUCCEEDED"}}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("BUCKET", "b")
    monkeypatch.delenv("SOBA_WEBHOOK_URL", raising=False)


def test_handler_writes_incident(monkeypatch, env):
    fake = FakeS3(with_(model=MODEL))
    monkeypatch.setattr(handler, "s3", fake)
    out = handler.handler(EVENT)
    key = "incidents/booking_events-2026-12-14-s1-abc.json"
    assert out["incident"] == key and out["severity"] == "medium"
    assert fake.puts[key]["findings"] == [MODEL]


def test_handler_no_incident_writes_nothing(monkeypatch, env):
    fake = FakeS3(BASE)
    monkeypatch.setattr(handler, "s3", fake)
    assert handler.handler(EVENT)["incident"] is None and fake.puts == {}


def test_handler_ignores_other_states(env):
    assert handler.handler({"detail": {"jobRunId": "jr_1", "state": "FAILED"}}) == {"incident": None}


def test_webhook_failure_does_not_raise(monkeypatch, env):
    monkeypatch.setattr(handler, "s3", FakeS3(with_(model=MODEL)))
    monkeypatch.setenv("SOBA_WEBHOOK_URL", "http://127.0.0.1:9/nada")
    assert handler.handler(EVENT)["severity"] == "medium"


def test_logs_carry_correlation_id(monkeypatch, env, caplog):
    monkeypatch.setattr(handler, "s3", FakeS3(with_(model=MODEL)))
    with caplog.at_level("INFO"):
        handler.handler(EVENT)
    msgs = [json.loads(r.getMessage()) for r in caplog.records if r.name == "root"]
    assert msgs and all(m["correlation_id"] == BASE["correlation_id"] for m in msgs)
