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
      await p.goto(new URL('index.html',base).href);
      assert.equal(await p.locator('#toc a').count(),13);
      for(let i=1;i<=13;i++){
        const id=`step-${String(i).padStart(2,'0')}`;
        if(width===390)await p.selectOption('#jump',id);
        else await p.locator(`#toc a[href="#${id}"]`).click();
        await p.locator(`#toc a[aria-current][href="#${id}"]`).waitFor({state:'attached'});
        assert.match(await p.locator('.eyebrow').innerText(),/Rev C/);
        await check();
      }
      await p.locator('.reference summary').click();
      await check();
      await p.locator('nav a[href="b05.html"]').click();
      await p.locator('#rev-c').waitFor({timeout:10000});
      await check();
      await p.screenshot({path:`${out}/b05-${width}.png`});
      for (const rev of ['a','b','c']) {
        await p.locator(`label:has(#${rev})`).click();
        assert.equal(await p.locator('figure:visible').count(),1);
        assert(await p.locator(`#rev-${rev}`).isVisible());
        await check();
      }
      await p.emulateMedia({media:'print'});
      assert.equal(await p.locator('figure:visible').count(),3);
      assert.deepEqual(errors,[]);
      console.log(width, '13 chapters, 3 figures, print OK');
      await p.close();
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
