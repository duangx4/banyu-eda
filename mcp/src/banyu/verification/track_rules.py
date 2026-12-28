"""Conservative interpretation of a single saved TRACK minimum."""
from math import isfinite

CELLS = ('oldOld', 'oldNew', 'newOld', 'newNew')
SCOPE = 'two_layer_straight_traces_default_track_minimum_mil'


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(v):
    return type(v) in (int,float) and isfinite(v)


def describe(data):
    """Conservative subset demonstrated against the native 4.1.128 TRACK checker."""
    check(data['units']=='mil', 'unsupported_units')
    check(data['copperLayers'] == [1,2] and not data['excludedPanelCount'], 'unsupported_stack')
    check(not data['netClasses'], 'net_classes')
    memberships = data.get('netMemberships', {})
    check(not memberships.get('differentialPairs') and not memberships.get('equalLengthGroups'), 'net_memberships')
    for s in data['ruleSelectors']:
        check(isinstance(s['ruleSelect'],list) and len(s['ruleSelect'])==2
              and s['ruleSelect'][0] == 'NET' and s['ruleSelect'][1] and s['ruleKeyValue'] == {} and not s.get('parent')
              and not s.get('copperValue') and not s.get('innerPlaneValue'), 'selector_override')
    rules = [r for r in data['rules'] if r['ruleType'] == 'TRACK']
    active = [r for r in rules if r.get('ruleState') == 'DEFAULT']
    check(len(active) == 1 and len({r['ruleName'] for r in rules}) == len(rules)
          and all(r['ruleState'] in ('DEFAULT','NORMAL') for r in rules), 'ambiguous_default')
    rule = active[0]
    track = rule['ruleContext']['track']
    check(rule['ruleContext']['unit']=='mm' and track['isOpen'] is True and len(track['content']) == 1,
          'layer_override')
    row = track['content'][0]
    check(type(row['layerId']) is int and row['layerId'] == 1, 'unknown_layer')
    check(set(row)=={'layerId','stroMin','stroDef','stroMax'} and set(track)=={'isOpen','content'}
          and set(rule['ruleContext'])=={'unit','track'}, 'unsupported_rule_fields')
    lo, nominal, hi = (row[key] for key in ('stroMin','stroDef','stroMax'))
    check(all(number(v) for v in (lo,nominal,hi)) and 0 < lo <= nominal <= hi, 'invalid_limits')
    lines = {}
    for o in data['objects']:
        check(o['kind'] != 'constraint', 'region_override')
        check(o['kind'] not in ('arc','bezier','polyline'), 'unsupported_geometry')
        if o['kind'] != 'trace':
            continue
        key = o['id']
        check(isinstance(key,str) and key and key not in lines and o['net'] and type(o['layer']) is int
              and o['layer'] in (1,2)
              and number(o['width']) and 0 < o['width'] <= hi, 'invalid_or_over_maximum')
        check(all(len(o[k]) == 2 and all(number(v) for v in o[k]) for k in ('start','end')), 'invalid_points')
        lines[key] = {k:o[k] for k in ('id','net','layer','start','end','width','locked')}
    check(lines, 'no_traces')
    return dict(name=rule['ruleName'], minMil=lo, defaultMil=nominal, maxMil=hi), lines
