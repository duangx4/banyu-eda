"""Self-contained, script-free report of local TRACK cross-checks."""
from html import escape

NAMES = {'fixed':'真实加宽','relaxed':'仅放宽规则','mixed':'混合改版','unused':'闲置规则变化',
         'partial':'只修一段','candidate':'候选改版'}
TITLES = {'fixed_under_original':'走线已满足原下限','depends_on_relaxation':'清零依赖放宽下限',
          'mixed':'只修好了一部分','violations_remain':'当前仍有违规','no_initial_violation':'原版没有最小线宽违规'}
CAUSES = {'fixed_under_original':'按原下限修复','depends_on_relaxation':'依赖放宽',
          'unresolved':'仍违规','new_violation':'新增违规','newly_masked':'放宽后掩盖新增违规',
          'width_changed':'线宽变化'}
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f5f4ee;color:#16332f;font:16px/1.6 system-ui,'Microsoft YaHei',sans-serif}
main{width:min(1080px,94vw);margin:32px auto}header,footer,.title{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
header{border-bottom:1px solid #a3b8ad;padding-bottom:14px}header b{letter-spacing:3px}small,footer{color:#516962;font-size:14px}
h1{font-size:clamp(26px,4vw,42px);margin:28px 0 4px}h2{margin:0;font-size:26px}p{margin:4px 0 20px}
input{position:absolute;opacity:0}label{display:inline-block;padding:8px 15px;border-radius:5px;cursor:pointer;margin:0 5px 6px 0;border:1px solid #c3d1cb}
input:focus-visible+label{outline:3px solid #e69c24}input:checked+label{background:#123e38;color:white;border-color:#123e38}
section{display:none;background:white;border:1px solid #d5dcd5;padding:clamp(14px,3vw,34px);margin:10px 0 16px;border-radius:12px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:28px;margin:20px 0}.table{overflow:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{text-align:left;border-bottom:1px solid #e3e8e4;padding:11px 12px}th{font-size:14px;color:#516962}td{font-family:Consolas,system-ui,sans-serif}
.matrix td{font-size:24px;font-weight:700}.matrix tr:last-child td{border-bottom:3px solid #42645e}.bad{color:#993b1c;background:#fff0e5}.good{color:#12634b;background:#e3f4e9}
.note{padding:18px;background:#eef2ef;border-radius:8px;align-self:stretch}.note b{display:block;margin-bottom:8px}
details{margin-top:18px;font-size:14px;color:#435b55;overflow-wrap:anywhere}summary{cursor:pointer}code{font:14px Consolas,monospace}
@media(max-width:760px){.grid{grid-template-columns:1fr;gap:12px}main{margin:14px auto}label{font-size:14px;padding:8px}td,th{padding:8px}}
@media print{section{display:block;break-inside:avoid}input,label{display:none}}
"""


def section(name,data):
    c = data['cliCounts']
    old,new = (data[k]['minMil'] for k in ('reference','candidate'))
    def count(key):
        cls = 'bad' if c[key] else 'good'
        return f'<td class="{cls}">{c[key]}</td>'
    rows = []
    for row in data['rows']:
        cls = 'bad' if 'newOld' in row['fails'] or 'newNew' in row['fails'] else 'good'
        rows.append(f"""<tr><td>{escape(row['id'])}</td><td>{escape(row['net'])}</td>
        <td>{'顶层' if row['layer']==1 else '底层'}</td>
        <td>{row['beforeMil']:g} → {row['afterMil']:g}</td><td class="{cls}">{CAUSES[row['cause']]}</td></tr>""")
    note = ('未选中的 TRACK 定义发生变化，生效下限保持不变。' if data['unusedTrackChanged'] and old==new
            else '如获批准调整下限，请另附审批依据。这里仅记录实际影响。' if old!=new
            else '两版采用相同下限。请同时检查未修复和新增的违规。')
    return f"""<section id="{name}"><div class="title"><h2>{NAMES[name]} · {TITLES[data['result']]}</h2>
    <small>原生 CLI 实测　/　{data['traceCount']} 条直线</small></div>
    <div class="grid"><div class="table"><table class="matrix">
    <tr><th>违规数</th><th>原下限 {old:g} mil</th><th>新下限 {new:g} mil</th></tr>
    <tr><th>改前走线</th>{count('oldOld')}{count('oldNew')}</tr>
    <tr><th>改后走线</th>{count('newOld')}{count('newNew')}</tr></table></div>
    <div class="note"><b>用原下限复查改后走线</b>按新下限有 {c['newNew']} 项，换回原下限有 {c['newOld']} 项。{note}</div></div>
    <div class="table"><table><tr><th>线段</th><th>网络</th><th>铜层</th><th>线宽变化 / mil</th><th>判定</th></tr>
    {''.join(rows)}</table></div><details><summary>工程指纹与复核范围</summary>
    原工程 SHA-256　<code>{data['oldProject']}</code><br>改后 SHA-256　<code>{data['newProject']}</code><br>
    单一默认 TRACK 规则，交叉替换最小线宽。每格均检查了 8 个 DRC 分组，核对具体违规对象。</details></section>"""


def render(results):
    tabs,panels,css = [],[],[]
    for key,row in results.items():
        assert key in NAMES and row['source']=='matched_local_cli_record'
        checked = ' checked' if key=='mixed' or len(results)==1 else ''
        tabs.append(f'<input id="t{key}" type="radio" name="case"{checked}><label for="t{key}">{NAMES[key]}</label>')
        css.append(f'#t{key}:checked~#{key}{{display:block}}')
        panels.append(section(key,row))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>板语 · 线宽复验</title><style>{STYLE}{''.join(css)}</style>
    <main><header><b>板语　/　改版复验</b><small>TRACK　·　双层 PCB　/　嘉立创 4.1.128</small></header>
    <h1>DRC 清零了，走线修好了吗？</h1><p>把改前、改后的走线分别放在两套下限下检查。看第二行，判断改版能否通过原来的要求。</p>
    {''.join(tabs)}{''.join(panels)}
    <footer>仅核对直线最小线宽。规则变更授权、整板验收和实物性能须另行确认。<span>1 mil = 0.0254 mm</span></footer>
    </main></html>"""
