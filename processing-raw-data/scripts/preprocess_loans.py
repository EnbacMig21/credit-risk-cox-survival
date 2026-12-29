#!/usr/bin/env python3
"""Prepare the 2015 Freddie Mac sample for the agreed Cox analysis.

Example:
  python preprocess_loans.py --orig sample_orig_2015.txt \
      --perf sample_perf_2015.txt --out results

Outputs pipe-delimited origination_2015_prepared.txt and cox_analysis_2015.txt.
Blank DTI, OLTV and CLTV values denote missing values. Imputation and model
fitting are performed after a train/test split and are not part of this script.
"""
import argparse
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

    histories = {}
    with args.perf.open(newline='', encoding='utf-8') as source:
        for row in csv.reader(source, delimiter='|'):
            if len(row) != 35:
                raise ValueError('Performance row must have 35 fields')
            loan_id, period, upb, dq = row[:4]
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
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
