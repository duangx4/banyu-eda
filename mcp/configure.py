"""Probe Banyu in the installed venv before touching the DSH user patch."""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import NamedTemporaryFile
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import yaml

BASE = Path(__file__).resolve().parent
ID = 'mcp-banyu-m7'
START = '# >>> Banyu MCP M7 '
END = '# <<< Banyu MCP M7'
EXPECTED = {'banyu_pcb_preview', 'banyu_list_projects', 'banyu_read_reference', 'banyu_open_project', 'banyu_project_status',
            'banyu_pcb_context', 'banyu_project_overview', 'banyu_inspect_verification', 'banyu_trace',
            'banyu_pin', 'banyu_net', 'banyu_changes', 'banyu_ticket', 'banyu_design_guide', 'banyu_design_review'}


def entry(workspace):
    return {'id': ID, 'name': '@deepseek-ai/dsh-mcp-client', 'config': {
        'serverName': 'banyu', 'transport': 'stdio', 'command': sys.executable,
        'args': ['-I', '-B', '-X', 'utf8', str(BASE / 'src/banyu/stdio.py'),
                 '--workspace', str(workspace)],
        'cwd': str(BASE), 'env': {}, 'toolCallTimeoutMs': 900000, 'failOnStartupError': False,
    }}


async def probe(row):
    cfg = row['config']
    params = StdioServerParameters(**{k: cfg[k] for k in ('command', 'args', 'cwd', 'env')})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        hello = await client.initialize()
        tools = {t.name: t for t in (await client.list_tools()).tools}
        if hello.serverInfo.name != 'Banyu' or EXPECTED != tools.keys():
            raise ValueError('未发现完整的板语只读工具集')
        if any(tool.annotations.readOnlyHint is not True for tool in tools.values()):
            raise ValueError('板语 MCP 暴露了非只读工具')
        resources = {str(r.uri) for r in (await client.list_resources()).resources}
        if resources != {'banyu://design/cli', 'banyu://design/workflow'}:
            raise ValueError('未发现板语 CLI 和设计流程资源')
        reply = await client.call_tool('banyu_list_projects', {})
        result = reply.structuredContent
        if reply.isError or not isinstance(result, dict) or 'count' not in result:
            raise ValueError('工作区只读查询失败')
        print(f"板语 stdio 自检通过，{len(tools)} 个只读工具，工程数 {result['count']}，工作区状态 {result['workspaceState']}。")
        if result['workspaceState'] == 'partial':
            raise ValueError('工作区扫描不完整，请指定一个可读取的较小目录')


def parse(text):
    # Compose only. Other plugins' !!js values must never be evaluated by an installer.
    try:
        return yaml.compose(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        raise ValueError('无法安全解析已有 Cordis 配置，请检查 YAML。') from None


def reject_collision(node, seen=None):
    if seen is None:
        seen = set()
    if node is None or id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if isinstance(key, yaml.ScalarNode) and isinstance(value, yaml.ScalarNode):
                if (key.value, value.value) in {('serverName', 'banyu'), ('id', ID)}:
                    raise ValueError('已存在手工配置的板语条目，未改动。请核对后再安装。')
            reject_collision(value, seen)
    elif isinstance(node, yaml.SequenceNode):
        for value in node.value:
            reject_collision(value, seen)


def split_block(text):
    if START not in text and END not in text:
        return text, None
    match = re.search(r'(?m)^' + re.escape(START) + r'([a-f0-9]{64})\n(.*?)^' +
                      re.escape(END) + r'(?:\n|\Z)', text, re.S)
    if (text.count(START) != 1 or text.count(END) != 1 or not match
            or sha256(match[2].encode()).hexdigest() != match[1]):
        raise ValueError('已有板语注册段被编辑过，保留原文，请先核对。')
    row = yaml.safe_load(match[2])[0]['insert'][0]
    return text[:match.start()] + text[match.end():], row


def render(text, row):
    doc = parse(text)
    if doc is not None:
        if not isinstance(doc, yaml.SequenceNode):
            raise ValueError('已有配置不是 YAML 列表，未改动。')
        reject_collision(doc)
        if doc.flow_style:
            if doc.value:
                raise ValueError('已有配置为行内列表，未改动。请先转换为分行列表。')
            text = text[:doc.start_mark.index] + text[doc.end_mark.index:]
    if row is None:
        return text if parse(text) is not None else text.rstrip() + ('\n' if text.strip() else '') + '[]\n'
    content = yaml.safe_dump([{'insert': [row]}], allow_unicode=True, sort_keys=False, width=4096)
    digest = sha256(content.encode()).hexdigest()
    result = text + ('' if not text or text.endswith('\n') else '\n') + START + digest + '\n' + content + END + '\n'
    merged = parse(result)
    if not isinstance(merged, yaml.SequenceNode) or len(merged.value) != (len(doc.value) if doc else 0) + 1:
        raise ValueError('无法追加到现有配置，已停止。')
    return result


def save(path, old, new):
    if new == old:
        print('配置已匹配，无需更改。')
        return
    with NamedTemporaryFile(dir=path.parent, prefix='banyu-', suffix='.tmp', delete=False) as fp:
        fp.write(new)
    pending = Path(fp.name)
    try:
        if old is not None:
            backup = path.with_name(path.name + '.banyu-' + uuid4().hex[:12] + '.bak')
            with backup.open('xb') as output:
                output.write(old)
            print('原配置备份', backup)
        if (path.read_bytes() if path.exists() else None) != old:
            raise ValueError('配置在安装期间发生变化，未覆盖，请重新运行。')
        os.replace(pending, path)
        print('已更新', path)
    finally:
        pending.unlink(missing_ok=True)


def configure(mode, profile, workspace):
    path = profile / 'cordis.patch.yml'
    if path.is_symlink() or path.resolve() != path:
        raise ValueError('配置文件为链接，未改动。')
    raw = path.read_bytes() if path.exists() else None
    original = raw or b''
    text = original.decode('utf-8-sig').replace('\r\n', '\n')
    rest, old = split_block(text)
    if mode == 'remove' and old is None:
        print('未找到由本安装器管理的注册段。')
        return
    if mode == 'check' and old is None:
        raise ValueError('尚未注册板语 MCP。')
    if mode == 'remove':
        if old['config']['command'] != sys.executable:
            raise ValueError('注册段属于另一个安装版本，未移除。')
        row = None
    else:
        for other in (profile / 'cordis.yml', profile.parent.parent / 'cordis.patch.yml'):
            if other.is_file():
                reject_collision(parse(other.read_text(encoding='utf-8-sig')))
        workspace = Path(workspace or old['config']['args'][-1]).resolve(strict=True)
        row = entry(workspace)
        if mode == 'check' and row != old:
            raise ValueError('现有注册的版本或工作区与本次指定值不同。')
        print('板语工作目录', workspace)
        asyncio.run(asyncio.wait_for(probe(row), timeout=75))
        print('嘉立创 CLI', shutil.which('lceda-pro') or shutil.which('easyeda-pro') or '未检测到，原生工程操作需安装 CLI')
    new = render(rest, row)
    if mode != 'check' and row != old:
        encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
        if b'\r\n' in original:
            new = new.replace('\n', '\r\n')
        save(path, raw, new.encode(encoding))
    elif mode != 'check':
        print('配置已匹配，无需更改。')
    if row is not None:
        print('注册配置已核对。请在 Harness 中实际调用 mcp__banyu__banyu_list_projects。若工具尚未出现，重启对应的 Harness 后再试。')


if __name__ == '__main__':
    try:
        configure(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
    except (ValueError, OSError) as error:
        sys.exit(str(error))
