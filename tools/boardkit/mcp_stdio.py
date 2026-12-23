'''BoardKit MCP for explicitly bound projects and isolated native rechecks.'''
import argparse
import re
import sys
from hashlib import sha256
from . import native
from .mcp_repairs import line_info
from .mcp_native import CopyFailed, run_copy
from .mcp_route import plan_route
from .mcp_verification import inspect_report, project_fingerprint
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import desk_workspace as work
from .design import require
from .desk_ticket import verify
from .handoff import inspect_boards
from .netlist import pad_names, pin_summary


def main(argv):
    parser = argparse.ArgumentParser(prog='banyu mcp', description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--project', type=Path, help='包含一个 .eprj3 的工程目录')
    group.add_argument('--workspace', type=Path, help='只在此目录内发现和绑定工程')
    args = parser.parse_args(argv)
    workspace = (args.workspace or args.project).absolute().resolve()
    if not workspace.is_dir():
        parser.error('工作目录不存在或无法访问')
    bound = {'project': None, 'session': None, 'copy': None, 'plan': None,
             'inventory': None, 'parts': None, 'snapshot': None}

    # A single-project scope cannot read sidecars above the selected directory.
    def bind(project):
        project = Path(project).absolute()
        require(project.resolve().is_relative_to(workspace), '工程必须位于本服务绑定的工作目录内')
        require(project.resolve() == project, '工程路径不能经过链接或快捷方式')
        session = work.project_session(project)
        if session and (native.RUNS/session).is_relative_to(workspace):
            copy = work.read_session(session)
            require(project == copy.project, '副本目录和接手记录不一致')
            plan, inventory = copy.plan, copy.inventory
        else:
            session, copy = None, None
            plan, inventory = work.project_inventory(project)
        bound.update(project=project, session=session, copy=copy, plan=plan,
                     inventory=inventory,
                     parts=[dict(ref=ref, pads=part['pads']) for ref, part in inventory['parts'].items()],
                     snapshot=dict(pcbSha256=plan['files'][plan['pcb']],
                                   basis='已保存的 PCB 网表，不代表实物导通或 DRC 通过'))
        return dict(status='bound', project=str(project), pcbSha256=bound['snapshot']['pcbSha256'],
                    projectSha256=project_fingerprint(plan['files']), boardBoundsMm=inventory['boardBoundsMm'],
                    parts=len(inventory['parts']))

    if args.project:
        try:
            bind(work.project_in_folder(args.project))
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f'无法读取已保存的工程：{error}')

    server = FastMCP('Banyu', log_level='WARNING')
    readonly = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    write_board = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=readonly)
    def banyu_list_projects() -> dict[str, object]:
        '''递归列出绑定工作目录内的 .eprj3 工程候选，不读取工作目录以外的路径。'''
        found = []
        import os
        for folder, children, files in os.walk(workspace, followlinks=False):
            root = Path(folder)
            children[:] = [name for name in children if not (root/name).is_symlink()
                           and not (root/name).is_junction()]
            for name in files:
                if not name.lower().endswith('.eprj3'):
                    continue
                path = root / name
                try:
                    if path.is_file() and path.resolve() == path and path.is_relative_to(workspace):
                        found.append(path)
                except OSError:
                    continue
        found.sort(key=lambda path: str(path).casefold())
        return dict(workspace=str(workspace), count=len(found),
                    message='' if found else '在指定工作目录内未发现 .eprj3 目录工程。', projects=[
            dict(project=str(path), relativePath=path.relative_to(workspace).as_posix(),
                 kind='boardkit' if any(part.lower().startswith('boardkit-') for part in path.parts) else 'eprj3')
            for path in found])

    @server.tool(annotations=readonly)
    def banyu_open_project(project: str) -> dict[str, object]:
        '''校验并绑定工作目录内一个明确指定的 .eprj3 文件。此操作只改变本次 MCP 会话绑定。'''
        try:
            target = Path(project)
            if not target.is_absolute():
                target = workspace / target
            if not target.resolve().is_relative_to(workspace):
                return dict(status='unavailable', workspace=str(workspace),
                            message='工程必须位于本服务绑定的工作目录内。')
            require(target.resolve() == target, '工程路径不能经过链接、快捷方式或上级目录')
            if target.is_file() and target.suffix.lower() == '.eprj3':
                selected = target
            else:
                selected = work.project_in_folder(target)
            return bind(selected)
        except (OSError, ValueError, KeyError, TypeError) as error:
            return dict(status='unavailable', workspace=str(workspace), message=str(error))

    @server.tool(annotations=readonly)
    def banyu_project_status() -> dict[str, object]:
        '''报告当前绑定工程的文件完整性和 PCB 指纹；未绑定时返回 unbound。'''
        if bound['project'] is None:
            return dict(status='unbound', workspace=str(workspace), message='先调用 banyu_list_projects，再用 banyu_open_project 绑定工程。')
        try:
            current, _ = work.project_inventory(bound['project'])
            same = current['files'] == bound['plan']['files']
            report = inspect_report(bound['project'], workspace, current)
            return dict(status='available' if same else 'stale', project=str(bound['project']),
                        pcbSha256=current['files'][current['pcb']], boundPcbSha256=bound['snapshot']['pcbSha256'],
                        filesUnchanged=same, reportStatus=report['status'], projectSha256=project_fingerprint(current['files']),
                        reportMessage=report.get('message', '调用 banyu_inspect_verification 查看结果和指纹。'))
        except (OSError, ValueError, KeyError, TypeError) as error:
            return dict(status='unavailable', project=str(bound['project']), message=str(error))

    def need_bound():
        require(bound['project'] is not None, '请先用 banyu_open_project 绑定工程')

    @server.tool(annotations=readonly)
    def banyu_inspect_verification() -> dict[str, object]:
        '''读取绑定工程相邻的 verify.json 摘要和最多 12 条错误，不运行 EDA 或修改文件。'''
        project = bound['project']
        if project is None:
            return dict(status='unbound')
        try:
            current, _ = work.project_inventory(project)
            return inspect_report(project, workspace, current)
        except (OSError, ValueError, KeyError, TypeError):
            return dict(status='unavailable', message='请重新核对工程完整性。')

    @server.tool(annotations=readonly)
    def banyu_trace(identifier: str) -> dict[str, object]:
        '''按 DRC 中的 Track ID 查询绑定 PCB 上的原线段，返回网络、层、起止点、线宽（mm）及锁定状态。'''
        if bound['project'] is None:
            return dict(status='unbound')
        try:
            data = work.stable_read(bound['project'].parent / bound['plan']['pcb'])
            if sha256(data).hexdigest() != bound['snapshot']['pcbSha256']:
                return dict(status='stale', message='PCB 已变化，请重新绑定。')
            return dict(status='available', **bound['snapshot'], **line_info(work.read_board(data), identifier))
        except (OSError, ValueError, KeyError, TypeError, OverflowError, IndexError) as error:
            return dict(status='unavailable', message=str(error)[:300])

    @server.tool(annotations=readonly)
    def banyu_plan_route(net: str, start: list[float], end: list[float],
                         widthMm: float) -> dict[str, object]:
        '''在绑定 PCB 的局部障碍图上提出保守同层线段建议。只读，不能拆线、换层、打孔或放宽规则。'''
        if bound['project'] is None:
            return dict(status='unbound', fabricationApproved=False)
        try:
            raw = work.stable_read(bound['project'].parent / bound['plan']['pcb'])
            if sha256(raw).hexdigest() != bound['snapshot']['pcbSha256']:
                return dict(status='stale', fabricationApproved=False, message='PCB 已变化，请重新绑定。')
            return plan_route(work.read_board(raw), net, start, end, widthMm)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, IndexError) as error:
            return dict(status='unavailable', fabricationApproved=False, message=str(error)[:300])

    def run_bound(source_run=None, repairs=None):
        project, plan = bound['project'], bound['plan']
        if project is None:
            return dict(status='unbound', fabricationApproved=False)
        folder, log = None, {}
        try:
            require(args.workspace is not None, '单工程模式只读，请用 --workspace 指定工程的上级目录。')
            if source_run is not None:
                require(workspace == native.RUNS.resolve(), '接续工具只在固定 native-replay 工作区启用')
                require(re.fullmatch(r'boardkit-[a-z0-9_-]{4,64}', source_run) is not None,
                        'source_run 必须是 boardkit-* 任务目录名')
                require(project == workspace/source_run/'BanyuDesign'/'BanyuDesign.eprj3',
                        '请先绑定该失败任务内的 BanyuDesign 工程')
                # Keep the MCP copy/repair path self-contained. The separate
                # native.py editing flow has additional design-stage behavior
                # and may not be present in a minimal MCP release checkout.
                folder, log = run_copy(project, workspace, repairs=repairs,
                                       expected_files=plan['files'])
            else:
                folder, log = run_copy(project, workspace, expected_files=plan['files'])
            new_project = folder / project.parent.name / project.name
            copied, _ = work.project_inventory(new_project)
            report = inspect_report(new_project, workspace, copied)
            require(work.snapshot(project.parent) == plan['files'], '操作期间源工程发生变化，请停止并检查')
            status = report['status']
            if status == 'passed' and log.get('passed') is not True:
                status = 'unverified'
            result = dict(status=status, project=str(new_project), runPath=str(folder/'run.json'),
                          sourceUnchanged=True, sourceProjectSha256=log['sourceProjectSha256'],
                          geometry=log['geometry'], rounds=log['rounds'], verification=report,
                          bindingUnchanged=True, fabricationApproved=False)
            if source_run is not None:
                result.update(sourceRun=source_run, resumedFrom=log['resumedFrom'], repair=log['repair'])
            return result
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RuntimeError) as error:
            if isinstance(error, CopyFailed):
                folder, log = error.folder, error.log
            try:
                unchanged = work.snapshot(project.parent) == plan['files']
            except (OSError, ValueError, TypeError):
                unchanged = False
            result = dict(status='failed' if folder else 'unavailable', sourceUnchanged=unchanged,
                          message=str(error)[:300], fabricationApproved=False)
            if folder:
                result.update(attemptedCopy=str(folder), failureStage=log.get('current'),
                              stagesCompleted=log.get('stages', []), errorType=log.get('errorType'),
                              runPath=str(folder/'run.json'))
            return result

    @server.tool(annotations=write_board)
    def banyu_resume_failed_board(source_run: str, repairs: dict[str, object]) -> dict[str, object]:
        '''绑定 native-replay 失败任务后仅在新副本修复，保存重开并复验。source_run 为 boardkit-* 名。
        repairs 支持 lines=[[net,layer,x1,y1,x2,y2,width]]、vias=[[net,x,y]]、drill、via，单位 mm。
        可选 replaceLine={id,net,layer,points:[[x,y],...]} 仅替换一条未锁定直线，保留网络、层、原宽和两端。
        新线与过孔合计 1 至 24 条。层 1 顶面、2 底面。源绑定不变，复查新工程需用返回的 project 重新绑定。'''
        return run_bound(source_run, repairs)

    @server.tool(annotations=write_board)
    def banyu_verify_board() -> dict[str, object]:
        '''在 --workspace 内创建独立复验副本，两轮 ERC/严格 DRC、保存重开、BOM、网表和逐焊盘比对。源绑定不变。'''
        return run_bound()

    @server.tool(annotations=readonly)
    def banyu_pin(ref: str, pin: str) -> dict[str, object]:
        '''按位号和脚号查启动时已保存的 PCB 网表。最多列出 10 个同网焊盘，保存新版后请重连。'''
        need_bound()
        ref, pin = ref.strip(), pin.strip().upper()
        if ref not in bound['inventory']['parts']:
            ref = ref.upper()
        result = pin_summary(bound['parts'], ref, pin)
        if result is None:
            result = dict(ref=ref, pin=pin, nets=[], peers=[], peerCount=0, message='未匹配到带网络的焊盘')
        return dict(bound['snapshot'],matched=bool(result['nets']),**result)

    @server.tool(annotations=readonly)
    def banyu_net(net: str) -> dict[str, object]:
        '''按准确网络名（区分大小写）查启动时的 PCB 网表。最多列 12 个焊盘，保存新版后请重连。'''
        need_bound()
        net = net.strip()
        pads = pad_names(bound['parts'],{net}) if net else []
        return dict(bound['snapshot'],net=net,matched=bool(pads),pads=pads[:12],padCount=len(pads),truncated=len(pads)>12)

    @server.tool(annotations=readonly)
    def banyu_changes() -> dict[str, object]:
        '''只复核当前编辑副本的保存差异，不含候选。普通工程返回 unavailable。'''
        need_bound()
        copy, session = bound['copy'], bound['session']
        if not session:
            return dict(status='unavailable', message='当前绑定的是普通工程，不是 BoardKit 编辑副本。')
        current = inspect_boards([work.read_board(copy.base), work.read_board(copy.current)])
        saved = copy.save_review() or {}
        nets, refs = saved.get('conflicts', []), saved.get('partConflicts', [])
        return dict(basePcbSha256=current['sha256'][0], pcbSha256=current['sha256'][1],
                    scope=current['scope'], changedNets=dict(count=len(current['protected']), names=current['protected'][:12]),
                    changedParts=dict(count=len(current['protectedParts']), names=current['protectedParts'][:12]),
                    otherFilesChanged=len(copy.outside),
                    saveConflictNets=dict(count=len(nets), names=nets[:12]),
                    saveConflictParts=dict(count=len(refs), names=refs[:12]),
                    pauseHandoff=bool(copy.outside or nets or refs), fabricationApproved=False)

    @server.tool(annotations=readonly)
    def banyu_ticket(ticket: str) -> dict[str, object]:
        '''只读核验当前副本的完整 desk- 交接单号。普通工程或无效单号返回 unverified。'''
        need_bound()
        copy, session = bound['copy'], bound['session']
        if not session or not native.RUNS.resolve().is_relative_to(workspace):
            return dict(status='unverified', pauseHandoff=True, fabricationApproved=False,
                        message='当前绑定的是普通工程，没有对应的编辑副本交接单。')
        bound_hashes = [sha256(copy.base).hexdigest(), bound['snapshot']['pcbSha256']]
        try:
            result = verify(ticket,bound_session=session,bound_hashes=bound_hashes)
        except (OSError,ValueError,KeyError,TypeError,IndexError):
            return dict(status='unverified',pauseHandoff=True,fabricationApproved=False,
                        message='无法核验本副本的交接单。请核对副本和单号，保存后重新生成交接单并重连。')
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

    server.run(transport='stdio')
