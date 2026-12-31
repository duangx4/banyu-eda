"""Saved default through-via size screen; never an effective-rule determination."""
from math import isfinite


def _limits(data):
    # 4.1.128 stores radii in mil even when the UI displays mm. Do not infer
    # priority from a template, region, override or an unfamiliar encoding.
    if (data.get('identity', {}).get('savedEditorVersion') != '4.1.128'
            or data.get('units') != 'mil' or data.get('copperLayers') != [1, 2]):
        return None, 'unsupported_editor_or_stack'
    if (data.get('ruleSelectors') != [] or data.get('netClasses') != []
            or any(o['kind'] == 'constraint' for o in data['objects'])):
        return None, 'possible_rule_override'
    rules = [r for r in data.get('rules', []) if r.get('ruleType') == 'RADIUS']
    if (len(rules) != 1 or rules[0].get('ruleState') != 'DEFAULT'
            or rules[0].get('ruleName') != 'viaSize'):
        return None, 'missing_or_ambiguous_radius_rule'
    ctx = rules[0].get('ruleContext')
    fields = ('minInner', 'defInner', 'maxInner', 'minRadius', 'defRadius', 'maxRadius')
    if (not isinstance(ctx, dict) or ctx.get('unit') != 'mm' or set(ctx) != {'unit', *fields}
            or not all(type(ctx[k]) in (int, float) and 0 < ctx[k] <= 1e6 for k in fields)):
        return None, 'unrecognized_radius_fields'
    lo, default, hi, outer, nominal, upper = (2 * ctx[k] for k in fields)
    if not (lo <= default <= hi and outer <= nominal <= upper and default < nominal):
        return None, 'inconsistent_radius_limits'
    return dict(innerMil=[lo, hi], outerMil=[outer, upper]), None


def size_screen(data, proposals=None):
    if proposals is None:
        vias = [(o['id'], o.get('holeDiameter'), o.get('diameter'))
                for o in data['objects'] if o['kind'] == 'via' and o.get('viaType') == 'NORMAL']
    else:
        vias = [(f'through[{i}]', v.hole_diameter, v.diameter) for i, v in enumerate(proposals)]
    result = dict(scope='saved_default_only', source='RULE/RADIUS/viaSize',
                  target='saved_normal' if proposals is None else 'proposed_through',
                  total=len(vias), status='unknown', effectiveLimits='unknown')
    limits, reason = _limits(data)
    if reason:
        return dict(result, reason=reason, unchecked=len(vias))
    flagged, unchecked = [], 0
    for key, inner, outer in vias:
        issues = []
        missing = False
        for field, value in [('innerMil', inner), ('outerMil', outer)]:
            if type(value) not in (float, int) or not isfinite(value) or value <= 0:
                missing = True
                continue
            lower, upper = limits[field]
            if value < lower or value > upper:
                issues.append(dict(field=field, valueMil=value, side='below' if value < lower else 'above'))
        unchecked += int(missing)
        if issues:
            flagged.append(dict(id=key, issues=issues))
    return dict(result, status='screen_only', limits=limits, unchecked=unchecked,
                flaggedCount=len(flagged), examples=flagged[:16], truncated=len(flagged) > 16)
