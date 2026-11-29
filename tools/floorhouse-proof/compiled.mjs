/** Copy the private compiled bundle and this fixture into one directory; only
 * synthetic data enters the browser. Run from a project with Playwright. */
import {chromium} from 'playwright';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {openSync, writeSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';
const path='/tmp/floorhouse-compiled-'+randomUUID()+'.log';
const fd=openSync(path,'wx',0o600), started=Date.now();
const log=stage=>{
  const line=new Date().toISOString()+' '+stage+' elapsed_ms='+(Date.now()-started)+' log='+path;
  writeSync(fd,line+'\n');process.stderr.write(line+'\n');
};
log('started');
process.on('exit',code=>log('finished rc='+code));
const root=resolve(process.argv[2]), out=resolve(process.argv[3]);
const server=createServer(async(req,res)=>{
  const files={'/compiled.html':'text/html','/floorhouse-card.js':'text/javascript'};
  if(!Object.hasOwn(files,req.url)){res.writeHead(404).end();return;}
  try {res.setHeader('Content-Type',files[req.url]);res.end(await readFile(root+req.url));}
  catch {res.writeHead(404).end();}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch(process.env.CHROMIUM_BIN?{executablePath:process.env.CHROMIUM_BIN}:{});
try {
 for(const width of [360,1024]) {
  const page=await browser.newPage({viewport:{width,height:950}});
  page.on('pageerror',err=>console.error(err.message));
  await page.goto('http://127.0.0.1:'+server.address().port+'/compiled.html');
  await page.locator('.ed-toggle').click();
  await page.locator('#status').filter({hasText:'Ревизия 1'}).waitFor();
  const handle=page.locator('.ed-layer [data-index="0"]').first();
  await handle.scrollIntoViewIfNeeded();
  const box=await handle.boundingBox();assert.ok(box);
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
  await page.mouse.down();await page.mouse.move(box.x+box.width/2+40,box.y+box.height/2);await page.mouse.up();
  await page.locator('#status').filter({hasText:'Есть правки'}).waitFor();
  await page.locator('[data-action="save"]').click();
  await page.waitForFunction(()=>fixture.scene().revision===2);
  let scene=await page.evaluate(()=>fixture.scene());
  assert.ok(scene.schematic['plant:proof'].x>1);assert.equal(scene.schematic['plant:proof'].extension,'keep');
  assert.deepEqual(scene.objects[0].metric.position_m,[1,2]);
  await page.locator('[data-action="yaml"]').click();
  const yamlText=await page.locator('.ed-yaml-text').inputValue();
  assert.ok(yamlText.includes('future_field') && yamlText.includes('scene_object_id') && yamlText.includes('extension'));
  await page.screenshot({path:out+'/native-drag-yaml-'+width+'.png',fullPage:true});
  await page.locator('#mode').selectOption('metric');
  const timestamp=page.locator('[name="timestamp"]'), acquisition=await timestamp.inputValue();
  await page.locator('[name="X"]').fill('3.75');
  assert.equal(await timestamp.inputValue(),'');
  await timestamp.fill(acquisition);
  await page.getByRole('button',{name:'В черновик'}).click();
  await page.locator('#save').click();await page.waitForFunction(()=>fixture.scene().revision===3);
  const measured=await page.evaluate(()=>fixture.scene());assert.deepEqual(measured.objects[0].metric.position_m,[3.75,2]);
  assert.deepEqual(measured.schematic,scene.schematic);
  assert.equal(await page.evaluate(()=>fixture.requests.includes('lovelace/config/save')),false);
  await page.screenshot({path:out+'/native-metric-'+width+'.png',fullPage:true});
  log(width+'px: native handle, CAS, metric, unknown YAML keys verified');
  await page.getByRole('button',{name:'+ Общий объект',exact:true}).click();
  await page.locator('#shared-name').fill('Новый фикус');
  await page.locator('#create-shared').click();
  assert.equal(await page.locator('#attach-shared').isDisabled(),true);
  await page.locator('#save').click();
  await page.waitForFunction(()=>fixture.scene().objects.length===2);
  const sharedId=await page.locator('#object').inputValue();
  assert.match(sharedId,/^object:/);
  await page.locator('#inventory').scrollIntoViewIfNeeded();
  await page.screenshot({path:out+'/native-inventory-'+width+'.png',fullPage:true});
  assert.equal(await page.evaluate(()=>fixture.scene().objects[1].metric),undefined);
  await page.locator('#attach-shared').click();
  await page.evaluate(()=>{fixture.failNext=true;});
  await page.locator('[data-action="save"]').click();
  await page.waitForFunction(()=>!fixture.failNext);
  assert.equal(await page.evaluate(()=>fixture.saved().floors[0].objects[0].scene_object_id),'plant:proof');
  await page.locator('[data-action="save"]').click();
  await page.waitForFunction(id=>fixture.saved().floors[0].objects[0].scene_object_id===id,sharedId);
  await handle.scrollIntoViewIfNeeded();
  const freshBox=await handle.boundingBox();
  await page.mouse.move(freshBox.x+freshBox.width/2,freshBox.y+freshBox.height/2);
  await page.mouse.down();await page.mouse.move(freshBox.x+freshBox.width/2+30,freshBox.y+freshBox.height/2);await page.mouse.up();
  await page.locator('#save').click();
  await page.waitForFunction(id=>fixture.scene().schematic[id]?.width===1,sharedId);
  assert.equal(await page.evaluate(()=>fixture.scene().objects[1].metric),undefined);
  await page.locator('#shared-name').fill('Фикус большой');
  await page.locator('#rename-shared').click();await page.locator('#save').click();
  await page.waitForFunction(()=>fixture.scene().objects[1].label==='Фикус большой');
  const checkFieldBounds=async()=>{
    const bounds=await page.locator('floorhouse-scene-editor').evaluate(editor=>{
      const section=editor.shadowRoot.querySelector('section');
      const box=section.getBoundingClientRect(), style=getComputedStyle(section);
      const left=box.left+parseFloat(style.paddingLeft)+parseFloat(style.borderLeftWidth);
      const right=box.right-parseFloat(style.paddingRight)-parseFloat(style.borderRightWidth);
      const visible=[...editor.shadowRoot.querySelectorAll('#fields input,#fields select,#appearance')].filter(el=>el.getClientRects().length);
      return {left,right,controls:visible.map(el=>{
        const r=el.getBoundingClientRect();
        return {name:el.id || el.name,left:r.left,right:r.right};
      })};
    });
    const names=bounds.controls.map(control=>control.name);
    assert.ok(names.includes('x') && names.includes('appearance'),JSON.stringify(bounds));
    for(const control of bounds.controls){
      assert.ok(control.left>=bounds.left-.5 && control.right<=bounds.right+.5,JSON.stringify({width,control,bounds}));
    }
  };
  await page.locator('.obj[title="Фикус большой"]').waitFor({state:'attached'});
  await page.locator('#appearance option:checked').filter({hasText:'Фикус большой'}).waitFor({state:'attached'});
  await checkFieldBounds();
  await page.locator('#delete-shared').click();
  assert.equal(await page.locator('#confirm-delete').isHidden(),true);
  await page.locator('#detach-shared').click();
  await page.locator('[data-action="save"]').click();
  await page.waitForFunction(()=>!fixture.saved().floors[0].objects[0].scene_object_id);
  await page.locator('#appearance option:checked').filter({hasText:'только на плане'}).waitFor({state:'attached'});
  await checkFieldBounds();
  await page.locator('#delete-shared').click();await page.locator('#confirm-delete').click();
  await page.locator('#save').click();await page.waitForFunction(()=>fixture.scene().objects.length===1);
  assert.equal(await page.evaluate(()=>fixture.saved().floors[0].objects[0].future_field),'keep');
  log(width+'px: inventory create, failed card save and retry, bind, rename, detach and delete verified');
  await page.close();
 }
 const edge=await browser.newPage({viewport:{width:360,height:720}});
 const errors=[];
 edge.on('pageerror',error=>errors.push(error.message));
 const fixtureUrl='http://127.0.0.1:'+server.address().port+'/compiled.html';
 await edge.goto(fixtureUrl+'#empty');await edge.locator('.ed-toggle').click();
 await edge.locator('#status').filter({hasText:'Ревизия 1'}).waitFor();
 const pad=edge.getByRole('button',{name:'Переместить',includeHidden:true});
 if(await pad.isVisible()) await pad.click();
 assert.deepEqual(errors,[]);assert.equal(await pad.isVisible(),false);
 await edge.getByRole('button',{name:'+ Общий объект',exact:true}).click();
 await edge.locator('#shared-name').fill('Первый объект');await edge.locator('#create-shared').click();
 await edge.locator('#save').click();await edge.waitForFunction(()=>fixture.scene().objects.length===1);
 await edge.goto(fixtureUrl+'#appearances');await edge.reload();
 await edge.locator('.ed-toggle').click();
 await edge.getByRole('button',{name:'+ Общий объект',exact:true}).click();
 await edge.locator('#appearance').selectOption({index:1});
 await edge.locator('#attach-shared').click();await edge.locator('[data-action="save"]').click();
 await edge.waitForFunction(()=>fixture.saved().floors[0].objects[1].scene_object_id==='plant:proof');
 await edge.locator('button[data-type="chair"]').click();
 await edge.locator('[data-action="save"]').click();
 await edge.waitForFunction(()=>fixture.saved().floors[0].objects.length===3);
 assert.deepEqual(await edge.evaluate(()=>fixture.saved().floors[0].objects.slice(0,2).map(o=>o.x)),[1,3]);
 assert.deepEqual(errors,[]);
 log('empty scene first object and saving with two bound appearances verified');
 await edge.close();
} finally {await browser.close();server.close();}
