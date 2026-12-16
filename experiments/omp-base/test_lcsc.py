"""Offline LCSC connector contracts. No API keys or project inputs needed."""
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
from lcsc import lookup


def reply(body, code=200):
    return SimpleNamespace(isError=False, structuredContent=None,
                           content=[SimpleNamespace(text=json.dumps(dict(code=code, result=body)))])


class ShopTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(productCode='C123', productModel='TEST-A', minBuyNumber=1,
                        productPriceList=[dict(startPurchasedNumber=1000, endPurchasedNumber=-1, productPrice=1.2)])
        self.detail = dict(productRecord=self.row, stockStatus='有货')

    def test_quantity_tier_and_stock_are_distinct(self):
        exchange = AsyncMock(return_value=reply(self.detail))
        result = lookup('c123', None, '', None, exchange)['results']['detail'][0]
        exchange.assert_awaited_once_with('get_component_detail', {'product_code': 'C123'})
        self.assertEqual((result['minimum'], result['stock'], result['prices'][0]['start']), (1, '有货', 1000))
        self.assertEqual(result['prices'][0]['unitPrice'], 1.2)

    def test_search_keeps_variants_and_omits_unknown_price(self):
        rows = [dict(productVO=self.row), dict(productVO=dict(productCode='C456',productModel='TEST-B'))]
        exchange = AsyncMock(return_value=reply(dict(searchResult=dict(productRecordList=rows))))
        items = lookup('TEST', None, '', None, exchange)['results']['search']
        self.assertEqual([x['code'] for x in items], ['C123','C456'])
        self.assertEqual(items[1]['prices'], [])
        self.assertIsNone(items[1]['stock'])

    def test_certificates_do_not_count_as_datasheets(self):
        files = dict(fileTypeVOList=[dict(fileType='certification_data_property',detailVOList=[dict(fileName='cert.pdf')])])
        self.row['fileTypeVOList'] = [dict(fileType='pdf_property',detailVOList=[dict(fileName='part',linkAddress='temporary')])]
        exchange = AsyncMock(side_effect=[reply(self.detail),reply(dict(productCode='C123',files=files))])
        result = lookup('C123', ['detail','datasheet'], '', None, exchange)
        self.assertEqual(exchange.await_count, 2)
        self.assertEqual(result['results']['datasheet'], [dict(name='part',available=True)])
        self.assertNotIn('temporary', json.dumps(result))

    def test_wrong_number_or_unsuccessful_request_stops(self):
        for response in [reply(dict(productRecord=dict(self.row, productCode='C456'))),
                         reply(self.detail,402), SimpleNamespace(isError=True)]:
            with self.assertRaises(ValueError):
                lookup('C123', None, '', None, AsyncMock(return_value=response))

    def test_model_gets_counts_only_and_no_writes(self):
        def select(model, request, plan, call):
            self.assertEqual(model, 'deepseek')
            self.assertNotIn('C123', request)
            self.assertEqual(set(plan['catalog']), {'detail','datasheet','search','alternatives'})
            self.assertEqual(call('detail'), dict(items=1))
            for name in ('create_bom', 'get_spot_pre_order_url', 'detail'):
                with self.assertRaises(ValueError):
                    call(name)
        exchange = AsyncMock(return_value=reply(self.detail))
        lookup('C123', None, '查库存', select, exchange)
        exchange.assert_awaited_once_with('get_component_detail', {'product_code':'C123'})

    def test_no_implicit_selection_or_key_forwarding(self):
        exchange = AsyncMock()
        for keyword, request in [('TEST',''),('lcsc_example',''),('C123','lcsc_example')]:
            with self.assertRaises(ValueError):
                lookup(keyword, ['detail'], request, None, exchange)
        exchange.assert_not_awaited()


@unittest.skipUnless(importlib.util.find_spec('mcp'), 'optional MCP SDK')
class ConnectorTests(unittest.TestCase):
    def test_allowlist_uses_declared_methods_only(self):
        from tools.lcsc_mcp import declared, ConnectionProblem
        tools = [SimpleNamespace(name=n) for n in ('detail','extra')]
        self.assertEqual(declared(tools, ['detail']), tools[:1])
        with self.assertRaises(ConnectionProblem):
            declared(tools, ['missing'])

    def test_failed_verification_preserves_previous_credential(self):
        from tools import lcsc_mcp as bridge
        with patch.object(sys.stdin,'isatty',return_value=True), patch.object(bridge,'getpass',return_value='example'), \
             patch.object(bridge,'exchange',side_effect=TimeoutError), patch.object(bridge,'store') as save:
            with self.assertRaises(TimeoutError):
                asyncio.run(bridge.prepare(True))
            save.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32' and importlib.util.find_spec('win32cred'), 'Windows only')
    def test_missing_credential_has_a_safe_error(self):
        import pywintypes
        from tools import lcsc_mcp as bridge
        with patch('win32cred.CredRead', side_effect=pywintypes.error(1168,'CredRead','missing')):
            with self.assertRaisesRegex(bridge.ConnectionProblem, '--login'):
                bridge.credential()
