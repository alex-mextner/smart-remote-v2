/** Universal scene client for a Home Assistant frontend or FloorHouse.
 * Pass the existing authenticated `hass` object; no tokens or separate backend.
 * A schematic edit never writes metric geometry, and conflicts are never hidden.
 */

const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const identifier = value => typeof value === 'string' && value.trim() !== '' && value.length <= 256;

function checkedScene(scene) {
  if (!object(scene) || scene.schema_version !== 1 || !identifier(scene.scene_id) ||
      !Number.isSafeInteger(scene.revision) || scene.revision < 1 || !Array.isArray(scene.objects)) {
    throw new TypeError('A complete versioned scene is required');
  }
  return structuredClone(scene);
}

function findObject(scene, id) {
  const found = scene.objects.find(row => row.id === id);
  if (!found) throw new RangeError('Unknown object ID');
  return found;
}

export function withSchematic(scene, objectId, patch) {
  const next=checkedScene(scene); findObject(next,objectId);
  const allowed=new Set(['x','y','width','height','rotation_deg']);
  if (!object(patch) || Object.keys(patch).some(key=>!allowed.has(key)) ||
      Object.values(patch).some(value=>!finite(value))) throw new TypeError('Invalid schematic patch');
  for (const key of ['width','height']) {
    if (key in patch && patch[key] <= 0) throw new RangeError('Schematic dimensions must be positive');
  }
  next.schematic ??= {};
  if (!object(next.schematic)) throw new TypeError('Invalid schematic container');
  const previous=Object.hasOwn(next.schematic,objectId) ? next.schematic[objectId] : {};
  if (!object(previous)) throw new TypeError('Invalid schematic item');
  const layout={...previous,...patch};
  if (['x','y','width','height'].some(key=>!finite(layout[key]))) {
    throw new TypeError('A new schematic item needs x, y, width and height');
  }
  // A legal object ID could coincide with a JavaScript prototype property.
  Object.defineProperty(next.schematic,objectId,{value:layout,
    enumerable:true,writable:true,configurable:true});
  return next;
}

function checkedMeasurement(measurement) {
  if (!object(measurement) || !identifier(measurement.frame_id) ||
      !finite(measurement.accuracy_m) || measurement.accuracy_m < 0) {
    throw new TypeError('A frame and declared measurement error are required');
  }
  const p=measurement.provenance;
  if (!object(p) || !identifier(p.method) || !identifier(p.source_id) ||
      !identifier(p.clock_id) || !finite(p.timestamp) || p.timestamp < 0) {
    throw new TypeError('Measurement provenance is required');
  }
  return p;
}

export function withMetricPosition(scene, objectId, position_m, measurement) {
  const next=checkedScene(scene); const row=findObject(next,objectId);
  if (!Array.isArray(position_m) || ![2,3].includes(position_m.length) || !position_m.every(finite)) {
    throw new TypeError('Position must have two or three finite components in metres');
  }
  const p=checkedMeasurement(measurement);
  const old=row.metric;
  if (old && old.frame_id !== measurement.frame_id) {
    throw new TypeError('A frame change needs an explicit transform of the whole metric geometry');
  }
  if (old && old.position_m?.length !== position_m.length &&
      ['dimensions_m','aim_points','quaternion_wxyz'].some(key=>key in old)) {
    throw new TypeError('A dimension change needs explicit replacement of dependent metric geometry');
  }
  row.metric={...(row.metric ?? {}),position_m:[...position_m],frame_id:measurement.frame_id,
    accuracy_m:measurement.accuracy_m,provenance:structuredClone(p)};
  if (old?.aim_points) {
    // Moving an object in the same frame translates its rigid aim geometry too.
    const delta=position_m.map((value,index)=>value-old.position_m[index]);
    row.metric.aim_points=old.aim_points.map(point=>({...point,
      position_m:point.position_m.map((value,index)=>value+delta[index])}));
  }
  return next;
}

export class SpatialSceneClient {
  constructor(hass) {
    if (!hass || typeof hass.callWS !== 'function') throw new TypeError('An authenticated HA frontend object is required');
    this.hass=hass;
  }
  get({projection=false}={}) {
    if (typeof projection !== 'boolean') throw new TypeError('projection must be boolean');
    return this.hass.callWS({type:'spatial_scene/get',projection});
  }
  replace(scene) {
    const copy=checkedScene(scene);
    return this.hass.callWS({type:'spatial_scene/replace',expected_revision:copy.revision,scene:copy});
  }
  nearby({origin,radius_m,frame_id,kind}) {
    if (!Array.isArray(origin) || ![2,3].includes(origin.length) || !origin.every(finite) ||
        !finite(radius_m) || radius_m <= 0 || !identifier(frame_id) ||
        (kind !== undefined && !identifier(kind))) throw new TypeError('Invalid nearby query');
    return this.hass.callWS({type:'spatial_scene/nearby',origin:[...origin],radius_m,frame_id,
      ...(kind === undefined ? {} : {kind})});
  }
  subscribe(callback) {
    if (typeof callback !== 'function' || typeof this.hass.connection?.subscribeMessage !== 'function') {
      throw new TypeError('HA subscription connection and callback are required');
    }
    return this.hass.connection.subscribeMessage(callback,{type:'spatial_scene/subscribe'});
  }
}
