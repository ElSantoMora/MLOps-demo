import subprocess
import sys

import pandas as pd

from conftest import ROOT
from generate import COLS


def test_files_and_schema(data_dir, read):
    assert len(list((data_dir / "baseline").glob("*.csv"))) == 14
    assert sorted(p.name[:2] for p in (data_dir / "scenarios").glob("*.csv")) == [f"S{i}" for i in range(6)]
    assert len(COLS) == 25
    assert list(read("S0").columns) == list(COLS)


def test_event_ids_unique(read):
    for name in ("events_2026-11-30", "S0", "S4"):
        ids = read(name)["event.id"]
        assert ids.is_unique, name


def test_s1_has_40_percent_of_rows(read):
    assert 0.35 < len(read("S1")) / len(read("S0")) < 0.45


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
    hour = pd.to_datetime(d["timestamp"], format="%m/%d/%Y, %I:%M:%S %p").dt.hour
    unav = d[d["event.type"] == "booking.seats_unavailable"]
    in_spike = unav[hour[unav.index].between(13, 16)]
    assert len(in_spike) / len(unav) > 0.5  # 4 de 24 horas concentran más de la mitad
    assert (in_spike["origin"] == "New York (JFK)").mean() > 0.7


def test_deterministic(tmp_path, data_dir):
    subprocess.run([sys.executable, str(ROOT / "data_generator" / "generate.py"), "--out", str(tmp_path)], check=True)
    for p in (data_dir / "scenarios").glob("*.csv"):
        assert (tmp_path / "scenarios" / p.name).read_bytes() == p.read_bytes()


def test_s4_passes_data_quality_metrics(data_dir, read):
    """S4 solo debe detectarlo el modelo: completitud y media de precio dentro de la historia (|z| < 2)."""
    def stats(d):
        return d["flight_id"].ne("").mean(), pd.to_numeric(d["total_price"].replace("", None)).mean()
    base = pd.DataFrame([stats(pd.read_csv(p, dtype=str, keep_default_na=False))
                         for p in sorted((data_dir / "baseline").glob("*.csv"))])
    s4 = stats(read("S4"))
    for i in range(2):
        assert abs((s4[i] - base[i].mean()) / base[i].std()) < 2
