import unittest

from src.banyu.pcb.query import query
from src.banyu.review.facts import review_facts


class Pages(unittest.TestCase):
    def test_independent_scopes_and_truncation(self):
        snapshot = dict(objects=[dict(kind='pad', id=f'p{i:02}', net='A') for i in range(20)] +
                        [dict(kind='trace', id='line', net='B', start=[0, 0], end=[3, 4], layer=2, width=8)])
        page = query(snapshot, net='A', kind='pad', limit=2, offset=4)
        self.assertEqual((page['total'], page['next_offset']), (20, 6))
        self.assertEqual([p['id'] for p in page['objects']], ['p04', 'p05'])
        review = review_facts(snapshot, {}, limit=1)
        self.assertEqual((review['total'], review['nextOffset']), (2, 1))
        self.assertEqual(review['nets'][0]['padCount'], 20)
        self.assertEqual(len(review['nets'][0]['padIds']), 16)
        last = review_facts(snapshot, {}, offset=1, limit=1)
        self.assertIsNone(last['nextOffset'])
        self.assertEqual(last['nets'][0]['traceLengthMil'], {'2': 5})
        region = query(snapshot, kind='pad', region=[0, 0, 5, 5])
        self.assertEqual((region['unlocatedCount'], region['total']), (20, 0))
