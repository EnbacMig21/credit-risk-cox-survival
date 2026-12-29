#!/usr/bin/env python3
"""Create reproducible event-stratified loan splits and training statistics."""
import argparse
import csv
import json
import random
import statistics
from collections import Counter
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True, type=Path)
    p.add_argument('--out', default=Path('cox_split_assignments.txt'), type=Path)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--test-fraction', type=float, default=0.2)
    args = p.parse_args()
    if not 0 < args.test_fraction < 1:
        p.error('test-fraction must be between 0 and 1')
    with args.input.open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f, delimiter='|'))
    ids = [row['loan_id'] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate loan_id')
    groups = {'0': [], '1': []}
    for row in rows:
        if row['event'] not in groups or int(row['duration_months']) <= 0:
            raise ValueError('Invalid event or duration for ' + row['loan_id'])
        groups[row['event']].append(row['loan_id'])
    rng = random.Random(args.seed)
    test_ids = set()
    for ids_in_group in groups.values():
        ids_in_group.sort()
        rng.shuffle(ids_in_group)
        test_ids.update(ids_in_group[:round(len(ids_in_group) * args.test_fraction)])
    train = [r for r in rows if r['loan_id'] not in test_ids]
    def median(column):
        return statistics.median(float(r[column]) for r in train if r[column] != '')
    with args.out.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, delimiter='|', lineterminator='\n')
        w.writerow(['loan_id', 'split'])
        for loan_id in sorted(ids):
            w.writerow([loan_id, 'test' if loan_id in test_ids else 'train'])
    for name, subset in [('train', train), ('test', [r for r in rows if r['loan_id'] in test_ids])]:
        print(name, 'n=', len(subset), 'events=', sum(int(r['event']) for r in subset),
              'late=', sum(int(r['entry_age_months']) > 0 for r in subset),
              'dti_missing=', sum(r['dti'] == '' for r in subset),
              'cltv_missing=', sum(r['cltv'] == '' for r in subset))
    print('train medians', json.dumps({'dti': median('dti'), 'cltv': median('cltv')}))


if __name__ == '__main__':
    main()
