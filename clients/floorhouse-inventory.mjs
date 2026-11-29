/** Shared object identity is independent of local FloorHouse appearances. */
function text(value, name) {
  if (typeof value !== 'string' || !value.trim() || value.length > 256 ||
      Array.from(value).some(character => character.codePointAt(0) < 32)) {
    throw new TypeError('Недопустимое поле: ' + name);
  }
  return value.trim();
}

export function inventoryEdit(scene, edit) {
  const id = text(edit.id, 'идентификатор');
  const next = structuredClone(scene);
  const index = next.objects.findIndex(object => object.id === id);
  if (edit.mode === 'create') {
    if (index !== -1) throw new Error('Объект с этим идентификатором уже существует');
    next.objects.push({id, kind:text(edit.kind, 'тип'), label:text(edit.label, 'название'), capabilities:[]});
    return next;
  }
  if (index === -1) throw new Error('Общий объект уже удалён');
  if (edit.mode === 'rename') {
    next.objects[index].label = text(edit.label, 'название');
  } else if (edit.mode === 'delete') {
    next.objects.splice(index, 1);
    if (next.schematic) delete next.schematic[id];
  } else {
    throw new TypeError('Неизвестная операция редактора');
  }
  return next;
}

export function objectAppearances(config) {
  return (config?.floors ?? []).flatMap(floor => (floor.objects ?? []).map((object,index) => ({
    floorId:floor.id, index, fingerprint:JSON.stringify(object),
    label:floor.name + ' · ' + (index+1) + ' · ' + object.type,
    boundId:object.passthrough?.scene_object_id,
  })));
}

export function bindAppearance(config, selected, id) {
  const floor = config?.floors.find(item => item.id === selected.floorId);
  const item = floor?.objects?.[selected.index];
  if (!item || JSON.stringify(item) !== selected.fingerprint) throw new Error('Элемент плана изменился. Выберите его заново');
  const next = structuredClone(config);
  const changed = next.floors.find(row=>row.id === selected.floorId).objects[selected.index];
  const passthrough = {...changed.passthrough};
  if (id === null) delete passthrough.scene_object_id;
  else passthrough.scene_object_id = text(id, 'идентификатор');
  if (Object.keys(passthrough).length) changed.passthrough = passthrough;
  else delete changed.passthrough;
  return next;
}

export function confirmBindingTargets(savedConfig, pendingConfig, published) {
  const known = new Set(published?.objects.map(row=>row.id) ?? []);
  for (const id of newBindingIds(savedConfig,pendingConfig)) {
    if (!known.has(id)) {
      throw new Error('Объект привязки отсутствует в опубликованной сцене. Выберите другой объект либо отвяжите элемент');
    }
  }
}

export function newSharedObjectId(random = globalThis.crypto) {
  if (typeof random?.randomUUID === 'function') return 'object:' + random.randomUUID();
  if (typeof random?.getRandomValues !== 'function') throw new Error('Браузер не поддерживает безопасные идентификаторы');
  const bytes = random.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const h = Array.from(bytes, b => b.toString(16).padStart(2,'0')).join('');
  return 'object:' + [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join('-');
}

export function newBindingIds(savedConfig, pendingConfig) {
  const key = row => JSON.stringify([row.floorId,row.fingerprint]);
  const saved = new Map();
  for (const row of objectAppearances(savedConfig)) {
    if (row.boundId) saved.set(key(row),(saved.get(key(row)) ?? 0)+1);
  }
  const added = [];
  for (const row of objectAppearances(pendingConfig)) {
    if (!row.boundId) continue;
    const signature = key(row);
    const remaining = saved.get(signature) ?? 0;
    if (remaining) saved.set(signature,remaining-1);
    else added.push(row.boundId);
  }
  return added;
}
