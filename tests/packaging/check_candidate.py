"""Exercise only the supplied ZIPs in new install and workspace directories."""
import argparse
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def unpack(bundle, extracted):
    with ZipFile(bundle) as archive:
        assert archive.testzip() is None
        checksums = dict(line.split('  ', 1)[::-1]
                         for line in archive.read('SHA256SUMS.txt').decode().splitlines())
        assert set(checksums) == set(archive.namelist()) - {'SHA256SUMS.txt'}
        assert all(sha256(archive.read(name)).hexdigest() == digest
                   for name, digest in checksums.items())
        assert all(not name.startswith(('tests/', 'native-replay/')) for name in checksums)
        archive.extractall(extracted)


def inventory(folder):
    return {path.relative_to(folder): sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


async def inspect_candidate(python, install, workspace):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=str(python), cwd=str(install), args=[
        '-I', '-B', '-X', 'utf8', str(install / 'src/banyu/stdio.py'),
        '--workspace', str(workspace)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert len((await client.list_prompts()).prompts) == 3

        async def call(name, **args):
            reply = await client.call_tool('banyu_' + name, args)
            assert not reply.isError, (name, reply)
            return reply.structuredContent

        async def bind(project):
            return await call('open_project', project=project)

        assert (await call('list_projects'))['count'] == 7
        assert (await bind('copies/baseline'))['parts'] == 5
        for pin, net in [('1', '5V_IN'), ('2', '3V3_IN'), ('3', 'GND')]:
            assert (await call('pin', ref='J1', pin=pin))['nets'] == [net]
        for project, trace in [('widen-5v', 'trace-5v-feed'), ('wrong-5v', 'trace-3v3-feed')]:
            assert (await bind('copies/' + project))['status'] == 'bound'
            diff = await call('changes', baseline='copies/baseline')
            assert diff['status'] == 'available' and diff['count'] == 1
            line = diff['changes'][0]
            assert (line['id'], line['beforeMil'], line['afterMil']) == (trace, 6, 10)
            width = await call('inspect_verification', track_baseline='copies/baseline')
            assert width['source'] == 'saved_estimate' and width['counts']['newNew'] == 0
        for sample, status in [('valid', 'consistent'), ('wrong-branch', 'unverified')]:
            folder = 'delivery/' + sample
            assert (await bind(folder + '/project'))['status'] == 'bound'
            review = await call('inspect_verification', manifest=folder + '/manifest.json')
            assert review['status'] == status and review['fabricationApproved'] is False, review


def exercise(args, root):
    import shutil

    home = root / 'DSH 临时'
    profile = home / 'profiles/desktop'
    profile.mkdir(parents=True)
    patch = profile / 'cordis.patch.yml'
    original = b'# Other plugin\r\n- insert:\r\n  - id: keep-plugin\r\n    name: keep-plugin\r\n'
    patch.write_bytes(original)
    enclosing = dict(os.environ, DSH_HOME=str(home))
    bundle = Path(shutil.copy2(args.candidate, root))
    prior = Path(shutil.copy2(args.dev, root))
    extracted = root / '试用 内容'
    unpack(bundle, extracted)
    workspace = extracted / 'examples/synthetic'
    before = inventory(workspace)

    def run(zip_path, *flags, expect=True, offline=False):
        print(zip_path.name, ' '.join(flags), 'offline' if offline else '', flush=True)
        env = dict(enclosing)
        if offline:
            env.update(PIP_NO_INDEX='1', PIP_NO_CACHE_DIR='1')
        proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', zip_path, *flags],
                              cwd=root, env=env, timeout=240, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        output = proc.stdout.decode('utf-8', errors='replace')
        print(output, end='', flush=True)
        assert (proc.returncode == 0) == expect, proc.returncode
        return output

    def install(zip_path, folder=workspace):
        return run(zip_path, '--install', '--workspace', str(folder))

    run(bundle, '--install', '--workspace', str(workspace), expect=False, offline=True)
    assert patch.read_bytes() == original
    install(prior)
    prior_patch = patch.read_bytes()
    assert prior_patch.startswith(original)
    install(bundle)
    upgraded = patch.read_bytes()
    assert upgraded != prior_patch and upgraded.startswith(original)
    assert any(path.read_bytes() == prior_patch for path in profile.glob('*.bak'))
    observed = inventory(profile)
    install(bundle)
    run(bundle, '--check')
    assert inventory(profile) == observed
    run(prior, '--remove', expect=False)
    assert inventory(profile) == observed
    install(prior)
    assert patch.read_bytes() == prior_patch
    install(bundle)
    assert patch.read_bytes() == upgraded

    digest = sha256(bundle.read_bytes()).hexdigest()
    installed = home / 'mcp/banyu-m8' / digest[:16]
    python = installed / '.venv/Scripts/python.exe'
    subprocess.run([python, '-I', '-B', '-X', 'utf8', '-m', 'pip', 'check'],
                   cwd=root, env=enclosing, check=True)
    subprocess.run([python, '-I', '-B', '-X', 'utf8', Path(__file__).resolve(),
                    '--inspect-installed', installed, workspace],
                   cwd=root, env=enclosing, check=True, timeout=60)
    print('SDK examples: seven projects, correct/wrong scope, manifest results', flush=True)
    if args.runtime:
        subprocess.run(['node', str(Path(__file__).resolve().parents[2]
                        / 'tools/mcp-dsh/check_bridge.mjs'), args.runtime, patch, 'copies/baseline'],
                       cwd=root, env=enclosing, check=True, timeout=90)

    moved = extracted / 'examples/moved'
    workspace.rename(moved)
    run(bundle, '--check', expect=False)
    install(bundle, moved)
    run(bundle, '--check', '--workspace', str(moved))
    assert inventory(moved) == before
    run(bundle, '--remove')
    assert patch.read_bytes() == original and installed.is_dir() and workspace.parent.is_dir()
    assert '尚未注册' in run(bundle, '--check', expect=False)

    fixed = original + b'- insert:\r\n  - id: mcp-banyu-m7\r\n    name: hand-written\r\n'
    patch.write_bytes(fixed)
    observed = inventory(profile)
    assert '手工配置' in run(bundle, '--install', '--workspace', str(moved), expect=False)
    assert inventory(profile) == observed
    patch.write_bytes(original)
    install(bundle, moved)
    patch.write_bytes(patch.read_bytes().replace(b'toolCallTimeoutMs: 900000', b'toolCallTimeoutMs: 1'))
    observed = inventory(profile)
    assert '编辑过' in run(bundle, '--remove', expect=False)
    assert inventory(profile) == observed and inventory(moved) == before
    print('Install, retries, upgrade, rollback, path relocation, collisions and removal passed')


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--inspect-installed':
        asyncio.run(inspect_candidate(Path(sys.executable), Path(sys.argv[2]), Path(sys.argv[3])))
        sys.exit()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('dev', type=Path)
    parser.add_argument('--runtime', type=Path, help='external DSH runtime directory for the Cordis bridge check')
    with TemporaryDirectory(prefix='banyu-trial-') as directory:
        exercise(parser.parse_args(), Path(directory).resolve())
