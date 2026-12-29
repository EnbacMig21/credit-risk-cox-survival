#!/usr/bin/env python3
"""Prepare the 2015 Freddie Mac sample for the agreed Cox analysis.

Example:
  python preprocess_cox_handover.py --orig sample_orig_2015.txt \
      --perf sample_perf_2015.txt --out results

Outputs pipe-delimited origination_2015_prepared.txt and cox_analysis_2015.txt.
Also writes excluded_loans.txt, processing_summary.json and data_manifest.json.
Blank DTI, OLTV and CLTV values denote missing values. Imputation and model
fitting are performed after a train/test split and are not part of this script.
"""
import argparse
import hashlib
import platform
import csv
import json
from collections import Counter
from pathlib import Path

ORIG_COLUMNS = [
    'classic_fico', 'first_payment_ym', 'first_time_homebuyer', 'maturity_ym',
    'msa', 'mi_pct', 'num_units', 'occupancy', 'cltv', 'dti', 'orig_upb',
    'oltv', 'orig_rate', 'channel', 'prepay_penalty', 'amort_type',
    'property_state', 'property_type', 'postal3', 'loan_id', 'loan_purpose',
    'orig_term', 'num_borrowers', 'seller_name', 'super_conforming',
    'pre_harp_seq', 'special_eligibility', 'harp', 'valuation_method',
    'io_flag', 'vantage4',
]
REMOVE_COLUMNS = {
    'prepay_penalty', 'amort_type', 'io_flag', 'valuation_method', 'vantage4'
}
EXTRA_ORIG_COLUMNS = [
    'cltv_original', 'oltv_original', 'dti_missing', 'cltv_outside_range',
    'oltv_outside_range',
]
EXTRA_COX_COLUMNS = [
    'first_period', 'first_dq_status', 'entry_age_months',
    'remaining_original_term_months', 'event_period', 'terminal_period',
    'terminal_code', 'terminal_effective_ym', 'same_month_event_terminal',
    'exit_period', 'duration_months', 'event', 'exit_reason',
]


def month_index(value):
    if len(value) != 6 or not value.isdigit() or not 1 <= int(value[4:]) <= 12:
        raise ValueError(f'Invalid month: {value!r}')
    return int(value[:4]) * 12 + int(value[4:]) - 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--orig', required=True, type=Path)
    parser.add_argument('--perf', required=True, type=Path)
    parser.add_argument('--out', default=Path('results'), type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    loans = {}
    with args.orig.open(newline='', encoding='utf-8') as source:
        for row in csv.reader(source, delimiter='|'):
            if len(row) != 31:
                raise ValueError('Origination row must have 31 fields')
            loan = dict(zip(ORIG_COLUMNS, row))
            if loan['loan_id'] in loans:
                raise ValueError(f"Duplicate loan ID: {loan['loan_id']}")
            loans[loan['loan_id']] = loan

    for name in REMOVE_COLUMNS:
        if len({r[name] for r in loans.values()}) != 1:
            raise ValueError(f"Column is no longer constant: {name}")

    histories = {}
    raw_perf_rows = 0
    periods = set()
    with args.perf.open(newline='', encoding='utf-8') as source:
        for row in csv.reader(source, delimiter='|'):
            if len(row) != 35:
                raise ValueError('Performance row must have 35 fields')
            loan_id, period, upb, dq = row[:4]
            raw_perf_rows += 1
            periods.add(period)
            if loan_id not in loans:
                raise ValueError(f'Unknown loan ID: {loan_id}')
            current = month_index(period)
            if loan_id not in histories:
                histories[loan_id] = {
                    'first': period, 'last': period, 'first_dq': dq,
                    'first_upb_zero': float(upb) == 0, 'gap': False,
                    'event_period': '', 'terminal_period': '',
                    'terminal_code': '', 'terminal_effective': '',
                }
            else:
                state = histories[loan_id]
                delta = current - month_index(state['last'])
                if delta <= 0 or state['terminal_period']:
                    raise ValueError(f'Duplicate, unsorted or post-terminal record: {loan_id}')
                if delta > 1:
                    state['gap'] = True
            state = histories[loan_id]
            state['last'] = period
            if not state['event_period'] and dq.isdigit() and 3 <= int(dq) <= 98:
                state['event_period'] = period
            if row[8]:
                state['terminal_period'] = period
                state['terminal_code'] = row[8]
                state['terminal_effective'] = row[9]

    if set(loans) != set(histories):
        raise ValueError('Some origination loans have no performance history')

    original_columns = [name for name in ORIG_COLUMNS if name not in REMOVE_COLUMNS]
    original_columns += EXTRA_ORIG_COLUMNS
    summary = Counter()
    exclusions = []
    prepared_path = args.out / 'origination_2015_prepared.txt'
    cox_path = args.out / 'cox_analysis_2015.txt'
    with prepared_path.open('w', newline='', encoding='utf-8') as prepared_file, \
         cox_path.open('w', newline='', encoding='utf-8') as cox_file:
        prepared = csv.DictWriter(prepared_file, fieldnames=original_columns,
                                  delimiter='|', lineterminator='\n')
        cox = csv.DictWriter(cox_file, fieldnames=original_columns + EXTRA_COX_COLUMNS,
                             delimiter='|', lineterminator='\n')
        prepared.writeheader()
        cox.writeheader()
        for loan_id, raw in loans.items():
            state = histories[loan_id]
            if state['first_upb_zero'] or state['gap']:
                exclusions.append({'loan_id': loan_id, 'first_upb_zero': int(state['first_upb_zero']),
                    'history_gap': int(state['gap']), 'first_period': state['first'], 'last_period': state['last']})
                summary['excluded_first_upb_zero'] += int(state['first_upb_zero'])
                summary['excluded_history_gap'] += int(state['gap'])
                summary['excluded_total'] += 1
                continue
            loan = {name: raw[name] for name in ORIG_COLUMNS if name not in REMOVE_COLUMNS}
            loan['cltv_original'] = raw['cltv']
            loan['oltv_original'] = raw['oltv']
            loan['dti_missing'] = int(raw['dti'] == '999')
            for name, upper in [('cltv', 200), ('oltv', 105)]:
                value = raw[name]
                outside = value != '999' and not 6 <= int(value) <= upper
                loan[name + '_outside_range'] = int(outside)
                if value == '999' or outside:
                    loan[name] = ''
                summary[name + '_outside_range'] += int(outside)
            if loan['dti_missing']:
                loan['dti'] = ''
            summary['dti_missing'] += loan['dti_missing']
            prepared.writerow(loan)

            event_period = state['event_period']
            terminal_period = state['terminal_period']
            event = bool(event_period and (not terminal_period or event_period <= terminal_period))
            same_month = bool(event_period and event_period == terminal_period)
            exit_period = event_period if event else (terminal_period or state['last'])
            duration = month_index(exit_period) - month_index(state['first'])
            if duration <= 0:
                raise ValueError(f'Nonpositive duration: {loan_id}')
            entry_age = month_index(state['first']) - month_index(raw['first_payment_ym']) + 1
            remaining = int(raw['orig_term']) - entry_age
            reason = ('delinquency_90' if event else
                      'terminal_' + state['terminal_code'] if terminal_period else
                      'end_of_observation')
            loan.update({
                'first_period': state['first'], 'first_dq_status': state['first_dq'],
                'entry_age_months': entry_age, 'remaining_original_term_months': remaining,
                'event_period': event_period, 'terminal_period': terminal_period,
                'terminal_code': state['terminal_code'],
                'terminal_effective_ym': state['terminal_effective'],
                'same_month_event_terminal': int(same_month), 'exit_period': exit_period,
                'duration_months': duration, 'event': int(event), 'exit_reason': reason,
            })
            cox.writerow(loan)
            summary['rows'] += 1
            summary['events'] += int(event)
            summary['same_month_event_terminal'] += int(same_month)
            summary['delayed_entry'] += int(entry_age > 0)
            summary['reason_' + reason] += 1
    write_audit(args, loans, histories, raw_perf_rows, periods, exclusions, summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def write_audit(args, loans, histories, raw_perf_rows, periods, exclusions, summary):
    """Write reproducibility and exclusion evidence without changing data rules."""
    def sha256(path):
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1024*1024), b''):
                h.update(block)
        return h.hexdigest()
    def save(name, obj):
        (args.out/name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    with (args.out/'excluded_loans.txt').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['loan_id','first_upb_zero','history_gap','first_period','last_period'],
                                delimiter='|', lineterminator='\n')
        writer.writeheader()
        writer.writerows(exclusions)
    with (args.out/'cox_analysis_2015.txt').open(newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f, delimiter='|')
        fields = reader.fieldnames
        rows = list(reader)
    missing = {k: sum(r[k] == '' for r in rows) for k in fields}
    reasons = Counter(r['exit_reason'] for r in rows)
    durations = [int(r['duration_months']) for r in rows]
    same_month = [r for r in rows if r['same_month_event_terminal'] == '1']
    checks = {
        'unique_loan_ids': len({r['loan_id'] for r in rows}) == len(rows),
        'origination_and_performance_ids_match': set(loans) == set(histories),
        'retained_plus_excluded_equals_input': len(rows)+len(exclusions) == len(loans),
        'positive_durations': all(t > 0 for t in durations),
        'nonnegative_entry_age': all(int(r['entry_age_months']) >= 0 for r in rows),
        'positive_remaining_original_term': all(int(r['remaining_original_term_months']) > 0 for r in rows),
        'duration_formula': all(int(r['duration_months']) == month_index(r['exit_period'])-month_index(r['first_period']) for r in rows),
        'entry_age_formula': all(int(r['entry_age_months']) == month_index(r['first_period'])-month_index(r['first_payment_ym'])+1 for r in rows),
        'remaining_term_formula': all(int(r['remaining_original_term_months']) == int(r['orig_term'])-int(r['entry_age_months']) for r in rows),
        'same_month_prioritizes_event': all(r['event']=='1' and r['exit_period']==r['event_period'] for r in same_month),
        'binary_event': all(r['event'] in {'0','1'} for r in rows),
        'dti_missing_matches_blank': all((r['dti']=='') == (r['dti_missing']=='1') for r in rows),
        'cltv_in_range_or_blank': all(r['cltv']=='' or 6 <= int(r['cltv']) <= 200 for r in rows),
        'oltv_in_range_or_blank': all(r['oltv']=='' or 6 <= int(r['oltv']) <= 105 for r in rows),
        'events_use_first_90_month': all(r['event']=='0' or r['exit_period']==r['event_period'] for r in rows),
        'event_and_reason_match': all((r['event']=='1') == (r['exit_reason']=='delinquency_90') for r in rows),
    }
    if not all(checks.values()):
        raise ValueError('Output validation failed: '+str([k for k,v in checks.items() if not v]))
    raw_late = sum(month_index(h['first'])-month_index(loans[k]['first_payment_ym'])+1 > 0 for k,h in histories.items())
    audit = {
        'input': {'origination_rows': len(loans), 'origination_columns': 31,
                  'performance_rows': raw_perf_rows, 'performance_columns': 35,
                  'first_reporting_month': min(periods), 'last_reporting_month': max(periods),
                  'reporting_month_count': len(periods), 'loans_ever_90': sum(bool(h['event_period']) for h in histories.values()),
                  'loans_with_terminal_record': sum(bool(h['terminal_period']) for h in histories.values()),
                  'late_observation_loans': raw_late},
        'processing_counts': dict(summary),
        'output': {'rows': len(rows), 'columns': len(fields), 'fields': fields,
                   'duration_min': min(durations), 'duration_max': max(durations),
                   'missing_blanks_by_column': missing, 'exit_reason_counts': dict(reasons),
                   'first_observed_dq_counts': dict(Counter(r['first_dq_status'] for r in rows)),
                   'terminal_reporting_effective_disagreements': sum(bool(r['terminal_period'] and r['terminal_effective_ym'] and r['terminal_period']!=r['terminal_effective_ym']) for r in rows)},
        'checks': checks,
        'removed_constant_columns': {k: next(iter({r[k] for r in loans.values()})) for k in sorted(REMOVE_COLUMNS)},
        'runtime_python': platform.python_version(),
        'model_preprocessing_done': False,
    }
    save('processing_summary.json', audit)
    outputs = [args.out/'origination_2015_prepared.txt',args.out/'cox_analysis_2015.txt',args.out/'excluded_loans.txt']
    save('data_manifest.json', {
        'inputs': [{'filename':p.name,'bytes':p.stat().st_size,'sha256':sha256(p)} for p in [args.orig,args.perf]],
        'outputs': [{'filename':p.name,'bytes':p.stat().st_size,'sha256':sha256(p)} for p in outputs],
        'code': {'filename':Path(__file__).name,'sha256':sha256(Path(__file__))},
    })


if __name__ == '__main__':
    main()
