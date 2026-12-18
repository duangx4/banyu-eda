// Run against a two-candidate report: old branch first, verified revision second.
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');

async function test(browser,dir,width){
  const page=await browser.newPage({offline:true,viewport:{width,height:width===320?568:900},acceptDownloads:true});
  page.setDefaultTimeout(4500);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(!r.url().startsWith('file:'))errors.push(r.url())});
  await page.goto(pathToFileURL(path.join(dir,'index.html')).href);
  await page.waitForFunction(()=>ready);
  const pixels=()=>page.locator('canvas').evaluate(c=>{
    const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    let sum=0;for(let n=3;n<d.length;n+=28)sum+=d[n]*d[n-1];return sum;
  });
  const snap=async label=>{
    assert(await pixels()>5000);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if([1440,390,320].includes(width))await page.screenshot({path:path.join(dir,label+'-'+width+'.png'),fullPage:true});
  };
  assert.equal(await page.locator('#get').getAttribute('href'),null);
  assert.match(await page.innerText('#decision'),/PA12/);
  await snap('blocked');
  await page.click('[data-mode=lock]');const changed=await pixels();
  await snap('lock');await page.click('#before');assert.notEqual(changed,await pixels());
  await page.click('#after');await page.click('#next');
  assert.match(await page.innerText('#decision'),/已保留/);
  assert.notEqual(changed,await pixels());
  await page.click('[data-mode=board]');await snap('accepted');
  await page.click('[data-mode=power]');await page.click('#in');await page.click('#fit');
  await page.click('#evidence');assert.match(await page.innerText('#details'),/SHA-256/);await page.click('#close');
  const [download]=await Promise.all([page.waitForEvent('download'),page.click('#get')]);
  const digest=createHash('sha256').update(fs.readFileSync(await download.path())).digest('hex');
  const evidence=JSON.parse(fs.readFileSync(path.join(dir,'evidence.json'),'utf8'));
  assert.equal(digest,evidence.candidates[1].sha256);
  assert.deepEqual(errors,[]);await page.close();console.log(width,'OK');
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||undefined});
  try{for(const w of [1440,1024,820,390,320])await test(browser,path.resolve(process.argv[2]),w)}
  finally{await browser.close()}
})();
