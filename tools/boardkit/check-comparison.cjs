// Offline smoke test for a task compare export and its sibling review folders.
const {chromium}=require('playwright');
const {pathToFileURL,fileURLToPath}=require('node:url');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');

async function check(browser,file,width){
  const page=await browser.newPage({offline:true,viewport:{width,height:900},acceptDownloads:true});
  page.setDefaultTimeout(5000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  // Chrome hands file:// ZIP navigation to its download manager. Check those bytes below.
  page.on('requestfailed',request=>{if(!request.url().endsWith('.zip'))errors.push(request.url())});
  await page.goto(pathToFileURL(path.resolve(file)).href);
  const pairs=JSON.parse(await page.locator('#payload').textContent());
  const tabs=page.locator('nav button');
  assert.equal(await tabs.count(),pairs.length);
  const canvas=page.locator('canvas');
  const pixels=()=>canvas.evaluate(c=>{
    const data=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    let n=0;
    for(let i=3;i<data.length;i+=4)if(data[i])n++;
    return n;
  });
  for(const [i,pair] of pairs.entries()){
    await tabs.nth(i).click();
    assert.equal(await tabs.nth(i).getAttribute('aria-pressed'),'true');
    for(const version of pair.versions)assert.equal(pair.retained.otherLines,version.checks.tracks-version.lines.length);
    assert((await page.locator('#copper').innerText()).includes(`${pair.retained.lines} 段`));
    for(const [j,v] of pair.versions.entries()){
      const img=page.locator(j?'#after':'#before');
      assert.equal(await img.getAttribute('src'),v.path+'assembly.png');
      await img.evaluate(node=>node.decode());
      assert(await img.evaluate(node=>node.naturalWidth>400 && node.clientWidth>250));
      const length=v.lines.reduce((sum,[net,layer,x,y,u,v])=>{
        assert.equal(net,'V12');assert.equal(layer,1);return sum+Math.hypot(u-x,v-y);
      },0);
      assert(Math.abs(length-(j?pair.retained.afterMm:pair.retained.beforeMm))<.001);
      assert((await page.locator('#lengths').textContent()).includes(length.toFixed(2)));
      const links=page.locator('.file').nth(j).locator('a');
      const files=await links.evaluateAll(nodes=>nodes.map(node=>node.href));
      assert.equal(files.length,4);
      for(const url of files)assert(fs.statSync(fileURLToPath(url)).size>0);
      const sha=createHash('sha256').update(fs.readFileSync(fileURLToPath(files[3]))).digest('hex');
      assert.equal(sha,v.archiveSha256);
    }
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    const padColors=()=>canvas.evaluate((c,versions)=>versions.map(({pads,size:[w,h]})=>{
      const pad=pads.find(p=>p.net==='V12');
      const x=(pad.xMm+1)*c.width/(w+2),y=(pad.yMm+1)*c.height/(h+2);
      return Array.from(c.getContext('2d').getImageData(x,y,1,1).data);
    }),pair.versions);
    const expected=[[255,152,88,255],[88,206,255,255]];
    assert.deepEqual(await padColors(),expected);
    const both=await pixels();
    assert(both>100);
    const out=`native-replay/site-check/${path.basename(path.dirname(file))}-${i}-${width}`;
    await page.screenshot({path:out+'.png',fullPage:true});
    const split=page.locator('#split');
    const bounds=await split.boundingBox();
    await split.click({position:{x:bounds.width*.72,y:bounds.height/2}});
    assert(Math.abs(Number(await split.inputValue())-72)<3);
    const cut=()=>page.locator('#plane').evaluate(node=>node.style.getPropertyValue('--cut'));
    assert.equal(await cut(),(await split.inputValue())+'%');
    await page.locator('[data-view=old]').click();
    assert.equal(await cut(),'100%');
    const old=await pixels();
    assert.deepEqual((await padColors())[0],expected[0]);
    await page.locator('[data-view=new]').click();
    assert.equal(await cut(),'0%');
    const revised=await pixels();
    assert.deepEqual((await padColors())[1],expected[1]);
    assert(old>0 && revised>0 && both>Math.max(old,revised));
    await page.locator('#traces').uncheck();
    assert.equal(await pixels(),0);
    await page.locator('#traces').check();
    await page.locator('[data-view=both]').click();
    assert.deepEqual(await padColors(),expected);
    await page.locator('#pinTitle').click();
    assert.equal(await page.locator('tbody tr').count(),48);
    const cells=await page.locator('tbody tr').evaluateAll(rows=>rows.map(row=>Array.from(row.cells,c=>c.textContent)));
    assert.deepEqual(cells,pair.pins.map(p=>[p.header+'.'+p.slot,p.source+'.'+p.pin,p.label,p.net]));
    await page.locator('#pinTitle').click();
    const [zip]=await Promise.all([page.waitForEvent('download'),page.getByLabel('改版ZIP').click()]);
    assert.equal(await zip.failure(),null);
    assert.equal(zip.suggestedFilename(),pair.versions[1].archive);
    assert.equal(createHash('sha256').update(fs.readFileSync(await zip.path())).digest('hex'),pair.versions[1].archiveSha256);
    assert.deepEqual(errors,[]);
    console.log(width,pair.channel,{both,old,revised},'48 pins, SHA-256, download OK');
  }
  await page.close();
}
(async()=>{
  assert(process.argv.length>2,'Provide a comparison index.html');
  fs.mkdirSync('native-replay/site-check',{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    for(const file of process.argv.slice(2))for(const width of [1440,390])await check(browser,file,width);
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
