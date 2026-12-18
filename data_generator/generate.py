#!/usr/bin/env python3
"""Synthetic data with the sftk-airlines bizevents schema.
Usage: python3 generate.py [--out data] [--seed 42] [--events-per-day 3000] [--days 14] [--live-runs 3]"""
import argparse, csv, random, statistics, string
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

COLS = ("timestamp,event.provider,passengers,results_count,origin,departure_date,event.type,destination,"
        "event.id,event.kind,dt.openpipeline.source,dt.openpipeline.pipelines,total_price,flight_id,"
        "baggage_count,baggage_price,confirmation_code,passenger_name,seat_number,seat_selected,"
        "seat_category,seat_extra_cost,seat_code,user_id,email,"
        # new check-in columns (defined by the team; there is no reference in the backend)
        "departure_time,checkin.channel,checkin.failure_reason").split(",")
CITY = {"JFK": "New York", "LAX": "Los Angeles", "MIA": "Miami", "ORD": "Chicago", "MEX": "Mexico City",
        "SFO": "San Francisco", "DFW": "Dallas", "BOS": "Boston"}
ROUTES = {("JFK", "LAX"): 360, ("LAX", "MIA"): 350, ("MIA", "ORD"): 280, ("MEX", "MIA"): 310,
          ("LAX", "JFK"): 400, ("ORD", "DFW"): 220, ("SFO", "BOS"): 380, ("JFK", "MIA"): 240}
# traffic per hour of the day
HOURS = [3, 2, 2, 2, 2, 3, 4, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 6, 6, 6, 5, 5, 4, 3]
P_UNAVAILABLE = 0.03   # assumption: normal rate of unavailable seats per payment attempt
P_ZERO = 0.30          # assumption: searches with no results
UTC_OFFSET = timedelta(hours=6)
CHECKIN_SEED = 42  # set by main() from --seed
SCENARIOS = {"S0": "dia normal", "S1": "carga incompleta (el archivo se corta; llega ~40% de las filas)",
             "S2": "30% de eventos de booking sin flight_id", "S3": "total_price en otra moneda (x18) en 30%",
             "S4": "pico de seats_unavailable en JFK-LAX, 13:00 a 17:00",
             "S5": "pico de busquedas sin resultados, 09:00 a 12:00",
             "S6": "falla la validacion de documentos en vuelos internacionales, 10:00 a 14:00",
             "S7": "la app no emite el pase de abordar tras completar el check-in, 15:00 a 19:00",
             "S8": "pases de abordar sin check-in completado (4% de los pasajeros)",
             "S9": "combinado S2 + S3 + S7: reservas sin flight_id, precios x18 y la app sin pase de abordar"}
# Combined scenarios: the failures of each listed scenario in a single file (for the live run).
PARTS = {"S9": {"S2", "S3", "S7"}}


def has(scenario, part):
    """True if the scenario injects the failure of `part` (itself or as part of a combined scenario)."""
    return scenario == part or part in PARTS.get(scenario, ())

# ---- check-in ----
# One flight per route and day (same flight_id as in the bookings). Two international routes from MEX
# are added to the check-in itinerary only: searches and bookings do not change, so S0-S5 stay the same.
CHECKIN_ROUTES = list(ROUTES) + [("MEX", "JFK"), ("MEX", "LAX")]
PAX_PER_FLIGHT = (110, 160)
CHANNELS = {"app": 45, "web": 30, "kiosk": 15, "counter": 10}   # kiosk and counter only in the last 3 h
P_CHECKIN_FAIL = 0.03      # assumption: normal failure per attempt
P_CHECKIN_RETRY = 0.5      # assumption: retries after a failure
P_CHECKIN_ABANDON = 0.02   # assumption: starts and does not finish
FAIL_REASONS = {"SEAT_UNAVAILABLE": 40, "TIMEOUT": 35, "PAYMENT_PENDING": 25}  # DOC_VALIDATION handled separately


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


def is_international(route):
    return "MEX" in route


def departure(route, dep_day):
    """Fixed departure time per route and day, between 06:00 and 22:45."""
    r = random.Random(f"dep-{route}-{dep_day:%Y-%m-%d}")
    return dep_day + timedelta(hours=r.randint(6, 22), minutes=r.choice([0, 15, 30, 45]))


def checkin_events(d, day, seed, scenario=None):
    """Check-ins with a timestamp on `day`: flights departing that day and the next (window from 24 h to 1 h).

    All of a passenger's randomness is drawn before looking at the day and the scenario, with one seed per flight:
    the same passenger behaves the same in the file of any day and scenario, except for what the scenario changes.
    """
    for dep_day in (day, day + timedelta(days=1)):
        for route in CHECKIN_ROUTES:
            dep = departure(route, dep_day)
            fr = random.Random(f"{seed}-checkin-{route}-{dep_day:%Y-%m-%d}")
            fid = flight_id(route, dep_day.date().isoformat())
            o, dest = route
            where = dict(origin=f"{CITY[o]} ({o})", destination=f"{CITY[dest]} ({dest})", flight_id=fid,
                         departure_date=dep_day.date().isoformat(), departure_time=f"{dep:%H:%M}")
            intl = is_international(route)
            for _ in range(fr.randint(*PAX_PER_FLIGHT)):
                u = fr.random()
                hours_before = fr.uniform(22, 24) if u < 0.35 else fr.uniform(3, 22) if u < 0.8 else fr.uniform(1, 3)
                t = dep - timedelta(hours=hours_before, milliseconds=fr.randrange(1000))
                channel = fr.choices(list(CHANNELS), list(CHANNELS.values()))[0]
                if hours_before > 3 and channel in ("kiosk", "counter"):
                    channel = fr.choice(["app", "web"])
                code = "SFTK" + "".join(fr.choices(string.ascii_uppercase + string.digits, k=14))
                name = f"Test Passenger {fr.randrange(100000)}"
                seat = f"{fr.randint(10, 30)}{fr.choice('ABCDEF')}"
                u_fail, u_retry, u_abandon, u_orphan = fr.random(), fr.random(), fr.random(), fr.random()
                normal_reason = fr.choices(list(FAIL_REASONS), list(FAIL_REASONS.values()))[0]
                if intl and fr.random() < 0.4:
                    normal_reason = "DOC_VALIDATION"
                retry_after = timedelta(minutes=fr.uniform(10, 40))
                if t.date() != day.date() or t.hour == 23 and t.minute >= 58:
                    continue  # this passenger belongs to another day's file
                pax = dict(where, confirmation_code=code, passenger_name=name, **{"checkin.channel": channel})
                attempt(d, t, pax, seat, intl, u_fail, normal_reason, u_abandon, u_orphan, scenario)
                if u_fail < fail_prob(t, intl, scenario) and u_retry < P_CHECKIN_RETRY:
                    t2 = t + retry_after
                    if t2.date() == day.date() and t2 <= dep - timedelta(hours=1):  # check-in closes 1 h before
                        attempt(d, t2, pax, seat, intl, 1.0 if scenario != "S6" else u_fail, normal_reason,
                                1.0, u_orphan, scenario)


def fail_prob(t, intl, scenario):
    if scenario == "S6" and intl and 10 <= t.hour < 14:
        return 0.6
    return P_CHECKIN_FAIL


def attempt(d, t, pax, seat, intl, u_fail, normal_reason, u_abandon, u_orphan, scenario):
    """One check-in attempt: started -> (documents) -> seat -> completed -> boarding pass."""
    step = lambda s: t + timedelta(seconds=s)
    s6 = scenario == "S6" and intl and 10 <= t.hour < 14
    failed = u_fail < fail_prob(t, intl, scenario)
    reason = "DOC_VALIDATION" if s6 else normal_reason
    if scenario == "S8" and u_orphan < 0.04:  # boarding pass without a completed check-in
        d.emit(step(1), "checkin.boarding_pass_issued", seat_number=seat, **pax)
        return
    d.emit(t, "checkin.started", **pax)
    if u_abandon < P_CHECKIN_ABANDON:
        return
    if intl:
        if failed and reason == "DOC_VALIDATION":
            d.emit(step(20), "checkin.failed", **pax, **{"checkin.failure_reason": reason})
            return
        d.emit(step(20), "checkin.documents_validated", **pax)
    if failed:
        d.emit(step(35), "checkin.failed", **pax, **{"checkin.failure_reason": reason})
        return
    d.emit(step(35), "checkin.seat_confirmed", seat_number=seat, **pax)
    d.emit(step(45), "checkin.completed", seat_number=seat, **pax)
    if has(scenario, "S7") and pax["checkin.channel"] == "app" and 15 <= t.hour < 19:
        return  # the app does not issue the pass
    d.emit(step(47), "checkin.boarding_pass_issued", seat_number=seat, **pax)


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
        # The spike does not change the booking conversion: that way S4 moves neither completeness nor the
        # mean price, and only the model detects it (adjustment of December 13).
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
            continue  # abandon
        code = "SFTK" + "".join(rng.choices(string.ascii_uppercase + string.digits, k=14))
        d.emit(step(60), "booking.created", total_price=f"{total:.2f}", baggage_count=f"{bags:.2f}",
               confirmation_code=code, passenger_name=f"Test Passenger {rng.randrange(100000)}",
               seat_number=seat, seat_selected="true", **where)
        d.emit(step(75), "booking.payment_initiated", total_price=f"{total:.2f}", **where)
        unavailable = rng.random() < (0.75 if spike else P_UNAVAILABLE)
        if unavailable:
            d.emit(step(75.1), "booking.seats_unavailable", **where)
            if rng.random() < (0.7 if spike else 0.3):  # retry
                d.emit(step(95), "booking.payment_initiated", total_price=f"{total:.2f}", **where)
                if spike:
                    d.emit(step(95.1), "booking.seats_unavailable", **where)
    checkin_events(d, day, CHECKIN_SEED, scenario)  # after the bookings: does not alter their randomness
    rows = d.rows
    if scenario == "S1":
        # The file is cut off: only the first hours of the day arrive, until 40% of the rows are gathered.
        # That lowers RowCount without distorting the hourly rates (random sampling breaks the
        # check-in completed / boarding pass pairs and the model would confuse it with S7).
        rows = sorted(rows, key=lambda r: r["_t"])[:int(len(rows) * 0.4)]
        last = rows[-1]["_t"].replace(minute=0, second=0, microsecond=0)
        rows = [r for r in rows if r["_t"] < last]
    for r in rows:
        if has(scenario, "S2") and r["event.type"].startswith("booking.") and rng.random() < 0.30:
            r["flight_id"] = ""
        if has(scenario, "S3") and r["total_price"] and rng.random() < 0.30:
            r["total_price"] = f"{float(r['total_price']) * 18:.2f}"
    return sorted(rows, key=lambda r: r["_t"], reverse=True)


def checkin_count(day):
    """Check-in events of a normal day (they depend on neither the scenario nor the bookings rng)."""
    d = Day(day, None)
    checkin_events(d, day, CHECKIN_SEED)
    return len(d.rows)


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
    # Live runs: the combined scenario S9 on the days after 2026-12-14 (one per session: test, rehearsal,
    # presentation), each with its own date and seed so the Data Quality history never sees the same day twice.
    ap.add_argument("--live-runs", type=int, default=3)
    a = ap.parse_args()
    global CHECKIN_SEED
    CHECKIN_SEED = a.seed
    out, start = Path(a.out), datetime(2026, 11, 30)
    history_rows = []
    for i in range(a.days):
        day = start + timedelta(days=i)
        rng = random.Random(f"{a.seed}-{i}")
        rows = build(day, rng, int(a.events_per_day * rng.uniform(0.95, 1.05)))
        history_rows.append(len(rows))
        write(out / "baseline" / f"events_{day:%Y-%m-%d}.csv", rows)
    # Set 2026-12-14: S0 to S8, each an alternate version of the same day (original seeds, files unchanged).
    day = start + timedelta(days=a.days)
    for s in SCENARIOS:
        if s not in PARTS:
            write(out / "scenarios" / f"{s}_{day:%Y-%m-%d}.csv", build(day, random.Random(f"{a.seed}-{s}"),
                                                                        a.events_per_day, s))
    for k in range(1, a.live_runs + 1):
        day = start + timedelta(days=a.days + k)
        # Check-in varies by date (passengers per flight); bookings are adjusted so the day has the
        # history's average volume and DetectAnomalies "RowCount" does not flag it.
        target = round(statistics.mean(history_rows) - checkin_count(day))
        for s in PARTS:
            seed = f"{a.seed}-{s}-{day:%Y-%m-%d}"
            rows = build(day, random.Random(seed), target, s)
            # S7 removes boarding passes, so the file falls short of the average: add the missing rows
            # as bookings (same seed, so the check-in part does not change).
            rows = build(day, random.Random(seed), target + round(statistics.mean(history_rows)) - len(rows), s)
            write(out / "scenarios" / f"{s}_{day:%Y-%m-%d}.csv", rows)
    with (out / "scenarios.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "description", "detected_by", "anomalous_hours"])
        expected = {"S0": ("ninguno", ""), "S1": ("Glue DQ RowCount", ""), "S2": ("Glue DQ Completeness", ""),
                    "S3": ("Glue DQ Mean total_price", ""), "S4": ("modelo", "13 14 15 16"), "S5": ("modelo", "9 10 11"),
                    "S6": ("modelo", "10 11 12 13"), "S7": ("modelo", "15 16 17 18"),
                    "S8": ("Glue DQ boarding pass sin check-in", ""),
                    "S9": ("Glue DQ Completeness + Mean total_price + modelo", "15 16 17 18")}
        w.writerows([k, v, *expected[k]] for k, v in SCENARIOS.items())


if __name__ == "__main__":
    main()
