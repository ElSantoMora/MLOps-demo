#!/usr/bin/env python3
"""Excel workbook for the demo: where the Isolation Forest detectors found anomalies.

Trains locally on the 14 baseline days with ml/features.py (same code and metrics as the SageMaker
training job), scores the model scenarios of one set and writes:
  Summary        one row per scenario with the finding (same fields as the incident)
  Hourly scores  24 hours per scenario: features, score, threshold and incident hours highlighted
  S4..S7 events  the scenario's events; red = evidence events, yellow = other events in the incident hours

Usage: python data_generator/export_anomalies.py [--date 2026-12-14] [--data data_generator/data] [--out demo_backup]
"""
import argparse
import glob
import sys
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml"))
import features as F  # noqa: E402

SCENARIOS = {
    "S4": "Seats-unavailable spike on JFK-LAX, 13:00 to 17:00",
    "S5": "Spike of searches with no results, 09:00 to 12:00",
    "S6": "Check-in fails with DOC_VALIDATION on flights from MEX, 10:00 to 14:00",
    "S7": "The app does not issue the boarding pass, 15:00 to 19:00",
}
EVENT_COLUMNS = ["timestamp", "event.type", "event.id", "origin", "destination", "flight_id", "departure_time",
                 "results_count", "total_price", "confirmation_code", "checkin.channel", "checkin.failure_reason"]

FONT = "Arial"
RED = PatternFill("solid", start_color="F4B6B6")
YELLOW = PatternFill("solid", start_color="FFF2CC")
HEADER = PatternFill("solid", start_color="1F3864")
GREY = PatternFill("solid", start_color="EDEDED")
THIN = Border(bottom=Side(style="thin", color="BFBFBF"))


def read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def evidence_mask(df, finding):
    """Rows the model uses to explain the finding, with the same logic as features.model_finding()."""
    hours = [int(h[:2]) for h in finding["anomalous_windows"]]
    in_hours = df["hour"].dt.hour.isin(hours)
    reason = finding["reason"]
    if reason == "ci_fail_rate":
        return in_hours & (df["event_type"] == F.CI_FAILED), in_hours
    if reason == "ci_bp_gap":
        with_pass = set(df.loc[in_hours & (df["event_type"] == F.CI_BOARDING_PASS), "confirmation_code"])
        done = in_hours & (df["event_type"] == F.CI_COMPLETED)
        return done & ~df["confirmation_code"].isin(with_pass), in_hours
    if reason == "zero_rate":
        return in_hours & (df["event_type"] == F.SEARCH) & (df["results_count"].astype(str) == "0.00"), in_hours
    return in_hours & (df["event_type"] == F.UNAVAILABLE), in_hours


def style_header(ws, row, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def set_widths(ws, widths):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-12-14")
    ap.add_argument("--data", default="data_generator/data")
    ap.add_argument("--out", default="demo_backup")
    args = ap.parse_args()

    base = pd.concat([F.hourly_features(F.normalize(read(p)))
                      for p in sorted(glob.glob(f"{args.data}/baseline/*.csv"))])
    bundle = F.train(base)
    s0 = F.normalize(read(f"{args.data}/scenarios/S0_{args.date}.csv"))
    s0_feats = F.hourly_features(s0)

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    hourly = wb.create_sheet("Hourly scores")

    # ---- Summary ----
    summary["A1"] = f"Anomalies detected by the Isolation Forest detectors, scenario set {args.date}"
    summary["A1"].font = Font(name=FONT, bold=True, size=14)
    summary["A2"] = ("Model trained on the 14 baseline days (same code and thresholds as the SageMaker training job, "
                     f"booking threshold {bundle['detectors']['booking']['threshold']:.4f}, check-in threshold "
                     f"{bundle['detectors']['checkin']['threshold']:.4f}). An incident needs 2 or more consecutive "
                     "flagged hours.")
    summary["A3"] = "Color legend: red = evidence events behind the finding; yellow = other events in the incident hours."
    for r in (2, 3):
        summary.cell(row=r, column=1).font = Font(name=FONT, italic=True, color="595959")
    head = ["Scenario", "What was injected", "Detector", "Incident hours", "Reason (feature)", "Top route",
            "Top failure reason", "Top channel", "Top origin", "Affected passengers", "Affected flights",
            "Min score", "Threshold", "Evidence events", "Events sheet"]
    summary.append([])
    summary.append(head)
    style_header(summary, 5, len(head))

    hourly_head = ["Scenario", "Detector", "Hour", "unav_count", "unav_rate", "zero_rate", "ci_fail_rate",
                   "ci_bp_gap", "S0 value of reason feature", "Score", "Threshold", "Below threshold",
                   "Incident hour"]
    hourly.append(hourly_head)
    style_header(hourly, 1, len(hourly_head))
    hrow = 2

    for sid, desc in SCENARIOS.items():
        df = F.normalize(read(f"{args.data}/scenarios/{sid}_{args.date}.csv"))
        finding = F.model_finding(df, bundle)
        if finding is None:
            print(f"{sid}: no finding")
            continue
        detector = bundle["detectors"][finding["detector"]]
        evidence, in_hours = evidence_mask(df, finding)
        summary.append([sid, desc, finding["detector"], ", ".join(finding["anomalous_windows"]), finding["reason"],
                        finding.get("top_route"), finding.get("top_reason"), finding.get("top_channel"),
                        finding.get("top_origin"), finding.get("affected_passengers"),
                        finding.get("affected_flights"), finding["min_score"], finding["threshold"],
                        int(evidence.sum()), f"{sid} events"])
        link = summary.cell(row=summary.max_row, column=len(head))
        link.hyperlink = f"#'{sid} events'!A1"
        link.font = Font(name=FONT, color="0563C1", underline="single")

        # ---- Hourly scores: every hour of the day for this scenario ----
        scored = F.score(detector, F.hourly_features(df))
        first = hrow
        for ts, r in scored.iterrows():
            s0_val = s0_feats[finding["reason"]].get(ts.replace(day=s0_feats.index[0].day,
                                                                month=s0_feats.index[0].month))
            hourly.append([sid, finding["detector"], f"{ts.hour:02d}:00",
                           r["unav_count"], r["unav_rate"], r["zero_rate"], r["ci_fail_rate"], r["ci_bp_gap"],
                           None if pd.isna(s0_val) else float(s0_val), float(r["score"]),
                           round(detector["threshold"], 4)])
            hrow += 1
        last = hrow - 1
        for r in range(first, last + 1):
            hourly.cell(row=r, column=12, value=f'=IF(J{r}<K{r},"Yes","No")')
            prev = f'L{r - 1}="Yes"' if r > first else "FALSE"
            nxt = f'L{r + 1}="Yes"' if r < last else "FALSE"
            hourly.cell(row=r, column=13, value=f'=IF(AND(L{r}="Yes",OR({prev},{nxt})),"INCIDENT","")')
        hourly.append([])
        hrow += 1

        # ---- Events sheet ----
        ws = wb.create_sheet(f"{sid} events")
        raw = read(f"{args.data}/scenarios/{sid}_{args.date}.csv")
        raw["_ts"] = pd.to_datetime(raw["timestamp"], format=F.TS_FORMAT)
        raw["_flag"] = ["Evidence" if e else ("Incident hour" if h else "")
                        for e, h in zip(evidence.values, in_hours.values)]
        raw = raw.sort_values("_ts")
        ws.append(["Anomaly flag", "Hour"] + EVENT_COLUMNS)
        style_header(ws, 1, len(EVENT_COLUMNS) + 2)
        for _, r in raw.iterrows():
            ws.append([r["_flag"], f"{r['_ts'].hour:02d}:00", r["_ts"].to_pydatetime()]
                      + [r[c] for c in EVENT_COLUMNS[1:]])
            row = ws.max_row
            ws.cell(row=row, column=3).number_format = "yyyy-mm-dd hh:mm:ss"
            fill = RED if r["_flag"] == "Evidence" else YELLOW if r["_flag"] else None
            if fill:
                for c in range(1, len(EVENT_COLUMNS) + 3):
                    ws.cell(row=row, column=c).fill = fill
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(EVENT_COLUMNS) + 2)}{ws.max_row}"
        set_widths(ws, [14, 7, 19, 30, 34, 22, 22, 12, 13, 13, 11, 16, 13, 20])
        ws["A1"].comment = Comment(f"{desc}. Filter this column by 'Evidence' to see only the events "
                                   f"behind the finding ({int(evidence.sum())} events).", "demo")

    # ---- Formatting ----
    set_widths(summary, [10, 48, 10, 26, 16, 12, 24, 12, 11, 12, 11, 10, 10, 11, 13])
    for row in summary.iter_rows(min_row=6, max_row=summary.max_row):
        for cell in row:
            if cell.column != len(head):
                cell.font = Font(name=FONT)
            cell.border = THIN
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in (2, 4))
        row[11].number_format = row[12].number_format = "0.0000"

    set_widths(hourly, [9, 9, 7, 11, 10, 10, 11, 10, 14, 10, 10, 10, 11])
    for row in hourly.iter_rows(min_row=2, max_row=hourly.max_row):
        for cell in row:
            cell.font = Font(name=FONT)
        for c in (4,):
            row[c - 1].number_format = "0"
        for c in (5, 6, 7, 8, 9):
            row[c - 1].number_format = "0.000"
        for c in (10, 11):
            row[c - 1].number_format = "0.0000"
    hourly.conditional_formatting.add(f"A2:M{hourly.max_row}",
                                      FormulaRule(formula=['$M2="INCIDENT"'], fill=RED, font=Font(name=FONT, bold=True)))
    hourly.conditional_formatting.add(f"A2:M{hourly.max_row}",
                                      FormulaRule(formula=['AND($L2="Yes",$M2="")'], fill=YELLOW))
    hourly.freeze_panes = "D2"
    hourly["I1"].comment = Comment("Value of the feature that explains the finding (Summary, 'Reason') in the "
                                   "normal day S0 of the same set, for comparison.", "demo")
    hourly["K1"].comment = Comment("2nd percentile of the training scores (14 normal days).", "demo")
    hourly["M1"].comment = Comment("An hour below the threshold counts only when a neighboring hour is also below "
                                   "it (2 or more consecutive hours). Yellow = below the threshold but isolated.",
                                   "demo")

    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = ws.title != "Summary"
    Path(args.out).mkdir(exist_ok=True)
    out = Path(args.out) / f"isolation_forest_anomalies_{args.date}.xlsx"
    wb.save(out)
    print(out)


if __name__ == "__main__":
    main()
