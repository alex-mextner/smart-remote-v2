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
  const objects = config => (config?.floors ?? []).flatMap(floor => floor.objects ?? []);
  const previous = new Map(objects(before).map(o => [o.passthrough?.scene_object_id, o]));
  previous.delete(undefined);
  return objects(after).some(object => {
    const old = previous.get(object.passthrough?.scene_object_id);
    return old && ['x','y','w','h','rot'].some(key => old[key] !== object[key]);
  });
}
