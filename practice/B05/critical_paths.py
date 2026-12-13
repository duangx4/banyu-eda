"""Measure X1 routed line centres. Exclude pad, component and barrel delays."""
import json
import math
from collections import Counter
from itertools import islice, pairwise

import networkx as nx
from shapely import get_parts
from shapely.geometry import LineString
from shapely.ops import unary_union

from board_check import copper, read_artifacts, reference_planes
from verify import require
from x1 import OUT


def measure(net, start, end, pads, traces, vias, planes):
    # Native layers 1/2 are top/bottom. Join them only at the actual drill sites.
    graph = nx.Graph()
    for (name, layer), lines in traces.items():
        if name != net:
            continue
        for part in get_parts(unary_union(lines)):
            for a, b in pairwise(part.coords):
                graph.add_edge((layer, a), (layer, b))
    holes = {tuple(round(v, 5) for v in p.coords[0]) for p in vias.get(net, [])}
    for xy in holes:
        ends = [node for node in graph if node[1] == xy]
        require(len(ends) >= 2, f'{net} unsupported via {xy}')
        graph.add_edges_from(((0, xy), node) for node in ends)

    def pin(key):
        name, pad = pads[key]
        require(name == net, f'{key} expected {net}, got {name}')
        # X1 was routed on a 0.05 mm grid. Only J5 here has plated through pads.
        matches = [node for node in graph if node[0] and math.dist(node[1], pad.coords[0]) < .03]
        if (key.startswith('J5.') and len(matches) == 2 and {n[0] for n in matches} == {1, 2}
                and matches[0][1] == matches[1][1]):
            graph.add_edge(*matches)
            return next(n for n in matches if n[0] == 1)
        require(len(matches) == 1 and matches[0][0] == 1, f'{key} ambiguous or missing top endpoint')
        return matches[0]

    first, last = pin(start), pin(end)
    require(nx.is_connected(graph) and first != last, f'{net} disconnected or coincident endpoints')
    routes = list(islice(nx.all_simple_paths(graph, first, last), 3))
    require(len(routes) <= 2, f'{net} too many paths for X1 screening')
    own = unary_union([p.buffer(.65) for p in vias.get(net, [])])
    results = [metrics(route, own, planes) for route in routes]
    results.sort(key=lambda r: r['outer_gap_mm'], reverse=True)
    result = results[0]
    if len(results) == 2:
        # C.2 SD_D3 reconnects to its pull-up branch on the bottom layer.
        other = results[1]
        require(abs(result['mm'] - other['mm']) < 1e-5 and result['vias'] == other['vias'],
                f'{net} unequal paths require manual review')
        result['alternative'] = other
        result['loop'] = nx.cycle_basis(graph)
    total = sum(math.dist(a, b) for (_, a), (_, b) in graph.edges)
    result['off_path_mm'] = max(0., total - result['mm'])
    result['off_path_vias'] = len(holes) - result['vias']
    return result


def metrics(route, own, planes):
    lengths = Counter()
    gap = 0.
    for (layer, a), (other, b) in pairwise(route):
        if layer != other:
            continue
        line = LineString([a, b])
        lengths[layer] += line.length
        if layer in planes:
            gap += line.difference(planes[layer]).difference(own).length
    # Octilinear lower bounds without obstacles, on the actual routing grid.
    def shortest(a, b):
        small, large = sorted(abs(x - y) for x, y in zip(a, b))
        return large + (math.sqrt(2) - 1) * small

    locked = [route[0][1], *(pt for layer, pt in route if layer == 0), route[-1][1]]
    return dict(mm=sum(lengths.values()), vias=len(locked) - 2,
                fixed_ends_min_mm=shortest(locked[0], locked[-1]),
                fixed_vias_min_mm=sum(shortest(a, b) for a, b in pairwise(locked)),
                layers_mm=dict(lengths), outer_gap_mm=gap)


def sdio(data, command, before, after):
    require(len(data) == 4, 'expected all four X1 data lines')
    clock = before['mm'] + after['mm']
    lengths = [path['mm'] for path in data]
    delta = {'data_range': max(lengths) - min(lengths), 'cmd_ck': abs(command['mm'] - clock)}
    delta.update({f'd{i}_ck': abs(mm - clock) for i, mm in enumerate(lengths)})
    fixed = lengths + [command['mm']]
    lower, upper = max(fixed) - 10, min(fixed) + 10
    # With fixed data and CMD, CK alone cannot fix a mismatch within D0-D3.
    window = [max(0., lower), upper] if lower < upper and delta['data_range'] < 10 else None
    return dict(clock_mm=clock, delta_mm=delta, at_least_10mm=[k for k, v in delta.items() if v >= 10],
                clock_only_open_interval_mm=window, equal_data_vias=len({p['vias'] for p in data}) == 1)


def report():
    base, prev, bom, pads, items = read_artifacts()
    vias, traces, widths = copper(base, items)
    planes = reference_planes()
    paths = {}

    def route(net, start, end):
        result = measure(net, start, end, pads, traces, vias, planes)
        paths[f'{net} {start}-{end}'] = result
        return result

    data = [route(f'SD_D{i}', f'U1.{u}', f'J3.{j}')
            for i, (u, j) in enumerate([(39, 7), (40, 8), (51, 1), (52, 2)])]
    command = route('SD_CMD', 'U1.54', 'J3.3')
    before = route('SD_CLK', 'U1.53', 'R23.1')
    after = route('SD_CK', 'R23.2', 'J3.5')
    timing = sdio(data, command, before, after)
    for key in ('fixed_ends_min_mm', 'fixed_vias_min_mm'):
        timing[key] = before[key] + after[key]
    route('CAN_H', 'U9.7', 'J5.1')
    route('CAN_L', 'U9.6', 'J5.2')
    route('TERM', 'R29.2', 'SW3.1')
    route('SYS_5V', 'U3.2', 'U4.2')
    route('SYS_5V', 'U4.2', 'C3.1')
    route('BUCK_SW', 'U4.7', 'L1.1')
    for net, u, y, c in [('HSE_IN', 5, 'Y1.1', 14), ('HSE_OUT', 6, 'Y1.3', 15),
                         ('LSE_IN', 3, 'Y2.1', 16), ('LSE_OUT', 4, 'Y2.2', 17)]:
        route(net, f'U1.{u}', y)
        route(net, y, f'C{c}.1')
    ground = {r: pads[r + '.2'][1].distance(pads['U4.1'][1]) for r in ('C3', 'C4', 'C5')}
    rails = ('VCC_3V3', 'USB_5V', 'EXT_5V', 'SYS_5V', 'SD_VCC')
    return dict(run=OUT.name, pcb=prev['hash'], gerber=prev['gerber'], pins=base['pins'],
                vias=base['vias'], gnd_vias=len(vias['GND']), power_vias=sum(len(vias[n]) for n in rails),
                main_paths=paths, sdio=timing,
                net_widths_mm={n: sorted(widths[n]) for n in sorted({k.split()[0] for k in paths})},
                ground_pad_to_pgnd_direct_mm=ground,
                parts={r: bom[r]['Manufacturer Part'] for r in ('U1', 'U4', 'U9', 'Y1', 'Y2')})


def rounded(value):
    if isinstance(value, dict):
        return {key: rounded(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(v) for v in value]
    return round(value, 3) if isinstance(value, float) else value


if __name__ == '__main__':
    print(json.dumps(rounded(report()), indent=2))
