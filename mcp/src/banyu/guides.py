"""Runtime Markdown dependencies shared by the server and snapshot check."""
from pathlib import Path

CLI = 'tools/M8-CLI直接操作流程.md'
REVIEW = 'tools/m9-review.md'


def document(name, root=Path(__file__).resolve().parents[2]):
    try:
        text = (root / name).read_text(encoding='utf-8-sig')
        if not text.strip():
            raise ValueError('empty')
        return text
    except (OSError, ValueError) as exc:
        raise ValueError(f'指南不可用：{name} 缺失、为空或编码错误，请重新校验运行快照。') from exc
