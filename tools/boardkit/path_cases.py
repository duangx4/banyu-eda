"""Original, synthetic saved-object data. Labels are calculated from the drawing by hand."""
import random


def cases(variant=False):
    rows = []

    def pad(i, ref, pin, x, y, net='P'):
        rows.append(dict(kind='pad', id=i, ref=ref, pin=pin, net=net, x=x, y=y, layer=1))

    def trace(i, start, end, width, layer=1, net='P'):
        rows.append(dict(kind='trace', id=i, start=start, end=end, width=width, net=net, layer=layer))

    def via(i, x, y):
        rows.append(dict(kind='via', id=i, layer=12, viaType='NORMAL', net='P', x=x, y=y,
                         diameter=20, holeDiameter=10))

    # One 60 mil displacement takes 100 + 100 + 60 + 140 + 60 mil.
    pad('p6', 'U8', '7', 0, 0)
    pad('p1', 'C3', '1', 60, 0)
    pad('p9', 'C1', '1', -160, 0)
    trace('e62', (0, -100), (0, 0), 12)
    via('e45', 0, -100)
    trace('e78', (0, -100), (0, -200), 9, 2)
    trace('e31', (60, -200), (0, -200), 7, 2)
    trace('e52', (60, -200), (60, -60), 7, 2)
    via('e12', 60, -60)
    trace('e88', (60, 0), (60, -60), 10)
    trace('e09', (0, -200), (-80, -200), 4, 2)
    trace('e83', (-60, 0), (0, 0), 11)
    trace('e14', (-160, 0), (-60, 0), 9)
    trace('e54', (-60, 0), (-60, 90), 6)

    pad('p2', 'J5', 'SH', 300, 0, 'G')
    pad('p3', 'J5', 'SH', 300, 80, 'G')
    pad('p4', 'U8', '2', 400, 0, 'G')
    pad('p8', 'R2', '2', 500, 0, 'AG')
    trace('e56', (300, 0), (400, 0), 12, net='G')
    trace('e37', (500, 0), (520, 0), 12, net='AG')
    pad('p7', 'C8', '2', 400, 180, 'G')
    trace('e21', (400, 0), (400, 70), 10, net='G')
    trace('e84', (400, 180), (400, 110), 10, net='G')
    trace('e16', (400, 70), (400, 110), 10, 2, 'G')

    # Two alternatives between (50,350) and (210,350): 60+80+100
    # versus 100+160+100. The common tails measure 50 and 50.
    pad('p5', 'L6', '2', 0, 350, 'Q')
    pad('p0', 'C9', '1', 260, 350, 'Q')
    trace('e67', (0, 350), (50, 350), 14, net='Q')
    trace('e11', (50, 410), (50, 350), 8, net='Q')
    trace('e40', (50, 410), (130, 410), 12, net='Q')
    trace('e99', (210, 350), (130, 410), 9, net='Q')
    trace('e38', (50, 350), (50, 250), 6, net='Q')
    trace('e18', (210, 250), (50, 250), 6, net='Q')
    trace('e71', (210, 250), (210, 350), 6, net='Q')
    trace('e24', (260, 350), (210, 350), 10, net='Q')

    pairs = [dict(start=a, end=b) for a, b in (
        ('U8.7', 'C3.1'), ('U8.7', 'C1.1'), ('J5.SH', 'U8.2'),
        ('U8.2', 'R2.2'), ('U8.2', 'C8.2'), ('L6.2', 'C9.1'))]

    def chain(ids, length, changes, width, narrow, decision):
        return dict(status='chain_found', ids=ids.split(), length=length, changes=changes,
                    width=width, narrow=narrow.split(), reason='saved_centerlines', decision=decision)

    def absent(reason):
        return dict(status='different_nets' if reason == 'different_nets' else 'unknown',
                    ids=[], length=None, changes=None, width=None, narrow=[], reason=reason, decision='review')

    gold = [
        chain('e62 e45 e78 e31 e52 e12 e88', 460, 2, 7, 'e31 e52', 'flag'),
        chain('e83 e14', 160, 0, 9, 'e14', 'within'),
        absent('ambiguous_pad'), absent('different_nets'), absent('no_supported_chain'),
        chain('e67 e11 e40 e99 e24', 340, 0, 8, 'e11', 'within'),
    ]
    rng = random.Random(781 if variant else 19)
    if variant:
        def names(keys, prefix):
            keys = sorted(set(keys))
            rng.shuffle(keys)
            return {key: prefix + str(i + 10) for i, key in enumerate(keys)}

        ids = names([r['id'] for r in rows], 'O')
        refs = names([r['ref'] for r in rows if 'ref' in r], 'D')
        nets = names([r['net'] for r in rows], 'N')
        for row in rows:
            row['id'] = ids[row['id']]
            row['net'] = nets[row['net']]
            if 'ref' in row:
                row['ref'] = refs[row['ref']]
        for pair, label in zip(pairs, gold):
            for k, selector in pair.items():
                ref, pin = selector.split('.')
                pair[k] = refs[ref] + '.' + pin
            for k in ('ids', 'narrow'):
                label[k] = [ids[i] for i in label[k]]
        order = [4, 1, 5, 3, 0, 2]
        pairs, gold = ([seq[i] for i in order] for seq in (pairs, gold))
    rng.shuffle(rows)
    return dict(objects=rows, copperLayers=[1, 2]), pairs, gold
