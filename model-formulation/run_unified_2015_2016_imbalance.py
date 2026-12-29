#!/usr/bin/env python3
"""Unified, reproducible pipeline for the Cox Competing-Risks Mortgage Project.

Aligns everything to the 49,974-loan (Sample 2015) + 49,977-loan (OOT 2016)
7-feature branch with time origin at first observed reporting month:
  1. Preprocess raw Freddie Mac Sample 2016 files using exact 2015 handover rules.
  2. Reproduce & verify baseline linear Cox (M0) and nonlinear_time Cox (M5)
     against workspace CSVs (errors < 1e-10 on beta, < 1e-9 on Test 2015 metrics).
  3. Reproduce & verify OOT Cohort 2016 evaluation for M0 and extend to M5.
  4. Audit data quality, class imbalance (IR, Shannon entropy, EPV), and PSI drift.
  5. Run controlled, leak-free (Train-2015-only) imbalance benchmarks:
       - M0: Unweighted baseline
       - M1_w5: Weighted Cox (w+ = 5) — raw & baseline-recalibrated
       - M1_bal: Balanced Weighted Cox (w+ = n_non / n_pos) — raw & recalibrated
       - M2_us5: Stratified Random Undersampling (1:5) — raw & recalibrated
       - M3_smote: Survival-aware SMOTE (k=5, 3x synthetic) — raw & recalibrated
       - M5: Locked nonlinear_time extension (from workspace CSVs)
  6. Run post-hoc cost-sensitive threshold optimization on Train 2015 CIF 60m
     (F1, F2, Bayes 10:1/20:1/30:1, Top-20%, Top-10%) evaluated on Test 2015 & OOT 2016.
  7. Export clean CSV/JSON tables and publication-grade PNG/PDF charts into
     04_KET_QUA/ (or the folder passed to --out).

Does NOT modify BAO_CAO/ or CAC_GOI_THEO_GIAI_DOAN/.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import shutil
import zipfile
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.neighbors import NearestNeighbors

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------
def find_project_paths() -> tuple[Path, Path, Path, Path]:
    here = Path(__file__).resolve()
    for parent in here.parents:
        # Clean GitHub repo layout
        if (parent / "processing-raw-data" / "processed" / "cox_analysis_2015.txt").exists():
            data_dir = parent / "processing-raw-data" / "processed"
            ref_dir = parent / "model-formulation" / "reference-coefficients"
            out_root = parent / "analysis"
            return parent, data_dir, ref_dir, out_root
        # Legacy submission layout
        if (parent / "03_DATA" / "cox_analysis_2015.txt").exists():
            data_dir = parent / "03_DATA"
            ref_dir = data_dir / "reference_M5_coefficients"
            out_root = parent / "04_KET_QUA"
            return parent, data_dir, ref_dir, out_root
    raise FileNotFoundError(
        "Could not locate project root containing processing-raw-data/processed/cox_analysis_2015.txt or 03_DATA/cox_analysis_2015.txt."
    )


ROOT, DATA_DIR, REF_DIR, OUT_ROOT = find_project_paths()
TAB_DIR = OUT_ROOT / "tables"
FIG_DIR = OUT_ROOT / "figures"

SEED = 20261114
HORIZONS = [12, 24, 36, 60, 120]
FEATURES = ["fico", "rate", "upb", "cltv", "dti", "age", "missing"]
FEATURE_LABELS_VI = {
    "fico": "FICO (+50 điểm)",
    "rate": "Lãi suất (+1 điểm %)",
    "upb": "UPB (+100.000 USD)",
    "cltv": "CLTV (+10 điểm %)",
    "dti": "DTI (+10 điểm %)",
    "age": "Tuổi vào mẫu (+12 tháng)",
    "missing": "Thiếu DTI / có DTI",
}

ORIG_COLUMNS = [
    "classic_fico", "first_payment_ym", "first_time_homebuyer", "maturity_ym",
    "msa", "mi_pct", "num_units", "occupancy", "cltv", "dti", "orig_upb",
    "oltv", "orig_rate", "channel", "prepay_penalty", "amort_type",
    "property_state", "property_type", "postal3", "loan_id", "loan_purpose",
    "orig_term", "num_borrowers", "seller_name", "super_conforming",
    "pre_harp_seq", "special_eligibility", "harp", "valuation_method",
    "io_flag", "vantage4",
]
REMOVE_COLUMNS = {"prepay_penalty", "amort_type", "io_flag", "valuation_method", "vantage4"}
EXTRA_ORIG_COLUMNS = [
    "cltv_original", "oltv_original", "dti_missing", "cltv_outside_range", "oltv_outside_range",
]
EXTRA_COX_COLUMNS = [
    "first_period", "first_dq_status", "entry_age_months",
    "remaining_original_term_months", "event_period", "terminal_period",
    "terminal_code", "terminal_effective_ym", "same_month_event_terminal",
    "exit_period", "duration_months", "event", "exit_reason",
]

# Styling palette matching HUS report & slide theme
C_DARK = "#1F3864"
C_BLUE = "#4E7D9F"
C_ORANGE = "#B1744B"
C_GREEN = "#4C8069"
C_PURPLE = "#7D67A4"
C_RED = "#A94442"
C_GRAY = "#6C757D"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "axes.edgecolor": "#444444",
    "axes.linewidth": 0.8,
    "grid.color": "#DCE3EA",
    "grid.linewidth": 0.6,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 8.2,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
})


# ---------------------------------------------------------------------------
# 1. Preprocessing Sample 2016 (exact preprocess_cox_handover.py rules)
# ---------------------------------------------------------------------------
def month_index(value: str) -> int:
    if len(value) != 6 or not value.isdigit() or not 1 <= int(value[4:]) <= 12:
        raise ValueError(f"Invalid month: {value!r}")
    return int(value[:4]) * 12 + int(value[4:]) - 1


def find_raw_2016_dir() -> Path:
    for cand in (DATA_DIR / "raw_sample_2016", ROOT.parent / "sample_2016"):
        if (cand / "sample_orig_2016.txt").exists() and (cand / "sample_perf_2016.txt").exists():
            return cand
    raise FileNotFoundError(
        "Raw Sample 2016 files not found. Place sample_orig_2016.txt and sample_perf_2016.txt "
        "in 03_DATA/raw_sample_2016/ or ../sample_2016/."
    )


def preprocess_sample_2016() -> tuple[pd.DataFrame, dict]:
    raw_dir = find_raw_2016_dir()
    orig_path = raw_dir / "sample_orig_2016.txt"
    perf_path = raw_dir / "sample_perf_2016.txt"
    out_txt = DATA_DIR / "cox_analysis_2016.txt"
    out_json = DATA_DIR / "processing_summary_2016.json"

    loans: dict[str, dict[str, str]] = {}
    with orig_path.open(newline="", encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="|"):
            if len(row) != 31:
                raise ValueError(f"Origination 2016 row has {len(row)} fields, expected 31")
            loan = dict(zip(ORIG_COLUMNS, row))
            lid = loan["loan_id"]
            if lid in loans:
                raise ValueError(f"Duplicate 2016 loan_id: {lid}")
            loans[lid] = loan

    histories: dict[str, dict] = {}
    raw_perf_rows = 0
    periods: set[str] = set()
    with perf_path.open(newline="", encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="|"):
            if len(row) != 35:
                raise ValueError(f"Performance 2016 row has {len(row)} fields, expected 35")
            lid, period, upb, dq = row[:4]
            raw_perf_rows += 1
            periods.add(period)
            if lid not in loans:
                raise ValueError(f"Unknown 2016 loan_id: {lid}")
            cur = month_index(period)
            if lid not in histories:
                histories[lid] = {
                    "first": period, "last": period, "first_dq": dq,
                    "first_upb_zero": float(upb) == 0.0, "gap": False,
                    "event_period": "", "terminal_period": "",
                    "terminal_code": "", "terminal_effective": "",
                }
            else:
                st = histories[lid]
                delta = cur - month_index(st["last"])
                if delta <= 0 or st["terminal_period"]:
                    raise ValueError(f"Duplicate/unsorted/post-terminal 2016 record: {lid}")
                if delta > 1:
                    st["gap"] = True
                st["last"] = period
            st = histories[lid]
            if not st["event_period"] and dq.isdigit() and 3 <= int(dq) <= 98:
                st["event_period"] = period
            if row[8]:
                st["terminal_period"] = period
                st["terminal_code"] = row[8]
                st["terminal_effective"] = row[9]

    if set(loans) != set(histories):
        raise ValueError("Origination and performance 2016 loan IDs do not match")

    base_cols = [c for c in ORIG_COLUMNS if c not in REMOVE_COLUMNS] + EXTRA_ORIG_COLUMNS
    all_cols = base_cols + EXTRA_COX_COLUMNS
    counts = Counter()

    with out_txt.open("w", newline="", encoding="utf-8") as fout:
        writer = csv.DictWriter(fout, fieldnames=all_cols, delimiter="|", lineterminator="\n")
        writer.writeheader()
        for lid, raw in loans.items():
            st = histories[lid]
            if st["first_upb_zero"] or st["gap"]:
                counts["excluded_first_upb_zero"] += int(st["first_upb_zero"])
                counts["excluded_history_gap"] += int(st["gap"])
                counts["excluded_total"] += 1
                continue
            rec = {c: raw[c] for c in ORIG_COLUMNS if c not in REMOVE_COLUMNS}
            rec["cltv_original"] = raw["cltv"]
            rec["oltv_original"] = raw["oltv"]
            rec["dti_missing"] = int(raw["dti"] == "999")
            for name, upper in [("cltv", 200), ("oltv", 105)]:
                val = raw[name]
                outside = val != "999" and not (6 <= int(val) <= upper)
                rec[name + "_outside_range"] = int(outside)
                if val == "999" or outside:
                    rec[name] = ""
                counts[name + "_missing_total"] += int(val == "999" or outside)
                counts[name + "_outside_range"] += int(outside)
            if rec["dti_missing"]:
                rec["dti"] = ""
            counts["dti_missing"] += rec["dti_missing"]

            ev_p = st["event_period"]
            tm_p = st["terminal_period"]
            ev = bool(ev_p and (not tm_p or ev_p <= tm_p))
            same = bool(ev_p and ev_p == tm_p)
            exit_p = ev_p if ev else (tm_p or st["last"])
            dur = month_index(exit_p) - month_index(st["first"])
            if dur <= 0:
                raise ValueError(f"Nonpositive duration in 2016: {lid}")
            entry_age = month_index(st["first"]) - month_index(raw["first_payment_ym"]) + 1
            rem_term = int(raw["orig_term"]) - entry_age
            reason = "delinquency_90" if ev else ("terminal_" + st["terminal_code"] if tm_p else "end_of_observation")

            rec.update({
                "first_period": st["first"], "first_dq_status": st["first_dq"],
                "entry_age_months": entry_age, "remaining_original_term_months": rem_term,
                "event_period": ev_p, "terminal_period": tm_p,
                "terminal_code": st["terminal_code"], "terminal_effective_ym": st["terminal_effective"],
                "same_month_event_terminal": int(same), "exit_period": exit_p,
                "duration_months": dur, "event": int(ev), "exit_reason": reason,
            })
            writer.writerow(rec)
            counts["rows"] += 1
            counts["events"] += int(ev)
            counts["same_month_event_terminal"] += int(same)
            counts["entry_age_gt0"] += int(entry_age > 0)
            counts["entry_age_eq1"] += int(entry_age == 1)
            counts["entry_age_ge2"] += int(entry_age >= 2)
            counts["reason_" + reason] += 1
            counts["first_dq_" + st["first_dq"]] += 1

    df16 = pd.read_csv(
        out_txt, sep="|",
        dtype={"loan_id": str, "terminal_code": str, "first_dq_status": str, "postal3": str, "msa": str},
    ).sort_values("loan_id").reset_index(drop=True)

    summary = {
        "input": {
            "origination_rows": len(loans),
            "performance_rows": raw_perf_rows,
            "first_reporting_month": min(periods),
            "last_reporting_month": max(periods),
            "reporting_month_count": len(periods),
        },
        "processing_counts": dict(counts),
        "output": {
            "rows": int(len(df16)),
            "columns": int(df16.shape[1]),
            "duration_min": int(df16["duration_months"].min()),
            "duration_max": int(df16["duration_months"].max()),
            "status_1_90plus": int((df16["event"] == 1).sum()),
            "status_2_competing_01_09": int(((df16["event"] == 0) & df16["exit_reason"].isin(["terminal_01", "terminal_09"])).sum()),
            "status_0_censored": int(((df16["event"] == 0) & ~df16["exit_reason"].isin(["terminal_01", "terminal_09"])).sum()),
            "events_90_le60": int(((df16["event"] == 1) & (df16["duration_months"] <= 60)).sum()),
        },
    }
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    assert counts["excluded_first_upb_zero"] == 23 and counts["excluded_history_gap"] == 0 and len(df16) == 49977
    return df16, summary


# ---------------------------------------------------------------------------
# 2. Math helpers: Feature scaling, Efron Cox solver, Breslow, CIF, Metrics
# ---------------------------------------------------------------------------
def make_X_linear(df: pd.DataFrame, med: dict[str, float]) -> np.ndarray:
    return np.column_stack([
        (df["classic_fico"].to_numpy(float) - 750.0) / 50.0,
        df["orig_rate"].to_numpy(float) - 4.0,
        df["orig_upb"].to_numpy(float) / 100000.0,
        df["cltv"].fillna(med["cltv"]).to_numpy(float) / 10.0,
        df["dti"].fillna(med["dti"]).to_numpy(float) / 10.0,
        df["entry_age_months"].to_numpy(float) / 12.0,
        df["dti_missing"].to_numpy(float),
    ])


def get_status(df: pd.DataFrame) -> np.ndarray:
    return np.where(
        df["event"].to_numpy(int) == 1, 1,
        np.where(df["exit_reason"].isin(["terminal_01", "terminal_09"]), 2, 0),
    )


def fit_cox_efron(
    X: np.ndarray, T: np.ndarray, E: np.ndarray,
    weights: np.ndarray | None = None,
    max_iter: int = 60, tol: float = 1e-11,
) -> dict:
    """Exact Newton-Raphson Cox PH solver with weighted Efron ties handling."""
    n, p = X.shape
    w = np.ones(n, dtype=float) if weights is None else np.asarray(weights, dtype=float)
    assert np.all(w > 0) and np.all(np.isfinite(w)) and np.all(np.isfinite(X))
    order = np.argsort(-T, kind="mergesort")
    Xs, Ts, Es, ws = X[order], T[order], E[order].astype(bool), w[order]
    mu = np.average(Xs, axis=0, weights=ws)
    Xc = Xs - mu

    _, first_idx, counts = np.unique(-Ts, return_index=True, return_counts=True)
    blocks = []
    for fi, cnt in zip(first_idx, counts):
        sl = slice(fi, fi + cnt)
        em = Es[sl]
        if em.any():
            blocks.append((fi + cnt, sl, em))

    def eval_obj(beta_vec: np.ndarray):
        eta = Xc @ beta_vec
        shift = float(np.max(eta))
        ew = ws * np.exp(eta - shift)
        cs0 = np.cumsum(ew)
        cs1 = np.cumsum(ew[:, None] * Xc, axis=0)
        XX = Xc[:, :, None] * Xc[:, None, :]
        cs2 = np.cumsum(ew[:, None, None] * XX, axis=0)
        grad = np.zeros(p)
        hess = np.zeros((p, p))
        ll = 0.0
        for end_i, sl, em in blocks:
            S0 = cs0[end_i - 1]
            S1 = cs1[end_i - 1]
            S2 = cs2[end_i - 1]
            Xev = Xc[sl][em]
            wev = ws[sl][em]
            ewev = ew[sl][em]
            D0 = float(ewev.sum())
            D1 = (ewev[:, None] * Xev).sum(axis=0)
            D2 = (ewev[:, None, None] * (Xev[:, :, None] * Xev[:, None, :])).sum(axis=0)
            m = len(wev)
            wt = float(wev.sum()) / m
            ll += float((wev * (eta[sl][em] - shift)).sum())
            grad += (wev[:, None] * Xev).sum(axis=0)
            for l_idx in range(m):
                frac = l_idx / m
                a0 = S0 - frac * D0
                if a0 <= 0:
                    return -np.inf, grad, hess
                a1 = S1 - frac * D1
                a2 = S2 - frac * D2
                ll -= wt * math.log(a0)
                mx = a1 / a0
                grad -= wt * mx
                hess += wt * (a2 / a0 - np.outer(mx, mx))
        return ll, grad, hess

    beta = np.zeros(p, dtype=float)
    ll_cur, grad, hess = eval_obj(beta)
    iters = 0
    for it in range(1, max_iter + 1):
        iters = it
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            raise RuntimeError("Singular Hessian in fit_cox_efron")
        if not np.all(np.isfinite(step)):
            raise RuntimeError("Non-finite Newton step in fit_cox_efron")
        alpha = 1.0
        while alpha > 1e-6:
            b_try = beta + alpha * step
            ll_try, g_try, h_try = eval_obj(b_try)
            if np.isfinite(ll_try) and ll_try >= ll_cur - 1e-12:
                beta, ll_cur, grad, hess = b_try, ll_try, g_try, h_try
                break
            alpha *= 0.5
        else:
            raise RuntimeError("Line search failed to improve partial log-likelihood")
        if float(np.max(np.abs(alpha * step))) < tol:
            break

    cov = np.linalg.inv(hess)
    se = np.sqrt(np.diag(cov))
    z = beta / se
    pvals = 2.0 * norm.sf(np.abs(z))
    return {
        "beta": beta, "se": se, "cov": cov, "z": z, "p": pvals,
        "hr": np.exp(beta),
        "hr_lo": np.exp(beta - 1.959963984540054 * se),
        "hr_hi": np.exp(beta + 1.959963984540054 * se),
        "iters": iters, "ll": ll_cur,
    }


def breslow_linear(
    X: np.ndarray, T: np.ndarray, S: np.ndarray, beta: np.ndarray, cause: int,
    H: int = 120, weights: np.ndarray | None = None,
) -> np.ndarray:
    w = np.ones(len(T), dtype=float) if weights is None else np.asarray(weights, dtype=float)
    wr = w * np.exp(X @ beta)
    inc = np.zeros(H, dtype=float)
    for m in range(1, H + 1):
        d = float(w[(T == m) & (S == cause)].sum())
        if d > 0:
            denom = float(wr[T >= m].sum())
            inc[m - 1] = d / denom if denom > 0 else 0.0
    return inc


def predict_cif_linear(
    X: np.ndarray, b1: np.ndarray, h1: np.ndarray, b2: np.ndarray, h2: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    n = len(X)
    H = len(h1)
    r1 = np.exp(X @ b1)
    r2 = np.exp(X @ b2)
    surv = np.ones(n, dtype=float)
    f1 = np.zeros(n, dtype=float)
    f2 = np.zeros(n, dtype=float)
    out1 = np.zeros((n, H), dtype=float)
    out2 = np.zeros((n, H), dtype=float)
    for m in range(H):
        a = r1 * h1[m]
        b = r2 * h2[m]
        tot = a + b
        inc = surv * (-np.expm1(-tot))
        f1 += inc * np.divide(a, tot, out=np.zeros_like(a), where=tot > 0)
        f2 += inc * np.divide(b, tot, out=np.zeros_like(b), where=tot > 0)
        surv *= np.exp(-tot)
        out1[:, m] = f1
        out2[:, m] = f2
    assert np.allclose(surv + f1 + f2, 1.0, atol=1e-11), "CIF mass conservation failed!"
    assert np.all(np.diff(out1, axis=1) >= -1e-12) and np.all((out1 >= 0) & (out1 <= 1))
    return out1, out2


def make_X_nlt(X_lin: np.ndarray, cause: int, t: int) -> np.ndarray:
    """Design matrix matching cox_cv_time_cif.py nonlinear_time exact column order."""
    cols = [X_lin]
    # fico=0, rate=1, upb=2, cltv=3, dti=4, age=5, missing=6
    if cause == 1:
        cols.append((X_lin[:, 0:1]) ** 2)  # fico_sq
        ind = 1.0 if t > 36 else 0.0
        cols.append(X_lin[:, [0, 2, 5]] * ind)  # fico_after36, upb_after36, age_after36
    else:
        cols.append((X_lin[:, [0, 1, 2, 5]]) ** 2)  # fico_sq, rate_sq, upb_sq, age_sq
        ind = 1.0 if t > 36 else 0.0
        cols.append(X_lin[:, [1, 5]] * ind)  # rate_after36, age_after36
    return np.hstack(cols)


def breslow_nlt(X_lin: np.ndarray, T: np.ndarray, S: np.ndarray, beta: np.ndarray, cause: int, H: int = 120) -> np.ndarray:
    r_pre = np.exp(make_X_nlt(X_lin, cause, 1) @ beta)
    r_post = np.exp(make_X_nlt(X_lin, cause, 37) @ beta)
    inc = np.zeros(H, dtype=float)
    for m in range(1, H + 1):
        d = int(((T == m) & (S == cause)).sum())
        if d > 0:
            r = r_post if m > 36 else r_pre
            inc[m - 1] = d / float(r[T >= m].sum())
    return inc


def predict_cif_nlt(
    X_lin: np.ndarray, b1: np.ndarray, h1: np.ndarray, b2: np.ndarray, h2: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    n = len(X_lin)
    H = len(h1)
    r1_pre = np.exp(make_X_nlt(X_lin, 1, 1) @ b1)
    r1_post = np.exp(make_X_nlt(X_lin, 1, 37) @ b1)
    r2_pre = np.exp(make_X_nlt(X_lin, 2, 1) @ b2)
    r2_post = np.exp(make_X_nlt(X_lin, 2, 37) @ b2)
    surv = np.ones(n, dtype=float)
    f1 = np.zeros(n, dtype=float)
    f2 = np.zeros(n, dtype=float)
    out1 = np.zeros((n, H), dtype=float)
    out2 = np.zeros((n, H), dtype=float)
    for m in range(1, H + 1):
        a = (r1_post if m > 36 else r1_pre) * h1[m - 1]
        b = (r2_post if m > 36 else r2_pre) * h2[m - 1]
        tot = a + b
        inc = surv * (-np.expm1(-tot))
        f1 += inc * np.divide(a, tot, out=np.zeros_like(a), where=tot > 0)
        f2 += inc * np.divide(b, tot, out=np.zeros_like(b), where=tot > 0)
        surv *= np.exp(-tot)
        out1[:, m - 1] = f1
        out2[:, m - 1] = f2
    assert np.allclose(surv + f1 + f2, 1.0, atol=1e-11), "NLT CIF mass conservation failed!"
    assert np.all(np.diff(out1, axis=1) >= -1e-12) and np.all((out1 >= 0) & (out1 <= 1))
    return out1, out2


def fit_km_censor(T: np.ndarray, S: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    times = np.sort(np.unique(T))
    surv = 1.0
    kt = [0]
    kg = [1.0]
    for t in times:
        n = int((T >= t).sum())
        dc = int(((T == t) & (S == 0)).sum())
        if dc > 0 and n > 0:
            surv *= 1.0 - dc / n
        kt.append(int(t))
        kg.append(surv)
    return np.asarray(kt, dtype=int), np.asarray(kg, dtype=float)


def eval_g(kt: np.ndarray, kg: np.ndarray, t: np.ndarray, left: bool = False) -> np.ndarray:
    k = np.searchsorted(kt, t, side="left" if left else "right") - 1
    return np.where(k < 0, 1.0, kg[np.maximum(k, 0)])


def ipcw_weights_at(kt: np.ndarray, kg: np.ndarray, T: np.ndarray, S: np.ndarray, h: int) -> np.ndarray:
    gl = eval_g(kt, kg, T, left=True)
    gh = float(eval_g(kt, kg, np.array([h]), left=False)[0])
    w = np.zeros(len(T), dtype=float)
    known = (T <= h) & (S > 0)
    alive = T > h
    w[known] = 1.0 / gl[known]
    w[alive] = 1.0 / gh if gh > 0 else 0.0
    return w


def aj_curve(T: np.ndarray, S: np.ndarray, H: int = 120, weights: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    w = np.ones(len(T), dtype=float) if weights is None else np.asarray(weights, dtype=float)
    surv = 1.0
    f1 = 0.0
    f2 = 0.0
    s_arr = np.zeros(H)
    f1_arr = np.zeros(H)
    f2_arr = np.zeros(H)
    for m in range(1, H + 1):
        n = float(w[T >= m].sum())
        if n > 0:
            d1 = float(w[(T == m) & (S == 1)].sum())
            d2 = float(w[(T == m) & (S == 2)].sum())
            f1 += surv * d1 / n
            f2 += surv * d2 / n
            surv *= 1.0 - (d1 + d2) / n
        s_arr[m - 1] = surv
        f1_arr[m - 1] = f1
        f2_arr[m - 1] = f2
    return s_arr, f1_arr, f2_arr


def dynamic_c_index(
    T: np.ndarray, S: np.ndarray, score_pre: np.ndarray, score_post: np.ndarray | None = None,
    weights: np.ndarray | None = None,
) -> tuple[float, int]:
    """Exact Harrell C-index excluding equal exit times, competing events censored."""
    w = np.ones(len(T), dtype=float) if weights is None else np.asarray(weights, dtype=float)
    if score_post is None:
        score_post = score_pre
    ev_times = np.unique(T[S == 1])
    num = 0.0
    den = 0.0
    for te in ev_times:
        sc = score_post if te > 36 else score_pre
        cmask = (T == te) & (S == 1)
        kmask = T > te
        if not np.any(kmask):
            continue
        cases_s = sc[cmask]
        cases_w = w[cmask]
        ctrl_s = sc[kmask]
        ctrl_w = w[kmask]
        ord_k = np.argsort(ctrl_s, kind="mergesort")
        cs = ctrl_s[ord_k]
        cw = ctrl_w[ord_k]
        pref = np.concatenate(([0.0], np.cumsum(cw)))
        tot_cw = pref[-1]
        lo = np.searchsorted(cs, cases_s - 1e-12, side="left")
        hi = np.searchsorted(cs, cases_s + 1e-12, side="right")
        concord_w = pref[lo] + 0.5 * (pref[hi] - pref[lo])
        num += float((cases_w * concord_w).sum())
        den += float(cases_w.sum() * tot_cw)
    return (num / den if den > 0 else np.nan), int(round(den))


def bootstrap_c_index(
    T: np.ndarray, S: np.ndarray, score_pre: np.ndarray, score_post: np.ndarray | None = None,
    reps: int = 200, seed: int = SEED,
) -> tuple[float, float, float, int]:
    """Fast exact bootstrap C-index: pre-sorts each event-time risk set once."""
    if score_post is None:
        score_post = score_pre
    ev_times = np.unique(T[S == 1])
    blocks = []
    for te in ev_times:
        sc = score_post if te > 36 else score_pre
        c_idx = np.flatnonzero((T == te) & (S == 1))
        k_idx = np.flatnonzero(T > te)
        if len(k_idx) == 0:
            continue
        cases_s = sc[c_idx]
        ctrl_s = sc[k_idx]
        ord_k = np.argsort(ctrl_s, kind="mergesort")
        cs = ctrl_s[ord_k]
        k_idx_s = k_idx[ord_k]
        lo = np.searchsorted(cs, cases_s - 1e-12, side="left")
        hi = np.searchsorted(cs, cases_s + 1e-12, side="right")
        blocks.append((c_idx, k_idx_s, lo, hi))

    rng = np.random.default_rng(seed)
    n = len(T)
    w_all = np.vstack([
        np.ones((1, n), dtype=float),
        np.array([np.bincount(rng.integers(0, n, size=n), minlength=n) for _ in range(reps)], dtype=float),
    ])  # shape (reps+1, n): row 0 = point estimate
    num_all = np.zeros(reps + 1, dtype=float)
    den_all = np.zeros(reps + 1, dtype=float)
    for c_idx, k_idx_s, lo, hi in blocks:
        wc = w_all[:, c_idx]           # (R, n_c)
        wk = w_all[:, k_idx_s]         # (R, n_k)
        pref = np.concatenate([np.zeros((reps + 1, 1)), np.cumsum(wk, axis=1)], axis=1)
        tot_wk = pref[:, -1]
        concord = pref[:, lo] + 0.5 * (pref[:, hi] - pref[:, lo])  # (R, n_c)
        num_all += np.sum(wc * concord, axis=1)
        den_all += np.sum(wc, axis=1) * tot_wk
    vals = num_all / den_all
    point = float(vals[0])
    pairs = int(round(den_all[0]))
    lo_ci, hi_ci = np.quantile(vals[1:], [0.025, 0.975])
    return point, float(lo_ci), float(hi_ci), pairs


def eval_calibration_5g(
    T: np.ndarray, S: np.ndarray, p60: np.ndarray,
    reps: int = 200, seed: int = SEED,
) -> tuple[pd.DataFrame, float]:
    _, aj_f1, _ = aj_curve(T, S, H=60)
    obs_all = float(aj_f1[59])
    groups = pd.qcut(p60, 5, labels=False, duplicates="drop")
    rng = np.random.default_rng(seed)
    n = len(T)
    resamples = np.array([np.bincount(rng.integers(0, n, size=n), minlength=n) for _ in range(reps)], dtype=float)
    rows = []
    for k in range(5):
        mask = groups == k
        tk, sk, pk = T[mask], S[mask], p60[mask]
        _, f1k, _ = aj_curve(tk, sk, H=60)
        obs_k = float(f1k[59])
        bobs = np.empty(reps, dtype=float)
        bdiff = np.empty(reps, dtype=float)
        for b in range(reps):
            wk = resamples[b, mask]
            if wk.sum() > 0:
                _, fk_b, _ = aj_curve(tk, sk, H=60, weights=wk)
                bobs[b] = float(fk_b[59])
                bdiff[b] = float(np.average(pk, weights=wk)) - bobs[b]
            else:
                bobs[b] = np.nan
                bdiff[b] = np.nan
        cases_k = int(((tk <= 60) & (sk == 1)).sum())
        rows.append({
            "group": k + 1,
            "n": int(mask.sum()),
            "cases_le60": cases_k,
            "case_share_pct": cases_k / max(1, int(((T <= 60) & (S == 1)).sum())) * 100.0,
            "pred_mean": float(pk.mean()),
            "obs_AJ": obs_k,
            "obs_lower95": float(np.nanquantile(bobs, 0.025)),
            "obs_upper95": float(np.nanquantile(bobs, 0.975)),
            "gap": float(pk.mean() - obs_k),
            "gap_lower95": float(np.nanquantile(bdiff, 0.025)),
            "gap_upper95": float(np.nanquantile(bdiff, 0.975)),
            "lift": obs_k / obs_all if obs_all > 0 else np.nan,
        })
    return pd.DataFrame(rows), obs_all


def compute_psi(ref: np.ndarray, cur: np.ndarray, bins: int = 10, is_binary: bool = False) -> float:
    eps = 1e-8
    if is_binary:
        p_ref = np.array([(ref == 0).mean(), (ref == 1).mean()], dtype=float)
        p_cur = np.array([(cur == 0).mean(), (cur == 1).mean()], dtype=float)
    else:
        qs = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
        if len(qs) <= 2:
            return 0.0
        qs[0] = -np.inf
        qs[-1] = np.inf
        p_ref, _ = np.histogram(ref, bins=qs)
        p_cur, _ = np.histogram(cur, bins=qs)
        p_ref = p_ref / max(1, len(ref))
        p_cur = p_cur / max(1, len(cur))
    p_ref = np.clip(p_ref, eps, 1.0)
    p_cur = np.clip(p_cur, eps, 1.0)
    return float(np.sum((p_cur - p_ref) * np.log(p_cur / p_ref)))


def eval_binary_at_h(y: np.ndarray, p: np.ndarray, w: np.ndarray) -> dict:
    pos_w = float(w[y == 1].sum())
    tot_w = float(w.sum())
    prev = pos_w / tot_w if tot_w > 0 else np.nan
    auc = float(roc_auc_score(y, p, sample_weight=w))
    pr_auc = float(average_precision_score(y, p, sample_weight=w))
    brier = float(np.mean(w * (y - p) ** 2))
    return {"prev_ipcw": prev, "roc_auc_ipcw": auc, "pr_auc_ipcw": pr_auc, "pr_lift": pr_auc / prev, "brier_ipcw": brier}


def eval_threshold(y: np.ndarray, p: np.ndarray, w: np.ndarray, tau: float, c_ratio: float = 20.0) -> dict:
    pred = (p >= tau).astype(float)
    tp = float(w[(pred == 1) & (y == 1)].sum())
    fp = float(w[(pred == 1) & (y == 0)].sum())
    fn = float(w[(pred == 0) & (y == 1)].sum())
    tn = float(w[(pred == 0) & (y == 0)].sum())
    alert_rate = float(pred.mean())
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    f2 = 5 * precision * recall / (4 * precision + recall) if (4 * precision + recall) > 0 else 0.0
    cost_norm = (c_ratio * fn + fp) / max(1e-12, float(w.sum()))
    return {
        "threshold": float(tau),
        "alert_rate": alert_rate,
        "recall_ipcw": recall,
        "precision_ipcw": precision,
        "specificity_ipcw": spec,
        "f1_ipcw": f1,
        "f2_ipcw": f2,
        "cost_norm_ratio20": cost_norm,
    }


def main():
    global OUT_ROOT, TAB_DIR, FIG_DIR
    parser = argparse.ArgumentParser(description="Standalone unified Cox 2015/2016 & imbalance pipeline.")
    parser.add_argument(
        "--reprocess-2016",
        action="store_true",
        help="Rebuild 03_DATA/cox_analysis_2016.txt from raw sample_orig_2016.txt / sample_perf_2016.txt.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory for tables/ and figures/ (default: 04_KET_QUA/).",
    )
    args = parser.parse_args()
    if args.out is not None:
        OUT_ROOT = args.out.resolve()
        TAB_DIR = OUT_ROOT / "tables"
        FIG_DIR = OUT_ROOT / "figures"
    for d in (TAB_DIR, FIG_DIR):
        d.mkdir(parents=True, exist_ok=True)

    print("[1/7] Loading Sample 2015 & Sample 2016 from 03_DATA/...")
    str_dtypes = {"loan_id": str, "terminal_code": str, "first_dq_status": str, "postal3": str, "msa": str}
    df15 = pd.read_csv(DATA_DIR / "cox_analysis_2015.txt", sep="|", dtype=str_dtypes)
    split = pd.read_csv(DATA_DIR / "cox_split_assignments.txt", sep="|", dtype={"loan_id": str})
    df15 = df15.merge(split, on="loan_id", validate="one_to_one").sort_values("loan_id").reset_index(drop=True)
    assert len(df15) == 49974

    c16_path = DATA_DIR / "cox_analysis_2016.txt"
    s16_path = DATA_DIR / "processing_summary_2016.json"
    if args.reprocess_2016 or not c16_path.exists():
        print("      Preprocessing raw Sample 2016 files...")
        df16, summary16 = preprocess_sample_2016()
        print(f"      Sample 2016 prepared: {summary16['output']}")
    else:
        df16 = pd.read_csv(c16_path, sep="|", dtype=str_dtypes)
        summary16 = json.loads(s16_path.read_text(encoding="utf-8"))
        print(f"      Loaded cleaned Sample 2016 ({len(df16)} rows). Pass --reprocess-2016 to rebuild from raw.")

    tr = df15[df15["split"] == "train"].reset_index(drop=True)
    te = df15[df15["split"] == "test"].reset_index(drop=True)
    assert len(tr) == 39979 and len(te) == 9995

    med = {"dti": float(tr["dti"].median()), "cltv": float(tr["cltv"].median())}
    X_tr = make_X_linear(tr, med)
    T_tr = tr["duration_months"].to_numpy(int)
    S_tr = get_status(tr)

    X_te = make_X_linear(te, med)
    T_te = te["duration_months"].to_numpy(int)
    S_te = get_status(te)

    X_16 = make_X_linear(df16, med)
    T_16 = df16["duration_months"].to_numpy(int)
    S_16 = get_status(df16)

    T_all15 = df15["duration_months"].to_numpy(int)
    S_all15 = get_status(df15)

    # -----------------------------------------------------------------------
    print("[2/7] Fitting baseline Cox (M0) and verifying against workspace CSVs...")
    ref_c1 = pd.read_csv(REF_DIR / "coefficients_90_linear.csv")
    ref_c2 = pd.read_csv(REF_DIR / "coefficients_competing_linear.csv")
    ref_nlt1 = pd.read_csv(REF_DIR / "coefficients_90_nonlinear_time.csv")
    ref_nlt2 = pd.read_csv(REF_DIR / "coefficients_competing_nonlinear_time.csv")
    ref_tm = pd.read_csv(REF_DIR / "test_metrics.csv")
    ref_null = pd.read_csv(REF_DIR / "null_brier.csv")
    ref_cal = pd.read_csv(REF_DIR / "calibration_60_linear.csv")

    m0_c1 = fit_cox_efron(X_tr, T_tr, S_tr == 1)
    m0_c2 = fit_cox_efron(X_tr, T_tr, S_tr == 2)
    b1_diff = float(np.max(np.abs(m0_c1["beta"] - ref_c1["coef"].to_numpy())))
    b2_diff = float(np.max(np.abs(m0_c2["beta"] - ref_c2["coef"].to_numpy())))
    assert b1_diff < 1e-9 and b2_diff < 1e-9, f"Beta mismatch: {b1_diff}, {b2_diff}"

    h1_m0 = breslow_linear(X_tr, T_tr, S_tr, m0_c1["beta"], 1, 120)
    h2_m0 = breslow_linear(X_tr, T_tr, S_tr, m0_c2["beta"], 2, 120)

    # Save exact M0 coefficients table
    coef_rows = []
    for cause_name, fit_obj in [("Cox1_90plus", m0_c1), ("Cox2_01_09", m0_c2)]:
        for j, feat in enumerate(FEATURES):
            coef_rows.append({
                "model": cause_name, "feature": feat, "label": FEATURE_LABELS_VI[feat],
                "coef": float(fit_obj["beta"][j]), "se": float(fit_obj["se"][j]),
                "HR": float(fit_obj["hr"][j]), "HR_lo95": float(fit_obj["hr_lo"][j]),
                "HR_hi95": float(fit_obj["hr_hi"][j]), "z": float(fit_obj["z"][j]),
                "p": float(fit_obj["p"][j]),
            })
    pd.DataFrame(coef_rows).to_csv(TAB_DIR / "baseline_coefficients_linear.csv", index=False)

    # Training KM censoring and AJ null curves
    kt_tr, kg_tr = fit_km_censor(T_tr, S_tr)
    _, aj_tr_f1, _ = aj_curve(T_tr, S_tr, 120)
    _, aj_all15_f1, aj_all15_f2 = aj_curve(T_all15, S_all15, 120)
    aj_all15_s, _, _ = aj_curve(T_all15, S_all15, 120)
    _, aj_te_f1, _ = aj_curve(T_te, S_te, 120)
    aj_16_s, aj_16_f1, aj_16_f2 = aj_curve(T_16, S_16, 120)

    # Predict CIF for M0 on Train 2015, Test 2015, OOT 2016
    p_tr_m0, _ = predict_cif_linear(X_tr, m0_c1["beta"], h1_m0, m0_c2["beta"], h2_m0)
    p_te_m0, _ = predict_cif_linear(X_te, m0_c1["beta"], h1_m0, m0_c2["beta"], h2_m0)
    p_16_m0, _ = predict_cif_linear(X_16, m0_c1["beta"], h1_m0, m0_c2["beta"], h2_m0)

    # Predict CIF for locked M5 (nonlinear_time)
    b1_nlt = ref_nlt1["coef"].to_numpy()
    b2_nlt = ref_nlt2["coef"].to_numpy()
    h1_nlt = breslow_nlt(X_tr, T_tr, S_tr, b1_nlt, 1, 120)
    h2_nlt = breslow_nlt(X_tr, T_tr, S_tr, b2_nlt, 2, 120)
    p_te_nlt, _ = predict_cif_nlt(X_te, b1_nlt, h1_nlt, b2_nlt, h2_nlt)
    p_16_nlt, _ = predict_cif_nlt(X_16, b1_nlt, h1_nlt, b2_nlt, h2_nlt)

    # Verify Test 2015 metrics against reference CSV
    c_te_m0, c_te_m0_lo, c_te_m0_hi, pairs_te = bootstrap_c_index(T_te, S_te, X_te @ m0_c1["beta"])
    c_te_nlt, c_te_nlt_lo, c_te_nlt_hi, _ = bootstrap_c_index(
        T_te, S_te, make_X_nlt(X_te, 1, 1) @ b1_nlt, make_X_nlt(X_te, 1, 37) @ b1_nlt
    )
    ref_c_lin = float(ref_tm.query("model=='linear' and metric=='C_index_dynamic'")["estimate"].iloc[0])
    ref_c_nlt = float(ref_tm.query("model=='nonlinear_time' and metric=='C_index_dynamic'")["estimate"].iloc[0])
    assert abs(c_te_m0 - ref_c_lin) < 1e-9, f"C_index linear diff: {c_te_m0} vs {ref_c_lin}"
    assert abs(c_te_nlt - ref_c_nlt) < 1e-9, f"C_index nlt diff: {c_te_nlt} vs {ref_c_nlt}"

    # Multi-horizon summary for M0 & M5 on Test 2015 and OOT 2016
    w_tr_map = {h: ipcw_weights_at(kt_tr, kg_tr, T_tr, S_tr, h) for h in HORIZONS}
    w_te_map = {h: ipcw_weights_at(kt_tr, kg_tr, T_te, S_te, h) for h in HORIZONS}
    w_16_map = {h: ipcw_weights_at(kt_tr, kg_tr, T_16, S_16, h) for h in HORIZONS}
    y_tr_map = {h: ((T_tr <= h) & (S_tr == 1)).astype(float) for h in HORIZONS}
    y_te_map = {h: ((T_te <= h) & (S_te == 1)).astype(float) for h in HORIZONS}
    y_16_map = {h: ((T_16 <= h) & (S_16 == 1)).astype(float) for h in HORIZONS}

    mh_rows = []
    max_brier_diff_lin = 0.0
    max_brier_diff_nlt = 0.0
    for h in HORIZONS:
        null_te = float(np.mean(w_te_map[h] * (y_te_map[h] - aj_tr_f1[h - 1]) ** 2))
        null_16 = float(np.mean(w_16_map[h] * (y_16_map[h] - aj_tr_f1[h - 1]) ** 2))
        for dname, preds, wmap, ymap, null_bs in [
            ("Test2015_linear", p_te_m0, w_te_map, y_te_map, null_te),
            ("Test2015_nlt", p_te_nlt, w_te_map, y_te_map, null_te),
            ("OOT2016_linear", p_16_m0, w_16_map, y_16_map, null_16),
            ("OOT2016_nlt", p_16_nlt, w_16_map, y_16_map, null_16),
        ]:
            ev = eval_binary_at_h(ymap[h], preds[:, h - 1], wmap[h])
            bss = 1.0 - ev["brier_ipcw"] / null_bs
            T_cur = T_te if "Test2015" in dname else T_16
            g_h = float(eval_g(kt_tr, kg_tr, np.array([h]))[0])
            mh_rows.append({
                "dataset_model": dname, "horizon": h,
                "cases_le_h": int(ymap[h].sum()),
                "n_at_risk": int((T_cur >= h).sum()),
                "G_h": g_h,
                "max_weight": float(wmap[h].max()),
                "mean_pred": float(preds[:, h - 1].mean()),
                "AJ_train_null": float(aj_tr_f1[h - 1]),
                "brier_model": ev["brier_ipcw"],
                "brier_null": null_bs,
                "bss_pct": bss * 100.0,
                "roc_auc_ipcw": ev["roc_auc_ipcw"],
                "pr_auc_ipcw": ev["pr_auc_ipcw"],
                "pr_lift": ev["pr_lift"],
                "prev_ipcw": ev["prev_ipcw"],
            })
            if dname == "Test2015_linear":
                rb = float(ref_tm.query(f"model=='linear' and metric=='Brier_IPCW' and month=={h}")["estimate"].iloc[0])
                max_brier_diff_lin = max(max_brier_diff_lin, abs(ev["brier_ipcw"] - rb))
            if dname == "Test2015_nlt":
                rb = float(ref_tm.query(f"model=='nonlinear_time' and metric=='Brier_IPCW' and month=={h}")["estimate"].iloc[0])
                max_brier_diff_nlt = max(max_brier_diff_nlt, abs(ev["brier_ipcw"] - rb))
    assert max_brier_diff_lin < 1e-9 and max_brier_diff_nlt < 1e-9
    pd.DataFrame(mh_rows).to_csv(TAB_DIR / "multihorizon_metrics_2015_2016.csv", index=False)

    # -----------------------------------------------------------------------
    print("[3/7] Running OOT 2016 bootstrap C-index & 5-group calibration...")
    c_16_m0, c_16_m0_lo, c_16_m0_hi, pairs_16 = bootstrap_c_index(T_16, S_16, X_16 @ m0_c1["beta"])
    c_16_nlt, c_16_nlt_lo, c_16_nlt_hi, _ = bootstrap_c_index(
        T_16, S_16, make_X_nlt(X_16, 1, 1) @ b1_nlt, make_X_nlt(X_16, 1, 37) @ b1_nlt
    )
    cal_te_m0, obs_all_te = eval_calibration_5g(T_te, S_te, p_te_m0[:, 59])
    cal_16_m0, obs_all_16 = eval_calibration_5g(T_16, S_16, p_16_m0[:, 59])
    cal_te_nlt, _ = eval_calibration_5g(T_te, S_te, p_te_nlt[:, 59])
    cal_16_nlt, _ = eval_calibration_5g(T_16, S_16, p_16_nlt[:, 59])

    # Check calibration against ref_cal (Test 2015 linear)
    cal_diff = float(np.max(np.abs(cal_te_m0["obs_AJ"].to_numpy() - ref_cal["observed_AJ"].to_numpy())))
    assert cal_diff < 1e-10, f"Calibration diff: {cal_diff}"
    cal_te_m0.to_csv(TAB_DIR / "calibration_60_test2015_linear.csv", index=False)
    cal_16_m0.to_csv(TAB_DIR / "calibration_60_oot2016_linear.csv", index=False)
    cal_te_nlt.to_csv(TAB_DIR / "calibration_60_test2015_nlt.csv", index=False)
    cal_16_nlt.to_csv(TAB_DIR / "calibration_60_oot2016_nlt.csv", index=False)

    # -----------------------------------------------------------------------
    print("[4/7] Computing data description, imbalance diagnostics & PSI drift...")
    desc_rows = []
    raw_cols = [
        ("classic_fico", "FICO (điểm)", False),
        ("orig_rate", "Lãi suất ban đầu (%)", False),
        ("orig_upb", "UPB ban đầu (USD)", False),
        ("cltv", "CLTV đã làm sạch (%)", False),
        ("dti", "DTI đã làm sạch (%)", False),
        ("entry_age_months", "Tuổi vào mẫu (tháng)", False),
        ("dti_missing", "Cờ thiếu DTI (0/1)", True),
    ]
    for col, label, is_bin in raw_cols:
        s15 = df15[col].dropna().to_numpy(float)
        s16 = df16[col].dropna().to_numpy(float)
        s_tr = tr[col].dropna().to_numpy(float)
        psi = compute_psi(s_tr, s16, bins=10, is_binary=is_bin)
        desc_rows.append({
            "column": col, "label": label,
            "n_2015": int(len(s15)), "miss_2015": int(df15[col].isna().sum()),
            "mean_2015": float(s15.mean()), "median_2015": float(np.median(s15)),
            "std_2015": float(s15.std(ddof=1)),
            "q25_2015": float(np.quantile(s15, 0.25)), "q75_2015": float(np.quantile(s15, 0.75)),
            "n_2016": int(len(s16)), "miss_2016": int(df16[col].isna().sum()),
            "mean_2016": float(s16.mean()), "median_2016": float(np.median(s16)),
            "std_2016": float(s16.std(ddof=1)),
            "psi_train2015_vs_oot2016": psi,
        })
    pd.DataFrame(desc_rows).to_csv(TAB_DIR / "descriptive_and_psi_2015_2016.csv", index=False)

    # Imbalance audit metrics
    def imb_stats(S_arr: np.ndarray, name: str) -> dict:
        n = len(S_arr)
        n0 = int((S_arr == 0).sum())
        n1 = int((S_arr == 1).sum())
        n2 = int((S_arr == 2).sum())
        p_bin = np.array([n1 / n, (n0 + n2) / n])
        h_bin = float(-np.sum(p_bin * np.log(p_bin)) / np.log(2))
        p_tri = np.array([n0 / n, n1 / n, n2 / n])
        h_tri = float(-np.sum(p_tri * np.log(p_tri)) / np.log(3))
        return {
            "cohort": name, "n_total": n,
            "n_censored_0": n0, "pct_0": n0 / n * 100,
            "n_event_90_1": n1, "pct_1": n1 / n * 100,
            "n_competing_2": n2, "pct_2": n2 / n * 100,
            "IR_binary_non90_over_90": (n0 + n2) / n1,
            "IR_3class_max_over_min": max(n0, n1, n2) / min(n0, n1, n2),
            "H_norm_binary": h_bin, "H_norm_3class": h_tri,
            "EPV_7vars": n1 / 7.0,
        }

    imb_df = pd.DataFrame([
        imb_stats(S_all15, "Sample 2015 (Toàn mẫu)"),
        imb_stats(S_tr, "Train 2015 (80%)"),
        imb_stats(S_te, "Test 2015 (20%)"),
        imb_stats(S_16, "OOT Cohort 2016"),
    ])
    imb_df.to_csv(TAB_DIR / "imbalance_audit.csv", index=False)

    # -----------------------------------------------------------------------
    print("[5/7] Running Train-only imbalance benchmark (Weighted / Undersample / Survival-SMOTE)...")
    rng = np.random.default_rng(SEED)

    # M1_w5: moderate weight w+ = 5
    w_w5 = np.where(S_tr == 1, 5.0, 1.0)
    fit_w5 = fit_cox_efron(X_tr, T_tr, S_tr == 1, weights=w_w5)

    # M1_bal: balanced weight w+ = n_non / n_pos
    ratio_bal = float((S_tr != 1).sum() / (S_tr == 1).sum())
    w_bal = np.where(S_tr == 1, ratio_bal, 1.0)
    fit_bal = fit_cox_efron(X_tr, T_tr, S_tr == 1, weights=w_bal)

    # M2_us5: stratified random undersampling 1:5 on non-90+ (preserving J=2 vs J=0 ratio)
    idx_pos = np.flatnonzero(S_tr == 1)
    idx_c2 = np.flatnonzero(S_tr == 2)
    idx_c0 = np.flatnonzero(S_tr == 0)
    target_non = 5 * len(idx_pos)  # 8190
    frac_c2 = len(idx_c2) / (len(idx_c2) + len(idx_c0))
    n_c2_s = int(round(target_non * frac_c2))
    n_c0_s = target_non - n_c2_s
    sel_c2 = rng.choice(idx_c2, size=n_c2_s, replace=False)
    sel_c0 = rng.choice(idx_c0, size=n_c0_s, replace=False)
    idx_us = np.sort(np.concatenate([idx_pos, sel_c2, sel_c0]))
    X_us, T_us, S_us = X_tr[idx_us], T_tr[idx_us], S_tr[idx_us]
    fit_us5 = fit_cox_efron(X_us, T_us, S_us == 1)

    # M3_smote: Survival-aware SMOTE (k=5 within J=1 matching dti_missing; 3x synthetic -> 4,914 synth)
    n_synth_factor = 3
    syn_X_list, syn_T_list = [], []
    cont_idx = [0, 1, 2, 3, 4, 5]
    for miss_val in (0, 1):
        sub_idx = np.flatnonzero((S_tr == 1) & (X_tr[:, 6] == miss_val))
        X_sub = X_tr[sub_idx][:, cont_idx]
        T_sub = T_tr[sub_idx].astype(float)
        stds = np.where(X_sub.std(axis=0) > 0, X_sub.std(axis=0), 1.0)
        X_sub_std = X_sub / stds
        k_nn = min(5, len(sub_idx) - 1)
        nn = NearestNeighbors(n_neighbors=k_nn + 1, metric="euclidean").fit(X_sub_std)
        _, neigh = nn.kneighbors(X_sub_std)
        neigh = neigh[:, 1:]  # exclude self
        n_gen = len(sub_idx) * n_synth_factor
        pick_i = rng.integers(0, len(sub_idx), size=n_gen)
        pick_j = neigh[pick_i, rng.integers(0, k_nn, size=n_gen)]
        lam = rng.random(size=n_gen)
        x_new_cont = X_sub[pick_i] + lam[:, None] * (X_sub[pick_j] - X_sub[pick_i])
        x_new = np.column_stack([x_new_cont, np.full(n_gen, float(miss_val))])
        t_new = np.maximum(1, np.rint(T_sub[pick_i] + lam * (T_sub[pick_j] - T_sub[pick_i]))).astype(int)
        syn_X_list.append(x_new)
        syn_T_list.append(t_new)
    X_sm_syn = np.vstack(syn_X_list)
    T_sm_syn = np.concatenate(syn_T_list)
    S_sm_syn = np.ones(len(T_sm_syn), dtype=int)
    X_sm = np.vstack([X_tr, X_sm_syn])
    T_sm = np.concatenate([T_tr, T_sm_syn])
    S_sm = np.concatenate([S_tr, S_sm_syn])
    fit_smote = fit_cox_efron(X_sm, T_sm, S_sm == 1)

    # Save HR comparison table
    hr_rows = []
    for j, feat in enumerate(FEATURES):
        hr_rows.append({
            "feature": feat, "label": FEATURE_LABELS_VI[feat],
            "M0_baseline": float(m0_c1["hr"][j]),
            "M1_w5": float(fit_w5["hr"][j]),
            "M1_bal": float(fit_bal["hr"][j]),
            "M2_us5": float(fit_us5["hr"][j]),
            "M3_smote": float(fit_smote["hr"][j]),
        })
    pd.DataFrame(hr_rows).to_csv(TAB_DIR / "imbalance_hr_comparison.csv", index=False)

    # Build model specs (note: Cox 2 stays fixed at baseline M0)
    models = [
        ("M0_baseline", "Cox tuyến tính gốc (Baseline)", m0_c1["beta"], h1_m0, False),
        ("M1_w5_raw", f"Weighted Cox (w+=5) — Chưa HC", fit_w5["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_w5["beta"], 1, 120, weights=w_w5), False),
        ("M1_w5_recal", f"Weighted Cox (w+=5) — Đã HC nền", fit_w5["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_w5["beta"], 1, 120), True),
        ("M1_bal_raw", f"Weighted Cox (cân bằng) — Chưa HC", fit_bal["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_bal["beta"], 1, 120, weights=w_bal), False),
        ("M1_bal_recal", f"Weighted Cox (cân bằng) — Đã HC nền", fit_bal["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_bal["beta"], 1, 120), True),
        ("M2_us5_raw", "Undersampling 1:5 — Chưa HC", fit_us5["beta"], breslow_linear(X_us, T_us, S_us, fit_us5["beta"], 1, 120), False),
        ("M2_us5_recal", "Undersampling 1:5 — Đã HC nền", fit_us5["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_us5["beta"], 1, 120), True),
        ("M3_smote_raw", "Survival-SMOTE (3×) — Chưa HC", fit_smote["beta"], breslow_linear(X_sm, T_sm, S_sm, fit_smote["beta"], 1, 120), False),
        ("M3_smote_recal", "Survival-SMOTE (3×) — Đã HC nền", fit_smote["beta"], breslow_linear(X_tr, T_tr, S_tr, fit_smote["beta"], 1, 120), True),
    ]

    null_te_60 = float(np.mean(w_te_map[60] * (y_te_map[60] - aj_tr_f1[59]) ** 2))
    null_16_60 = float(np.mean(w_16_map[60] * (y_16_map[60] - aj_tr_f1[59]) ** 2))
    null_te_120 = float(np.mean(w_te_map[120] * (y_te_map[120] - aj_tr_f1[119]) ** 2))
    null_16_120 = float(np.mean(w_16_map[120] * (y_16_map[120] - aj_tr_f1[119]) ** 2))

    bench_te, bench_16 = [], []
    cal_curves_te = {}
    cal_curves_16 = {}

    for key, label, b1_k, h1_k, is_recal in models:
        pte, _ = predict_cif_linear(X_te, b1_k, h1_k, m0_c2["beta"], h2_m0)
        p16, _ = predict_cif_linear(X_16, b1_k, h1_k, m0_c2["beta"], h2_m0)
        for dtag, Xd, Td, Sd, pd_arr, w60, y60, w120, y120, n60, n120, obs_all, store, cstore in [
            ("test2015", X_te, T_te, S_te, pte, w_te_map[60], y_te_map[60], w_te_map[120], y_te_map[120], null_te_60, null_te_120, obs_all_te, bench_te, cal_curves_te),
            ("oot2016", X_16, T_16, S_16, p16, w_16_map[60], y_16_map[60], w_16_map[120], y_16_map[120], null_16_60, null_16_120, obs_all_16, bench_16, cal_curves_16),
        ]:
            c_idx, _ = dynamic_c_index(Td, Sd, Xd @ b1_k)
            ev60 = eval_binary_at_h(y60, pd_arr[:, 59], w60)
            ev120 = eval_binary_at_h(y120, pd_arr[:, 119], w120)
            mean_p60 = float(pd_arr[:, 59].mean())
            grp = pd.qcut(pd_arr[:, 59], 5, labels=False, duplicates="drop")
            g_pred, g_obs = [], []
            for k in range(5):
                mk = grp == k
                _, fk, _ = aj_curve(Td[mk], Sd[mk], 60)
                g_pred.append(float(pd_arr[mk, 59].mean()))
                g_obs.append(float(fk[59]))
            cstore[key] = (g_pred, g_obs)
            ece5 = float(np.mean(np.abs(np.array(g_pred) - np.array(g_obs))))
            store.append({
                "model_key": key, "label": label, "recalibrated": is_recal,
                "c_index": c_idx,
                "pred60_mean_pct": mean_p60 * 100.0,
                "obs60_AJ_pct": obs_all * 100.0,
                "ratio_pred_obs": mean_p60 / obs_all,
                "ece5_60m_pct": ece5 * 100.0,
                "brier_60m": ev60["brier_ipcw"],
                "bss_60m_pct": (1.0 - ev60["brier_ipcw"] / n60) * 100.0,
                "brier_120m": ev120["brier_ipcw"],
                "bss_120m_pct": (1.0 - ev120["brier_ipcw"] / n120) * 100.0,
                "roc_auc_60m": ev60["roc_auc_ipcw"],
                "pr_auc_60m": ev60["pr_auc_ipcw"],
                "pr_lift_60m": ev60["pr_lift"],
                "lift_g5_60m": g_obs[4] / obs_all,
            })

    # Append M5 (nonlinear_time) for unified comparison
    for dtag, Xd, Td, Sd, pd_arr, w60, y60, w120, y120, n60, n120, obs_all, store, cstore in [
        ("test2015", X_te, T_te, S_te, p_te_nlt, w_te_map[60], y_te_map[60], w_te_map[120], y_te_map[120], null_te_60, null_te_120, obs_all_te, bench_te, cal_curves_te),
        ("oot2016", X_16, T_16, S_16, p_16_nlt, w_16_map[60], y_16_map[60], w_16_map[120], y_16_map[120], null_16_60, null_16_120, obs_all_16, bench_16, cal_curves_16),
    ]:
        c_idx = c_te_nlt if dtag == "test2015" else c_16_nlt
        ev60 = eval_binary_at_h(y60, pd_arr[:, 59], w60)
        ev120 = eval_binary_at_h(y120, pd_arr[:, 119], w120)
        mean_p60 = float(pd_arr[:, 59].mean())
        grp = pd.qcut(pd_arr[:, 59], 5, labels=False, duplicates="drop")
        g_pred, g_obs = [], []
        for k in range(5):
            mk = grp == k
            _, fk, _ = aj_curve(Td[mk], Sd[mk], 60)
            g_pred.append(float(pd_arr[mk, 59].mean()))
            g_obs.append(float(fk[59]))
        cstore["M5_nlt"] = (g_pred, g_obs)
        ece5 = float(np.mean(np.abs(np.array(g_pred) - np.array(g_obs))))
        store.append({
            "model_key": "M5_nlt", "label": "Cox mở rộng (phi tuyến + T>36)", "recalibrated": True,
            "c_index": c_idx,
            "pred60_mean_pct": mean_p60 * 100.0,
            "obs60_AJ_pct": obs_all * 100.0,
            "ratio_pred_obs": mean_p60 / obs_all,
            "ece5_60m_pct": ece5 * 100.0,
            "brier_60m": ev60["brier_ipcw"],
            "bss_60m_pct": (1.0 - ev60["brier_ipcw"] / n60) * 100.0,
            "brier_120m": ev120["brier_ipcw"],
            "bss_120m_pct": (1.0 - ev120["brier_ipcw"] / n120) * 100.0,
            "roc_auc_60m": ev60["roc_auc_ipcw"],
            "pr_auc_60m": ev60["pr_auc_ipcw"],
            "pr_lift_60m": ev60["pr_lift"],
            "lift_g5_60m": g_obs[4] / obs_all,
        })

    df_bench_te = pd.DataFrame(bench_te)
    df_bench_16 = pd.DataFrame(bench_16)
    df_bench_te.to_csv(TAB_DIR / "imbalance_benchmark_test2015.csv", index=False)
    df_bench_16.to_csv(TAB_DIR / "imbalance_benchmark_oot2016.csv", index=False)

    # -----------------------------------------------------------------------
    print("[6/7] Running post-hoc cost-sensitive threshold optimization (learned on Train 2015)...")
    p_tr60 = p_tr_m0[:, 59]
    y_tr60 = y_tr_map[60]
    w_tr60 = w_tr_map[60]

    grid = np.linspace(0.005, 0.25, 491)
    f1_vals = [eval_threshold(y_tr60, p_tr60, w_tr60, tau)["f1_ipcw"] for tau in grid]
    f2_vals = [eval_threshold(y_tr60, p_tr60, w_tr60, tau)["f2_ipcw"] for tau in grid]
    tau_f1 = float(grid[int(np.argmax(f1_vals))])
    tau_f2 = float(grid[int(np.argmax(f2_vals))])
    tau_top20 = float(np.quantile(p_tr60, 0.80))
    tau_top10 = float(np.quantile(p_tr60, 0.90))

    rules = [
        ("Tối ưu F1 (trên Train)", tau_f1),
        ("Tối ưu F2 (trên Train)", tau_f2),
        ("Chi phí Bayes 10:1 (1/11)", 1.0 / 11.0),
        ("Chi phí Bayes 20:1 (1/21)", 1.0 / 21.0),
        ("Chi phí Bayes 30:1 (1/31)", 1.0 / 31.0),
        ("Phân vị Top-20% (Train)", tau_top20),
        ("Phân vị Top-10% (Train)", tau_top10),
        ("Ngưỡng mặc định 0,50", 0.50),
    ]
    thr_rows = []
    for rname, tau in rules:
        for dname, yd, pd60, wd in [
            ("Test2015", y_te_map[60], p_te_m0[:, 59], w_te_map[60]),
            ("OOT2016", y_16_map[60], p_16_m0[:, 59], w_16_map[60]),
        ]:
            res = eval_threshold(yd, pd60, wd, tau, c_ratio=20.0)
            thr_rows.append({"rule": rname, "dataset": dname, **res})
    df_thr = pd.DataFrame(thr_rows)
    df_thr.to_csv(TAB_DIR / "threshold_optimization_results.csv", index=False)

    # Save master verification JSON
    checks = {
        "beta_cox1_max_diff_vs_lifelines": b1_diff,
        "beta_cox2_max_diff_vs_lifelines": b2_diff,
        "test2015_c_index_linear": c_te_m0,
        "test2015_c_index_linear_ci95": [c_te_m0_lo, c_te_m0_hi],
        "test2015_c_index_pairs": pairs_te,
        "test2015_c_index_nlt": c_te_nlt,
        "test2015_c_index_nlt_ci95": [c_te_nlt_lo, c_te_nlt_hi],
        "test2015_max_brier_diff_linear": max_brier_diff_lin,
        "test2015_max_brier_diff_nlt": max_brier_diff_nlt,
        "test2015_cal_max_diff": cal_diff,
        "oot2016_n": int(len(df16)),
        "oot2016_events_le60": int(y_16_map[60].sum()),
        "oot2016_c_index_linear": c_16_m0,
        "oot2016_c_index_linear_ci95": [c_16_m0_lo, c_16_m0_hi],
        "oot2016_c_index_pairs": pairs_16,
        "oot2016_c_index_nlt": c_16_nlt,
        "oot2016_c_index_nlt_ci95": [c_16_nlt_lo, c_16_nlt_hi],
        "oot2016_obs_aj60_pct": obs_all_16 * 100.0,
        "oot2016_pred60_linear_pct": float(p_16_m0[:, 59].mean() * 100.0),
        "oot2016_pred60_nlt_pct": float(p_16_nlt[:, 59].mean() * 100.0),
        "train_medians": med,
        "imbalance_train_w_bal": ratio_bal,
        "undersample_n": int(len(X_us)),
        "smote_synth_n": int(len(X_sm_syn)),
        "smote_total_n": int(len(X_sm)),
        "thresholds_learned_on_train": {
            "F1": tau_f1, "F2": tau_f2, "Top20": tau_top20, "Top10": tau_top10
        },
        "all_verified": bool(
            b1_diff < 1e-9 and b2_diff < 1e-9 and max_brier_diff_lin < 1e-9
            and max_brier_diff_nlt < 1e-9 and cal_diff < 1e-10
        ),
    }
    (TAB_DIR / "verification_checks.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8")

    # -----------------------------------------------------------------------
    print("[7/7] Generating publication-quality charts...")
    months = np.arange(1, 121)

    # Fig 1: Follow-up duration histogram (49,974 loans)
    fig, ax = plt.subplots(figsize=(7.6, 4.0))
    d_vals = df15["duration_months"].to_numpy()
    med_d = float(np.median(d_vals))
    q25_d, q75_d = np.quantile(d_vals, [0.25, 0.75])
    ax.hist(d_vals, bins=27, color=C_BLUE, edgecolor="white", linewidth=0.5, alpha=0.92)
    ax.axvline(med_d, color=C_ORANGE, linestyle="--", linewidth=1.6, label=f"Trung vị = {med_d:.0f} tháng")
    ax.axvspan(q25_d, q75_d, color=C_ORANGE, alpha=0.10, label=f"IQR = [{q25_d:.0f}; {q75_d:.0f}] tháng")
    ax.set_xlabel("Thời lượng theo dõi kể từ tháng đầu quan sát (tháng)")
    ax.set_ylabel("Số khoản vay")
    ax.set_title("Phân bố thời lượng theo dõi quan sát (Sample 2015, N = 49.974)")
    ax.grid(axis="y", alpha=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=True, facecolor="white", edgecolor="#DCE3EA")
    fig.tight_layout()
    p1 = FIG_DIR / "followup_duration_2015.png"
    fig.savefig(p1, dpi=300)
    plt.close(fig)

    # Fig 2: Aalen-Johansen CIF on full 2015 cohort (49,974 loans)
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    ax.step(months, aj_all15_f1 * 100, where="post", color=C_BLUE, linewidth=2.0, label="Quá hạn 90+ (J = 1)")
    ax.step(months, aj_all15_f2 * 100, where="post", color=C_ORANGE, linewidth=2.0, label="Kết thúc 01/09 (J = 2)")
    ax.step(months, aj_all15_s * 100, where="post", color=C_GREEN, linewidth=2.0, label="Chưa gặp biến cố (S_all)")
    ax.set_xlim(0, 120)
    ax.set_ylim(0, 102)
    ax.set_xlabel("Số tháng từ lần đầu quan sát")
    ax.set_ylabel("Xác suất (%)")
    ax.set_title("Ước lượng Aalen–Johansen trên toàn mẫu Sample 2015 (N = 49.974)")
    ax.grid(True, alpha=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=True, facecolor="white", edgecolor="#DCE3EA", loc="center right")
    fig.tight_layout()
    p2 = FIG_DIR / "aalen_johansen_2015.png"
    fig.savefig(p2, dpi=300)
    plt.close(fig)

    # Fig 3: CIF 90+ comparison (2015 full, Test 2015, OOT 2016 + COVID window)
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    ax.axvspan(40, 55, color="#F3D9D7", alpha=0.55, label="Giai đoạn COVID-19 (tháng 40–55 của Cohort 2016)")
    ax.step(months, aj_all15_f1 * 100, where="post", color=C_DARK, linewidth=2.0, label="Sample 2015 — Toàn mẫu (N = 49.974)")
    ax.step(months, aj_te_f1 * 100, where="post", color=C_BLUE, linewidth=1.6, linestyle="--", label="Sample 2015 — Tập Test (N = 9.995)")
    ax.step(months, aj_16_f1 * 100, where="post", color=C_RED, linewidth=2.0, label="OOT Cohort 2016 (N = 49.977)")
    ax.set_xlim(0, 120)
    ax.set_ylim(0, 5.4)
    ax.set_xlabel("Số tháng từ lần đầu quan sát")
    ax.set_ylabel("CIF quá hạn 90+ (%)")
    ax.set_title("So sánh xác suất tích lũy quá hạn 90+: Sample 2015 và OOT Cohort 2016")
    ax.grid(True, alpha=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=True, facecolor="white", edgecolor="#DCE3EA", loc="upper left")
    fig.tight_layout()
    p3 = FIG_DIR / "cif_90plus_2015_vs_2016.png"
    fig.savefig(p3, dpi=300)
    plt.close(fig)

    # Fig 4 & 5: Calibration 5 groups (Test 2015 & OOT 2016)
    def plot_cal(cal_df: pd.DataFrame, title: str, png_path: Path, pdf_path: Path | None = None):
        fig, ax = plt.subplots(figsize=(5.1, 4.7))
        px = cal_df["pred_mean"].to_numpy() * 100
        py = cal_df["obs_AJ"].to_numpy() * 100
        ylo = np.maximum(0.0, (cal_df["obs_AJ"] - cal_df["obs_lower95"]).to_numpy() * 100)
        yhi = np.maximum(0.0, (cal_df["obs_upper95"] - cal_df["obs_AJ"]).to_numpy() * 100)
        lim = max(px.max(), (cal_df["obs_upper95"].max() * 100)) * 1.12
        ax.plot([0, lim], [0, lim], "--", color=C_GRAY, linewidth=1.2, label="Hiệu chuẩn lý tưởng (y = x)")
        ax.errorbar(px, py, yerr=[ylo, yhi], fmt="o-", color=C_DARK, ecolor=C_BLUE, elinewidth=1.5, capsize=4, markersize=6, label="5 nhóm nguy cơ (KTC 95%)")
        for idx_g, (xi, yi) in enumerate(zip(px, py), 1):
            dx = 0.025 * lim
            dy = -0.045 * lim if idx_g in (1, 3, 5) else 0.02 * lim
            ax.annotate(str(idx_g), (xi, yi), xytext=(xi + dx, yi + dy), fontsize=8.5, fontweight="bold", color=C_DARK)
        ax.set_xlim(0, lim)
        ax.set_ylim(0, lim)
        ax.set_xlabel("CIF 90+ dự báo trung bình (%)")
        ax.set_ylabel("CIF 90+ quan sát Aalen–Johansen (%)")
        ax.set_title(title, fontsize=10.2)
        ax.grid(True, alpha=0.65)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#DCE3EA")
        fig.tight_layout()
        fig.savefig(png_path, dpi=300)
        if pdf_path is not None:
            fig.savefig(pdf_path)
        plt.close(fig)

    p4 = FIG_DIR / "calibration_60_test2015_linear.png"
    plot_cal(cal_te_m0, "Hiệu chuẩn 60 tháng — Test 2015 (N = 9.995)", p4)

    p5 = FIG_DIR / "calibration_60_oot2016_linear.png"
    p5_pdf = FIG_DIR / "calibration_2016_oot.pdf"
    plot_cal(cal_16_m0, "Hiệu chuẩn 60 tháng — OOT Cohort 2016 (N = 49.977)", p5, p5_pdf)

    # Fig 6: Imbalance calibration & PR-AUC/BSS comparison (2-panel)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 4.35), gridspec_kw={"width_ratios": [1.05, 1.15]})

    # Left panel: Calibration on Test 2015 (Raw distorted vs Recalibrated vs Baseline)
    ax1.plot([0, 8.2], [0, 8.2], "--", color=C_GRAY, linewidth=1.2, label="Lý tưởng (y = x)")
    curve_specs = [
        ("M0_baseline", "M0 gốc (tuyến tính)", C_DARK, "-", "o", 2.0),
        ("M1_w5_raw", "Weighted (w+=5) — Chưa HC", C_RED, ":", "s", 1.5),
        ("M2_us5_raw", "Undersample 1:5 — Chưa HC", C_ORANGE, ":", "^", 1.5),
        ("M3_smote_raw", "SMOTE (3×) — Chưa HC", C_PURPLE, ":", "D", 1.5),
        ("M1_w5_recal", "Weighted (w+=5) — Đã HC nền", C_RED, "-", "o", 1.4),
        ("M2_us5_recal", "Undersample 1:5 — Đã HC nền", C_ORANGE, "-", "o", 1.4),
        ("M3_smote_recal", "SMOTE (3×) — Đã HC nền", C_PURPLE, "-", "o", 1.4),
    ]
    for k, lbl, col, ls, mk, lw in curve_specs:
        gp, go = cal_curves_te[k]
        ax1.plot(np.array(gp) * 100, np.array(go) * 100, color=col, linestyle=ls, marker=mk, linewidth=lw, markersize=4.2, label=lbl, alpha=0.92)
    ax1.set_xlim(0, 23)
    ax1.set_ylim(0, 8.2)
    ax1.set_xlabel("CIF 90+ dự báo trung bình (%)")
    ax1.set_ylabel("CIF 90+ quan sát AJ (%)")
    ax1.set_title("Hiệu chuẩn 60m trước & sau hiệu chỉnh nền (Test 2015)", fontsize=10)
    ax1.grid(True, alpha=0.65)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="lower right", fontsize=7.0, frameon=True, facecolor="white", edgecolor="#DCE3EA")

    # Right panel: IPCW PR-AUC (60m) on Test 2015 vs OOT 2016 for main recalibrated/baseline models
    bar_keys = ["M0_baseline", "M1_w5_recal", "M1_bal_recal", "M2_us5_recal", "M3_smote_recal", "M5_nlt"]
    bar_lbls = ["M0 gốc", "W (w=5)\nHC", "W (bal)\nHC", "US 1:5\nHC", "SMOTE 3×\nHC", "M5 mở\nrộng"]
    pr_te = [float(df_bench_te.query("model_key==@k")["pr_auc_60m"].iloc[0]) * 100 for k in bar_keys]
    pr_16 = [float(df_bench_16.query("model_key==@k")["pr_auc_60m"].iloc[0]) * 100 for k in bar_keys]
    prev_te60_pct = float(w_te_map[60][y_te_map[60] == 1].sum() / w_te_map[60].sum()) * 100
    prev_1660_pct = float(w_16_map[60][y_16_map[60] == 1].sum() / w_16_map[60].sum()) * 100
    x_pos = np.arange(len(bar_keys))
    bw = 0.36
    b_a = ax2.bar(x_pos - bw / 2, pr_te, bw, color=C_BLUE, label=f"Test 2015 (nền {prev_te60_pct:.2f}%)".replace(".", ","))
    b_b = ax2.bar(x_pos + bw / 2, pr_16, bw, color=C_ORANGE, label=f"OOT 2016 (nền {prev_1660_pct:.2f}%)".replace(".", ","))
    for bars in (b_a, b_b):
        for rect in bars:
            h_v = rect.get_height()
            ax2.text(rect.get_x() + rect.get_width() / 2, h_v + 0.25, f"{h_v:.1f}".replace(".", ","), ha="center", va="bottom", fontsize=7.0, color="#333333")
    ax2.set_xticks(x_pos)
    ax2.set_xticklabels(bar_lbls, fontsize=8.0)
    ax2.set_ylabel("IPCW PR-AUC tại 60 tháng (%)")
    ax2.set_ylim(0, max(max(pr_te), max(pr_16)) * 1.28)
    ax2.set_title("So sánh IPCW PR-AUC (60m) giữa các phương pháp", fontsize=10)
    ax2.grid(axis="y", alpha=0.65)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper right", fontsize=7.8, frameon=True, facecolor="white", edgecolor="#DCE3EA")

    fig.tight_layout(w_pad=2.2)
    p6 = FIG_DIR / "imbalance_calibration_comparison.png"
    p6_pdf = FIG_DIR / "imbalance_comparison.pdf"
    fig.savefig(p6, dpi=300)
    fig.savefig(p6_pdf)
    plt.close(fig)

    # Fig 7: IPCW Precision-Recall Curve & Thresholds at 60m
    from sklearn.metrics import precision_recall_curve
    fig, ax = plt.subplots(figsize=(7.6, 4.35))
    annot_pos = {
        "Test2015": {
            "Tối ưu F2 (trên Train)": ("F2", "o", (0.565, 0.044)),
            "Chi phí Bayes 20:1 (1/21)": ("20:1", "s", (0.295, 0.062)),
            "Phân vị Top-20% (Train)": ("Top20%", "^", (0.395, 0.042)),
        },
        "OOT2016": {
            "Tối ưu F2 (trên Train)": ("F2", "o", (0.485, 0.130)),
            "Chi phí Bayes 20:1 (1/21)": ("20:1", "s", (0.285, 0.156)),
            "Phân vị Top-20% (Train)": ("Top20%", "^", (0.370, 0.139)),
        },
    }
    for dtag, lbl, col, yd, pd60, wd in [
        ("Test2015", ("Test 2015 (M0, PR-AUC = {:.3f})".format(float(df_bench_te.query("model_key=='M0_baseline'")["pr_auc_60m"].iloc[0]))).replace(".", ","), C_BLUE, y_te_map[60], p_te_m0[:, 59], w_te_map[60]),
        ("OOT2016", ("OOT 2016 (M0, PR-AUC = {:.3f})".format(float(df_bench_16.query("model_key=='M0_baseline'")["pr_auc_60m"].iloc[0]))).replace(".", ","), C_ORANGE, y_16_map[60], p_16_m0[:, 59], w_16_map[60]),
    ]:
        prec, rec, _ = precision_recall_curve(yd, pd60, sample_weight=wd)
        prev = float(wd[yd == 1].sum() / wd.sum())
        ax.plot(rec, prec, color=col, linewidth=2.0, label=lbl)
        ax.axhline(prev, color=col, linestyle="--", linewidth=0.9, alpha=0.65)
        for rname, (short, mk, xy_txt) in annot_pos[dtag].items():
            row = df_thr.query("rule==@rname and dataset==@dtag").iloc[0]
            px_v, py_v = float(row["recall_ipcw"]), float(row["precision_ipcw"])
            ax.scatter(px_v, py_v, color=col, edgecolor="white", s=58, marker=mk, zorder=5)
            ax.annotate(
                short,
                xy=(px_v, py_v),
                xytext=xy_txt,
                textcoords="data",
                fontsize=7.6,
                color=col,
                fontweight="bold",
                ha="center",
                va="center",
                bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor=col, alpha=0.88, linewidth=0.6),
                arrowprops=dict(arrowstyle="-", color=col, lw=0.85, alpha=0.85),
                zorder=6,
            )
    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 0.30)
    ax.set_xlabel("IPCW Recall (Độ nhạy phát hiện ca 90+ trong 60 tháng)")
    ax.set_ylabel("IPCW Precision (Tỷ lệ cảnh báo đúng)")
    ax.set_title("Đường cong IPCW Precision–Recall tại 60 tháng và các ngưỡng quyết định (M0)")
    ax.grid(True, alpha=0.65)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#DCE3EA")
    fig.tight_layout()
    p7 = FIG_DIR / "pr_curve_and_threshold_60m.png"
    p7_pdf = FIG_DIR / "threshold_60m.pdf"
    fig.savefig(p7, dpi=300)
    fig.savefig(p7_pdf)
    plt.close(fig)

    print("\n=== VERIFICATION SUMMARY ===")
    print(json.dumps(checks, indent=2, ensure_ascii=False))
    print("\n=== IMBALANCE BENCHMARK (TEST 2015) ===")
    print(df_bench_te[["model_key", "c_index", "pred60_mean_pct", "brier_60m", "bss_60m_pct", "pr_auc_60m", "lift_g5_60m"]].to_string(index=False))
    print("\n=== IMBALANCE BENCHMARK (OOT 2016) ===")
    print(df_bench_16[["model_key", "c_index", "pred60_mean_pct", "brier_60m", "bss_60m_pct", "pr_auc_60m", "lift_g5_60m"]].to_string(index=False))
    print("\n=== THRESHOLD OPTIMIZATION ===")
    print(df_thr.to_string(index=False))
    print("\nDONE. All outputs written to:", OUT_ROOT)


if __name__ == "__main__":
    main()
