"""Offline visual for the two supply paths checked by check_m9_paths.py."""
from html import escape


def render_demo(ctx):
    near, far, ground, unresolved = ctx['pathEvidence'][:4]
    assert unresolved['status'] == 'unknown'
    points = [p['centerMil'] for p in (near['start'], near['end'], far['end'])]
    xmin, ymin = (min(v) for v in zip(*points))

    def xy(point):
        return point[0] - xmin + 80, point[1] - ymin + 60

    def route(row, name):
        shapes = []
        for step in row['steps']:
            x, y = xy(step['startMil'])
            u, v = xy(step['endMil'])
            if step['kind'] == 'via':
                element = f'<circle cx="{x}" cy="{y}" r="7" class="via">'
            else:
                element = f'<line x1="{x}" y1="{y}" x2="{u}" y2="{v}" class="l{step["fromLayer"]}">'
            tag = 'circle' if step['kind'] == 'via' else 'line'
            shapes.append(element + '<title>' + escape(step['id']) + f'</title></{tag}>')
        return f'<g class="{name}">' + ''.join(shapes) + '</g>'

    labels = ''
    for pt, text, dx, dy in zip(points, ('U2.8', 'C5.1', 'C7.1'), (-61, -13, -35), (-14, 41, -22)):
        x, y = xy(pt)
        labels += f'<circle cx="{x}" cy="{y}" r="9"/><text x="{x+dx}" y="{y+dy}">{text}</text>'

    def mm(value):
        return f'{value * 0.0254:.2f}'

    def card(row, key, note):
        traces = [step for step in row['steps'] if step['kind'] == 'trace']
        ids = ' → '.join(escape(step['id']) for step in row['steps'])
        return f"""<article class="{key}">
          <h2>U2.8 → {escape(row['end']['selector'])}</h2>
          <strong>{mm(row['planarLengthMil'])} mm</strong><p>沿走线的平面长度</p>
          <dl><dt>焊盘中心直线距离</dt><dd>{mm(row['centerDistanceMil'])} mm</dd>
          <dt>走线段数</dt><dd>{len(traces)}</dd><dt>换层次数</dt><dd>{row['layerChanges']}</dd>
          <dt>路径最小线宽</dt><dd>{mm(row['minTraceWidthMil'])} mm</dd></dl>
          <p class="ids">{ids}</p><aside>{note}</aside></article>"""

    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>板语 · 555 供电路径</title>
<style>
*{{box-sizing:border-box}}body{{background:#f3f5f7;color:#172f3b;margin:0;font:16px/1.6 'Microsoft YaHei',sans-serif}}
main{{max-width:1120px;margin:auto;padding:5vh 25px}}header{{color:#00765f;letter-spacing:2px;font-weight:bold}}
h1{{font-size:clamp(24px,3vw,36px);margin:.35em 0}}p,footer{{color:#546976;margin:0 0 1em}}
input{{position:absolute;opacity:0}}label{{cursor:pointer;display:inline-block;padding:8px 20px;border-radius:7px;background:#dde6eb;margin-right:5px}}
input:focus-visible+label{{outline:3px solid #df7717}}input:checked+label{{color:white;background:#006955}}
section{{display:grid;grid-template-columns:2fr 1fr;gap:18px;margin:20px 0}}
figure,article{{margin:0;border-radius:14px}}figure{{background:#102d39;color:white;padding:20px;display:flex;flex-direction:column;justify-content:space-between}}
figcaption{{color:#cee0e6;font-size:14px}}svg{{width:100%;display:block}}line{{stroke-width:8;stroke-linecap:round}}
.l1{{stroke:#59e2b2}}.l2{{stroke:#ffbc63}}circle{{stroke:#eef9ff;stroke-width:4;fill:#102d39}}text{{fill:white;font:bold 20px monospace}}
#c5:checked~section g.far,#c7:checked~section g.near{{opacity:.17}}
#c5:checked~section article.far,#c7:checked~section article.near{{display:none}}
article{{background:white;padding:22px}}h2{{font:bold 19px monospace;margin:0 0 12px}}strong{{font-size:34px;color:#006955}}
dl{{display:grid;grid-template-columns:1fr auto;gap:6px;font-size:15px}}dd{{text-align:right;margin:0;font-weight:bold}}
.ids{{font:14px/1.6 monospace;overflow-wrap:anywhere}}aside{{padding:12px;background:#eff6f3;border-radius:7px;font-size:14px}}
footer{{font-size:14px}}small{{overflow-wrap:anywhere}}@media(max-width:760px){{section{{grid-template-columns:1fr}}main{{padding:20px 14px}}figure{{padding:14px}}}}
</style><main><header>板语　/　555 练习板　 ·　VLED</header>
<h1>从 U2 的 8 脚到两颗电容，走线差多远？</h1>
<p>两颗电容都接在 VLED 上。切换目标，查看每条路径经过的线段和过孔。</p>
<input type="radio" id="c5" name="target" checked><label for="c5">C5 · {mm(near['planarLengthMil'])} mm</label>
<input type="radio" id="c7" name="target"><label for="c7">C7 · {mm(far['planarLengthMil'])} mm</label>
<section><figure><figcaption>保存版局部几何　 /　 同一比例，线宽和标记放大</figcaption>
<svg viewBox="0 0 720 560" role="img" aria-label="两条供电路径及换层位置">
{route(near, 'near')}{route(far, 'far')}{labels}</svg>
<figcaption><span style="color:#59e2b2">━ 顶层</span>　 <span style="color:#ffbc63">━ 底层</span>　 ○ 过孔或端点</figcaption></figure>
{card(near, 'near', '地线另查　U2.1 → C5.2 的平面走线长 ' + mm(ground['planarLengthMil']) + ' mm。')}
{card(far, 'far', '地线另查　U2.1 → C7.2 未追到完整的直线端点链，需核对原生铜连接。')}</section>
<footer>长度只累计这条几何链的直线段，未计入孔深和覆铜。实际导通、电流路径与去耦效果仍需核实。<br>
<small>PCB SHA-256　{escape(ctx['pcbSha256'])}</small></footer></main></html>"""
