#!/usr/bin/env python3
"""Build a loan-level Cox dataset from prepared origination and monthly performance.

Usage: python build_cox_data.py origination_2015_prepared.txt sample_perf_2015.txt
Time zero is the first observed reporting month. The first numeric delinquency
status 03--98 is the event. Rows ending in the event month are flagged.
"""
import csv
import json
import sys
from collections import Counter

orig_path, perf_path = sys.argv[1:3]
with open(orig_path, newline='', encoding='utf-8') as f:
    reader = csv.DictReader(f, delimiter='|')
    original_columns = reader.fieldnames
    loans = {row['loan_id']: row for row in reader}

states = {}

def month_index(ym):
    if len(ym) != 6 or not ym.isdigit() or not 1 <= int(ym[4:]) <= 12:
        raise ValueError(f'Invalid reporting month: {ym!r}')
    return int(ym[:4]) * 12 + int(ym[4:]) - 1

with open(perf_path, newline='', encoding='utf-8') as f:
    for row in csv.reader(f, delimiter='|'):
        loan_id = row[0]
        if loan_id not in loans:
            continue
        period, dq, code, effective = row[1], row[3], row[8], row[9]
        current = month_index(period)
        if loan_id not in states:
            states[loan_id] = {'first':period, 'last':period, 'event_period':'',
                               'terminal_period':'', 'terminal_code':'',
                               'terminal_effective':'', 'first_dq':dq}
        state = states[loan_id]
        if current < month_index(state['last']):
            raise ValueError(f'Unsorted history for {loan_id}')
        state['last'] = period
        if not state['event_period'] and dq.isdigit() and 3 <= int(dq) <= 98:
            state['event_period'] = period
        if code:
            if state['terminal_period']:
                raise ValueError(f'Multiple terminal records for {loan_id}')
            state['terminal_period'], state['terminal_code'], state['terminal_effective'] = period, code, effective

if set(states) != set(loans):
    raise ValueError('Missing performance data for some loans')
extra = ['first_period','first_dq_status','entry_age_months','remaining_original_term_months',
         'event_period','terminal_period','terminal_code','terminal_effective_ym',
         'same_month_event_terminal','exit_period','duration_months','event','exit_reason']
counts = Counter()
with open('cox_analysis_2015.txt','w',newline='',encoding='utf-8') as f:
    writer=csv.DictWriter(f,fieldnames=original_columns+extra,delimiter='|',lineterminator='\n')
    writer.writeheader()
    for loan_id, loan in loans.items():
        s=states[loan_id]
        event_period=s['event_period']
        terminal_period=s['terminal_period']
        same=bool(event_period and event_period == terminal_period)
        event=bool(event_period and (not terminal_period or event_period <= terminal_period))
        exit_period=event_period if event else (terminal_period or s['last'])
        duration=month_index(exit_period)-month_index(s['first'])
        entry_age=month_index(s['first'])-month_index(loan['first_payment_ym'])+1
        remaining=int(loan['orig_term'])-entry_age
        reason='delinquency_90' if event else ('terminal_'+s['terminal_code'] if terminal_period else 'end_of_observation')
        loan.update({'first_period':s['first'], 'first_dq_status':s['first_dq'],
                     'entry_age_months':entry_age,'remaining_original_term_months':remaining,
                     'event_period':event_period,'terminal_period':terminal_period,
                     'terminal_code':s['terminal_code'],'terminal_effective_ym':s['terminal_effective'],
                     'same_month_event_terminal':int(same),'exit_period':exit_period,
                     'duration_months':duration,'event':int(event),'exit_reason':reason})
        writer.writerow(loan)
        counts['rows']+=1;counts['events']+=int(event);counts['same_month']+=int(same)
        counts['duration_zero']+=int(duration==0);counts['duration_negative']+=int(duration<0)
        counts['entry_age_negative']+=int(entry_age<0);counts['remaining_negative']+=int(remaining<0)
        counts['late']+=int(entry_age>0);counts['event_after_terminal']+=int(bool(event_period and terminal_period and event_period>terminal_period))
        counts['reason_'+reason]+=1
        counts['terminal_effective_disagree']+=int(bool(terminal_period and s['terminal_effective'] and terminal_period!=s['terminal_effective']))
print(json.dumps(counts,indent=2))
