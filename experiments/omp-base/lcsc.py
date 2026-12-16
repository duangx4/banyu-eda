"""立创商城只读查询。仅发送指定的公开料号或检索词，默认不使用模型。"""
import argparse
import asyncio
from datetime import datetime
import json
import logging
import re

TOOLS = {
    'search': ('search_components', '在立创商城按关键词检索候选器件、封装、库存状态和价格档。'),
    'detail': ('get_component_detail', '按已选 C 编号核对厂商型号、参数、封装、库存状态、起订量和价格档。'),
    'datasheet': ('get_datasheet_info', '按已选 C 编号查找规格书、数据手册文件。'),
    'alternatives': ('find_alternatives', '按已选 C 编号查找可能的替代料，不更换设计物料。'),
}


def product(row, stock=None):
    code = row['productCode']
    if not re.fullmatch(r'C[0-9]+', code):
        raise ValueError('商城返回的 C 编号异常。')
    prices = [dict(start=p['startPurchasedNumber'], end=p.get('endPurchasedNumber'),
                   unitPrice=p['productPrice'], currency=p.get('currency') or 'CNY')
              for p in row.get('productPriceList') or [] if p.get('productPrice') is not None]
    return dict(code=code, model=row['productModel'], maker=row.get('productGradePlateName'),
                package=row.get('encapsulationModel'), stock=stock or row.get('stockStatus'),
                minimum=row.get('minBuyNumber'), step=row.get('theRatio'), unit=row.get('productUnit'),
                prices=prices)


def payload(response):
    if response.isError:
        raise ValueError('商城未完成本次查询。')
    data = response.structuredContent or json.loads(response.content[0].text)
    if data.get('code') != 200 or data.get('ok') is False:
        raise ValueError('商城未返回有效结果，请核对关键词和查询权限。')
    return data['result']


def sheets(files):
    # Certification and reference design PDFs are separate categories.
    return [dict(name=f.get('fileName'), available=bool(f.get('urlSign') or f.get('linkAddress')))
            for group in files.get('fileTypeVOList') or [] if group.get('fileType') == 'pdf_property'
            for f in group.get('detailVOList') or []]


def unpack(name, keyword, body):
    if name == 'search':
        return [product(item['productVO']) for item in body['searchResult']['productRecordList']]
    if name == 'alternatives':
        return [dict(group=group, **product(item['productVO']))
                for group in ('domestic', 'internation', 'sameBrand') for item in body.get(group) or []]
    if name == 'detail':
        part = product(body['productRecord'], body.get('stockStatus'))
        if part['code'] != keyword:
            raise ValueError('商城详情与指定 C 编号不一致。')
        part['parameters'] = [[p['parameterName'], p['parameterValue']] for p in body.get('paramList') or []]
        return [part]
    if name != 'datasheet' or body['productCode'] != keyword:
        raise ValueError('手册与指定 C 编号不一致。')
    return sheets(body.get('files') or {})


def lookup(keyword, names, request, select, exchange):
    keyword = keyword.strip()
    if not 2 <= len(keyword) <= 52 or not keyword.isprintable() or 'lcsc_' in (keyword + request).lower():
        raise ValueError('请提供 2 至 52 字符的公开检索词，勿包含凭据。')
    code = bool(re.fullmatch(r'[Cc][0-9]+', keyword))
    if code:
        keyword = keyword.upper()
    options = {k: v[1] for k, v in TOOLS.items() if code or k == 'search'}
    results = {}
    responses = {}

    def fetch(name):
        if name not in responses:
            args = dict(keyword=keyword, page_size=10) if name == 'search' else dict(product_code=keyword)
            responses[name] = payload(asyncio.run(exchange(TOOLS[name][0], args)))
        return responses[name]

    def read(name):
        if name not in options or name in results:
            raise ValueError('请按 C 编号查询详情、手册或替代料，每项限一次。')
        results[name] = unpack(name, keyword, fetch(name))
        if name == 'datasheet' and not results[name]:
            record = fetch('detail')['productRecord']
            if record['productCode'] != keyword:
                raise ValueError('手册与指定 C 编号不一致。')
            results[name] = sheets(record)
        return dict(items=len(results[name]))

    selection = None
    if request:
        context = '本机已经选定商城 C 编号。先查所需详情，再按需查手册和替代料。' if code else '本机已经指定商城搜索词。'
        prompt = context + '每轮只选一个查询，不要并行调用。返回数量即本项完成，数据由本机显示。用户要求：' + request
        selection = select('deepseek', prompt, dict(scope='kit', catalog=options), read)
    else:
        for name in names or ['detail' if code else 'search']:
            read(name)
    if not results:
        raise ValueError('未选择商城查询。')
    return dict(source='立创商城', queriedAt=datetime.now().astimezone().isoformat(timespec='seconds'),
                keyword=keyword, selection=selection, results=results)


def main(argv, select):
    parser = argparse.ArgumentParser(prog='banyu lcsc', description=__doc__)
    parser.add_argument('keyword', nargs='?', help='型号、参数或 C 编号')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='在线核对 Skill 工具清单')
    mode.add_argument('--login', action='store_true', help='验证并更新本机 Windows 凭据')
    mode.add_argument('--use', nargs='+', choices=TOOLS, help='按顺序查询')
    mode.add_argument('--ask', help='发送公开问题和计数给 DeepSeek Flash，由 OMP 选查询工具，可能计费')
    args = parser.parse_args(argv)
    if bool(args.keyword) == bool(args.check or args.login):
        parser.error('请指定检索词，或单独使用 --check、--login。')
    try:
        from tools import lcsc_mcp
    except ImportError:
        parser.exit(1, '商城查询需要安装 mcp、httpx 和 pywin32。\n')
    logging.disable(logging.CRITICAL)
    try:
        if args.check or args.login:
            asyncio.run(lcsc_mcp.prepare(args.login, refresh=args.login))
        else:
            result = lookup(args.keyword, args.use, args.ask or '', select, lcsc_mcp.exchange)
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    except Exception as error:
        parser.exit(1, lcsc_mcp.failure(error) + '\n')
    return 0
