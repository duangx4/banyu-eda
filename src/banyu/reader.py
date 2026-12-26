"""Saved-project operations shared by MCP and direct read-only clients."""
from hashlib import sha256
from pathlib import Path

from .core.values import canonical_zeros, require
from .easyeda.board import line_info
from .workspace import project as work
from .workspace.session import Workspace
from .references.reader import read_reference
from .workspace.discovery import overview
from .verification.manifest import inspect_manifest
from .verification.reports import inspect_report, project_fingerprint
from .pcb.extract import extract
from .pcb.query import query
from .review.facts import review_facts
from .verification.track_width import inspect as inspect_tracks
from .pcb.paths import path_evidence, summarize_paths
from .schematic.netlist import pad_names, pin_summary
from .review.changes import compare_copy


class Reader:
    def __init__(self, root, *, bind=False):
        self.runs = Path(__file__).resolve().parents[2] / 'native-replay'
        self.bound = Workspace(root, self.legacy_reader)
        self.workspace = self.bound.root
        if bind:
            self.bound.bind(self.workspace)

    def legacy_reader(self, project):
        # Never load the editor stack for ordinary folders or out-of-scope sidecars.
        if project.is_relative_to(self.runs):
            relative = project.relative_to(self.runs)
            if (relative.parts and relative.parts[0].lower().startswith('desk-work-')
                    and (self.runs / relative.parts[0]).is_relative_to(self.workspace)):
                from . import legacy as desk_workspace
                session = desk_workspace.project_session(project)
                if session:
                    return session, desk_workspace.read_session(session)
        return None

    def list_projects(self, intent):
        return overview(self.workspace, intent, self.bound.project)

    def read_reference(self, path, page, start):
        try:
            return read_reference(self.workspace, path, page, start)
        except Exception as error:
            return dict(status='unavailable', errorType=type(error).__name__,
                        message=str(error)[:200] if type(error) is ValueError else '资料无法读取，请核对格式、页码和本机解析支持。')

    def open_project(self, project):
        try:
            return self.bound.bind(project)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            return dict(status='unavailable', workspace=str(self.workspace), message=str(error))

    def project_status(self):
        if self.bound.project is None:
            return dict(status='unbound', workspace=str(self.workspace),
                        message='先用 banyu_list_projects 了解工作区和需求。仅在需要已有工程时调用 banyu_open_project。')
        try:
            current, _ = work.observation_inventory(self.bound.project)
            report = inspect_report(self.bound.project, self.workspace, current)
            issue = self.bound.issue()
            if issue and issue['status'] == 'unavailable':
                return issue
            same = current['files'] == self.bound.plan['files'] and not issue
            if not same:
                self.bound.invalid = 'stale'
            return dict(status='available' if same else 'stale', project=str(self.bound.project),
                        pcbSha256=current['files'][current['pcb']], boundPcbSha256=self.bound.snapshot['pcbSha256'],
                        filesUnchanged=same, excludedPanelCount=current.get('excludedPanelCount', 0), reportStatus=report['status'], projectSha256=project_fingerprint(current['files']),
                        reportMessage=report.get('message', '调用 banyu_inspect_verification 查看结果和指纹。'))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            self.bound.invalid = 'unavailable'
            return dict(status='unavailable', project=str(self.bound.project), message=str(error))

    def need_bound(self):
        require(self.bound.project is not None, '请先用 banyu_open_project 绑定工程')

    def pcb_context(self, *, include_review=False, path_pairs=None, paths_only=False, **filters):
        issue = self.bound.issue()
        if issue:
            return issue
        project, files = self.bound.project, self.bound.plan['files']
        digest = project_fingerprint(files)
        try:
            if paths_only:
                require(path_pairs and not include_review and not filters['include_svg']
                        and filters['region'] is None and not any(filters[k] for k in ('net', 'kind', 'object_id', 'offset'))
                        and filters['limit'] == 100, 'paths_only 需要 path_pairs，不能同时过滤、分页、请求审查或 SVG')
            data = extract(project)
            require(data['pcbSha256'] == files[self.bound.plan['pcb']], 'PCB 读取指纹不匹配')
            data['source_sha256'] = digest
            if paths_only:
                summary = summarize_paths(path_evidence(data, path_pairs, compare_endpoints=False))
                return self.bound.issue() or canonical_zeros(dict(
                    status='available', pcbSha256=data['pcbSha256'], source_sha256=digest,
                    freshness='saved_files_only', applied=False, pathSummary=summary,
                    savedEvidence=data['savedEvidence']))
            result = {key: value for key, value in data.items() if key != 'objects'}
            result.update(query(data, **filters))
            result.update(status='available', savedReport=inspect_report(project, self.workspace, self.bound.plan))
            if path_pairs:
                result['pathEvidence'] = path_evidence(data, path_pairs)
            if include_review:
                result['reviewFacts'] = review_facts(data, result['savedReport'],
                                                    offset=filters['offset'], limit=filters['limit'])
            result.update(source_sha256=digest, freshness='saved_files_only', applied=False)
            return self.bound.issue() or canonical_zeros(result)
        except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, RuntimeError) as error:
            return self.bound.issue() or dict(status='unavailable', applied=False,
                errorType=type(error).__name__, message=str(error)[:240])

    def project_overview(self, offset, limit):
        status = self.project_status()
        if status['status'] != 'available':
            return status
        if offset < 0 or not 1 <= limit <= 60:
            return dict(status='unavailable', message='offset 应非负，limit 为 1 至 60')
        inv = self.bound.inventory
        refs = sorted(inv['parts'])
        pads = [pad for part in inv['parts'].values() for pad in part['pads']]
        nets = sorted({pad['net'] for pad in pads if pad['net']})
        rows = [dict(ref=ref, **{k:inv['parts'][ref][k] for k in ('footprint','xMm','yMm','angle','locked')})
                for ref in refs[offset:offset+limit]]
        if issue := self.bound.issue():
            return issue
        return dict(status, components=len(refs), boardBoundsMm=inv['boardBoundsMm'], pads=len(pads),
                    netCount=len(nets), nets=nets[:100], netsTruncated=len(nets)>100, parts=rows,
                    nextOffset=offset+limit if offset+limit < len(refs) else None)

    def inspect_verification(self, track_baseline, track_report, approved_min_mil, manifest=None):
        project = self.bound.project
        if project is None:
            return dict(status='unbound')
        track = any(v is not None for v in (track_baseline, track_report, approved_min_mil))
        if manifest is not None:
            if track:
                return dict(status='unknown', reason='choose_manifest_or_track', applied=False,
                            fabricationApproved=False)
            if issue := self.bound.issue():
                return issue
            review = inspect_manifest(self.bound, manifest)
            return self.bound.issue() or canonical_zeros(review)
        if track:
            if not track_baseline:
                return dict(status='unknown', reason='baseline_required', applied=False)
            issue = self.bound.issue()
            if issue:
                return issue
            review = inspect_tracks(self.workspace, project.parent, track_baseline, track_report, approved_min_mil)
            return self.bound.issue() or canonical_zeros(review)
        try:
            if issue := self.bound.issue():
                return issue
            review = inspect_report(project, self.workspace, self.bound.plan)
            return self.bound.issue() or review
        except (OSError, ValueError, KeyError, TypeError):
            return dict(status='unavailable', message='请重新核对工程完整性。')

    def trace(self, identifier):
        if self.bound.project is None:
            return dict(status='unbound')
        try:
            if issue := self.bound.issue(trace=True):
                return issue
            data = work.stable_read(self.bound.project.parent / self.bound.plan['pcb'])
            if sha256(data).hexdigest() != self.bound.snapshot['pcbSha256']:
                return dict(status='stale', message='PCB 已变化，请重新绑定。')
            info = line_info(work.read_observation(data), identifier, allow_inner=True)
            return self.bound.issue(trace=True) or canonical_zeros(dict(status='available', **self.bound.snapshot, **info))
        except (OSError, ValueError, KeyError, TypeError, OverflowError, IndexError) as error:
            return self.bound.issue() or dict(status='unavailable', message=str(error)[:300])

    def pin(self, ref, pin):
        if issue := self.bound.issue():
            return dict(issue, matched=False, nets=[], peers=[])
        ref, pin = ref.strip(), pin.strip().upper()
        if ref not in self.bound.inventory['parts']:
            ref = ref.upper()
        result = pin_summary(self.bound.parts, ref, pin)
        if result is None:
            result = dict(ref=ref, pin=pin, nets=[], peers=[], peerCount=0, message='未匹配到带网络的焊盘')
        if issue := self.bound.issue():
            return dict(issue, matched=False, nets=[], peers=[])
        return dict(self.bound.snapshot,matched=bool(result['nets']),**result)

    def net(self, net):
        if issue := self.bound.issue():
            return dict(issue, matched=False, pads=[])
        net = net.strip()
        pads = pad_names(self.bound.parts,{net}) if net else []
        if issue := self.bound.issue():
            return dict(issue, matched=False, pads=[])
        return dict(self.bound.snapshot,net=net,matched=bool(pads),pads=pads[:12],padCount=len(pads),truncated=len(pads)>12)

    def changes(self, baseline):
        self.need_bound()
        if baseline is not None:
            return compare_copy(self.bound, baseline)
        copy, session = self.bound.copy, self.bound.session
        if not session:
            return dict(status='unavailable', message='当前绑定的是普通工程，不是 BoardKit 编辑副本。')
        if issue := self.bound.issue():
            return dict(issue, pauseHandoff=True, fabricationApproved=False)
        from . import legacy
        from .legacy import inspect_boards
        try:
            latest = legacy.read_session(session)
            if (latest.base, latest.current, latest.created, latest.outside, latest.receipt) != (
                    copy.base, copy.current, copy.created, copy.outside, copy.receipt):
                return dict(status='stale', pauseHandoff=True, fabricationApproved=False)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return dict(status='unverified', pauseHandoff=True, fabricationApproved=False)
        current = inspect_boards([legacy.read_board(copy.base), legacy.read_board(copy.current)])
        saved = copy.save_review() or {}
        if issue := self.bound.issue():
            return dict(issue, pauseHandoff=True, fabricationApproved=False)
        nets, refs = saved.get('conflicts', []), saved.get('partConflicts', [])
        return dict(basePcbSha256=current['sha256'][0], pcbSha256=current['sha256'][1],
                    scope=current['scope'], changedNets=dict(count=len(current['protected']), names=current['protected'][:12]),
                    changedParts=dict(count=len(current['protectedParts']), names=current['protectedParts'][:12]),
                    otherFilesChanged=len(copy.outside),
                    saveConflictNets=dict(count=len(nets), names=nets[:12]),
                    saveConflictParts=dict(count=len(refs), names=refs[:12]),
                    pauseHandoff=bool(copy.outside or nets or refs), fabricationApproved=False)

    def ticket(self, ticket):
        self.need_bound()
        copy, session = self.bound.copy, self.bound.session
        if not session or not self.runs.resolve().is_relative_to(self.workspace):
            return dict(status='unverified', pauseHandoff=True, fabricationApproved=False,
                        message='当前绑定的是普通工程，没有对应的编辑副本交接单。')
        if issue := self.bound.issue():
            return dict(issue, pauseHandoff=True, fabricationApproved=False)
        bound_hashes = [sha256(copy.base).hexdigest(), self.bound.snapshot['pcbSha256']]
        try:
            from .legacy import verify
            result = verify(ticket,bound_session=session,bound_hashes=bound_hashes)
        except (OSError,ValueError,KeyError,TypeError,IndexError):
            return dict(status='unverified',pauseHandoff=True,fabricationApproved=False,
                        message='无法核验本副本的交接单。请核对副本和单号，保存后重新生成交接单并重连。')
        if issue := self.bound.issue():
            return dict(issue, pauseHandoff=True, fabricationApproved=False)
        hashes = result['sha256']
        summary = lambda names: dict(count=len(names), names=names[:12])
        return dict(status=result['status'],scope=result['scope'],synthetic=result['synthetic'],
                    basePcbSha256=hashes[0],pcbSha256=hashes[1],
                    candidatePcbSha256=hashes[2] if len(hashes)==3 else None,
                    protectedNets=summary(result['protected']),protectedParts=summary(result['protectedParts']),
                    candidateChangedNets=summary(result['changed']),candidateChangedParts=summary(result['changedParts']),
                    conflictNets=summary(result['conflicts']),conflictParts=summary(result['partConflicts']),
                    revertedNets=summary(result['reverted']),revertedParts=summary(result['revertedParts']),
                    pauseHandoff=result['status']=='conflict' or result['synthetic'],fabricationApproved=False)
