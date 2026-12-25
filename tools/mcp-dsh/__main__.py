"""直接用 Python 3.12 运行本 ZIP。默认只显示帮助，不修改 Harness。"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

FLAGS = ['-I', '-B', '-X', 'utf8']


def run(*command, timeout):
    subprocess.run(command, check=True, timeout=timeout)


def unpack(archive, dest):
    with ZipFile(archive) as bundle:
        for member in bundle.namelist():
            if (member != 'tools/M8-CLI直接操作流程.md' and not re.fullmatch(r'[A-Za-z0-9_./-]+', member)) or set(member.split('/')) & {'', '.', '..'}:
                raise ValueError(f'Invalid ZIP member: {member}')
            target = dest / member
            if not target.resolve().is_relative_to(dest):
                raise ValueError('Invalid extraction path')
            raw = bundle.read(member)
            if target.exists():
                if not target.is_file() or target.read_bytes() != raw:
                    raise ValueError(f'已安装文件发生变化，未覆盖 {target}')
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as output:
                    output.write(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--install', action='store_true', help='安装、只读自检，再注册到所选 profile')
    action.add_argument('--check', action='store_true', help='核验注册内容并只读自检')
    action.add_argument('--remove', action='store_true', help='仅移除本包维护的注册段，保留安装文件')
    parser.add_argument('--profile', choices=['desktop', 'web', 'headless'], default='desktop')
    parser.add_argument('--workspace', type=Path, help='板语工作目录，安装时默认取 ZIP 所在目录')
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32 or sys.platform != 'win32':
        parser.error('请在 Windows 上用 64 位 Python 3.12 运行 ZIP')
    archive = Path(sys.argv[0]).resolve()
    if not archive.is_file() or archive.suffix.lower() != '.zip':
        parser.error('请直接用 Python 运行原始 ZIP，无需手动解压')
    home = Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh').expanduser().resolve()
    profile = home / 'profiles' / args.profile
    if not profile.is_dir():
        parser.error(f'找不到 {profile}，请先启动一次目标 Harness，并核对 DSH_HOME')
    workspace = (args.workspace or archive.parent).resolve()
    if args.install and not workspace.is_dir():
        parser.error('指定的工作目录不存在')
    fingerprint = sha256(archive.read_bytes()).hexdigest()
    base = home / 'mcp' / 'banyu-m8' / fingerprint[:16]
    if base.resolve() != base or profile.resolve() != profile:
        parser.error('安装或配置目录为链接，请核实实际目录')
    python = base / '.venv' / 'Scripts' / 'python.exe'
    ready = base / '.ready'
    if args.install:
        base.mkdir(parents=True, exist_ok=True)
        unpack(archive, base)
        if not ready.exists() or not python.is_file():
            print('正在创建板语独立环境并安装依赖。首次需要访问 Python 包索引。', flush=True)
            run(sys.executable, *FLAGS, '-m', 'venv', str(base / '.venv'), timeout=180)
            run(python, *FLAGS, '-m', 'pip', 'install', '--disable-pip-version-check',
                '--only-binary=:all:', '--no-input', '-q', '-r',
                base / 'requirements-dsh.txt', timeout=900)
            run(python, *FLAGS, '-m', 'pip', 'check', timeout=90)
            ready.write_text(fingerprint, encoding='ascii')
    if not ready.is_file() or ready.read_text(encoding='ascii') != fingerprint or not python.is_file():
        parser.error('此版本还没有安装成功，请先用 --install')
    operation = 'install' if args.install else 'remove' if args.remove else 'check'
    run(python, *FLAGS, base / 'configure.py', operation, profile,
        str(workspace) if args.workspace or args.install else '', timeout=120)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
    except subprocess.CalledProcessError as exc:
        sys.exit(f'步骤失败，退出码 {exc.returncode}。请检查上方错误。')
