const assert=require('node:assert/strict');
const { chromium }=require('playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:['--disable-gpu','--disk-cache-size=1']});
 try{
  const p=await browser.newPage({viewport:{width:1360,height:850},locale:'en-US'});
  const errors=[];
  p.setDefaultTimeout(6000);
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(r.url().includes('/api/'))errors.push('Demo touched phone API')});
  const shot=async name=>{if(process.env.SHOTS)await p.screenshot({path:'docs/screenshots/'+name+'.png'})};
  await p.goto('http://127.0.0.1:8774');
  await p.click('#older');
  await p.waitForSelector('.bubble:nth-child(1)');
  await p.waitForFunction(()=>document.querySelectorAll('.bubble').length===7);
  await p.click('#star');await shot('light');
  await p.click('[data-tab=saved]');assert.equal(await p.locator('.thread').count(),1);
  await p.click('[data-tab=unread]');assert.equal(await p.locator('.thread').count(),2);
  await p.click('[data-tab=all]');await p.click('#more');await p.waitForFunction(()=>document.querySelectorAll('.thread').length===7);
  await p.fill('#search','kabir');assert.equal(await p.locator('.thread').count(),1);await p.fill('#search','');
  await p.click('#theme');await p.click('#find');await p.fill('#query','river');
  assert.equal(await p.textContent('#hits'),'1/3');await p.click('#next');assert.equal(await p.textContent('#hits'),'2/3');
  await shot('dark');await p.keyboard.press('Escape');assert.equal(await p.isVisible('main'),false);await p.click('#resume');
  await p.setViewportSize({width:390,height:844});await p.click('#back');await shot('mobile');
  await p.click('.thread:first-child');await p.waitForSelector('.bubble');
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);console.log('Pairleaf studio checks passed')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
