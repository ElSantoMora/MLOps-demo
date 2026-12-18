import subprocess
import sys

import pandas as pd
import pytest

from conftest import ROOT
from generate import COLS


def hour(d):
    return pd.to_datetime(d["timestamp"], format="%m/%d/%Y, %I:%M:%S %p").dt.hour


def checkin_rule_values(d):
    """pandas equivalent of the columns the Glue job adds for the check-in rules."""
    key = d["confirmation_code"] + "|" + d["flight_id"]
    done = set(key[d["event.type"] == "checkin.completed"])
    has_checkin = key[d["event.type"] == "checkin.boarding_pass_issued"].isin(done).mean()
    st = d[d["event.type"] == "checkin.started"]
    before = (pd.to_datetime(st["departure_date"] + " " + st["departure_time"])
              - pd.to_datetime(st["timestamp"], format="%m/%d/%Y, %I:%M:%S %p")).dt.total_seconds() / 3600
    return has_checkin, before.between(1, 24).mean()


def test_files_and_schema(data_dir, read):
    assert len(list((data_dir / "baseline").glob("*.csv"))) == 14
    assert len(COLS) == 28
    assert list(read("S0").columns) == list(COLS)


def test_event_ids_unique(read):
    for name in ("events_2026-11-30", "S0", "S4"):
        ids = read(name)["event.id"]
        assert ids.is_unique, name


def test_s1_is_a_cut_file(read):
    """Incomplete load: ~40% of the rows arrive, and they are the first complete hours of the day."""
    s1, s0 = read("S1"), read("S0")
    assert 0.35 < len(s1) / len(s0) < 0.45
    assert sorted(hour(s1).unique()) == list(range(hour(s1).max() + 1))  # from 00:00, without gaps
    assert hour(s1).max() < 12


def test_s2_drops_flight_id_in_bookings(read):
    b = read("S2")
    booking = b[b["event.type"].str.startswith("booking.")]
    assert 0.25 < (booking["flight_id"] == "").mean() < 0.35
    s0 = read("S0")
    assert (s0[s0["event.type"].str.startswith("booking.")]["flight_id"] == "").sum() == 0


def test_s3_inflates_prices(read):
    mean = lambda d: pd.to_numeric(d["total_price"].replace("", None)).mean()
    assert mean(read("S3")) > 3 * mean(read("S0"))


def test_s4_spike_is_jfk_lax_afternoon(read):
    d = read("S4")
    unav = d[d["event.type"] == "booking.seats_unavailable"]
    in_spike = unav[hour(d)[unav.index].between(13, 16)]
    assert len(in_spike) / len(unav) > 0.5  # 4 of 24 hours hold more than half
    assert (in_spike["origin"] == "New York (JFK)").mean() > 0.7


def test_deterministic(tmp_path, data_dir):
    subprocess.run([sys.executable, str(ROOT / "data_generator" / "generate.py"), "--out", str(tmp_path)], check=True)
    for p in (data_dir / "scenarios").glob("*.csv"):
        assert (tmp_path / "scenarios" / p.name).read_bytes() == p.read_bytes()


def test_s4_passes_data_quality_metrics(data_dir, read):
    """Only the model should detect S4: completeness and mean price within the history (|z| < 2)."""
    def stats(d):
        return d["flight_id"].ne("").mean(), pd.to_numeric(d["total_price"].replace("", None)).mean()
    base = pd.DataFrame([stats(pd.read_csv(p, dtype=str, keep_default_na=False))
                         for p in sorted((data_dir / "baseline").glob("*.csv"))])
    s4 = stats(read("S4"))
    for i in range(2):
        assert abs((s4[i] - base[i].mean()) / base[i].std()) < 2


def test_checkin_funnel_s0(read):
    d = read("S0")
    c = d[d["event.type"].str.startswith("checkin.")]["event.type"].value_counts()
    assert c["checkin.completed"] == c["checkin.boarding_pass_issued"]
    assert 0.01 < c["checkin.failed"] / c["checkin.started"] < 0.05
    assert d.loc[d["event.type"] == "checkin.documents_validated", "origin"].eq("Mexico City (MEX)").all()


@pytest.mark.parametrize("name", ["events_2026-11-30", "events_2026-12-07", "S0", "S1", "S4", "S6", "S7"])
def test_checkin_rules_pass(read, name):
    has_checkin, in_window = checkin_rule_values(read(name))
    assert has_checkin > 0.99 and in_window > 0.99


def test_s8_breaks_boarding_pass_rule(read):
    has_checkin, in_window = checkin_rule_values(read("S8"))
    assert has_checkin < 0.99 and in_window > 0.99


def test_s6_fails_only_international_doc_validation(read):
    d = read("S6")
    f = d[(d["event.type"] == "checkin.failed") & hour(d).between(10, 13)]
    assert (f["checkin.failure_reason"] == "DOC_VALIDATION").mean() > 0.9
    assert (f["origin"] == "Mexico City (MEX)").mean() > 0.9


def test_s7_missing_passes_only_app_afternoon(read):
    d = read("S7")
    key = d["confirmation_code"] + "|" + d["flight_id"]
    passes = set(key[d["event.type"] == "checkin.boarding_pass_issued"])
    done = d[d["event.type"] == "checkin.completed"]
    missing = done[~key[done.index].isin(passes)]
    assert len(missing) > 50
    assert (missing["checkin.channel"] == "app").all() and hour(d)[missing.index].between(15, 18).all()


LIVE_DATES = ["2026-12-15", "2026-12-16", "2026-12-17"]


def test_s9_files_only_for_the_live_runs(data_dir):
    names = sorted(p.name for p in (data_dir / "scenarios").glob("*.csv"))
    assert names == [f"S{i}_2026-12-14.csv" for i in range(9)] + [f"S9_{d}.csv" for d in LIVE_DATES]
    files = [(data_dir / "scenarios" / f"S9_{d}.csv").read_bytes() for d in LIVE_DATES]
    assert len(set(files)) == 3  # another date and another seed: different data


@pytest.mark.parametrize("date", LIVE_DATES)
def test_s9_combines_s2_s3_s7_and_keeps_row_count(data_dir, date):
    d = pd.read_csv(data_dir / "scenarios" / f"S9_{date}.csv", dtype=str, keep_default_na=False)
    history = [len(pd.read_csv(p, dtype=str)) for p in (data_dir / "baseline").glob("*.csv")]
    assert abs(len(d) - sum(history) / len(history)) <= 2  # DetectAnomalies "RowCount" must pass
    bookings = d[d["event.type"].str.startswith("booking.")]
    assert (bookings["flight_id"] != "").mean() < 0.95  # S2: completeness rule fails
    assert d.loc[d["total_price"] != "", "total_price"].astype(float).mean() > 1000  # S3: price rule fails
    assert all(v > 0.99 for v in checkin_rule_values(d))  # check-in rules pass
    key = d["confirmation_code"] + "|" + d["flight_id"]
    passes = set(key[d["event.type"] == "checkin.boarding_pass_issued"])
    done = d[d["event.type"] == "checkin.completed"]
    missing = done[~key[done.index].isin(passes)]
    assert len(missing) > 50 and (missing["checkin.channel"] == "app").all()  # S7
