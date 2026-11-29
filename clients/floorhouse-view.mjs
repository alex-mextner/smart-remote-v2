/** Project only explicitly bound floor objects. Grid units and their origin are
 * chosen in the private schematic; no physical geometry is consulted. */
export function floorhouseSceneView(config, scene) {
  if (!scene || config?.passthrough?.scene_id !== scene.scene_id) return config;
  const labels = new Map(scene.objects.map(o=>[o.id,o.label]));
  function project(item) {
    const id = item.passthrough?.scene_object_id;
    if (typeof id !== 'string') return item;
    const sceneLabel = labels.get(id);
    if (!sceneLabel) return {...item,scene_label:'Связанный объект отсутствует'};
    if (!Object.hasOwn(scene.schematic ?? {}, id)) return {...item,scene_label:sceneLabel};
    const s = scene.schematic[id];
    if (item.type === 'light') {
      const light = {...item, scene_label:sceneLabel, x:s.x, y:s.y};
      if (item.polyline) light.polyline = item.polyline.map(([x,y]) => [x+s.x-item.x,y+s.y-item.y]);
      return light;
    }
    return {...item, scene_label:sceneLabel, x:s.x, y:s.y, w:s.width, h:s.height, rot:s.rotation_deg ?? item.rot};
  }
  return {...config, floors:config.floors.map(floor => !floor.objects ? floor :
    {...floor,objects:floor.objects.map(project)})};
}

/** Legacy grouped moves/rotations must never silently alter fallback coordinates
 * that a shared display would ignore. Explicit YAML imports still round-trip. */
export function changesBoundGeometry(before, after) {
  const counts = new Map();
  function count(config, delta) {
    for (const floor of config?.floors ?? []) {
      for (const row of floor.objects ?? []) {
        const id = row.passthrough?.scene_object_id;
        if (!id) continue;
        const identity = JSON.stringify([floor.id,id,row.type,row.entity_id,row.passthrough?.id]);
        if (!counts.has(identity)) counts.set(identity,new Map());
        const group = counts.get(identity);
        const geometry = JSON.stringify([row.x,row.y,row.w,row.h,row.rot]);
        group.set(geometry,(group.get(geometry) ?? 0)+delta);
      }
    }
  }
  count(before,-1);
  count(after,1);
  // A pure insertion or removal has only one sign; a changed fallback
  // removes an old shape and adds a new one to the same appearance group.
  for (const group of counts.values()) {
    const changes = [...group.values()];
    if (changes.some(value=>value<0) && changes.some(value=>value>0)) return true;
  }
  return false;
}
