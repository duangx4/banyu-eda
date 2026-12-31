"""One explicit binding per service, never a process-global active project."""
from pathlib import Path

from ..core.values import project_fingerprint, require
from .project import checked_path, observation_inventory, project_in_folder, snapshot


class Workspace:
    def __init__(self, root, legacy_reader=None):
        self.root = checked_path(root)
        require(self.root.is_dir(), '工作目录不存在或无法访问')
        self.legacy_reader = legacy_reader
        self.clear()

    def clear(self):
        self.project = self.session = self.copy = self.plan = None
        self.inventory = self.parts = self.snapshot = self.invalid = None
        self.pcb_changed = False

    def bind(self, location):
        self.clear()
        target = self.root / Path(location)
        require(target.resolve().is_relative_to(self.root), '工程必须位于本服务绑定的工作目录内。')
        target = checked_path(target)
        project = project_in_folder(target) if target.is_dir() else target
        require(project.suffix.lower() == '.eprj3' and project.is_file(), '需要 .eprj3 目录工程')
        legacy = self.legacy_reader(project) if self.legacy_reader else None
        if legacy:
            session, copy = legacy
            require(project == copy.project, '副本目录和接手记录不一致')
        else:
            session, copy = None, None
        plan, inventory = observation_inventory(project)
        if copy is not None:
            require(copy.plan['files'] == plan['files'], '读取接手记录期间工程已变化')
        pcb_hash = plan['files'][plan['pcb']]
        parts = [dict(ref=ref, pads=part['pads']) for ref, part in inventory['parts'].items()]
        result = dict(status='bound', project=str(project), pcbSha256=pcb_hash,
                      projectSha256=project_fingerprint(plan['files']),
                      boardBoundsMm=inventory['boardBoundsMm'], parts=len(parts))
        if 'sheetIds' in plan:
            result.update(sheetCount=len(plan['sheetIds']), scope='pcb_and_individual_sheets',
                          defaultSheetUnresolved=plan['defaultSheetUnresolved'],
                          sheets=[(project.parent / name).relative_to(self.root).as_posix()
                                  for name in plan['sheetIds']])
        self.project, self.session, self.copy = project, session, copy
        self.plan, self.inventory, self.parts = plan, inventory, parts
        self.snapshot = dict(pcbSha256=pcb_hash, basis='已保存的 PCB 网表，不代表实物导通或 DRC 通过')
        return result

    def issue(self, *, trace=False):
        if self.project is None:
            return dict(status='unbound', message='请先绑定工程')
        if self.invalid is None:
            try:
                files = snapshot(self.project.parent)
                if files != self.plan['files']:
                    self.invalid = 'stale'
                    self.pcb_changed = files.get(self.plan['pcb']) != self.snapshot['pcbSha256']
            except (OSError, RuntimeError, ValueError):
                self.invalid = 'unavailable'
        if self.invalid == 'unavailable':
            return dict(status='unavailable', message='原工程已移走或无法安全读取。')
        if self.invalid:
            message = ('PCB 已变化，请重新绑定。' if trace and self.pcb_changed
                       else '保存版已改变，请重新绑定并确认版本。')
            return dict(status='stale', message=message)
        return None
