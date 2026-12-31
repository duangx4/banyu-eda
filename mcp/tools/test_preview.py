"""Offline synthetic checks. Run with the same Python environment as Banyu."""
import asyncio
import base64
import json
import shutil
import sys
import tempfile
from pathlib import Path
from hashlib import sha256
from io import BytesIO

from PIL import Image
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from src.banyu.workspace.project import snapshot


async def smoke(root):
    sample = root/'example'
    shutil.copytree(BASE/'examples/synthetic/copies/baseline', sample)
    pcb = next(sample.rglob('*.epcb2'))
    with pcb.open('a', encoding='utf8') as out:
        for n, (text, x, y, face) in enumerate([
                ('OUT', 80, 80, 3), ('OVER', 205, 152, 3), ('LAP', 213, 152, 3),
                ('EDGE', 449, 350, 3), ('BACK', 280, 300, 4), ('FRAME', 140, 325, 3)]):
            item = dict(text=text, x=x, y=y, layerId=face, fontSize=18, angle=0,
                        origin='CENTER_MIDDLE', mirror=face==4)
            head = dict(type='STRING', id='s'+str(n), ticket=200+n)
            out.write('\n'+json.dumps(head)+'||'+json.dumps(item)+'|\n')
        out.write('{"type":"POLY","id":"silk","ticket":209}||'
                  '{"layerId":3,"path":[90,325,"L",200,325],"width":4}|\n')
    initial = snapshot(sample)
    params = StdioServerParameters(command=sys.executable,
                args=['-I','-B','-X','utf8',str(BASE/'src/banyu/stdio.py'),'--workspace',str(root)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 15 and all(t.annotations.readOnlyHint for t in tools)
        async def check(ok=True, **args):
            result = await client.call_tool('banyu_pcb_preview', args)
            assert result.isError != ok, str(result.content[0])[:500]
            if not ok:
                assert not any(b.type == 'image' for b in result.content)
                return result.structuredContent
            text, image = result.content
            facts = result.structuredContent
            assert text.type == 'text' and json.loads(text.text) == facts
            assert image.type == 'image' and image.mimeType == 'image/png'
            data = base64.b64decode(image.data, validate=True)
            assert facts['imageSha256'] == sha256(data).hexdigest()
            assert facts['readability'] == 'unverified' and facts['fabricationApproved'] is False
            with Image.open(BytesIO(data)) as img:
                assert img.format == 'PNG' and list(img.size) == facts['imageSize']
                img.verify()
            return facts
        assert (await check(False))['status']=='unbound'
        opened = await client.call_tool('banyu_open_project',dict(project='example'))
        assert not opened.isError
        top = await check(pixels=960)
        assert top['visibleStrings']==5 and top['pcbSha256']==opened.structuredContent['pcbSha256']
        reasons = [a.split(' ')[0] for obj in top['candidates'] for a in obj['near']]
        assert {'text','pad','board_edge','silk'} <= set(reasons), reasons
        bottom = await check(side='bottom')
        assert bottom['visibleStrings']==1 and bottom['mirroredView']
        assert (await check(region=[140,120,300,190], pixels=640))['visibleStrings']==2
        for invalid in [dict(region=[0,0,0,1]),dict(side='front'),dict(pixels=9999),
                        dict(native='../escape.json'),dict(region=[1,2,3]),dict(save=True)]:
            await check(False, **invalid)
        for pcb_hash in ('wrong',top['pcbSha256']):
            (root/'bad.json').write_text(json.dumps(dict(format='banyu-gerber-v1',
                     pcbSha256=pcb_hash, gerber='YXJ0', gerberSha256='wrong')), encoding='utf8')
            await check(False,native='bad.json')
        assert snapshot(sample)==initial
        with pcb.open('ab') as out:
            out.write(b'\n')
        assert (await check(False))['status']=='stale'
        stale = await client.call_tool('banyu_pcb_context',dict(placement=dict(
            moves=[dict(ref='X',dx=0,dy=0,rotation_deg=37)])))
        assert stale.structuredContent['status']=='stale' and 'placementPreview' not in stale.structuredContent
        print('PASS | 15 read-only tools, PNG, two sides, crop, pad, text, edge, silk, '
              'invalid arguments, mismatched digests, stale binding, unchanged source')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(smoke(Path(folder)))
