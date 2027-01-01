"""Build or verify an isolated source snapshot; never package a venv or touch user config."""
import argparse
import asyncio
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from src.banyu.core.values import require
from src.banyu.guides import CLI, REVIEW, document
from src.banyu.workspace.project import stable_read


def assets():
    return sorted([CLI, REVIEW, 'tools/export_preview.py', 'requirements-dsh.txt', *(
        p.relative_to(BASE).as_posix() for p in (BASE / 'src').rglob('*')
        if p.suffix in {'.py', '.ps1'} and p.is_file())])


def manifest(root):
    for name in (CLI, REVIEW):
        document(name, root)
    return ''.join(f'{sha256(stable_read(root / name)).hexdigest()}  {name}\n' for name in assets()).encode()


def verify(root):
    # Derive required names from the developer checkout, not the supplied manifest.
    expected = manifest(BASE)
    required = {*assets(), 'SHA256SUMS.txt'}
    actual = set()
    for item in root.rglob('*'):
        require(not item.is_junction() and not item.is_symlink(), '精简目录不接受链接')
        if not item.is_dir():
            actual.add(item.relative_to(root).as_posix())
    require(actual == required, '精简快照有额外文件或缺少必要依赖')
    require(stable_read(root / 'SHA256SUMS.txt') == expected == manifest(root), '精简快照不匹配当前源码或依赖')
    return sha256(expected).hexdigest()


def build(root):
    require(not root.resolve().is_relative_to(BASE / 'src'), '禁止在源码目录内生成运行快照')
    expected = manifest(BASE)
    root.mkdir(exist_ok=False)
    for name in assets():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(stable_read(BASE / name))
    with (root / 'SHA256SUMS.txt').open('xb') as stream:
        stream.write(expected)
    verify(root)


async def smoke(root):
    with TemporaryDirectory() as work:
        params = StdioServerParameters(command=sys.executable, args=[
            '-I', '-B', '-X', 'utf8', str(root / 'src/banyu/stdio.py'), '--workspace', work], cwd=work)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            init = await client.initialize()
            start = await client.get_prompt('banyu_start')
            for message in (init.instructions or '', start.messages[0].content.text):
                require('lceda-pro' in message and 'doctor' in message and '离线' in message, '缺少原生环境引导')
            tools = (await client.list_tools()).tools
            require(len(tools) == 15 and all(t.annotations.readOnlyHint for t in tools), '工具数量或只读标记异常')
            for stage in ('plan', 'schematic', 'layout', 'routing', 'delivery', 'uncertain', 'cli'):
                res = await client.call_tool('banyu_design_guide', {'stage': stage})
                data = res.structuredContent or {}
                require(not res.isError and data.get('stage') == stage and data.get('checks')
                        and data['applied'] is False and data['fabricationApproved'] is False, f'阶段不可用：{stage}')
                if stage == 'plan':
                    require(any('lceda-pro' in step for step in data['checks']), '规划缺少本机检查提示')
            text = document(CLI, root)
            require(all(key in text for key in ('lceda-pro', '--help', 'doctor', 'value.connected',
                    'value.versionMatch', 'doc api', '未核实')) and 'easyeda-pro' not in text, 'CLI 检查步骤不完整')
            resource = await client.read_resource('banyu://design/cli')
            require(data.get('guide') == resource.contents[0].text == text, '指南与资源正文不一致')
            for prompt, name in [('banyu_cli_operator', CLI), ('banyu_hardware_review', REVIEW)]:
                msg = await client.get_prompt(prompt)
                require(msg.messages[0].content.text == document(name, root), f'提示正文不一致：{prompt}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    parser.add_argument('--verify', action='store_true', help='verify an existing clean snapshot without copying')
    args = parser.parse_args()
    root = args.target.absolute()
    if not args.verify:
        build(root)
    verify(root)
    asyncio.run(smoke(root))
    print('PASS runtime snapshot, 15 read-only tools, 7 stages, CLI resource and both prompts:', verify(root))
