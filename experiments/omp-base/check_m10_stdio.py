"""Read-only SDK checks on a trusted M10 demo. Never open the native editor."""
import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sys
from zipfile import ZipFile

from check_mcp_workspace import call
from check_mcp_stdio import ROOT, ClientSession, StdioServerParameters, stdio_client, snapshot
from m10_native import read
from check_path_ab import save


async def run(demo, archive):
    before = snapshot(demo)
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server = ROOT
        if archive:
            server = root/'package'
            with ZipFile(archive) as package:
                assert package.testzip() is None
                package.extractall(server)
        workspace = root/'复验 空间'
        for name in ('before','mixed','fixed'):
            shutil.copytree(demo/name/'Breathe',workspace/name/'Breathe')
        for name in ('mixed','fixed'):
            path = name+'.track-cross.json'
            shutil.copyfile(demo/path,workspace/path)
        bad = read(workspace/'mixed.track-cross.json')
        bad['cells']['newOld']['errors'][0]['layer']=1
        save(workspace/'bad.track-cross.json',bad)
        params = StdioServerParameters(command=sys.executable,cwd=server,args=[
            '-I','-B','-X','utf8','experiments/omp-base/mcp_service.py','--workspace',str(workspace)])
        initial = snapshot(workspace)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert len(tools)==12 and all(t.annotations.readOnlyHint for t in tools)
            name = 'inspect_verification'
            base = dict(track_baseline='before/Breathe')
            assert (await call(client,name,**base))['status']=='unbound'
            assert (await call(client,'open_project',project='mixed/Breathe'))['status']=='bound'
            assert (await call(client,name,**base))['source']=='saved_estimate'
            good = dict(base,track_report='mixed.track-cross.json')
            row = await call(client,name,**good,approved_min_mil=3)
            assert row['source']=='matched_local_cli_record' and row['result']=='mixed'
            assert row['candidateViolations']==dict(underOriginalLimit=['ie286'],underCurrentLimit=[],truncated=False)
            assert row['approval']=='caller_declared_new_limit' and row['wholeBoardAccepted'] is False
            for delta,reason in [(dict(track_report='fixed.track-cross.json'),'stale_report'),
                                (dict(track_report='bad.track-cross.json'),'record_mismatch'),
                                (dict(track_report='../outside.track-cross.json'),'workspace_relative_only'),
                                (dict(track_baseline=str(workspace/'before/Breathe')),'workspace_relative_only')]:
                out = await call(client,name,**dict(good,**delta))
                assert out['status']=='unknown' and out['reason']==reason,out
            assert snapshot(workspace)==initial
            shutil.copyfile(workspace/'fixed/Breathe/pcb/Breathe.epcb2',workspace/'mixed/Breathe/pcb/Breathe.epcb2')
            assert (await call(client,name,**good))['status']=='stale'
            assert (await call(client,'open_project',project='fixed/Breathe'))['status']=='bound'
            assert (await call(client,name,**base,track_report='fixed.track-cross.json'))['result']=='fixed_under_original'
    assert snapshot(demo)==before
    print('M10 SDK verified: estimates, matched and stale records, tampering, approval, workspace and rebind')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo',type=Path)
    parser.add_argument('--zip',type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.demo.resolve(),args.zip))
