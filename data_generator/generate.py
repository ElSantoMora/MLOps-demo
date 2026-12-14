#!/usr/bin/env python3
"""Datos sinteticos con el esquema de los bizevents de sftk-airlines.
Uso: python3 generate.py [--out data] [--seed 42] [--events-per-day 3000] [--days 14]"""
import argparse, csv, random, string
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

COLS = ("timestamp,event.provider,passengers,results_count,origin,departure_date,event.type,destination,"
        "event.id,event.kind,dt.openpipeline.source,dt.openpipeline.pipelines,total_price,flight_id,"
        "baggage_count,baggage_price,confirmation_code,passenger_name,seat_number,seat_selected,"
        "seat_category,seat_extra_cost,seat_code,user_id,email").split(",")
CITY = {"JFK": "New York", "LAX": "Los Angeles", "MIA": "Miami", "ORD": "Chicago", "MEX": "Mexico City",
        "SFO": "San Francisco", "DFW": "Dallas", "BOS": "Boston"}
ROUTES = {("JFK", "LAX"): 360, ("LAX", "MIA"): 350, ("MIA", "ORD"): 280, ("MEX", "MIA"): 310,
          ("LAX", "JFK"): 400, ("ORD", "DFW"): 220, ("SFO", "BOS"): 380, ("JFK", "MIA"): 240}
# trafico por hora del dia
HOURS = [3, 2, 2, 2, 2, 3, 4, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 6, 6, 6, 5, 5, 4, 3]
P_UNAVAILABLE = 0.03   # supuesto: tasa normal de asientos no disponibles por intento de pago
P_ZERO = 0.30          # supuesto: busquedas sin resultados
UTC_OFFSET = timedelta(hours=6)
SCENARIOS = {"S0": "dia normal", "S1": "carga incompleta (40% de las filas)",
             "S2": "30% de eventos de booking sin flight_id", "S3": "total_price en otra moneda (x18) en 30%",
             "S4": "pico de seats_unavailable en JFK-LAX, 13:00 a 17:00",
             "S5": "pico de busquedas sin resultados, 09:00 a 12:00"}


def fmt_ts(t):
    h = t.hour % 12 or 12
    return f"{t.month}/{t.day}/{t.year}, {h}:{t:%M:%S} {'AM' if t.hour < 12 else 'PM'}"


class Day:
    def __init__(self, day, rng):
        self.day, self.rng, self.rows, self.ids = day, rng, [], set()

    def emit(self, t, etype, **f):
        ms = int((t + UTC_OFFSET - datetime(1970, 1, 1)).total_seconds() * 1000)
        while (etype, ms) in self.ids:
            ms += 1
        self.ids.add((etype, ms))
        row = dict.fromkeys(COLS, "")
        row.update({"timestamp": fmt_ts(t), "event.provider": "sftk-airlines-backend", "event.type": etype,
                    "event.id": f"{etype}-{ms}", "event.kind": "BIZ_EVENT",
                    "dt.openpipeline.source": "/api/v2/bizevents/ingest",
                    "dt.openpipeline.pipelines": "bizevents:default"})
        row.update(f)
        row["_t"] = t
        self.rows.append(row)


def flight_id(route, dep):
    r = random.Random(f"{route}{dep}")
    return "cm" + "".join(r.choices(string.ascii_lowercase + string.digits, k=23))


def build(day, rng, target, scenario=None):
    d = Day(day, rng)
    while len(d.rows) < target:
        hour = rng.choices(range(24), HOURS)[0]
        t = day + timedelta(hours=hour, seconds=rng.randrange(3600), milliseconds=rng.randrange(1000))
        route = rng.choice(list(ROUTES))
        spike = scenario == "S4" and 13 <= hour < 17 and rng.random() < 0.6
        if spike:
            route = ("JFK", "LAX")
        o, dest = route
        dep = (day + timedelta(days=rng.randint(1, 45))).date().isoformat()
        p_zero = 0.85 if scenario == "S5" and 9 <= hour < 12 else P_ZERO
        found = 0 if rng.random() < p_zero else 1
        search = dict(origin=o, destination=dest, departure_date=dep, passengers="1.00",
                      results_count=f"{found:.2f}")
        d.emit(t, "flight.searched", **search)
        if rng.random() < 0.02:
            n = rng.randrange(10000)
            d.emit(t + timedelta(seconds=2), "auth.login_success", user_id=f"user{n:05d}",
                   email=f"user{n}@example.com")
        # El pico no cambia la conversión a booking: así S4 no mueve la completitud ni la media de precio
        # y solo lo detecta el modelo (ajuste del 13 de diciembre).
        if not found or rng.random() > 0.22:
            continue
        fid = flight_id(route, dep)
        where = dict(origin=f"{CITY[o]} ({o})", destination=f"{CITY[dest]} ({dest})", flight_id=fid)
        bags = rng.choices([0, 1, 2], [35, 45, 20])[0]
        seat = f"{rng.randint(10, 30)}{rng.choice('ABCDEF')}"
        total = ROUTES[route] + 30 * bags + rng.choice([-20, -10, 0, 0, 10, 20])
        step = lambda s: t + timedelta(seconds=s, milliseconds=rng.randrange(1000))
        d.emit(step(20), "booking.passenger_submitted", **where)
        d.emit(step(35), "booking.seat_selected", flight_id=fid, seat_category="Standard",
               seat_extra_cost="10.00", seat_code=seat)
        d.emit(step(45), "booking.baggage_confirmed", flight_id=fid, baggage_count=f"{bags:.2f}",
               baggage_price=f"{30 * bags:.2f}")
        if rng.random() < 0.10:
            continue  # abandono
        code = "SFTK" + "".join(rng.choices(string.ascii_uppercase + string.digits, k=14))
        d.emit(step(60), "booking.created", total_price=f"{total:.2f}", baggage_count=f"{bags:.2f}",
               confirmation_code=code, passenger_name=f"Test Passenger {rng.randrange(100000)}",
               seat_number=seat, seat_selected="true", **where)
        d.emit(step(75), "booking.payment_initiated", total_price=f"{total:.2f}", **where)
        unavailable = rng.random() < (0.75 if spike else P_UNAVAILABLE)
        if unavailable:
            d.emit(step(75.1), "booking.seats_unavailable", **where)
            if rng.random() < (0.7 if spike else 0.3):  # reintento
                d.emit(step(95), "booking.payment_initiated", total_price=f"{total:.2f}", **where)
                if spike:
                    d.emit(step(95.1), "booking.seats_unavailable", **where)
    rows = d.rows
    if scenario == "S1":
        rows = rng.sample(rows, int(len(rows) * 0.4))
    for r in rows:
        if scenario == "S2" and r["event.type"].startswith("booking.") and rng.random() < 0.30:
            r["flight_id"] = ""
        if scenario == "S3" and r["total_price"] and rng.random() < 0.30:
            r["total_price"] = f"{float(r['total_price']) * 18:.2f}"
    return sorted(rows, key=lambda r: r["_t"], reverse=True)


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--events-per-day", type=int, default=3000)
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    out, start = Path(a.out), datetime(2026, 11, 30)
    for i in range(a.days):
        day = start + timedelta(days=i)
        rng = random.Random(f"{a.seed}-{i}")
        write(out / "baseline" / f"events_{day:%Y-%m-%d}.csv",
              build(day, rng, int(a.events_per_day * rng.uniform(0.95, 1.05))))
    day = start + timedelta(days=a.days)
    for s in SCENARIOS:  # cada escenario es una version alterna del mismo dia siguiente
        rng = random.Random(f"{a.seed}-{s}")
        write(out / "scenarios" / f"{s}_{day:%Y-%m-%d}.csv", build(day, rng, a.events_per_day, s))
    with (out / "scenarios.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "description", "detected_by", "anomalous_hours"])
        expected = {"S0": ("ninguno", ""), "S1": ("Glue DQ RowCount", ""), "S2": ("Glue DQ Completeness", ""),
                    "S3": ("Glue DQ Mean total_price", ""), "S4": ("modelo", "13 14 15 16"), "S5": ("modelo", "9 10 11")}
        w.writerows([k, v, *expected[k]] for k, v in SCENARIOS.items())


if __name__ == "__main__":
    main()
