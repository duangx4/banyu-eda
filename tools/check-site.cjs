// From the event root: node tools/check-site.cjs [published site root URL]
const { chromium } = require('playwright');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.argv[2] || pathToFileURL(process.cwd() + '/docs/');
const out = 'native-replay/site-check';
fs.mkdirSync(out, {recursive: true});
(async () => {
  const browser = await chromium.launch({channel:'chrome', headless:true});
  try {
    for (const width of [1440,390]) {
      const errors=[];
      const p=await browser.newPage({viewport:{width,height:900},colorScheme:width===390?'dark':'light'});
      p.on('pageerror',e=>errors.push(e.message));
      const check=async()=>{
        await p.evaluate(()=>Promise.all([...document.images].filter(i=>i.offsetWidth).map(i=>i.decode())));
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),p.url());
      };
      await p.goto(new URL('陌生板设计手册.html#step-11',base).href);
      await p.locator('#toc a[href="#step-11"][aria-current]').waitFor({state:'attached'});
      await p.locator('.reference a[href="b05.html#crystal"]').click();
      await p.locator('#crystal-detail').waitFor();
      await p.goto(new URL('index.html',base).href);
      assert.equal(await p.locator('nav a[href="banyu-tools.html"]').count(),1);
      assert.equal(await p.locator('#toc a').count(),13);
      const anchors = new Set();
      for(let i=1;i<=13;i++){
        const id=`step-${String(i).padStart(2,'0')}`;
        if(width===390)await p.selectOption('#jump',id);
        else await p.locator(`#toc a[href="#${id}"]`).click();
        await p.locator(`#toc a[aria-current][href="#${id}"]`).waitFor({state:'attached'});
        assert.match(await p.locator('.eyebrow').innerText(),/Rev C\.11/);
        for(const hash of await p.locator('.reference a[href^="b05.html#"]').evaluateAll(links=>links.map(a=>a.hash)))anchors.add(hash);
        await check();
      }
      assert(anchors.has('#rev-c11'));
      await p.screenshot({path:`${out}/manual-${width}.png`});
      await p.locator('.reference summary').click();
      await check();
      await p.evaluate(()=>window.dispatchEvent(new Event('beforeprint')));
      assert.equal(await p.locator('#reader article').count(),13);
      await p.evaluate(()=>window.dispatchEvent(new Event('afterprint')));
      assert.equal(await p.locator('#reader article').count(),1);
      await p.locator('nav a[href="b05.html"]').click();
      await p.locator('#rev-c6').waitFor({timeout:10000});
      assert.match(await p.title(),/Rev C\.11/);
      assert.equal(await p.locator('#rev-c11 img').getAttribute('src'),'b05-c11.png');
      assert.equal(await p.locator('#rev-c11 .links a').count(),5);
      assert.match(await p.locator('#rev-c11').innerText(),/3 → 0 处/);
      for(const hash of anchors)assert.equal(await p.locator(hash).count(),1,hash);
      assert(await p.locator('#sdio-detail').isVisible());
      await check();
      await p.screenshot({path:`${out}/b05-${width}.png`});
      for (const change of ['can','buck','crystal','sdio']) {
        await p.locator(`label:has(#${change})`).click();
        assert.equal(await p.locator('.finding:visible').count(),1);
        assert(await p.locator(`#${change}-detail`).isVisible());
        const {before,after,ratio}=await p.locator(`label:has(#${change})`).evaluate(label=>{
          const bars=label.querySelector('.bars');
          const [before,after]=label.querySelector('.reading').textContent.split(' → ').map(Number);
          return {before,after,ratio:parseFloat(getComputedStyle(bars,'::after').width)/bars.offsetWidth};
        });
        assert(Math.abs(ratio-after/before)<0.01,change);
        await check();
      }
      await p.locator('#scope summary').click();
      await check();
      for (const rev of ['a','b','c','c6']) {
        await p.locator(`label:has(#${rev})`).click();
        assert.equal(await p.locator('figure:visible').count(),1);
        assert(await p.locator(`#rev-${rev}`).isVisible());
        await check();
      }
      await p.emulateMedia({media:'print'});
      assert.equal(await p.locator('figure:visible').count(),4);
      assert.equal(await p.locator('.finding:visible').count(),4);
      await p.emulateMedia({media:'screen'});
      for (const name of ['banyu-tools','omp-base','项目工作流程','项目规划']) {
        const file=`${name}.html`;
        await p.goto(new URL('b05.html',base).href);
        await p.locator(`nav a[href="${file}"]`).click();
        const buttons=p.locator('[data-guided-view-id]');
        await buttons.first().waitFor({state:'attached'});
        const kind=['banyu-tools','omp-base'].includes(name)?'architecture':'workflow';
        const spec=JSON.parse(fs.readFileSync(`docs/${name}.${kind}.json`,'utf8'));
        const nodes=spec.components??spec.nodes;
        assert.equal(await p.title(),spec.meta.title,file);
        assert.equal(spec.meta.views.length,5,file);
        assert.deepEqual(await buttons.evaluateAll(list=>list.map(b=>b.dataset.guidedViewId)),spec.meta.views.map(v=>v.id),file);
        assert.equal(await p.locator('svg g[data-node-id]').count(),nodes.length,file);
        for(const node of nodes){
          const element=p.locator(`svg #node-${node.id}`);
          assert.equal(await element.getAttribute('data-node-label'),node.label,file);
          assert.equal(await element.getAttribute('data-node-sublabel'),node.sublabel,file);
        }
        if(name==='banyu-tools') {
          const tools=spec.meta.views.find(v=>v.id==='tools').focus.filter(id=>id!=='banyu');
          assert.deepEqual(tools.sort(),['inspect','j2','preview','timing']);
          await p.screenshot({path:`${out}/tools-${width}.png`,fullPage:true});
        }
        for (const button of await buttons.all()) {
          await button.click({timeout:5000});
          assert.equal(await button.getAttribute('aria-pressed'),'true',file);
          await check();
        }
      }
      assert.deepEqual(errors,[]);
      console.log(width, '13 chapters, deep links, 4 comparisons, 4 maps, print, 20 diagram views OK');
      await p.close();
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
