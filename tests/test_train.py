import json
import subprocess
import sys

import joblib

from conftest import ROOT


def test_train_script_writes_bundle_and_metrics(tmp_path, data_dir):
    out = subprocess.run([sys.executable, str(ROOT / "ml" / "train.py"), "--train", str(data_dir / "baseline"),
                          "--model-dir", str(tmp_path)], check=True, capture_output=True, text=True).stdout
    bundle = joblib.load(tmp_path / "model.joblib")
    metrics = json.loads((tmp_path / "metrics.json").read_text())
    assert bundle["sklearn_version"] == "1.4.2" == metrics["sklearn_version"]
    assert metrics["train_days"] == 14 and metrics["train_windows"] > 300
    assert "metric threshold=" in out  # formato que lee MetricDefinitions en SageMaker
