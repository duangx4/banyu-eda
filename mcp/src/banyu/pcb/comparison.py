"""Independent local alternatives against one saved board, never a design selector."""
from collections import Counter
from itertools import chain
from math import fsum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictFloat
from shapely.geometry import LineString
from shapely.errors import GEOSException

from ..core.values import require
from .contacts import iter_changes
from .coordination import ProposedLine, ProposedVia, RouteGeometry, _clearances, measure_geometry, overlay, pair_gaps
from .npth import ScreenMil, track_screen
from .paths import CENTER_TOLERANCE, PathPair, path_evidence
from .placement import Offset, board_shape, preview, transform_board

Digest = Annotated[str, Field(pattern='^[0-9a-f]{64}$')]


class ComparisonRoutes(RouteGeometry):
    lines: list[ProposedLine] = Field(default_factory=list, max_length=512)
    through: list[ProposedVia] = Field(default_factory=list, max_length=128)


class Alternative(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=64)
    moves: list[Offset] = Field(default_factory=list, max_length=16)
    routes: ComparisonRoutes | None = None


class Comparison(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    project_sha256: Digest
    pcb_sha256: Digest
    screen_mil: StrictFloat | None = Field(default=None, ge=0, le=1e6)
    npth_track_mil: ScreenMil | None = None
    path_pairs: list[PathPair] = Field(default_factory=list, max_length=8)
    candidates: list[Alternative] = Field(min_length=1, max_length=6)


def _paths(board, pairs):
    keys = ('net', 'status', 'reason', 'centerDistanceMil', 'planarLengthMil', 'layerChanges',
            'minTraceWidthMil', 'planarToDirectRatio')
    return [{**{key: row[key] for key in keys}, 'stepCount': len(row['steps']),
             'stepExamples': [step['id'] for step in row['steps'][:8]]}
            for row in path_evidence(board, pairs, compare_endpoints=False)]


def _path_delta(before, after):
    exact = before['reason'] == after['reason'] == 'saved_centerlines'
    def delta(key):
        if before[key] is not None and after[key] is not None:
            return after[key] - before[key]
    return dict(after, deltaCenterMil=delta('centerDistanceMil'),
                deltaPlanarMil=delta('planarLengthMil') if exact else None,
                deltaLayerChanges=delta('layerChanges') if exact else None,
                deltaMinWidthMil=delta('minTraceWidthMil') if exact else None)


def _nearest(report, net=None, shapes=()):
    ids = {c['id'] for c in report['candidates'] if net is None or c['net'] == net}
    saved = (c['nearestSaved'] for c in report['candidates']
             if c['id'] in ids and c['nearestSaved'] is not None)
    nearest, count, examples = None, 0, []
    for gap in chain(saved, pair_gaps(shapes, report['screenMil'], compact=True)):
        if gap['first'] not in ids and gap['second'] not in ids:
            continue
        if nearest is None or gap['gapMil'] < nearest['gapMil']:
            nearest = gap
        if gap['gapMil'] <= 0 or gap['belowScreen']:
            count += 1
            if len(examples) < 6:
                examples.append(gap)
    return dict(nearest=nearest, warningCount=count, warningExamples=examples, skipped=report['skipped'],
                nonSimple=[c['id'] for c in report['candidates'] if not c['simple']])


def _contacts(rows):
    counts, examples = Counter(), []
    for row in rows:
        counts[row['change']] += 1
        if row['change'] != 'retained' and len(examples) < 8:
            examples.append({k: row[k] for k in ('pad', 'net', 'kind', 'objectId', 'change')})
    return dict(counts=dict(counts), examples=examples)


def _position(board, ref):
    row = preview(board, ref, 0, 0, [])
    row['missingOutlines'] = len(row['missingOutlines'])
    row['blockedCount'] = len(row['blocked'])
    row['blocked'] = row['blocked'][:8]
    row['angleDeg'] = next(o['angle'] for o in board['objects'] if o['kind']=='component' and o['ref']==ref)
    del row['links']
    return row


def _routing(saved, projected, routes, screen):
    report, shapes = measure_geometry(projected, routes, screen, original=saved, compact=True)
    outline = board_shape(saved)
    outside = [key for key, _, _, core, radius in shapes
               if not outline.covers(core) or outline.boundary.distance(core) < radius]
    excluded = set(routes.replace_trace_ids)
    old = [o for o in saved['objects'] if o['id'] in excluded]
    # Compare moved pads only against retained objects. Replacement contacts are
    # evaluated as one chain, not as losses for each removed segment ID.
    def retained(board):
        return dict(board, objects=[o for o in board['objects'] if o['id'] not in excluded])
    before, after = retained(saved), retained(projected)
    replacement = report.get('replacement')
    other = [s for s in shapes if not replacement or s[1] != replacement['net']]
    contacts = iter_changes(before, after, candidates=other)
    added = fsum(c['lengthMil'] for c in report['candidates'])
    result = dict(addedPlanarMil=added, deltaPlanarMil=added, addedThrough=len(routes.through),
                  outsideBoard=outside,
                  missingDrill=[i for i,v in enumerate(routes.through) if v.hole_diameter is None],
                  minAddedWidthMil=min((p.width for p in routes.lines), default=None), **_nearest(report, shapes=shapes))
    if routes.through:
        result['viaSizeScreen'] = report['viaSizeScreen']
    if replacement:
        require(all(o['layer'] in saved['copperLayers'] and (o.get('width') or 0) > 0 for o in old),
                'unsupported old trace geometry')
        require(len(old)*len(before['objects']) <= 2_000_000, 'old chain comparison budget exceeded')
        old_shapes = [(o['id'],o['net'],{o['layer']},LineString([o['start'],o['end']]),o['width']/2) for o in old]
        baseline = _clearances(before['objects'], set(saved['copperLayers']), old_shapes, screen, compact=True)
        old_near = _nearest(baseline)['nearest']
        new_near = _nearest(report, replacement['net'], shapes)['nearest']
        delta = new_near['gapMil'] - old_near['gapMil'] if old_near and new_near else None
        result.update(deltaPlanarMil=added-replacement['oldLengthMil'],
                      replacement={**replacement, 'contactChanges': _contacts(replacement['contactChanges']),
                                   'oldNearest': old_near, 'newNearest': new_near, 'deltaGapMil': delta,
                                   'oldMinWidthMil': min(o['width'] for o in old),
                                   'newMinWidthMil': min(p.width for p in routes.lines if p.net == replacement['net'])})
    return overlay(projected, routes), result, contacts


def compare_candidates(data, request):
    plan = Comparison.model_validate(request)
    require((plan.project_sha256,plan.pcb_sha256)==(data['source_sha256'],data['pcbSha256']),
            'comparison fingerprint changed')
    require(len({c.label for c in plan.candidates})==len(plan.candidates), 'duplicate comparison label')
    baseline = _paths(data, plan.path_pairs)
    saved_positions = {}
    results = []
    for candidate in plan.candidates:
        try:
            require(candidate.moves or candidate.routes, 'supply moves or routes')
            projected = data
            if candidate.moves:
                projected, _, _ = transform_board(data, dict(moves=candidate.moves))
            row = dict(label=candidate.label, status='geometry_only')
            if candidate.routes:
                projected, row['routing'], contacts = _routing(data, projected, candidate.routes, plan.screen_mil)
            else:
                contacts = iter_changes(data, projected)
            row['otherContactChanges'] = _contacts(contacts)
            row['npthTrackScreen'] = track_screen(projected, plan.npth_track_mil)
            row['positions'] = []
            positions = {}
            for move in candidate.moves:
                if move.ref not in saved_positions:
                    positions[move.ref] = _position(data, move.ref)
                row['positions'].append(_position(projected, move.ref))
            paths = _paths(projected, plan.path_pairs)
            row['paths'] = [_path_delta(a,z) for a,z in zip(baseline, paths, strict=True)]
            saved_positions.update(positions)
        except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, GEOSException) as error:
            row = dict(label=candidate.label, status='unavailable', message=str(error)[:180])
        results.append(row)
    return dict(scope='local_geometry_only', units='mil', screenMil=plan.screen_mil,
                savedNpthTrackScreen=track_screen(data, plan.npth_track_mil),
                savedPositions=[saved_positions[k] for k in sorted(saved_positions)], savedPaths=[dict(**pair.model_dump(), **path)
                    for pair,path in zip(plan.path_pairs,baseline,strict=True)], candidates=results,
                centerToleranceMil=CENTER_TOLERANCE, electricalConnectivityVerified=False,
                ruleCompliance='unknown', returnPath='unknown', mechanicalFit='unknown',
                limits='Each row starts from the saved board. Paths follow savedPaths order; saved_centerlines '
                       'denotes the endpoint method on that snapshot, not an applied edit. No planar path delta for '
                       'offset, rounded or absent chains. Missing drills do not link layers. Track totals count '
                       'segments, not copper union or hole depth. Contacts exclude pours and separate the replacement '
                       'chain. Warnings count nearest foreign obstacles per proposed shape and foreign proposal pairs, '
                       'not DRC errors. Screen applies to routes only. Box gaps are bounds. Board edge uses '
                       'round caps and inscribed chords. No region, '
                       'hole, arc, silk, manufacturing or electrical verdict. Null is unknown.')
