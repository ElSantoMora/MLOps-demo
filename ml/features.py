"""Features por hora, entrenamiento y scoring de los Isolation Forest.

Hay un detector por proceso de negocio (reservas y check-in), cada uno con sus features y su umbral:
con un solo modelo para todo, una feature que se sale del rango queda diluida entre las demás.
Este mismo módulo lo usan el training job de SageMaker, el Glue job (scoring) y las pruebas locales,
para que las features sean idénticas en todos lados. Solo depende de numpy, pandas y scikit-learn.
"""
import re

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest

DETECTORS = {"booking": ["unav_count", "unav_rate", "zero_rate"],
             "checkin": ["ci_fail_rate", "ci_bp_gap"]}
FEATURES = [f for fs in DETECTORS.values() for f in fs]
CHECKIN_FEATURES = set(DETECTORS["checkin"])
THRESHOLD_QUANTILE = 0.02   # percentil 2 del score de entrenamiento
MIN_CONSECUTIVE_HOURS = 2   # solo hay incidente con 2 o más horas seguidas
SAMPLE_SIZE = 5
TS_FORMAT = "%m/%d/%Y, %I:%M:%S %p"
UNAVAILABLE, PAYMENT, SEARCH = "booking.seats_unavailable", "booking.payment_initiated", "flight.searched"
CI_STARTED, CI_FAILED, CI_COMPLETED, CI_BOARDING_PASS = ("checkin.started", "checkin.failed", "checkin.completed",
                                                        "checkin.boarding_pass_issued")
# Columnas que usa el modelo; el Glue job las pasa del DataFrame de Spark a pandas.
COLUMNS = ["timestamp", "event_type", "event_id", "results_count", "origin", "destination", "flight_id",
           "confirmation_code", "checkin_channel", "checkin_failure_reason"]


def normalize(df):
    """Columnas con guion bajo (event.type -> event_type), como las deja el Glue job, y columna de hora."""
    df = df.rename(columns=lambda c: c.replace(".", "_"))
    df = df.copy()
    df["hour"] = pd.to_datetime(df["timestamp"], format=TS_FORMAT).dt.floor("h")
    return df


def hourly_features(df):
    """Una fila por hora con eventos. Recibe la salida de normalize()."""
    counts = pd.crosstab(df["hour"], df["event_type"])
    col = lambda name: counts[name] if name in counts else 0 * counts.iloc[:, 0]
    pay, unav, searches = col(PAYMENT), col(UNAVAILABLE), col(SEARCH)
    zero = (df[df["results_count"].astype(str) == "0.00"].groupby("hour").size()
            .reindex(counts.index, fill_value=0))
    # check-in: fallas entre intentos, y check-ins completados que no recibieron pase de abordar
    started, failed, completed, passes = col(CI_STARTED), col(CI_FAILED), col(CI_COMPLETED), col(CI_BOARDING_PASS)
    return pd.DataFrame({"unav_count": unav, "unav_rate": unav / (pay + 5),
                         "zero_rate": zero / (searches + 5),
                         "ci_fail_rate": failed / (started + 5),
                         "ci_bp_gap": (completed - passes).clip(lower=0) / (completed + 5)})[FEATURES].astype(float)


def _train_detector(features, cols, seed, n_estimators):
    model = IsolationForest(n_estimators=n_estimators, random_state=seed).fit(features[cols])
    scores = model.score_samples(features[cols])
    threshold = float(np.quantile(scores, THRESHOLD_QUANTILE))
    return {"model": model, "threshold": threshold, "features": cols,
            "train_mean": features[cols].mean().to_dict(),
            "train_std": features[cols].std(ddof=0).replace(0, 1e-9).to_dict(),
            "train_flag_rate": float((scores < threshold).mean())}


def train(features, seed=0, n_estimators=300):
    """Entrena un detector por proceso con las ventanas normales; devuelve un bundle serializable con joblib."""
    detectors = {name: _train_detector(features, cols, seed, n_estimators) for name, cols in DETECTORS.items()}
    return {
        "detectors": detectors,
        "sklearn_version": sklearn.__version__,
        # threshold = umbral de reservas (nombre de la métrica de la fase 1); checkin_threshold, el de check-in
        "metrics": {"train_windows": int(len(features)),
                    "train_flag_rate": max(d["train_flag_rate"] for d in detectors.values()),
                    "threshold_quantile": THRESHOLD_QUANTILE,
                    "threshold": detectors["booking"]["threshold"],
                    "checkin_threshold": detectors["checkin"]["threshold"]},
    }


def score(detector, features):
    """Agrega score, flagged y la feature que más se desvía (z-score contra el entrenamiento)."""
    out = features.copy()
    out["score"] = detector["model"].score_samples(features[detector["features"]])
    out["flagged"] = out["score"] < detector["threshold"]
    z = pd.DataFrame({f: (features[f] - detector["train_mean"][f]) / detector["train_std"][f]
                      for f in detector["features"]})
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


def _top(values, min_share=0.6):
    """Valor dominante (motivo, canal, origen) si concentra al menos min_share; si no, None.
    En check-in se pide 60%: con 30%, MEX (3 de 10 rutas) saldría como origen de cualquier falla."""
    values = values.dropna()  # Spark deja null donde el CSV trae vacío
    values = values[values.astype(str) != ""]
    return _top_route(values, min_share)


def _checkin_events(in_hours, reason):
    """Eventos que explican un hallazgo de check-in: fallas, o check-ins completados sin pase de abordar."""
    if reason == "ci_fail_rate":
        return in_hours[in_hours["event_type"] == CI_FAILED]
    with_pass = set(in_hours.loc[in_hours["event_type"] == CI_BOARDING_PASS, "confirmation_code"])
    done = in_hours[in_hours["event_type"] == CI_COMPLETED]
    return done[~done["confirmation_code"].isin(with_pass)]


def model_finding(df, bundle, model_version=None):
    """Hallazgo del modelo para el resumen del Glue job, o None si no hay incidente.

    df es la salida de normalize(). Corre todos los detectores y devuelve el más desviado de su umbral
    (el contrato con SOBA lleva un solo hallazgo del modelo). Lleva horas, motivo, ruta y una muestra de eventos.
    """
    feats = hourly_features(df)
    best = None
    for name, detector in bundle["detectors"].items():
        scored = score(detector, feats)
        hours = incident_hours(scored)
        if not hours:
            continue
        flagged = scored[scored.index.hour.isin(hours)]
        gap = float(flagged["score"].min()) - detector["threshold"]
        if best is None or gap < best[0]:
            best = (gap, name, detector, hours, flagged)
    if best is None:
        return None
    _, name, detector, hours, flagged = best
    reason = flagged["reason"].mode().iloc[0]
    in_hours = df[df["hour"].dt.hour.isin(hours)]
    if reason in CHECKIN_FEATURES:
        events = _checkin_events(in_hours, reason)
    elif reason == "zero_rate":
        events = in_hours[(in_hours["event_type"] == SEARCH) & (in_hours["results_count"].astype(str) == "0.00")]
    else:
        events = in_hours[in_hours["event_type"] == UNAVAILABLE]
    routes = events["origin"].map(_route) + "-" + events["destination"].map(_route)
    checkin = reason in CHECKIN_FEATURES
    finding = {
        "source": "isolation_forest",
        "model_version": model_version,
        "detector": name,
        "anomalous_windows": [f"{h:02d}:00" for h in hours],
        "reason": reason,
        "top_route": _top(routes) if checkin else _top_route(routes),
        "min_score": round(float(flagged["score"].min()), 4),
        "threshold": round(detector["threshold"], 4),
        "sample": [{"event_id": e} for e in events["event_id"].head(SAMPLE_SIZE)],
    }
    if checkin:  # campos opcionales del contrato: solo en hallazgos de check-in
        finding.update({
            "process": "checkin",
            "top_reason": _top(events["checkin_failure_reason"]) if reason == "ci_fail_rate" else "BOARDING_PASS_NOT_ISSUED",
            "top_channel": _top(events["checkin_channel"]),
            "top_origin": _top(events["origin"].map(_route)),
            "affected_passengers": int(events["confirmation_code"].nunique()),
            "affected_flights": int(events["flight_id"].nunique()),
        })
    return finding
