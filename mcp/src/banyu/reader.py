"""Saved-project operations shared by MCP and direct read-only clients."""
from hashlib import sha256
from pathlib import Path

from pydantic_core import to_jsonable_python

from .core.values import canonical_zeros, require
from .easyeda.board import line_info
from .workspace import project as work
from .workspace.session import Workspace
from .references.reader import read_reference
from .workspace.discovery import overview
from .verification.manifest import inspect_manifest
from .verification.reports import inspect_report, project_fingerprint
from .pcb.extract import extract
from .pcb.query import query, trace_regions
from .pcb.placement import project_board
from .pcb.coordination import route_preview
from .pcb.npth import track_screen
from .pcb.comparison import compare_candidates
from .pcb.via_limits import size_screen
from .review.facts import review_facts
from .review.geometry import screen
from .review.progress import Findings, feedback
from .review.artwork import inspect as inspect_artwork
from .review.assembly import assembly_evidence
from .review.thermal import thermal
from .knowledge.review import review, sheet_only
from .references.comparison import compare_parameters
from .verification.track_width import inspect as inspect_tracks
from .pcb.paths import path_evidence, summarize_paths, requested_pair_paths
from .schematic.netlist import pad_names, pin_summary
from .schematic.drawing import drawing_inventory, page_objects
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
        result = overview(self.workspace, intent, self.bound.project)
        if intent == 'new_design' and result['nextAction'] == 'discuss_requirements':
            result['nextTool'] = dict(name='banyu_design_guide', arguments={'stage': 'plan'},
                                      reason='先取审查计划。参数不明用 stage=uncertain；查官方 CLI 操作用 stage=cli，无需已有工程。')
        return result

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
            failure = dict(status='unavailable', workspace=str(self.workspace), message=str(error))
            if str(error) in ('需要一个明确的直线板框', '单板单页工程需要一个 .epcb2 文件，找到 0 个'):
                failure.update(reason='missing_board_outline' if '板框' in str(error) else 'missing_pcb',
                               nextAction='仅审查原理图时，传入工作区相对路径 sheet。PCB 检查需建板框并重新绑定。')
                try:
                    target = work.checked_path(self.workspace / project)
                    folder = target if target.is_dir() else target.parent
                    require(folder.is_relative_to(self.workspace), '工程越界')
                    sheets = [p for p in work.snapshot(folder) if p.lower().endswith('.esch2')]
                    if len(sheets) == 1:
                        sheet = (folder / sheets[0]).relative_to(self.workspace).as_posix()
                        failure['nextTool'] = dict(name='banyu_design_review', arguments=dict(sheet=sheet))
                except (OSError, RuntimeError, ValueError):
                    pass
            return failure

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

    def pcb_context(self, *, include_review=False, path_pairs=None, paths_only=False, placement=None, routes=None,
                    comparison=None, npth_track_mil=None, **filters):
        issue = self.bound.issue()
        if issue:
            return issue
        project, files = self.bound.project, self.bound.plan['files']
        digest = project_fingerprint(files)
        try:
            require(npth_track_mil is None or (comparison is None and not paths_only),
                    'comparison 请在内部传 npth_track_mil；paths_only 不接受孔距')
            if placement is not None or routes is not None or comparison is not None:
                if comparison is not None:
                    require(not filters.keys() - {'region','net','kind','object_id','offset','limit','include_svg'},
                            'comparison 不接收未知字段')
                    require(placement is None and routes is None and filters.get('region') is None,
                            'comparison 单独使用，不混传 placement、routes 或区域')
                require(path_pairs is None and not paths_only and not include_review and not filters.get('include_svg')
                        and not any(filters.get(k) for k in ('region','net','kind','object_id','offset'))
                        and filters.get('limit',100)==100, '预演不能同时过滤、分页、请求图或审查')
            if paths_only:
                require(path_pairs and not include_review and not filters['include_svg']
                        and filters['region'] is None and not any(filters[k] for k in ('net', 'kind', 'object_id', 'offset'))
                        and filters['limit'] == 100, 'paths_only 需要 path_pairs，不能同时过滤、分页、请求审查或 SVG')
            data = extract(project)
            require(data['pcbSha256'] == files[self.bound.plan['pcb']], 'PCB 读取指纹不匹配')
            data['source_sha256'] = digest
            if comparison is not None:
                result = compare_candidates(data, comparison)
                return self.bound.issue() or canonical_zeros(dict(
                    status='partial', pcbSha256=data['pcbSha256'], projectSha256=digest, source_sha256=digest,
                    freshness='saved_files_only', applied=False, fabricationApproved=False, comparison=result))
            if placement is not None or routes is not None:
                original = data
                previews = {}
                if placement is not None:
                    data, previews['placementPreview'] = project_board(data, placement)
                if routes is not None:
                    previews['routePreview'] = route_preview(data, routes, original=original, npth_track_mil=npth_track_mil)
                    if placement is not None:
                        previews['routePreview']['padsAtProjectedPositions'] = True
                else:
                    previews['placementPreview']['npthTrackScreen'] = track_screen(data, npth_track_mil)
                return self.bound.issue() or canonical_zeros(dict(
                    status='available', pcbSha256=data['pcbSha256'], source_sha256=digest,
                    freshness='saved_files_only', applied=False, **previews))
            if paths_only:
                summary = summarize_paths(path_evidence(data, path_pairs, compare_endpoints=False))
                return self.bound.issue() or canonical_zeros(dict(
                    status='available', pcbSha256=data['pcbSha256'], source_sha256=digest,
                    freshness='saved_files_only', applied=False, pathSummary=summary,
                    savedEvidence=data['savedEvidence']))
            result = {key: value for key, value in data.items() if key != 'objects'}
            result.update(query(data, **filters))
            result['viaSizeScreen'] = size_screen(data)
            result['npthTrackScreen'] = track_screen(data, npth_track_mil)
            if (filters.get('object_id') and result['total']==1 and result['objects']
                    and result['objects'][0]['kind']=='trace'
                    and any(o['kind']=='constraint' for o in data['objects'])):
                result['traceRegionEvidence'] = trace_regions(data, result['objects'][0])
            result.update(status='available', savedReport=inspect_report(project, self.workspace, self.bound.plan))
            if path_pairs:
                result['pathEvidence'] = path_evidence(data, path_pairs)
                for pair in result['netMemberships']['differentialPairs']:
                    comparison = requested_pair_paths(pair, result['pathEvidence'])
                    if comparison is not None:
                        pair['requestedPaths'] = comparison
            if include_review:
                result['reviewFacts'] = review_facts(data, result['savedReport'],
                                                    offset=filters['offset'], limit=filters['limit'])
            result.update(source_sha256=digest, freshness='saved_files_only', applied=False)
            return self.bound.issue() or canonical_zeros(result)
        except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, RuntimeError) as error:
            return self.bound.issue() or dict(status='unavailable', applied=False,
                errorType=type(error).__name__, message=str(error)[:240])

    def design_review(self, offset=0, limit=25, reference=None, page=1, start=1, *,
                      sheet=None, delivery=None, chinese_frames=None, usb_role=None, power_case=None, shield_stitching=None,
                      native=None, reference_net=None, signal_nets=None, ldo_scenario=None, decoupling_pairs=None,
                      history=None, silk_limits=None, signal_paths=None, assembly_refs=None):
        unavailable = dict(applied=False, fabricationApproved=False,
                           nextAction='用 banyu_open_project 绑定当前保存版；失败时不得沿用原结果。')
        if sheet is not None:
            try:
                require(all(x is None for x in (delivery, reference, usb_role, power_case, shield_stitching,
                                                 native, reference_net, signal_nets, ldo_scenario, decoupling_pairs,
                                                 history, silk_limits, signal_paths, assembly_refs))
                        and (offset, limit, page, start) == (0, 25, 1, 1), '单页模式仅可附加中文分区偏好')
                report = sheet_only(self.workspace, sheet, chinese_frames)
                return dict(progress=feedback(report), **report)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, RuntimeError) as error:
                return dict(status='unavailable', scope='sheet_only', message=str(error)[:160],
                            applied=False, fabricationApproved=False)
        if issue := self.bound.issue():
            return dict(issue, **unavailable)

        findings = Findings(compare=history is not None and offset == 0)

        def finish(report):
            progress = feedback(report, self.bound, findings, history if offset == 0 else None)
            if issue := self.bound.issue():
                return dict(issue, **unavailable)
            return canonical_zeros(dict(progress=progress, **report))

        def attach_evidence(report, plan, board):
            if assembly_refs is not None:
                report['assemblyEvidence'] = assembly_evidence(plan, board, assembly_refs)
            if ldo_scenario is not None:
                report['thermalScenario'] = thermal(board, ldo_scenario)
            if native is not None:
                report['manufacturingEvidence'] = inspect_artwork(
                    self.workspace, plan, board, native, reference_net, signal_nets, decoupling_pairs, silk_limits, signal_paths)
            elif any(x is not None for x in (reference_net, signal_nets, decoupling_pairs, silk_limits, signal_paths)):
                report['manufacturingEvidence'] = dict(status='unchecked', reason='需提供同版 native 导出，不能使用铺铜轮廓')

        try:
            pages = self.bound.plan.get('sheetIds')
            if pages or any(p.get('layer') == 2 for p in self.bound.inventory['parts'].values()):
                reason = '多页工程' if pages else '双面装配'
                # Preserve useful geometry without opening unsupported reference or operating files.
                requests = dict(reference=reference, delivery=delivery, usb_role=usb_role,
                                power_case=power_case, shield_stitching=shield_stitching,
                                page=page if page != 1 else None, start=start if start != 1 else None)
                skipped = [dict(input=key, status='unchecked', reason=reason + '未支持该专项')
                           for key, value in requests.items() if value is not None]
                names = sorted(pages or [n for n in self.bound.plan['files'] if n.lower().endswith('.esch2')])
                summaries = []
                for name in names:
                    path = (self.bound.project.parent / name).relative_to(self.workspace).as_posix()
                    sheet_result = sheet_only(self.workspace, path, chinese_frames)
                    require(sheet_result['sheetSha256'] == self.bound.plan['files'][name], '图页已改变，请重新绑定')
                    summaries.append(dict(sheet=path, sheetSha256=sheet_result['sheetSha256'],
                                          layoutBlocked=sheet_result['layoutBlocked'],
                                          state=sheet_result['drawing']['state']))
                blocked = any(row['layoutBlocked'] for row in summaries)
                plan, _, board = work.observation_snapshot(self.bound.project, geometry_only=True)
                require(plan['files']==self.bound.plan['files'], '保存版已变化，请重新绑定')
                report = screen(board, offset, limit, sheet_checked=True, observe=findings.add)
                attach_evidence(report, plan, board)
                report['unchecked'] = ['整板知识库、完整制造交付与参数专项', *report['unchecked']]
                if blocked:
                    report['action'] = 'fix_schematic_layout'
                following = None
                if report['nextOffset'] is not None:
                    following = dict(offset=report['nextOffset'], limit=limit, chinese_frames=chinese_frames)
                    requested = dict(native=native, reference_net=reference_net, signal_nets=signal_nets,
                                     signal_paths=signal_paths, silk_limits=silk_limits, assembly_refs=assembly_refs,
                                     decoupling_pairs=decoupling_pairs, ldo_scenario=ldo_scenario)
                    following.update(to_jsonable_python({k:v for k,v in requested.items() if v is not None}))
                if pages:
                    report.update(sheetReviews=summaries, sheetCount=len(summaries))
                    report['unchecked'].append('跨页电气关联；用 sheet 参数逐页获取排版明细')
                else:
                    report.update(sheetReview=sheet_result, sheetSha256=sheet_result['sheetSha256'])
                return finish(dict(report, status='partial', scope='sheet_and_saved_geometry',
                    pcbReview='geometry_only', pcbSha256=board.digest,
                    projectSha256=plan['projectSha256'],
                    uncheckedRequests=skipped, nextArguments=following,
                    layoutBlocked=blocked, message=reason + '仅审图页与保存几何，未做整板知识库与工况专项审查',
                    nextAction='按 nextArguments 续查并核对同版摘要，未查专项另行取证，不可判通过。' if following else
                               '复核图页、几何命中及未查专项，仍需原生复验。'))
            plan, _, board = work.observation_snapshot(self.bound.project)
            require(plan['files'] == self.bound.plan['files'], '保存版已改变，请重新绑定')
            report = screen(board, offset, limit, sheet_checked=True, observe=findings.add)
            sheet, = [name for name in plan['files'] if name.lower().endswith('.esch2')]
            data = work.stable_read(Path(plan['root']) / sheet)
            require(sha256(data).hexdigest() == plan['files'][sheet], '原理图已变化，请重新绑定')
            objects = page_objects(data, plan['sheetId'])
            report['schematicDrawing'] = drawing_inventory(objects)
            report['parameterEvidence'] = dict(status='not_provided', checked=0, sourceAuthenticated=False)
            if reference is not None:
                source = self.read_reference(reference, page, start)
                report['parameterEvidence'] = compare_parameters(board, source, objects, start)
                if report['parameterEvidence']['status'] == 'conflict':
                    report['action'] = 'resolve_parameter_conflict'
                    report['nextAction'] = '先核实冲突行与保存版，未解决前不能声称满足相关要求。'
                elif report['parameterEvidence']['status'] != 'compared':
                    report['nextAction'] = '资料缺失或存在未核实内容，需查阅原文，不得以自报值代替。'
            attach_evidence(report, plan, board)
            knowledge = review(self.workspace, board, objects, data, plan, report['parameterEvidence'],
                               delivery, chinese_frames, usb_role, power_case, shield_stitching)
            report['knowledge'] = knowledge
            drawing = next(row for row in knowledge['checks'] if row['rule']=='07')
            report['layoutBlocked'] = drawing['state']=='不符合'
            report['schematicDrawing'].update(layoutBlocked=report['layoutBlocked'],
                                               issues=drawing['layout']['issues'])
            if any(row['state'] == '不符合' for row in knowledge['checks']) and report['action'] != 'resolve_parameter_conflict':
                report['action'] = 'review_knowledge_findings'
                report['nextAction'] = '逐项处理 knowledge.unresolved，整改后保存并重新绑定。另查几何项。'
                if report['layoutBlocked']:
                    report['action'] = 'fix_schematic_layout'
                    report['nextAction'] = drawing['recheck']
            return finish(dict(report, status='available', projectSha256=plan['projectSha256'],
                               pcbSha256=board.digest))
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, RuntimeError) as error:
            return dict(self.bound.issue() or dict(status='unavailable', message=str(error)[:200]),
                        **unavailable)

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
