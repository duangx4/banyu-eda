"""Shared saved-file identities and numeric conventions."""
from hashlib import sha256
import json
import re

MIL_MM = 0.0254


def require(ok, message):
    if not ok:
        raise ValueError(message)


def project_fingerprint(files):
    """Fingerprint the complete, ordered project file inventory."""
    if not isinstance(files, dict) or not files:
        raise ValueError('工程文件清单无效')
    if any(not isinstance(path, str) or not isinstance(digest, str)
           or not re.fullmatch('[0-9a-f]{64}', digest)
           for path, digest in files.items()):
        raise ValueError('工程文件指纹格式无效')
    payload = json.dumps(files, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return sha256(payload).hexdigest()


def canonical_zeros(value):
    """DSH lossless JSON rejects negative zero, including reflected board coordinates."""
    if isinstance(value, dict):
        return {key: canonical_zeros(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical_zeros(item) for item in value]
    return 0.0 if type(value) is float and value == 0 else value
