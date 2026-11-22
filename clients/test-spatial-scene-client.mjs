import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync } from 'node:fs';
import { SpatialSceneClient, withSchematic, withMetricPosition } from './spatial-scene-client.mjs';

const scene = () => ({schema_version:1, scene_id:'scene:fixture', revision:9, units:'m',
  objects:[{id:'plant:1',kind:'plant',metric:{frame_id:'room',position_m:[1,2],accuracy_m:.05,
    provenance:{method:'survey',source_id:'ruler',timestamp:10,clock_id:'survey'}, custom:'keep'}}],
  schematic:{'plant:1':{x:20,y:30,width:9,height:12,editor_extension:{group:'living'}}},
  editor_extension:{layers:['lighting','plants']}});

test('schematic movement preserves physical geometry, unknown editor data, and original scene', () => {
  const before=scene(); const after=withSchematic(before,'plant:1',{x:50,y:60});
  assert.deepEqual(after.objects,before.objects);
  assert.equal(after.schematic['plant:1'].x,50);
  assert.equal(before.schematic['plant:1'].x,20);
  assert.deepEqual(after.schematic['plant:1'].editor_extension,{group:'living'});
  assert.deepEqual(after.editor_extension,before.editor_extension);
  assert.equal(after.revision,9);
});

test('metric edit retains unknown height and provenance without moving dashboard', () => {
  const before=scene(); const after=withMetricPosition(before,'plant:1',[3,4],{
    frame_id:'room',accuracy_m:.1,provenance:{method:'survey',source_id:'laser',timestamp:20,clock_id:'survey'}});
  assert.deepEqual(after.objects[0].metric.position_m,[3,4]);
  assert.deepEqual(after.schematic,before.schematic);
  assert.equal(after.objects[0].metric.custom,'keep');
  assert.equal(before.objects[0].metric.provenance.source_id,'ruler');
});

test('schematic cannot smuggle physical coordinates; invalid metric data is rejected', () => {
  assert.throws(()=>withSchematic(scene(),'plant:1',{position_m:[0,0,0]}));
  assert.throws(()=>withSchematic(scene(),'missing',{x:1}));
  assert.throws(()=>withMetricPosition(scene(),'plant:1',[NaN,2],{}));
  assert.throws(()=>withMetricPosition(scene(),'plant:1',[1,2,3],{frame_id:'room',accuracy_m:0.1}));
});

test('CAS conflict remains visible; client never retries old scene under new revision', async () => {
  const requests=[]; const err=Object.assign(new Error('conflict'),{code:'revision_conflict'});
  const client = new SpatialSceneClient({callWS:async msg=>{requests.push(msg);throw err;}});
  await assert.rejects(()=>client.replace(scene()), e=>e===err);
  assert.equal(requests.length,1);
  assert.equal(requests[0].expected_revision,9);
  assert.equal(requests[0].scene.scene_id,'scene:fixture');
});

test('API supports metric projection, nearby, and subscription disposal using HA connection', async () => {
  const requests=[]; let disposed=false; let callback;
  const client = new SpatialSceneClient({callWS:async msg=>{requests.push(msg);return {revision:10};},
    connection:{subscribeMessage:async (cb,msg)=>{callback=cb;requests.push(msg);return ()=>{disposed=true;};}}});
  await client.get({projection:true});
  await client.nearby({origin:[1,2,3],radius_m:2,frame_id:'room',kind:'plant'});
  const notices=[]; const stop=await client.subscribe(e=>notices.push(e));
  callback({revision:11}); stop();
  assert.equal(requests[0].projection,true);
  assert.equal(requests[1].type,'spatial_scene/nearby');
  assert.equal(requests[2].type,'spatial_scene/subscribe');
  assert.deepEqual(notices,[{revision:11}]); assert.equal(disposed,true);
});

test('real fixture refuses frame or dimensionality changes with dependent geometry', () => {
  const full=JSON.parse(readFileSync(new URL('../examples/scene.json',import.meta.url)));
  const p={method:'survey',source_id:'laser',timestamp:20,clock_id:'survey'};
  assert.throws(()=>withMetricPosition(full,'plant:fern',[1.2,2.4],{
    frame_id:'room:demo',accuracy_m:.1,provenance:p}),/dimension/);
  assert.throws(()=>withMetricPosition(full,'plant:fern',[1.2,2.4,.8],{
    frame_id:'sensor:demo',accuracy_m:.1,provenance:p}),/frame/);
});

test('moving a measured object also translates its aim points in the same frame', () => {
  const full=JSON.parse(readFileSync(new URL('../examples/scene.json',import.meta.url)));
  const before=full.objects.find(o=>o.id==='plant:fern').metric;
  const moved=before.position_m.map((v,i)=>v+[.2,.4,.1][i]);
  const result=withMetricPosition(full,'plant:fern',moved,{
    frame_id:before.frame_id,accuracy_m:.1,
    provenance:{method:'survey',source_id:'laser',timestamp:20,clock_id:'survey'}});
  const after=result.objects.find(o=>o.id==='plant:fern').metric;
  for (let i=0;i<before.aim_points.length;i++) {
    for (let axis=0;axis<3;axis++) {
      assert.ok(Math.abs(after.aim_points[i].position_m[axis]-before.aim_points[i].position_m[axis]-[.2,.4,.1][axis])<1e-12);
    }
  }
  assert.deepEqual(after.dimensions_m,before.dimensions_m);
});
