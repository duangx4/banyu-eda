"""Mask one saved LINE at a time in memory. No EDA writes or model calls."""
from collections import Counter, defaultdict
from itertools import combinations
import json
from math import dist

from check_m9_roundtrip import PCB, PINNED, SOURCE, extract, snapshot
from tools.boardkit.m9_paths import PathPair, path_evidence


def matches(side, line, end):
    # Frozen scoring tolerance, independent of the implementation under test.
    tol = .0001 if side.get('kind') in ('pad', 'via') else 0
    return side['layer'] == line['layer'] and dist(side['pointMil'], line[end]) <= tol


def sweep(data):
    pads = defaultdict(list)
    lines = {}
    for obj in data['objects']:
        if obj['kind'] == 'pad' and obj['net']:
            pads[obj['net']].append(obj['id'])
        if obj['kind'] == 'trace':
            lines[obj['id']] = obj
    # Freeze the questions before masking. Score only originally exact paths
    # using this line, and retain lines not covered by any such question.
    questions = defaultdict(list)
    for ids in pads.values():
        pairs = [PathPair(start=a, end=b) for a, b in combinations(sorted(ids), 2)]
        for pair, row in zip(pairs, path_evidence(data, pairs, compare_endpoints=False), strict=True):
            if row['reason'] == 'saved_centerlines':
                for step in row['steps']:
                    if step['kind'] == 'trace':
                        questions[step['id']].append(pair)

    outcomes = Counter()
    per_line = defaultdict(list)
    for key, line in sorted(lines.items()):
        labels = set()
        masked = dict(data, objects=[o for o in data['objects'] if o is not line])
        for row in path_evidence(masked, questions[key]):
            info = row['endpointComparison']
            label = row['reason']
            if info:
                assert row['status'] == 'unknown' and not row['steps']
                assert row['planarLengthMil'] is None and not row['electricalConnectivityVerified']
                label = info['status']
                if label == 'unique':
                    a, b = info['startSide'], info['endSide']
                    hit = any(matches(a, line, x) and matches(b, line, y)
                              for x, y in [('start', 'end'), ('end', 'start')])
                    label = 'both_original_ends' if hit else 'other_endpoints'
            outcomes[label] += 1
            labels.add(label)
        per_line['+'.join(sorted(labels)) or 'no_baseline_pair'].append(key)
    return dict(lines=len(lines), pairObservations=sum(outcomes.values()),
                byPair=dict(outcomes), byLine=dict(per_line))


if __name__ == '__main__':
    before = snapshot(SOURCE)
    assert before[PCB] == PINNED
    report = sweep(extract(SOURCE / 'Breathe.eprj3'))
    assert snapshot(SOURCE) == before
    print(json.dumps(report, sort_keys=True, indent=2))
    assert report['lines'] == 134 and report['pairObservations'] == 1257
    assert report['byLine']['other_endpoints'] == ['ie252', 'ie259', 'ie288', 'ie296', 'ie343']
    assert report['byLine']['ambiguous'] == ['ie222']
    assert len(report['byLine']['both_original_ends']) == 111
    assert report['byPair'] == dict(both_original_ends=1119, ambiguous=33, other_endpoints=105)
