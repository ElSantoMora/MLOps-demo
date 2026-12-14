"""Entrenamiento del Isolation Forest.

En SageMaker (contenedor scikit-learn 1.4-2, script mode) lee el canal "train" y guarda en /opt/ml/model.
En local: python ml/train.py --train data_generator/data/baseline --model-dir build/model
Las métricas se imprimen como "metric nombre=valor" para que SageMaker las capture con MetricDefinitions.
"""
import argparse
import glob
import json
import os
from pathlib import Path

import joblib
import pandas as pd

import features as F


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default=os.environ.get("SM_CHANNEL_TRAIN", "data_generator/data/baseline"))
    ap.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR", "build/model"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n-estimators", type=int, default=300)
    a, _ = ap.parse_known_args()

    files = sorted(glob.glob(os.path.join(a.train, "*.csv")))
    if not files:
        raise SystemExit(f"no hay CSV en {a.train}")
    windows = pd.concat([F.hourly_features(F.normalize(pd.read_csv(p, dtype=str))) for p in files])
    bundle = F.train(windows, seed=a.seed, n_estimators=a.n_estimators)

    out = Path(a.model_dir)
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, out / "model.joblib")
    metrics = {**bundle["metrics"], "threshold": bundle["threshold"], "train_days": len(files)}
    (out / "metrics.json").write_text(json.dumps({**metrics, "sklearn_version": bundle["sklearn_version"]}, indent=2))
    for k, v in metrics.items():
        print(f"metric {k}={v}")
    print(f"scikit-learn {bundle['sklearn_version']}, modelo en {out / 'model.joblib'}")


if __name__ == "__main__":
    main()
