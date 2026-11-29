import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {FloorhouseSession} from './floorhouse-session.mjs';
import {floorhouseSceneView,changesBoundGeometry} from './floorhouse-view.mjs';
const input = () => JSON.parse(readFileSync(new URL('../examples/scene.json',import.meta.url)));
const id='plant:fern', patch=x=>({mode:'schematic',id,layout:{x}});
function fixture() {
  const f={scene:input(), wait:null, store:new Map(), subscribers:new Set()};
  const hass={connection:{subscribeMessage:async cb=>{f.subscribers.add(cb);return ()=>f.subscribers.delete(cb);}},
    async callWS(msg) {
      if(msg.type==='spatial_scene/get')return structuredClone(f.scene);
      assert.equal(msg.type,'spatial_scene/replace');
      if(f.wait)await f.wait;
      if(msg.expected_revision!==f.scene.revision) throw Error('conflict');
      f.scene={...msg.scene,revision:f.scene.revision+1};
      for(const cb of f.subscribers)cb(f.scene);
      return structuredClone(f.scene);
    }};
  f.make=(cardId='A')=>new FloorhouseSession(hass,{sceneId:f.scene.scene_id,cardId,dashboard:'demo',
    storage:{getItem:k=>f.store.get(k),setItem:(k,v)=>f.store.set(k,v),removeItem:k=>f.store.delete(k)}});
  return f;
}
test('in-flight edits survive save; a changed card cannot adopt its response',async()=>{
  const f=fixture(), s=f.make();await s.open();
  const metrics=JSON.stringify(f.scene.objects);
  s.stage(patch(1));let release;f.wait=new Promise(r=>{release=r;});
  const p=s.save();s.stage(patch(2));release();await p;
  assert.equal(f.scene.schematic[id].x,1);assert.equal(s.working.schematic[id].x,2);
  assert.equal(s.ops.length,1);assert.equal(JSON.stringify(f.scene.objects),metrics);
  await s.save();assert.equal(f.scene.schematic[id].x,2);assert.equal(f.store.size,0);
  await s.close();assert.equal(f.subscribers.size,0);
});
test('stale draft requires explicit reconciliation and preserves same-field conflict',async()=>{
  const f=fixture(), s=f.make();await s.open();s.stage(patch(15));await s.close();
  f.scene.revision++; f.scene.schematic[id].x=50;
  const restored=f.make();await restored.open();
  await assert.rejects(()=>restored.save());assert.throws(()=>restored.rebase());
  const other=f.make('B');await other.open();assert.equal(other.ops.length,0);
  restored.discard();assert.equal(restored.working.schematic[id].x,50);
});
test('rebase a non-overlapping change without discarding new metadata',async()=>{
  const f=fixture(), s=f.make();await s.open();s.stage(patch(33));
  f.scene.objects[0].label='Новое имя';f.scene.revision++;
  await s.refresh();s.rebase();await s.save();assert.equal(f.scene.objects[0].label,'Новое имя');
  assert.equal(f.scene.schematic[id].x,33);
});
test('only bound schematic objects move; legacy and unknown items survive projection',()=>{
  const scene=input(), unknown={type:'chair',x:5,y:6,passthrough:{future:true}};
  const bound={type:'chair',x:5,y:6,passthrough:{scene_object_id:id}};
  const cfg={passthrough:{scene_id:scene.scene_id},floors:[{objects:[unknown,bound]}]};
  const projected=floorhouseSceneView(cfg,scene);
  assert.equal(projected.floors[0].objects[0],unknown);
  assert.equal(projected.floors[0].objects[1].x,scene.schematic[id].x);
  assert.equal(bound.x,5);assert.equal(floorhouseSceneView(cfg,null),cfg);
});
test('draft hydrates on first accepted GET even when subscribe refresh supersedes open',async()=>{
  const f=fixture(), first=f.make(); await first.open();first.stage(patch(77));await first.close();
  const s=f.make(), pending=[];
  s.client.get=()=>new Promise(resolve=>pending.push(resolve));
  const opening=s.open();await new Promise(resolve=>setImmediate(resolve));
  for(const cb of f.subscribers)cb({scene_id:f.scene.scene_id,revision:f.scene.revision});
  assert.equal(pending.length,2);
  pending[0](structuredClone(f.scene));await opening;
  pending[1](structuredClone(f.scene));await new Promise(resolve=>setImmediate(resolve));
  assert.equal(s.working.schematic[id].x,77);
  assert.equal(s.ops.length,1);
});
test('reload reconciles committed multi-edit prefix and retains the unpublished tail', async()=>{
  const f=fixture(), s=f.make(); await s.open();
  const item='object:fixture';
  s.stage({mode:'create', id:item, kind:'plant', label:'A'});
  s.stage({mode:'rename', id:item, label:'B'});
  const replace=s.client.replace.bind(s.client);
  let release;
  f.wait=new Promise(resolve=>{release=resolve;});
  s.client.replace=async scene=>{await replace(scene);throw Error('lost reply');};
  const saving=s.save();
  s.stage({mode:'rename', id:item, label:'C'});
  release();await assert.rejects(saving,/lost reply/);await s.close();
  const restored=f.make();await restored.open();restored.rebase();
  assert.equal(restored.ops.length,1);
  assert.equal(restored.working.objects.find(row=>row.id===item).label,'C');
  await restored.save();
  assert.equal(f.scene.objects.find(row=>row.id===item).label,'C');
});
test('LAN crypto fallback produces v4 identities; reference updates preserve presentation fields',async()=>{
  const {newSharedObjectId,objectAppearances,bindAppearance,confirmBindingTargets}=await import('./floorhouse-inventory.mjs');
  const {webcrypto}=await import('node:crypto');
  const random={getRandomValues:array=>webcrypto.getRandomValues(array)};
  const uuid=()=>newSharedObjectId(random);
  assert.match(uuid(),/^object:[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
  assert.notEqual(uuid(),uuid());
  const card={floors:[{id:'floor',name:'F',objects:[{type:'plant',x:2,y:4,passthrough:{extension:13}}]}]};
  const linked=bindAppearance(card,objectAppearances(card)[0],id);
  assert.throws(()=>confirmBindingTargets(card,linked,{objects:[]}));
  confirmBindingTargets(card,linked,input());
  const detached=bindAppearance(linked,objectAppearances(linked)[0],null);
  assert.deepEqual(detached,card);
});

test('corrupt retained draft leaves the published scene usable',async()=>{
  const f=fixture(), s=f.make(), published=f.scene.schematic[id].x;
  f.store.set(s.key,'not JSON');
  await s.open();
  assert.equal(s.working.schematic[id].x,published);
  assert.equal(s.ops.length,0);
  assert.equal(f.store.has(s.key),false);
  assert.equal(f.store.get(s.key + ':rejected'),'not JSON');
  assert.match(s.draftWarning,/черновик/i);
  s.stage(patch(66));
  assert.equal(s.working.schematic[id].x,66);
  assert.equal(s.draftWarning,undefined);
});

test('a replaced snapshot at the same revision cannot overwrite publication',async()=>{
  const f=fixture(), first=f.make();
  await first.open(); first.stage(patch(66)); await first.close();
  f.scene.schematic[id].x=42;
  const restored=f.make(); await restored.open();
  await assert.rejects(()=>restored.save(), /сверьте.*сцен/i);
  assert.equal(f.scene.schematic[id].x,42);
  assert.throws(()=>restored.rebase(), /изменился/i);
});


test('unavailable draft quarantine leaves the original bytes intact',async()=>{
  const f=fixture(), s=f.make(), raw='obsolete {draft';
  f.store.set(s.key,raw);
  s.storage.setItem=(key,value)=>{
    if (key === s.key + ':rejected') throw new Error('Storage quota exhausted');
    f.store.set(key,value);
  };
  await s.open();
  assert.equal(f.store.get(s.key),raw);
  assert.equal(s.working.schematic[id].x,f.scene.schematic[id].x);
  s.stage(patch(80));
  assert.equal(s.working.schematic[id].x,80);
  assert.equal(f.store.get(s.key),raw);
  assert.match(s.draftWarning,/памяти/i);
});

test('repeated appearances keep independent fallback geometry through reorders and deletions',()=>{
  const row=x=>({type:'plant',x,y:2,w:1,h:1,passthrough:{scene_object_id:id}});
  const cfg=(...objects)=>({floors:[{id:'floor-a',objects}]});
  const a=row(1), b=row(6), c=row(6);
  assert.equal(changesBoundGeometry(cfg(a),cfg(a,b)),false);
  for (const next of [cfg(a,b,c),cfg(c,a,b),cfg(c,a),cfg(b,c),cfg(a)]) {
    assert.equal(changesBoundGeometry(cfg(a,b,c),next),false);
  }
  assert.equal(changesBoundGeometry(cfg(a,b,c),cfg(a,row(7),c)),true);
  assert.equal(changesBoundGeometry(cfg(a,b,c),cfg(a,a,c)),true);
});

test('fresh binding validation follows unchanged appearances across moves and removals', async()=>{
  const {confirmBindingTargets}=await import('./floorhouse-inventory.mjs');
  const unbound={type:'chair',x:0,y:0};
  const orphan={type:'plant',x:5,y:4,passthrough:{scene_object_id:'object:missing'}};
  const replacement={...unbound,passthrough:{scene_object_id:'object:missing'}};
  const cfg=(...objects)=>({floors:[{id:'f',objects}]});
  const empty={objects:[]};
  confirmBindingTargets(cfg(unbound,orphan),cfg(orphan),empty);
  confirmBindingTargets(cfg(unbound,orphan),cfg(orphan,unbound),empty);
  assert.throws(()=>confirmBindingTargets(cfg(orphan,unbound),cfg(replacement),empty));
  assert.throws(()=>confirmBindingTargets(cfg(orphan),cfg(orphan,{...orphan}),empty));
  assert.throws(()=>confirmBindingTargets(cfg(unbound),cfg(replacement),empty));
});
