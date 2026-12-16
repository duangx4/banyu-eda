// Run from the event root with one or more exported index.html paths.
const { chromium } = require('playwright');
const { pathToFileURL, fileURLToPath } = require('node:url');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

async function check(browser,file,width) {
  const page = await browser.newPage({viewport:{width,height:900},offline:true,acceptDownloads:true});
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(pathToFileURL(path.resolve(file)).href);
  const data = JSON.parse(await page.locator('#payload').textContent());
  const image = page.locator('#picture');
  const canvas = page.locator('canvas');
  async function verifyImage(file) {
    assert.equal(await image.getAttribute('src'),file+'.png');
    await image.evaluate(img=>img.decode());
    assert(await image.evaluate(img=>img.naturalWidth>400 && img.clientWidth>250));
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  const pixels = ()=>canvas.evaluate(c=>{
    const bytes=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    let n=0;
    for(let i=3;i<bytes.length;i+=4)if(bytes[i])n++;
    return n;
  });
  await verifyImage('assembly');
  assert.equal(await page.locator('.entry').count(),data.checks.components);
  const out=`native-replay/site-check/${path.basename(path.dirname(file))}-${width}`;
  await page.screenshot({path:out+'.png',fullPage:true});
  const [ref,part]=Object.entries(data.parts)[0];
  const bounds=await canvas.boundingBox();
  await canvas.click({position:{x:(part.xMm+1)*bounds.width/(data.size[0]+2),y:(part.yMm+1)*bounds.height/(data.size[1]+2)}});
  assert.equal(await page.locator('#selection strong').textContent(),ref);
  const nearest=data.checks.spacing?.neighbors[ref];
  if(nearest)assert((await page.locator('#selection').innerText()).includes(`最近封装 ${nearest.ref} · 净距 ${nearest.mm.toFixed(3)} mm`));
  assert(await pixels()>0);
  await page.locator('#clear').click();
  assert.equal(await pixels(),0);
  await page.locator('#query').fill('no matches expected');
  assert.equal(await page.locator('.entry').count(),0);
  await page.locator('#query').fill(data.bom[ref]['Supplier Part']);
  await page.locator(`[data-key="${ref}"]`).click();
  assert((await page.locator('#selection').innerText()).includes(data.bom[ref]['Manufacturer Part']));
  await page.locator('[data-mode=silk]').click();
  await verifyImage('silk');
  await page.locator('[data-mode=route]').click();
  await verifyImage('silk');
  assert.equal(await page.locator('.entry').count(),data.checks.nets);
  const n=await pixels();
  const net=data.retained?.rerouted[0]??data.lines[0][0];
  await page.locator(`[data-key="${net}"]`).click();
  const selected=await pixels();
  assert(selected>0 && selected<n);
  await page.screenshot({path:out+'-route.png',fullPage:true});
  if(data.pinout?.length){
    await page.locator('[data-mode=assembly]').click();
    await verifyImage('assembly');
    await page.locator('[data-tab=pinout]').click();
    assert.equal(await page.locator('.entry').count(),data.checks.breakout.pins);
    const spot=data.pinout.find(p=>p.net!==p.label&&data.pinout.filter(q=>q.net===p.net).length===1)??data.pinout[0];
    const key=`${spot.header}.${spot.slot}`;
    for(const token of [spot.net,spot.label,key]){
      await page.locator('#query').fill(token);
      await page.locator(`[data-key="${key}"]`).click();
      const text=await page.locator('#selection').innerText();
      assert(text.includes(`${spot.source}.${spot.pin}`)&&text.includes(spot.name)&&text.includes(spot.net));
      assert(await pixels()>0);
    }
    await page.locator('[data-mode=route]').click();
    await verifyImage('silk');
    assert((await pixels())<n);
    await page.locator('[data-mode=silk]').click();
    const bounds=await canvas.boundingBox();
    for(const p of data.pinout.filter(p=>p.slot==='1'||p.net===data.pinout[0].net)){
      await canvas.click({position:{x:(p.xMm+1)*bounds.width/(data.size[0]+2),y:(p.yMm+1)*bounds.height/(data.size[1]+2)}});
      assert.equal(await page.locator('#selection strong').textContent(),`${p.header}.${p.slot}`);
    }
    await page.screenshot({path:out+'-pins.png',fullPage:true});
    const [table]=await Promise.all([page.waitForEvent('download'),page.locator('[href="pinout.csv"]').click()]);
    assert.equal(table.suggestedFilename(),'pinout.csv');
    assert.equal(fs.readFileSync(await table.path(),'utf8').trim().split(/\r?\n/).length,data.pinout.length+1);
  }
  await page.locator('[data-mode=sheet]').click();
  await verifyImage('sheet');
  const w=(await image.boundingBox()).width;
  await page.locator('#in').click();
  assert((await image.boundingBox()).width>w);
  await page.locator('#fit').click();
  assert.equal((await image.boundingBox()).width,w);
  await page.locator('[data-tab=checks]').click();
  assert.match(await page.locator('#items').innerText(),/严格 DRC/);
  if(data.checks.spacing){
    const hit=data.checks.spacing.limiting;
    const text=await page.locator('#items').innerText();
    assert(text.includes('装配初筛') && text.includes(`${data.checks.spacing.checked} / ${data.checks.components}`));
    assert(text.includes(`${hit.mm.toFixed(3)} mm · 目标 ${hit.limitMm} mm`));
    await page.locator('[data-mode=assembly]').click();
    await page.locator('[data-tab=checks]').click();
    await page.locator('.values h2').filter({hasText:'装配初筛'}).scrollIntoViewIfNeeded();
    await page.screenshot({path:out+'-spacing.png',fullPage:true});
  }
  if(data.retained)assert.match(await page.locator('#items').innerText(),/局部重布/);
  if(data.retained?.sweep){
    const values=await page.locator('#items').innerText();
    assert(values.includes('48 针保留') && values.includes(data.retained.afterMm.toFixed(2)+' mm'));
    await page.locator('.values h2').filter({hasText:'局部重布'}).scrollIntoViewIfNeeded();
    await page.screenshot({path:out+'-inlet.png',fullPage:true});
  }
  await verifyImage(data.checks.spacing?'assembly':'sheet');
  for(const href of await page.locator('a').evaluateAll(links=>links.map(a=>a.href)))assert(fs.statSync(fileURLToPath(href)).size>0);
  const [download]=await Promise.all([page.waitForEvent('download'),page.locator('#archive').click()]);
  assert.equal(download.suggestedFilename(),data.archive);
  assert.equal(await download.failure(),null);
  assert.deepEqual(errors,[]);
  console.log(data.name,width,`${n} route pixels, ${selected} filtered, ${data.checks.components} parts, ${data.checks.nets} nets, downloads OK`);
  await page.close();
}
(async()=>{
  assert(process.argv.length>2,'Provide index.html paths');
  fs.mkdirSync('native-replay/site-check',{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    for(const file of process.argv.slice(2))for(const width of [1440,390])await check(browser,file,width);
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
