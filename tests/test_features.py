import joblib
import pandas as pd
import pytest

import features as F


def rows(*events):
    """events: (hora, event.type, results_count)"""
    return pd.DataFrame([{"timestamp": f"12/14/2026, {h % 12 or 12}:05:00 {'AM' if h < 12 else 'PM'}",
                          "event.type": t, "event.id": f"{t}-{i}", "results_count": rc,
                          "origin": "New York (JFK)", "destination": "Los Angeles (LAX)"}
                         for i, (h, t, rc) in enumerate(events)])


def test_normalize_renames_dots():
    df = F.normalize(rows((13, "flight.searched", "1.00")))
    assert {"event_type", "event_id", "hour"} <= set(df.columns)


def test_hourly_features_values():
    df = F.normalize(rows((13, "booking.payment_initiated", ""), (13, "booking.payment_initiated", ""),
                          (13, "booking.seats_unavailable", ""), (13, "flight.searched", "0.00"),
                          (14, "flight.searched", "1.00")))
    f = F.hourly_features(df)
    assert list(f.columns) == F.FEATURES
    assert f.iloc[0].tolist() == pytest.approx([1, 1 / 7, 1 / 6])
    assert f.iloc[1].tolist() == pytest.approx([0, 0, 0])


def test_incident_hours_needs_two_consecutive():
    idx = pd.date_range("2026-12-14", periods=24, freq="h")
    s = pd.DataFrame({"flagged": False}, index=idx)
    s.loc[idx[[3, 9, 10, 20]], "flagged"] = True
    assert F.incident_hours(s) == [9, 10]


@pytest.mark.parametrize("name", ["S0", "S1", "S2", "S3"])
def test_no_model_incident(read, bundle, name):
    assert F.model_finding(F.normalize(read(name)), bundle) is None


def test_s4_flags_afternoon_on_jfk_lax(read, bundle):
    f = F.model_finding(F.normalize(read("S4")), bundle, model_version=1)
    assert f["anomalous_windows"] == ["13:00", "14:00", "15:00", "16:00"]
    assert f["reason"] in ("unav_count", "unav_rate")
    assert f["top_route"] == "JFK-LAX"
    assert f["model_version"] == 1
    assert 0 < len(f["sample"]) <= F.SAMPLE_SIZE
    assert all(s["event_id"].startswith("booking.seats_unavailable-") for s in f["sample"])


def test_s5_flags_morning_zero_results(read, bundle):
    f = F.model_finding(F.normalize(read("S5")), bundle)
    assert f["anomalous_windows"] == ["09:00", "10:00", "11:00"]
    assert f["reason"] == "zero_rate"


def test_bundle_roundtrip(tmp_path, read, bundle):
    joblib.dump(bundle, tmp_path / "model.joblib")
    loaded = joblib.load(tmp_path / "model.joblib")
    df = F.normalize(read("S4"))
    assert F.model_finding(df, loaded) == F.model_finding(df, bundle)
