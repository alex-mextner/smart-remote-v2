/** Project only explicitly bound floor objects. Grid units and their origin are
 * chosen in the private schematic; no physical geometry is consulted. */
export function floorhouseSceneView(config, scene) {
  if (!scene || config?.passthrough?.scene_id !== scene.scene_id) return config;
  function project(item) {
    const id = item.passthrough?.scene_object_id;
    if (typeof id !== 'string' || !Object.hasOwn(scene.schematic ?? {}, id)) return item;
    const s = scene.schematic[id];
    if (item.type === 'light') {
      const light = {...item, x:s.x, y:s.y};
      if (item.polyline) light.polyline = item.polyline.map(([x,y]) => [x+s.x-item.x,y+s.y-item.y]);
      return light;
    }
    return {...item, x:s.x, y:s.y, w:s.width, h:s.height, rot:s.rotation_deg ?? item.rot};
  }
  return {...config, floors:config.floors.map(floor => !floor.objects ? floor :
    {...floor,objects:floor.objects.map(project)})};
}
