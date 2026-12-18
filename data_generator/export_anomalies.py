#!/usr/bin/env python3
"""Reference workbooks for the demo: one Excel per scenario CSV, with the anomalies highlighted.

Each workbook has two sheets:
  <scenario>    the CSV exactly as it is (same 28 columns, same order, same values, same row order);
                light red rows = events the Isolation Forest used as evidence for its finding;
                dark red cells = values that break a Data Quality rule (empty flight_id, inflated price,
                boarding pass without check-in).
  How to find   what was injected, the expected result in Glue and in the incident, and the filters to
                reach the anomaly with the CSV open in Excel.

The model is trained locally on the 14 baseline days with ml/features.py (same code and thresholds as the
SageMaker training job). The workbooks are a reference for the presenter; the demo shows the CSV itself.

Usage: python data_generator/export_anomalies.py [--data data_generator/data] [--out demo_backup/excel]
"""
import argparse
import glob
import sys
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import features as F  # noqa: E402
from generate import COLS, PARTS, SCENARIOS  # noqa: E402

FONT = "Arial"
MODEL_FILL = PatternFill("solid", start_color="F8CBAD")      # light red: model evidence row
RULE_FILL = PatternFill("solid", start_color="C00000")       # dark red: value that breaks a rule
RULE_FONT = Font(name=FONT, bold=True, color="FFFFFF")
PRICE_LIMIT = 1000  # normal prices top out at 480; the S3 failure multiplies them by 18


def read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def has(sid, part):
    return sid == part or part in PARTS.get(sid, ())


def hours_of(df):
    return pd.to_datetime(df["timestamp"], format=F.TS_FORMAT).dt.hour


def model_evidence(df, finding):
    """Rows the model uses to explain its finding (same logic as features.model_finding)."""
    if finding is None:
        return pd.Series(False, index=df.index)
    hours = [int(h[:2]) for h in finding["anomalous_windows"]]
    in_hours = hours_of(df).isin(hours)
    etype = df["event.type"]
    reason = finding["reason"]
    if reason == "ci_fail_rate":
        return in_hours & (etype == F.CI_FAILED)
    if reason == "ci_bp_gap":
        with_pass = set(df.loc[in_hours & (etype == F.CI_BOARDING_PASS), "confirmation_code"])
        return in_hours & (etype == F.CI_COMPLETED) & ~df["confirmation_code"].isin(with_pass)
    if reason == "zero_rate":
        return in_hours & (etype == F.SEARCH) & (df["results_count"] == "0.00")
    return in_hours & (etype == F.UNAVAILABLE)


def rule_cells(df, sid):
    """{column: mask} of the values that break a static Data Quality rule."""
    cells = {}
    if has(sid, "S2"):
        cells["flight_id"] = df["event.type"].str.startswith("booking.") & (df["flight_id"] == "")
    if has(sid, "S3"):
        price = pd.to_numeric(df["total_price"], errors="coerce")
        cells["total_price"] = price > PRICE_LIMIT
    if has(sid, "S8"):
        key = df["confirmation_code"] + "|" + df["flight_id"]
        done = set(key[df["event.type"] == F.CI_COMPLETED])
        cells["event.type"] = (df["event.type"] == F.CI_BOARDING_PASS) & ~key.isin(done)
    return cells


def guide(sid, date, df, finding, evidence, cells):
    """Rows of the 'How to find' sheet: (text, style) pairs."""
    out = [(f"{sid} ({date}): {SCENARIOS[sid]}", "title"),
           (f"File: raw/scenarios/{sid}_{date}.csv · {len(df):,} rows · 28 columns", "note"), ("", None),
           ("Legend: light red row = event the model used as evidence; dark red cell = value that breaks a "
            "Data Quality rule. The first sheet is the CSV unchanged.", "note"), ("", None)]

    out.append(("Expected result", "h"))
    rules = []
    if sid == "S1":
        rules.append('Data quality tab: DetectAnomalies "RowCount" Failed (the file is cut off); incident medium.')
    if has(sid, "S2"):
        rules.append('Data quality tab: Mean "booking_flight_id_complete" > 0.95 Failed.')
    if has(sid, "S3"):
        rules.append('Data quality tab: Mean "total_price_num" between 100 and 1000 Failed.')
    if has(sid, "S8"):
        rules.append('Data quality tab: Mean "checkin_bp_has_checkin" > 0.99 Failed.')
    failed = len(rules)
    if not rules:
        rules.append("Data quality tab: all 7 rules Passed.")
    out += [(r, None) for r in rules]
    if finding:
        extra = ", ".join(f"{k} {finding[k]}" for k in ("top_route", "top_reason", "top_channel", "top_origin",
                                                         "affected_passengers", "affected_flights")
                          if finding.get(k) is not None)
        out.append((f"Model ({finding['detector']} detector): hours {', '.join(finding['anomalous_windows'])}; "
                    f"reason {finding['reason']}; {extra}; min score {finding['min_score']} vs threshold "
                    f"{finding['threshold']}.", None))
    else:
        out.append(("Model: no finding (results/<run>.json shows \"model\": null).", None))
    static = any(has(sid, s) for s in ("S2", "S3", "S8"))
    if static:
        out.append(("Batch goes to quarantine/ and is not written to Iceberg (not visible in Athena).", None))
    severity = "high" if static else "medium" if (finding or sid == "S1") else None
    count = failed + (1 if finding else 0)
    out.append((f"Incident: {severity} with {count} finding{'s' if count > 1 else ''}." if severity
                else "Incident: none.", None))
    out.append(("", None))

    out.append(("How to find it in the CSV (Excel: Data > Filter on the header row)", "h"))
    steps = []
    if sid == "S0":
        steps.append("Nothing to find: this is the normal day used for comparison.")
    if sid == "S1":
        last = pd.to_datetime(df["timestamp"], format=F.TS_FORMAT).max()
        steps.append(f"Sort by timestamp: the last event is {last:%I:%M %p}; nothing arrives after that hour "
                     f"({len(df):,} rows against ~8,700 on a normal day).")
    if has(sid, "S2"):
        steps.append(f"S2: filter event.type by the values that start with booking. and flight_id = (Blanks) "
                     f"-> {int(cells['flight_id'].sum())} rows. On a normal day every booking has a flight_id.")
    if has(sid, "S3"):
        steps.append(f"S3: filter total_price with Number Filters > Greater than {PRICE_LIMIT} -> "
                     f"{int(cells['total_price'].sum())} rows (normal prices go from 200 to 480; these are x18).")
    if has(sid, "S8"):
        steps.append(f"S8: filter event.type = checkin.boarding_pass_issued and look up its confirmation_code: "
                     f"{int(cells['event.type'].sum())} passes have no checkin.completed for that booking.")
    if finding:
        hours = [int(h[:2]) for h in finding["anomalous_windows"]]
        span = f"{hours[0] % 12 or 12} {'AM' if hours[0] < 12 else 'PM'} to " \
               f"{(hours[-1] + 1) % 12 or 12} {'AM' if hours[-1] + 1 < 12 else 'PM'}"
        r = finding["reason"]
        if r == "ci_bp_gap":
            steps.append(f"S7: filter event.type = checkin.completed and checkin.channel = app, and look at the "
                         f"timestamps from {span}. Pick a confirmation_code and search it (Ctrl+F): it has no "
                         f"checkin.boarding_pass_issued. {int(evidence.sum())} passengers are in that situation.")
        elif r == "ci_fail_rate":
            steps.append(f"Filter event.type = checkin.failed and checkin.failure_reason = DOC_VALIDATION: most "
                         f"rows are from {span} and from Mexico City (MEX) ({int(evidence.sum())} failures in "
                         "those hours).")
        elif r == "zero_rate":
            steps.append(f"Filter event.type = flight.searched and results_count = 0.00: from {span} almost every "
                         f"search returns nothing ({int(evidence.sum())} searches in those hours).")
        else:
            steps.append(f"Filter event.type = booking.seats_unavailable: from {span} they pile up on JFK-LAX "
                         f"({int(evidence.sum())} events in those hours, versus 0 to 2 per hour normally).")
        examples = df.loc[evidence, "confirmation_code" if r == "ci_bp_gap" else "event.id"].head(3).tolist()
        steps.append("Examples to search: " + ", ".join(examples))
    out += [(s, None) for s in steps]

    if finding:
        out += [("", None), ("Evidence events per hour", "h")]
        per_hour = hours_of(df[evidence]).value_counts().sort_index()
        out += [(f"{h:02d}:00  {n}", None) for h, n in per_hour.items()]
    return out


def write_workbook(path, sid, date, df, finding, evidence, cells):
    wb = Workbook()
    ws = wb.active
    ws.title = sid
    ws.append(COLS)
    for c in range(1, len(COLS) + 1):
        ws.cell(row=1, column=c).font = Font(name=FONT, bold=True)
    col_index = {c: i + 1 for i, c in enumerate(COLS)}
    flagged = {c: set(m[m].index) for c, m in cells.items()}
    evidence_rows = set(evidence[evidence].index)
    base_font = Font(name=FONT)
    for pos, (idx, row) in enumerate(df.iterrows(), start=2):
        ws.append(row[COLS].tolist())
        is_evidence = idx in evidence_rows
        for c in range(1, len(COLS) + 1):
            cell = ws.cell(row=pos, column=c)
            cell.font = base_font
            if is_evidence:
                cell.fill = MODEL_FILL
        for col, rows in flagged.items():
            if idx in rows:
                cell = ws.cell(row=pos, column=col_index[col])
                cell.fill, cell.font = RULE_FILL, RULE_FONT
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLS))}{ws.max_row}"
    for i, c in enumerate(COLS, 1):
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(34, len(c) + 4))
    ws.column_dimensions["A"].width = 24

    g = wb.create_sheet("How to find")
    g.column_dimensions["A"].width = 130
    for text, style in guide(sid, date, df, finding, evidence, cells):
        g.append([text])
        cell = g.cell(row=g.max_row, column=1)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.font = (Font(name=FONT, bold=True, size=14) if style == "title" else
                     Font(name=FONT, bold=True, color="1F3864", size=12) if style == "h" else
                     Font(name=FONT, italic=True, color="595959") if style == "note" else Font(name=FONT))
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data_generator/data")
    ap.add_argument("--out", default="demo_backup/excel")
    args = ap.parse_args()
    base = pd.concat([F.hourly_features(F.normalize(read(p)))
                      for p in sorted(glob.glob(f"{args.data}/baseline/*.csv"))])
    bundle = F.train(base)
    for p in sorted(glob.glob(f"{args.data}/scenarios/*.csv")):
        sid, date = Path(p).stem.split("_")
        df = read(p)
        finding = F.model_finding(F.normalize(df), bundle)
        evidence = model_evidence(df, finding)
        cells = rule_cells(df, sid)
        out = Path(args.out) / f"{sid}_{date}.xlsx"
        write_workbook(out, sid, date, df, finding, evidence, cells)
        print(out, "| model rows", int(evidence.sum()), "| rule cells",
              {c: int(m.sum()) for c, m in cells.items()})


if __name__ == "__main__":
    main()
