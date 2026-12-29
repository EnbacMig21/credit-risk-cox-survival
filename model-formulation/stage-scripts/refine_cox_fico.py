#!/usr/bin/env python3
"""Training-only comparison of FICO functional forms for the approved Cox cohort.

Run: python3 refine_cox_fico.py --out cox_fico_refinement
No fitting, model selection, or performance evaluation uses the held-out test set.
Default: 5-fold stratified CV, four predeclared unpenalized Cox candidates.
The competing-cause model stays linear during this step to isolate the FICO change
in the primary cause. Month 1--60 IBS is secondary/exploratory, not a final horizon.
"""
import argparse
import hashlib
import json
import platform
import warnings
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy
from scipy.stats import chi2, false_discovery_control
from scipy.interpolate import CubicSpline
import sklearn
from sklearn.model_selection import StratifiedKFold
import lifelines
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.exceptions import ConvergenceWarning
from lifelines.statistics import proportional_hazard_test
from lifelines.utils import concordance_index

CANDIDATES = ('linear', 'quadratic', 'rcs3', 'rcs4')
FICO_DF = {'linear': 1, 'quadratic': 2, 'rcs3': 2, 'rcs4': 3}
OTHER = ['rate_pp', 'upb_100k', 'cltv_10', 'dti_10', 'age_12', 'dti_missing']


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding='utf-8')


def status(data):
    return np.where(data.event.eq(1), 1,
                    np.where(data.exit_reason.isin(['terminal_01', 'terminal_09']), 2, 0))


class Design:
    """Restricted cubic spline basis with linear tails; no intercept in Cox.

    x = (FICO - 750)/50. For sorted knots k1,...,kK, nonlinear term j is
    [(x-kj)+^3 -(x-kK-1)+^3*(kK-kj)/(kK-kK-1)
      +(x-kK)+^3*(kK-1-kj)/(kK-kK-1)]/(kK-k1)^2.
    j=1,...,K-2. FICO=750 is only a fixed numerical reference, not learned.
    """
    def __init__(self, kind):
        self.kind = kind

    def fit(self, data):
        self.medians = {c: float(data[c].median()) for c in ['dti', 'cltv']}
        self.knots = None
        if self.kind in ('rcs3', 'rcs4'):
            q = [0.1, 0.5, 0.9] if self.kind == 'rcs3' else [0.05, 0.35, 0.65, 0.95]
            self.knots = np.quantile((data.classic_fico.to_numpy()-750)/50, q)
            if not np.all(np.diff(self.knots) > 0):
                raise ValueError('Spline knots are not distinct')
        return self

    def transform(self, data):
        x = (data.classic_fico.astype(float)-750)/50
        out = pd.DataFrame({'fico_linear': x}, index=data.index)
        if self.kind == 'quadratic':
            out['fico_quadratic'] = x**2
        if self.knots is not None:
            a, b = self.knots[-2:]
            for j, k in enumerate(self.knots[:-2], 1):
                out[f'fico_rcs_{j}'] = (np.maximum(x-k, 0)**3
                    - np.maximum(x-a, 0)**3*(b-k)/(b-a)
                    + np.maximum(x-b, 0)**3*(a-k)/(b-a)) / (b-self.knots[0])**2
        out['rate_pp'] = data.orig_rate
        out['upb_100k'] = data.orig_upb/100000
        out['cltv_10'] = data.cltv.fillna(self.medians['cltv'])/10
        out['dti_10'] = data.dti.fillna(self.medians['dti'])/10
        out['age_12'] = data.entry_age_months/12
        out['dti_missing'] = data.dti_missing
        if not np.isfinite(out.to_numpy()).all():
            raise ValueError('Nonfinite design matrix')
        return out

    def metadata(self):
        return {'kind': self.kind, 'medians': self.medians, 'fico_reference': 750,
                'fico_scale': 50, 'knots_fico': None if self.knots is None
                else (self.knots*50+750).tolist()}


def model_frame(data, design, cause=1):
    frame = design.transform(data)
    frame['duration'] = data.duration_months.astype(float)
    frame['event'] = (status(data) == cause).astype(int)
    return frame


def fit(data, design, cause=1):
    frame = model_frame(data, design, cause)
    with warnings.catch_warnings():
        warnings.simplefilter('error', ConvergenceWarning)
        model = CoxPHFitter(penalizer=0).fit(frame, 'duration', 'event', batch_mode=True)
    if not np.isfinite(model.params_.to_numpy()).all():
        raise ValueError('Nonfinite fitted coefficients')
    return model, frame


def predict_cif(primary, competing, xp, xc, horizon=60):
    rp = primary.predict_partial_hazard(xp).to_numpy()
    rc = competing.predict_partial_hazard(xc).to_numpy()
    grid = np.arange(1, horizon+1)
    hp = primary.baseline_hazard_.iloc[:, 0].reindex(grid, fill_value=0).to_numpy()
    hc = competing.baseline_hazard_.iloc[:, 0].reindex(grid, fill_value=0).to_numpy()
    s, f1, f2 = np.ones(len(xp)), np.zeros(len(xp)), np.zeros(len(xp))
    result = []
    for ap, ac in zip(hp, hc):
        a, b = ap*rp, ac*rc
        total = a+b
        delta = s*(-np.expm1(-total))
        f1 += delta*np.divide(a, total, out=np.zeros_like(a), where=total > 0)
        f2 += delta*np.divide(b, total, out=np.zeros_like(b), where=total > 0)
        s *= np.exp(-total)
        np.testing.assert_allclose(s+f1+f2, 1, atol=1e-12)
        result.append(f1.copy())
    result = np.asarray(result).T
    assert np.all(np.diff(result, axis=1) >= -1e-12)
    assert np.all((result >= 0) & (result <= 1))
    return result


def aj_curve(data, horizon=60):
    durations, states = data.duration_months.to_numpy(), status(data)
    s, f, result = 1., 0., []
    for t in range(1, horizon+1):
        n = np.sum(durations >= t)
        if n:
            d1 = np.sum((durations == t) & (states == 1))
            da = np.sum((durations == t) & (states > 0))
            f += s*d1/n
            s *= 1-da/n
        result.append(f)
    return np.asarray(result)


def brier_weights(training, validation, horizon=60):
    km = KaplanMeierFitter().fit(training.duration_months, event_observed=status(training) == 0)
    kt = km.survival_function_.index.to_numpy()
    kg = km.survival_function_.iloc[:, 0].to_numpy()
    def g(t, left=False):
        ix = np.searchsorted(kt, t, side='left' if left else 'right')-1
        return np.where(ix < 0, 1., kg[np.maximum(ix, 0)])
    t, st = validation.duration_months.to_numpy(), status(validation)
    gl = g(t, left=True)
    w, y = [], []
    for h in range(1, horizon+1):
        known = (t <= h) & (st > 0)
        alive = t > h
        if np.any(gl[known] <= 0) or g(h) <= 0:
            raise ValueError('Censoring support insufficient')
        wh = np.zeros(len(t))
        wh[known] = 1/gl[known]
        wh[alive] = 1/g(h)
        w.append(wh)
        y.append(((t <= h) & (st == 1)).astype(float))
    return np.array(w).T, np.array(y).T


def ibs(weights, outcomes, predictions):
    bs = np.mean(weights*(outcomes-predictions)**2, axis=0)
    return float(np.trapezoid(bs, np.arange(1, len(bs)+1))/(len(bs)-1))


def export_model(model, design, out, name):
    model.summary.to_csv(out/f'{name}_coefficients.csv')
    model.baseline_hazard_.to_csv(out/f'{name}_baseline_hazard.csv', index_label='month')
    dump(out/f'{name}_parameters.json', {
        'design': design.metadata(), 'coefficients': model.params_.to_dict(),
        'training_design_means': model._norm_mean.to_dict(),
        'variance': model.variance_matrix_.to_dict(),
        'interpretation': 'Spline basis coefficients are not standalone FICO hazard ratios.'})


def diagnostic(model, frame, name, out):
    result = proportional_hazard_test(model, frame, time_transform='rank').summary
    result['p_BH_within_model'] = false_discovery_control(result.p.to_numpy(), method='bh')
    result.to_csv(out/f'ph_{name}.csv')
    residuals = model.compute_residuals(frame, kind='scaled_schoenfeld')
    columns = list(model.params_.index)
    fig, axes = plt.subplots(int(np.ceil(len(columns)/3)), 3, figsize=(12, 3.2*np.ceil(len(columns)/3)))
    for ax, col in zip(axes.flat, columns):
        temp = pd.DataFrame({'time': frame.loc[residuals.index, 'duration'], 'residual': residuals[col]})
        temp['bin'] = pd.qcut(temp.time, 10, duplicates='drop')
        means = temp.groupby('bin', observed=True)[['time', 'residual']].mean()
        ax.plot(means.time, means.residual, 'o-', lw=1.3)
        ax.axhline(0, color='gray', linestyle='--', lw=.8)
        ax.set(title=col, xlabel='Months since first observation', ylabel='Mean scaled residual')
    for ax in list(axes.flat)[len(columns):]:
        ax.set_visible(False)
    fig.suptitle(f'Rank PH diagnostics: {name}; binned residual trends')
    fig.tight_layout()
    fig.savefig(out/f'ph_{name}.png', dpi=160)
    plt.close(fig)
    return result


def verify_math():
    """Meaningful numerical checks for the custom spline and competing-risk code."""
    toy = pd.DataFrame({'classic_fico': np.linspace(500, 850, 101), 'orig_rate': 4.,
        'orig_upb': 200000., 'cltv': 80., 'dti': 35., 'entry_age_months': 0., 'dti_missing': 0.})
    for kind in ('rcs3', 'rcs4'):
        design = Design(kind).fit(toy)
        k = np.array(design.metadata()['knots_fico'])
        # Independent natural-cubic interpolator must span the same spline space
        # between boundary knots; including a constant for this span check only.
        probe = pd.concat([toy.iloc[[0]]]*101, ignore_index=True)
        probe['classic_fico'] = np.linspace(k[0], k[-1], 101)
        basis = design.transform(probe).filter(like='fico').to_numpy()
        basis = np.column_stack([np.ones(len(probe)), basis])
        natural = CubicSpline(k, np.eye(len(k)), bc_type='natural')(probe.classic_fico)
        projection = basis@np.linalg.lstsq(basis, natural, rcond=None)[0]
        np.testing.assert_allclose(projection, natural, atol=1e-11)
        for vals in ([k[0]-30, k[0]-20, k[0]-10], [k[-1]+10, k[-1]+20, k[-1]+30]):
            part = toy.iloc[:3].copy()
            part['classic_fico'] = vals
            np.testing.assert_allclose(np.diff(design.transform(part).filter(like='fico').to_numpy(), n=2, axis=0), 0, atol=1e-11)
    # Hand-calculable AJ: one target and one competitor at month 1 among four.
    toy_aj = pd.DataFrame({'duration_months': [1, 1, 2, 3], 'event': [1, 0, 0, 1],
        'exit_reason': ['event', 'terminal_01', 'administrative', 'event']})
    np.testing.assert_allclose(aj_curve(toy_aj, 3), [.25, .25, .75])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('cox_analysis_2015.txt'))
    parser.add_argument('--split', type=Path, default=Path('cox_split_assignments.txt'))
    parser.add_argument('--out', type=Path, default=Path('cox_fico_refinement'))
    parser.add_argument('--folds', type=int, default=5)
    parser.add_argument('--seed', type=int, default=20261113)
    parser.add_argument('--reuse-cv', action='store_true', help='Reuse completed CV only if the protocol and input hashes match')
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    verify_math()
    splits = pd.read_csv(args.split, sep='|', dtype={'loan_id': str})
    if not splits.loan_id.is_unique or not set(splits.split).issubset({'train', 'test'}):
        raise ValueError('Invalid original split')
    train_ids = set(splits.loc[splits.split.eq('train'), 'loan_id'])
    # Immediately discard test rows while streaming input; never evaluate test outcomes.
    chunks = pd.read_csv(args.data, sep='|', dtype={'loan_id': str, 'terminal_code': str}, chunksize=10000)
    training = pd.concat([chunk.loc[chunk.loan_id.isin(train_ids)] for chunk in chunks], ignore_index=True)
    training = training.sort_values('loan_id').reset_index(drop=True)
    assert set(training.loan_id) == train_ids and training.loan_id.is_unique
    assert len(training) == 39979 and int(training.event.sum()) == 1638
    assert np.all(training.duration_months > 0)
    protocol = {'stage': 'FICO functional-form refinement, training only',
        'training_n': len(training), 'training_events': int(training.event.sum()),
        'heldout_test_evaluated': False, 'seed': args.seed, 'folds': args.folds,
        'candidates': list(CANDIDATES), 'fico_degrees_of_freedom': FICO_DF,
        'primary_criterion': 'mean validation negative Efron partial log-likelihood per target event',
        'selection_rule': 'one-standard-error rule: simplest eligible FICO form; same df breaks by lower mean loss',
        'secondary_metrics': ['Harrell C-index', 'exploratory IPCW competing-risk IBS months 1-60'],
        'competing_model': 'baseline seven-feature linear Cox, fitted separately within each fold',
        'business_horizons_finalized': False,
        'input_sha256': {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [args.data, args.split]},
        'versions': {'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__,
                     'scipy': scipy.__version__, 'lifelines': lifelines.__version__, 'scikit-learn': sklearn.__version__}}
    if args.reuse_cv:
        if json.loads((out/'protocol.json').read_text()) != protocol:
            raise ValueError('Saved CV protocol differs from this run')
    else:
        dump(out/'protocol.json', protocol)
    folds = StratifiedKFold(n_splits=args.folds, shuffle=True, random_state=args.seed)
    assignments = training[['loan_id']].copy()
    rows = pd.read_csv(out/'cv_folds.csv').to_dict('records') if args.reuse_cv else []
    preprocessing = []
    fold_iterator = [] if args.reuse_cv else folds.split(training, status(training))
    for fold, (fit_ix, val_ix) in enumerate(fold_iterator, 1):
        a, b = training.iloc[fit_ix], training.iloc[val_ix]
        assignments.loc[val_ix, 'validation_fold'] = fold
        assert set(a.loan_id).isdisjoint(b.loan_id)
        comp_design = Design('linear').fit(a)
        comp, _ = fit(a, comp_design, cause=2)
        weights, outcomes = brier_weights(a, b)
        null_ibs = ibs(weights, outcomes, np.broadcast_to(aj_curve(a), outcomes.shape))
        for kind in CANDIDATES:
            design = Design(kind).fit(a)
            model, _ = fit(a, design)
            validation = model_frame(b, design)
            # lifelines score(log_likelihood) returns partial LL divided by N.
            loss = -float(model.score(validation, scoring_method='log_likelihood'))*len(b)/b.event.sum()
            cindex = float(concordance_index(b.duration_months,
                -model.predict_log_partial_hazard(validation), b.event))
            prediction = predict_cif(model, comp, design.transform(b), comp_design.transform(b))
            row = {'fold': fold, 'candidate': kind, 'train_n': len(a), 'validation_n': len(b),
                'validation_events': int(b.event.sum()), 'negative_PLL_per_event': loss,
                'c_index': cindex, 'IBS_1_60': ibs(weights, outcomes, prediction), 'null_AJ_IBS_1_60': null_ibs}
            rows.append(row)
            preprocessing.append({'fold': fold, **design.metadata()})
            print(json.dumps(row), flush=True)
        pd.DataFrame(rows).to_csv(out/'cv_folds.csv', index=False)
    if not args.reuse_cv:
        assignments['validation_fold'] = assignments.validation_fold.astype(int)
        assignments.to_csv(out/'training_cv_assignments.csv', index=False)
        dump(out/'fold_preprocessing.json', preprocessing)
    cv = pd.DataFrame(rows)
    assert len(cv) == args.folds*len(CANDIDATES)
    assert not cv.duplicated(['fold', 'candidate']).any()
    paired = cv.pivot(index='fold', columns='candidate', values='negative_PLL_per_event')
    (paired['linear'].to_numpy()[:, None]-paired).to_csv(out/'paired_loss_gain_vs_linear.csv')
    summary = cv.groupby('candidate').agg(mean_loss=('negative_PLL_per_event', 'mean'),
        sd_loss=('negative_PLL_per_event', 'std'), mean_cindex=('c_index', 'mean'),
        sd_cindex=('c_index', 'std'), mean_IBS=('IBS_1_60', 'mean'),
        mean_null_IBS=('null_AJ_IBS_1_60', 'mean')).reset_index()
    summary['SE_loss'] = summary.sd_loss/np.sqrt(args.folds)
    summary['fico_df'] = summary.candidate.map(FICO_DF)
    best = summary.loc[summary.mean_loss.idxmin()]
    threshold = float(best.mean_loss+best.SE_loss)
    summary['eligible_one_SE'] = summary.mean_loss <= threshold
    eligible = summary.loc[summary.eligible_one_SE].sort_values(['fico_df', 'mean_loss', 'candidate'])
    selected = eligible.iloc[0].candidate
    summary['selected'] = summary.candidate.eq(selected)
    summary.to_csv(out/'cv_summary.csv', index=False)
    decision = {'minimum_loss_candidate': best.candidate, 'one_SE_threshold': threshold,
                'selected_candidate': selected, 'heldout_test_evaluated': False}
    dump(out/'selection.json', decision)
    print('SELECTION', json.dumps(decision), flush=True)

    full_models = {}
    for kind in CANDIDATES:
        design = Design(kind).fit(training)
        model, frame = fit(training, design)
        full_models[kind] = (model, design, frame)
        export_model(model, design, out, kind)
    linear = full_models['linear'][0]
    lrt_rows = []
    for kind in CANDIDATES[1:]:
        model = full_models[kind][0]
        lr = 2*(model.log_likelihood_-linear.log_likelihood_)
        lrt_rows.append({'candidate': kind, 'LR_vs_linear': lr, 'df': FICO_DF[kind]-1,
                        'p_exploratory': float(chi2.sf(max(lr, 0), FICO_DF[kind]-1))})
    pd.DataFrame(lrt_rows).to_csv(out/'training_nonlinearity_tests.csv', index=False)
    for kind in dict.fromkeys(['linear', selected, best.candidate]):
        model, _, frame = full_models[kind]
        diagnostic(model, frame, kind, out)
    comp_design = Design('linear').fit(training)
    comp, comp_frame = fit(training, comp_design, cause=2)
    export_model(comp, comp_design, out, 'competing_linear')
    diagnostic(comp, comp_frame, 'competing_linear', out)

    # Compare nonlinear hazard curves with conditional model-based 95% CIs.
    lo, hi = training.classic_fico.min(), training.classic_fico.max()
    values = np.arange(lo, hi+1)
    profile = pd.concat([training.iloc[[0]]]*len(values), ignore_index=True)
    profile['classic_fico'] = values
    reference = profile.copy()
    reference['classic_fico'] = 750
    fig, ax = plt.subplots(figsize=(8, 5))
    curve_rows = []
    for kind in dict.fromkeys(['linear', selected, best.candidate]):
        model, design, _ = full_models[kind]
        contrast = (design.transform(profile)-design.transform(reference)).to_numpy()
        log_hr = contrast@model.params_.to_numpy()
        se = np.sqrt(np.maximum(np.einsum('ij,jk,ik->i', contrast, model.variance_matrix_.to_numpy(), contrast), 0))
        hr, low, high = np.exp(log_hr), np.exp(log_hr-1.96*se), np.exp(log_hr+1.96*se)
        ax.plot(values, hr, label=kind)
        ax.fill_between(values, low, high, alpha=.15)
        for i, value in enumerate(values):
            curve_rows.append({'candidate': kind, 'fico': int(value), 'HR_vs_750': hr[i], 'lower95': low[i], 'upper95': high[i]})
    q5, q95 = np.quantile(training.classic_fico, [.05, .95])
    ax.axvspan(lo, q5, color='gray', alpha=.1)
    ax.axvspan(q95, hi, color='gray', alpha=.1, label='Outside central 90% of training FICO')
    ax.axhline(1, color='gray', linestyle='--')
    ax.set(xlabel='FICO at origination', ylabel='Conditional hazard ratio vs FICO 750 (log scale)',
           title='FICO functional form: training fit; PH assumption still under review', yscale='log')
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out/'fico_shape.png', dpi=180)
    plt.close(fig)
    pd.DataFrame(curve_rows).to_csv(out/'fico_hazard_curve.csv', index=False)

    fig, ax = plt.subplots(figsize=(8, 4))
    for kind in dict.fromkeys(['linear', selected, best.candidate]):
        model, _, frame = full_models[kind]
        residual = model.compute_residuals(frame, kind='martingale').martingale.reindex(frame.index)
        temp = pd.DataFrame({'fico': training.classic_fico, 'residual': residual})
        temp['bin'] = pd.qcut(temp.fico, 15, duplicates='drop')
        means = temp.groupby('bin', observed=True)[['fico', 'residual']].mean()
        means.to_csv(out/f'martingale_fico_{kind}.csv', index=False)
        ax.plot(means.fico, means.residual, 'o-', label=kind)
    ax.axhline(0, color='gray', linestyle='--')
    ax.set(xlabel='Mean FICO in training quantile group', ylabel='Mean martingale residual', title='FICO functional-form diagnostic')
    ax.legend()
    fig.tight_layout()
    fig.savefig(out/'martingale_fico_comparison.png', dpi=180)
    plt.close(fig)
    # Confirm centered linear refit reproduces the saved baseline estimates if present.
    prior = args.data.parent/'cox_results'/'cox_coefficients.csv'
    if prior.exists():
        old = pd.read_csv(prior, index_col=0)['coef'].rename(index={'fico_50': 'fico_linear'})
        np.testing.assert_allclose(linear.params_.loc[old.index], old, atol=2e-7, rtol=2e-7)
    dump(out/'checks.json', {'training_id_partition': 'passed', 'spline_linear_tails': 'passed',
        'spline_space_vs_independent_scipy_natural_cubic': 'passed',
        'hand_calculated_AJ': 'passed', 'CIF_probability_conservation_each_fold': 'passed',
        'convergence_warnings': 'none (warnings are errors)', 'test_evaluations_this_run': 0,
        'baseline_coefficient_reproduction': 'passed' if prior.exists() else 'not_available'})
    print(summary.to_string(index=False), flush=True)
    print('Completed training-only FICO refinement.', flush=True)


if __name__ == '__main__':
    main()
