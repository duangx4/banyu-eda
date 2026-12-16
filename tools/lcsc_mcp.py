"""Local stdio adapter for the official LCSC Skill and Banyu's read-only client."""
import argparse
import asyncio
from getpass import getpass
import json
import logging
from pathlib import Path
import re
import sys

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

ENDPOINT = 'https://agent.szlcsc.com/mcp'
TARGET = 'Banyu/LCSC/agent.szlcsc.com'
SKILL = Path.home() / '.codex/skills/lcsc-agent'
SCHEMAS = SKILL / 'mcp-tools.json'


class ConnectionProblem(RuntimeError):
    pass


def credential():
    import pywintypes
    import win32cred
    try:
        entry = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        return entry['CredentialBlob'].decode('utf-16le')
    except (pywintypes.error, UnicodeError):
        raise ConnectionProblem('请在本机用 --login 配置立创商城凭据。') from None


def store(key):
    import win32cred
    win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC, TargetName=TARGET,
                             UserName='lcsc-agent', CredentialBlob=key,
                             Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)
    if credential() != key:
        raise ConnectionProblem('Windows 凭据保存失败。')


def declared(tools, names):
    by_name = {tool.name: tool for tool in tools}
    if not names or len(by_name) != len(tools) or not set(names) <= by_name.keys():
        raise ConnectionProblem('立创商城工具清单不完整，请核对 Skill 版本。')
    return [by_name[name] for name in names]


async def exchange(name=None, arguments=None, *, key=None):
    """Use a fresh bounded session so later calls also see credential rotations."""
    key = credential() if key is None else key
    if not re.fullmatch(r'lcsc_[A-Za-z0-9_-]{32,96}', key):
        raise ConnectionProblem('立创商城凭据格式无效。')
    meta = json.loads((SKILL / '_meta.json').read_text(encoding='utf-8'))
    if name is not None and name not in meta['mcpTools']:
        raise ConnectionProblem('该工具未在本机 Skill 中声明。')
    identity = types.Implementation(name=meta['slug'], version=meta['version'])
    headers = {'Authorization': 'Bearer ' + key}
    async with asyncio.timeout(40), httpx.AsyncClient(headers=headers, timeout=25,
            follow_redirects=False, trust_env=False) as client:
        async with streamable_http_client(ENDPOINT, http_client=client) as (read, write, _):
            async with ClientSession(read, write, client_info=identity) as session:
                await session.initialize()
                tools = declared((await session.list_tools()).tools, meta['mcpTools'])
                if name is None:
                    return tools
                result = await session.call_tool(name, arguments)
                if key in result.model_dump_json():
                    raise ConnectionProblem('商城返回中包含凭据，已停止。')
                return result


def failure(error):
    if isinstance(error, BaseExceptionGroup):
        return failure(error.exceptions[0])
    if isinstance(error, ConnectionProblem):
        return str(error)
    if isinstance(error, httpx.HTTPStatusError):
        return f'立创商城连接失败，HTTP {error.response.status_code}。'
    if isinstance(error, FileNotFoundError):
        return '未找到立创商城 Skill 配置。'
    return '立创商城连接或响应校验失败，请检查网络和本机凭据。'


async def prepare(login, *, refresh=True):
    if login and not sys.stdin.isatty():
        raise ConnectionProblem('请在交互式终端输入凭据。')
    key = getpass('LCSC API Key: ').strip() if login else credential()
    tools = await exchange(key=key)
    # Cache only public definitions. Codex discovery must also work offline.
    schema = [dict(name=t.name, description=t.description, inputSchema=t.inputSchema) for t in tools]
    text = json.dumps(schema, ensure_ascii=False)
    if key in text:
        raise ConnectionProblem('工具定义异常。')
    if login:
        store(key)
    if refresh:
        SCHEMAS.write_text(text, encoding='utf-8')
    print(f'立创商城已连接，已核对 {len(tools)} 项 Skill 工具。')


async def serve():
    server = Server('lcsc-mcp')
    tools = [types.Tool.model_validate(t) for t in json.loads(SCHEMAS.read_text(encoding='utf-8'))]

    @server.list_tools()
    async def list_tools():
        return tools

    @server.call_tool()
    async def call_tool(name, arguments):
        try:
            if not any(t.name == name for t in tools):
                raise ConnectionProblem('未注册的商城工具。')
            return await exchange(name, arguments)
        except Exception as error:
            return types.CallToolResult(isError=True, content=[types.TextContent(type='text', text=failure(error))])

    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--login', action='store_true', help='验证并保存 Windows 用户凭据')
    mode.add_argument('--prepare', action='store_true', help='用现有凭据核对并刷新工具定义')
    mode.add_argument('--stdio', action='store_true', help='启动本地 MCP 连接器')
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(serve() if args.stdio else prepare(args.login))
    except Exception as error:
        parser.exit(1, failure(error) + '\n')
