'''Explicit local snapshot hand-off. The model receives only the recomputed change summary.'''
from hashlib import sha256
import re

from . import desk_workspace as work
from .design import require
from .handoff import inspect_boards
from .native import load,save
from .wish import digest


def validate_session(session,hashes):
    if not session:
        return
    copy = work.read_session(session)
    require(not copy.outside,'原理图或其他文件也有变化，先单独核对，不能生成或沿用交接单')
    require(hashes[:2]==[sha256(d).hexdigest() for d in (copy.base,copy.current)],'副本又有保存，旧交接单已过期')
    if check:=copy.save_review():
        overlap = check['conflicts']+check['partConflicts']
        require(not overlap,'本次保存改动了保护项：'+'、'.join(overlap[:12])+'。暂停交接，请核对副本。')


def issue(sources,session=None):
    require(len(sources) in (2,3),'交接单只绑定两版或三版 PCB')
    result = inspect_boards([work.read_board(s.data) for s in sources])
    validate_session(session,result['sha256'])
    manifest = dict(schema=1,sha256=result['sha256'],session=session,
                    synthetic=any(s.origin=='synthetic' for s in sources))
    ticket = 'desk-'+digest(manifest)
    folder = work.RUNS/ticket
    if not folder.exists():
        folder.mkdir(parents=True)
        for i,source in enumerate(sources):
            with (folder/f'{i}.epcb2').open('xb') as stream:
                stream.write(source.data)
        save(folder/'ticket.json',manifest)
    verify(ticket)
    return ticket


def read_manifest(ticket):
    require(isinstance(ticket,str) and re.fullmatch(r'desk-[0-9a-f]{64}',ticket),'需要完整桌面交接单号，不接受路径')
    folder = work.RUNS/ticket
    path = folder/'ticket.json'
    require(path.resolve()==path and path.is_file() and path.stat().st_size<2048,'本机不存在该交接单或文件异常')
    manifest = load(path)
    require('desk-'+digest(manifest)==ticket and manifest['schema']==1,'交接单校验失败')
    return manifest


def verify(ticket,*,bound_session=None,bound_hashes=None):
    manifest = read_manifest(ticket)
    folder = work.RUNS/ticket
    hashes = manifest['sha256']
    require(len(hashes) in (2,3),'交接单输入数量不符')
    if bound_session is not None or bound_hashes is not None:
        require(bound_session and manifest['session']==bound_session and hashes[:2]==bound_hashes,
                '交接单不属于当前副本或启动版本')
    boards = []
    for i,expected in enumerate(hashes):
        path = folder/f'{i}.epcb2'
        require(path.resolve()==path,'交接快照不能是链接')
        data = work.stable_read(path)
        require(sha256(data).hexdigest()==expected,'交接快照已变化')
        boards.append(work.read_board(data))
    result = inspect_boards(boards)
    validate_session(manifest['session'],hashes)
    return dict(result,synthetic=manifest['synthetic'],source='working_copy' if manifest['session'] else 'snapshot',
                fabricationApproved=False)
