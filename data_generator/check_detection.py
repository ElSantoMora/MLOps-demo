#!/usr/bin/env python3
"""Prueba local del modelo con el mismo código que usan SageMaker y Glue (ml/features.py).
Requiere pandas y scikit-learn (ver requirements-dev.txt). Uso: python3 check_detection.py data"""
import glob, sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml"))
import features as F  # noqa: E402

root = sys.argv[1] if len(sys.argv) > 1 else "data"
baseline = sorted(glob.glob(root + "/baseline/*.csv"))
train = pd.concat([F.hourly_features(F.normalize(pd.read_csv(p, dtype=str))) for p in baseline])
bundle = F.train(train)
print(f"scikit-learn {bundle['sklearn_version']}, {len(train)} ventanas, umbral {bundle['threshold']:.4f}")
for p in sorted(glob.glob(root + "/scenarios/*.csv")):
    finding = F.model_finding(F.normalize(pd.read_csv(p, dtype=str)), bundle)
    name = Path(p).name
    if finding is None:
        print(name, "sin incidente")
    else:
        print(name, finding["anomalous_windows"], finding["reason"], finding["top_route"])
