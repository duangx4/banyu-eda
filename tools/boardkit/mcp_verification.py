"""Compatibility exports and the legacy report writer. No writes in the reader."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.banyu.core.values import project_fingerprint
from src.banyu.verification.reports import (
    DRC_GROUPS, EVIDENCE, REPAIR_EVIDENCE, _load, _summary, inspect_report, required_evidence,
)


def stamp_report_fingerprints(path, current):
    """Bind a just-produced native report to the exact saved project snapshot."""
    if path.resolve() != path or not path.is_file():
        raise ValueError('当前副本缺少原生验证报告')
    report = _load(path)
    files = current.get('files')
    pcb = current.get('pcb')
    if not isinstance(pcb, str) or not isinstance(files, dict) or pcb not in files:
        raise ValueError('当前工程清单缺少 PCB 指纹')
    if 'projectSha256' in report or 'pcbSha256' in report:
        raise ValueError('不能覆盖已绑定工程的验证报告')
    report['projectSha256'] = project_fingerprint(files)
    report['pcbSha256'] = files[pcb]
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as stream:
        temporary = Path(stream.name)
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    temporary.replace(path)
    return report
