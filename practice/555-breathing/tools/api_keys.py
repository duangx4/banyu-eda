"""Manage gateway API keys in the current user's Windows Credential Manager."""
import argparse
import ctypes
from ctypes import wintypes
import getpass
import hashlib
import os
import sys
from urllib.parse import urlsplit, urlunsplit

KEY_ENV = "BANYU_MODEL_API_KEY"
PREFIX = "Banyu/API/"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
MAX_BLOB_BYTES = 2560


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


CredentialPointer = ctypes.POINTER(Credential)


def normalize_api_url(base_url):
    if any(ord(char) <= 32 or ord(char) == 127 or char in "\\?#" for char in base_url):
        raise ValueError("请输入完整的 HTTPS API 地址")
    url = urlsplit(base_url)
    if url.scheme != "https" or not url.hostname or url.username is not None:
        raise ValueError("请输入不含登录信息的 HTTPS API 地址")
    hostname = url.hostname
    host = f"[{hostname}]" if ":" in hostname else hostname.encode("idna").decode("ascii")
    port = url.port
    authority = host if port in (None, 443) else f"{host}:{port}"
    return urlunsplit(("https", authority, url.path.rstrip("/"), "", ""))


def credential_target(base_url, *, profile=None):
    url = normalize_api_url(base_url)
    if profile not in (None, "gpt"):
        raise ValueError("未知的凭据配置")
    # Windows compares target names without regard to case. API paths can be case-sensitive.
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    # Keep the original target intact for the default account and older clients.
    scope = f"{profile}/" if profile else ""
    return f"{PREFIX}{scope}{url}#{digest}"


def windows_credentials():
    if os.name != "nt":
        raise RuntimeError(f"本机凭据管理需要 Windows，其他系统可使用 {KEY_ENV}")
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredWriteW.argtypes = [CredentialPointer, wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                             ctypes.POINTER(CredentialPointer)]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    return api


def read_key(base_url, *, profile=None):
    target = credential_target(base_url, profile=profile)
    api = windows_credentials()
    pointer = CredentialPointer()
    if not api.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
        error = ctypes.get_last_error()
        if error == ERROR_NOT_FOUND:
            return None
        raise ctypes.WinError(error)
    try:
        stored = pointer.contents
        return ctypes.string_at(stored.CredentialBlob, stored.CredentialBlobSize).decode("ascii")
    finally:
        api.CredFree(pointer)


def save_key(base_url, key, *, profile=None):
    target = credential_target(base_url, profile=profile)
    if not key or len(key) > MAX_BLOB_BYTES or any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("API 密钥须为非空 ASCII 字符串，且不能含空白")
    data = key.encode("ascii")
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    credential = Credential(Type=CRED_TYPE_GENERIC, TargetName=target,
                            CredentialBlobSize=len(data), CredentialBlob=buffer,
                            Persist=CRED_PERSIST_LOCAL_MACHINE, UserName="Banyu")
    if not windows_credentials().CredWriteW(ctypes.byref(credential), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def delete_key(base_url, *, profile=None):
    target = credential_target(base_url, profile=profile)
    if windows_credentials().CredDeleteW(target, CRED_TYPE_GENERIC, 0):
        return True
    error = ctypes.get_last_error()
    if error == ERROR_NOT_FOUND:
        return False
    raise ctypes.WinError(error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [("set", "保存或更新密钥"), ("status", "查看本机是否已保存"),
                            ("delete", "删除本机记录")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("base_url", metavar="API_URL")
        command.add_argument("--profile", choices=("gpt",), help="使用独立的 GPT 凭据")
        if name == "set":
            command.add_argument("--from-env", action="store_true", help=f"读取 {KEY_ENV}")
    args = parser.parse_args()
    try:
        base_url = normalize_api_url(args.base_url)
        label = f"{base_url} [{args.profile}]" if args.profile else base_url
        if args.command == "set":
            if args.from_env:
                if args.profile:
                    raise ValueError("GPT 配置需单独输入密钥，不能导入默认环境变量")
                key = os.environ.get(KEY_ENV, "")
                if not key:
                    raise ValueError(f"未设置 {KEY_ENV}")
            else:
                if not sys.stdin.isatty():
                    raise ValueError("请在交互式终端输入密钥，或使用 --from-env")
                key = getpass.getpass("API 密钥（输入不回显）：")
            save_key(base_url, key, profile=args.profile)
            print(f"已保存 {label}")
        elif args.command == "status":
            exists = read_key(base_url, profile=args.profile) is not None
            print(f"{'已保存' if exists else '未保存'} {label}")
            return 0 if exists else 1
        else:
            removed = delete_key(base_url, profile=args.profile)
            print(f"{'已删除' if removed else '未保存'} {label}")
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
