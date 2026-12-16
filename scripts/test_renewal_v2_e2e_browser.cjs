const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
(async()=>{
 const base=process.argv[2],dir=process.argv[3];
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN,args:['--no-sandbox','--disable-dev-shm-usage']});
 try{
  for(const mode of ['legacy','v2'])for(const width of [1280,390,320]){
   const page=await browser.newPage({viewport:{width,height:900}});
   const errs=[];page.on('pageerror',e=>errs.push(e.message));
   await page.route('https://api.github.com/**',r=>r.abort());
   const data=JSON.parse(fs.readFileSync(path.join(dir,mode+'.json')));
   await page.route('**/data/logic-lab.json',r=>r.fulfill({json:data}));
   await page.goto(base+'/logic-lab.html');
   await page.waitForFunction(()=>!document.getElementById('lab-content').hidden&&document.querySelectorAll('#lab-parent-pools tr').length===3);
   const v2=mode==='v2';
   assert.equal(await page.locator('#lab-parent-rule-section').isVisible(),v2);
   assert.equal(await page.locator('#lab-policy-rules-v1').isVisible(),!v2);
   assert.equal(await page.locator('#lab-policy-rules-v2').isVisible(),v2);
   assert.equal(await page.locator('#lab-policy-history-v2').isVisible(),v2);
   if(v2){
    assert.equal(await page.locator('#lab-policy-history-v2-title').innerText(),'R246　共通12ルール・親ルール制へ移行');
    assert.equal(await page.locator('#lab-parent-rules tr').count(),3);
    assert.equal(await page.locator('#lab-parent-rules td').count(),21);
    assert.ok(await page.locator('#lab-parent-rules').evaluate(el=>[...el.querySelectorAll('tr')].every(r=>[...r.cells].slice(1).every(c=>c.textContent.trim()!=='―'))));
    assert.ok(await page.locator('.lab-rule-table').evaluate(t=>t.parentElement.scrollWidth<=t.parentElement.clientWidth+1));
    await page.locator('#lab-more').click();
    assert.equal(await page.locator('#lab-candidates tr').count(),108);
   }
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'page horizontal overflow');
   assert.deepEqual(errs,[]);
   await page.screenshot({path:path.join(dir,mode+'-'+width+'.png'),fullPage:true});
   await page.close();
   console.log('PASS browser',mode,width);
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
