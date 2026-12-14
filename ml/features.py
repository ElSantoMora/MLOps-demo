"""Features por hora, entrenamiento y scoring del Isolation Forest.

Este mismo módulo lo usan el training job de SageMaker, el Glue job (scoring) y las pruebas locales,
para que las features sean idénticas en todos lados. Solo depende de numpy, pandas y scikit-learn.
"""
import re

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest

FEATURES = ["unav_count", "unav_rate", "zero_rate"]
THRESHOLD_QUANTILE = 0.02   # percentil 2 del score de entrenamiento
MIN_CONSECUTIVE_HOURS = 2   # solo hay incidente con 2 o más horas seguidas
SAMPLE_SIZE = 5
TS_FORMAT = "%m/%d/%Y, %I:%M:%S %p"
UNAVAILABLE, PAYMENT, SEARCH = "booking.seats_unavailable", "booking.payment_initiated", "flight.searched"


def normalize(df):
    """Columnas con guion bajo (event.type -> event_type), como las deja el Glue job, y columna de hora."""
    df = df.rename(columns=lambda c: c.replace(".", "_"))
    df = df.copy()
    df["hour"] = pd.to_datetime(df["timestamp"], format=TS_FORMAT).dt.floor("h")
    return df


def hourly_features(df):
    """Una fila por hora con eventos. Recibe la salida de normalize()."""
    counts = pd.crosstab(df["hour"], df["event_type"])
    zeros = 0 * counts.iloc[:, 0]
    pay = counts[PAYMENT] if PAYMENT in counts else zeros
    unav = counts[UNAVAILABLE] if UNAVAILABLE in counts else zeros
    searches = counts[SEARCH] if SEARCH in counts else zeros
    zero = (df[df["results_count"].astype(str) == "0.00"].groupby("hour").size()
            .reindex(counts.index, fill_value=0))
    return pd.DataFrame({"unav_count": unav, "unav_rate": unav / (pay + 5),
                         "zero_rate": zero / (searches + 5)})[FEATURES].astype(float)


def train(features, seed=0, n_estimators=300):
    """Entrena con las ventanas normales y devuelve un bundle serializable con joblib."""
    model = IsolationForest(n_estimators=n_estimators, random_state=seed).fit(features[FEATURES])
    scores = model.score_samples(features[FEATURES])
    return {
        "model": model,
        "threshold": float(np.quantile(scores, THRESHOLD_QUANTILE)),
        "features": FEATURES,
        "train_mean": features[FEATURES].mean().to_dict(),
        "train_std": features[FEATURES].std(ddof=0).replace(0, 1e-9).to_dict(),
        "sklearn_version": sklearn.__version__,
        "metrics": {"train_windows": int(len(features)),
                    "train_flag_rate": float((scores < np.quantile(scores, THRESHOLD_QUANTILE)).mean()),
                    "threshold_quantile": THRESHOLD_QUANTILE},
    }


def score(bundle, features):
    """Agrega score, flagged y la feature que más se desvía (z-score contra el entrenamiento)."""
    out = features.copy()
    out["score"] = bundle["model"].score_samples(features[bundle["features"]])
    out["flagged"] = out["score"] < bundle["threshold"]
    z = pd.DataFrame({f: (features[f] - bundle["train_mean"][f]) / bundle["train_std"][f]
                      for f in bundle["features"]})
    out["reason"] = z.abs().idxmax(axis=1)
    return out


def incident_hours(scored):
    """Horas marcadas que tienen al menos una vecina marcada (2 o más horas seguidas)."""
    hours = sorted(h.hour for h in scored.index[scored["flagged"]])
    return [h for h in hours if h - 1 in hours or h + 1 in hours]


def _route(value):
    m = re.search(r"\(([A-Z]{3})\)", value or "")
    return m.group(1) if m else (value or "")


def _top_route(routes, min_share=0.3):
    """Ruta dominante solo si concentra al menos min_share de los eventos; si el pico no es de una ruta, None."""
    if not len(routes):
        return None
    share = routes.value_counts(normalize=True)
    return share.index[0] if share.iloc[0] >= min_share else None


def model_finding(df, bundle, model_version=None):
    """Hallazgo del modelo para el resumen del Glue job, o None si no hay incidente.

    df es la salida de normalize(). El hallazgo lleva horas, motivo, ruta principal y una muestra de eventos.
    """
    scored = score(bundle, hourly_features(df))
    hours = incident_hours(scored)
    if not hours:
        return None
    flagged = scored[scored.index.hour.isin(hours)]
    reason = flagged["reason"].mode().iloc[0]
    in_hours = df[df["hour"].dt.hour.isin(hours)]
    if reason == "zero_rate":
        events = in_hours[(in_hours["event_type"] == SEARCH) & (in_hours["results_count"].astype(str) == "0.00")]
    else:
        events = in_hours[in_hours["event_type"] == UNAVAILABLE]
    routes = events["origin"].map(_route) + "-" + events["destination"].map(_route)
    return {
        "source": "isolation_forest",
        "model_version": model_version,
        "anomalous_windows": [f"{h:02d}:00" for h in hours],
        "reason": reason,
        "top_route": _top_route(routes),
        "min_score": round(float(flagged["score"].min()), 4),
        "threshold": round(bundle["threshold"], 4),
        "sample": [{"event_id": e} for e in events["event_id"].head(SAMPLE_SIZE)],
    }
