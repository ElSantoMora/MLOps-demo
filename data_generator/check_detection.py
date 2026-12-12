#!/usr/bin/env python3
"""Prueba local del modelo (requiere pandas y scikit-learn). Uso: python3 check_detection.py data"""
import glob, sys
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


def windows(path):
    d = pd.read_csv(path, dtype=str)
    d["h"] = pd.to_datetime(d.timestamp, format="%m/%d/%Y, %I:%M:%S %p").dt.floor("h")
    c = pd.crosstab(d.h, d["event.type"])
    pay, un = c["booking.payment_initiated"], c.get("booking.seats_unavailable", 0 * c.iloc[:, 0])
    zero = d[d.results_count == "0.00"].groupby("h").size().reindex(c.index, fill_value=0)
    return pd.DataFrame({"unav_count": un, "unav_rate": un / (pay + 5),
                         "zero_rate": zero / (c["flight.searched"] + 5)})


def incident_hours(flags):
    """Solo cuentan 2 o mas horas seguidas."""
    hours = [h.hour for h in flags]
    return [h for h in hours if h - 1 in hours or h + 1 in hours]


root = sys.argv[1]
train = pd.concat([windows(p) for p in sorted(glob.glob(root + "/baseline/*.csv"))])
model = IsolationForest(n_estimators=300, random_state=0).fit(train)
threshold = np.quantile(model.score_samples(train), 0.02)
for p in sorted(glob.glob(root + "/scenarios/*.csv")):
    w = windows(p)
    print(p.split("/")[-1], incident_hours(w.index[model.score_samples(w) < threshold]) or "sin incidente")
