"""Nominal round non-plated cutouts against straight, round-ended track segments."""
from math import isfinite
from typing import Annotated

import numpy as np
from pydantic import Field, StrictFloat
from shapely import distance, linestrings, Point


ScreenMil = Annotated[StrictFloat, Field(ge=0, le=1e6, allow_inf_nan=False)]


def track_screen(data, limit=None):
    if limit is not None and (type(limit) not in (int,float) or not 0 <= limit <= 1e6):
        raise ValueError('invalid npth_track_mil')
    holes, unknown = [], []
    tracks = {layer: [] for layer in data['copperLayers']}
    for obj in data['objects']:
        if obj['kind'] == 'hole':
            if (obj.get('holeShape') == 'round' and obj.get('plated') is False
                    and all(type(obj.get(k)) in (int,float) and isfinite(obj[k])
                            for k in ('x','y','holeDiameter')) and obj['holeDiameter'] > 0):
                holes.append(obj)
            else:
                unknown.append(obj['id'])
        elif obj['kind'] == 'trace' and obj['layer'] in tracks:
            tracks[obj['layer']].append(obj)
    count = len(holes)*sum(map(len, tracks.values()))
    result = dict(scope='whole_board_straight_tracks', screenMil=limit, roundHoles=len(holes),
                  uncheckedHoles=len(unknown), uncheckedExamples=unknown[:8], effectiveRule='unknown',
                  limits='Nominal circular NPTH only. Each hole/segment pair once; signed gaps, not penetration depth. '
                         'No plated slots, vias, pads, arcs, pours, drill tolerances or DRC verdict.')
    if count > 2_000_000 or not count:
        return dict(result, status='unknown', reason='budget' if count else 'no_measurable_pairs')
    layers = []
    for layer, rows in sorted(tracks.items()):
        summary = dict(layer=layer, segments=len(rows), nearest=None, contactCount=0,
                       belowScreenCount=None if limit is None else 0, examples=[])
        layers.append(summary)
        if not rows:
            continue
        cores = linestrings([[o['start'], o['end']] for o in rows])
        radii = np.array([o['width']/2 for o in rows])
        for hole in holes:
            gaps = distance(Point(hole['x'],hole['y']), cores) - radii - hole['holeDiameter']/2
            if not np.isfinite(gaps).all():
                return dict(result, status='unknown', reason='invalid_geometry')
            # Roundoff from rotation must not turn tangencies into positive gaps.
            gaps[np.abs(gaps) <= 1e-9] = 0
            def example(i):
                return dict(holeId=hole['id'], traceId=rows[i]['id'], net=rows[i]['net'],
                            gapMil=float(gaps[i]))
            near = example(gaps.argmin())
            if summary['nearest'] is None or near['gapMil'] < summary['nearest']['gapMil']:
                summary['nearest'] = near
            flagged = gaps <= 0
            summary['contactCount'] += int(flagged.sum())
            if limit is not None:
                below = gaps < limit - 1e-9
                summary['belowScreenCount'] += int(below.sum())
                flagged |= below
            indices = np.flatnonzero(flagged)
            if len(indices):
                items = summary['examples'] + [example(i) for i in indices[gaps[indices].argsort()[:8]]]
                summary['examples'] = sorted(items, key=lambda item: item['gapMil'])[:8]
    return dict(result, status='partial' if unknown else 'geometry_only', pairs=count, layers=layers)
