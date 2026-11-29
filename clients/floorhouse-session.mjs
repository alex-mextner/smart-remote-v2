import {SpatialSceneClient, withMetricPosition, withSchematic} from './spatial-scene-client.mjs';

import {inventoryEdit} from './floorhouse-inventory.mjs';

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const clone = value => structuredClone(value);

export function applyEdit(scene, edit) {
  if (edit.mode === 'schematic') return withSchematic(scene, edit.id, edit.layout);
  if (edit.mode === 'metric') return withMetricPosition(scene, edit.id, edit.position, edit.measurement);
  return inventoryEdit(scene, edit);
}

function target(scene, edit) {
  const row = scene.objects.find(object => object.id === edit.id);
  if (edit.mode === 'schematic') return scene.schematic?.[edit.id];
  if (edit.mode === 'metric') return row?.metric;
  if (edit.mode === 'rename') return row?.label;
  return [row, scene.schematic?.[edit.id]];
}

export class FloorhouseSession {
  constructor(hass, {sceneId, cardId, dashboard, storage, notify = () => {}}) {
    if (![sceneId, cardId, dashboard].every(value => typeof value === 'string' && value.length)) {
      throw new Error('Scene, dashboard and stable card IDs are required');
    }
    this.client = new SpatialSceneClient(hass);
    this.sceneId = sceneId;
    this.cardId = cardId;
    this.dashboard = dashboard;
    this.key = 'floorhouse.scene.v1:' + JSON.stringify([dashboard, cardId, sceneId]);
    this.storage = storage;
    this.notify = notify;
    this.ops = [];
    this.generation = 0;
    this.refreshSequence = 0;
  }
  async open() {
    const generation = ++this.generation;
    const unsub = await this.client.subscribe(event => {
      if (event.scene_id === this.sceneId && generation === this.generation) {
        this.refresh().catch(error => { if (generation === this.generation) this.notify(error); });
      }
    });
    if (generation !== this.generation) { await unsub(); return; }
    this.unsubscribe = unsub;
    await this.refresh();
  }
  restoreDraft() {
    if (this.hydrated) return;
    this.hydrated = true;
    const record = this.storage?.getItem(this.key);
    if (record) {
      const draft = JSON.parse(record);
      if (draft.base?.scene_id !== this.sceneId || !Array.isArray(draft.ops)) throw new Error('Invalid draft');
      const current = this.base;
      const working = draft.ops.reduce(applyEdit, draft.base);
      this.base = draft.base;
      this.ops = draft.ops;
      this.attempted = draft.attempted;
      this.working = working;
      this.latest = current;
    }
  }
  async close() {
    this.generation++;
    this.refreshSequence++;
    const unsub = this.unsubscribe;
    this.unsubscribe = null;
    if (unsub) await unsub();
  }
  async refresh() {
    const seq = ++this.refreshSequence;
    const fresh = await this.client.get();
    if (seq !== this.refreshSequence) return;
    if (fresh.scene_id !== this.sceneId) throw new Error('Подключена другая сцена');
    if (this.latest && fresh.revision < this.latest.revision) return;
    this.latest = fresh;
    if (!this.ops.length && !this.saving) this.working = this.base = fresh;
    this.restoreDraft();
    this.notify();
  }
  stage(edit) {
    const copy = clone(edit);
    this.working = applyEdit(this.working, copy);
    this.ops.push(copy);
    this.persist();
    this.notify();
  }
  persist() {
    if (!this.ops.length) this.storage?.removeItem(this.key);
    else this.storage?.setItem(this.key, JSON.stringify({base:this.base, ops:this.ops, attempted:this.attempted}));
  }
  rebase() {
    let old = this.base, next = this.latest;
    const attempted = this.ops.slice(0, this.attempted || 0);
    const submitted = attempted.reduce(applyEdit, old);
    const accepted = next.revision > old.revision && attempted.every(edit => same(target(submitted, edit), target(next, edit)));
    const pending = accepted ? this.ops.slice(attempted.length) : this.ops;
    if (accepted) old = submitted;
    const remaining = [];
    for (const edit of pending) {
      const applied = applyEdit(old, edit);
      const current = target(next, edit);
      if (!same(target(applied, edit), current)) {
        if (!same(target(old, edit), current)) throw new Error('Объект изменился. Сверьте черновик с опубликованной сценой');
        next = applyEdit(next, edit);
        remaining.push(edit);
      }
      old = applied;
    }
    this.attempted = 0;
    this.ops = remaining;
    this.working = next;
    this.base = this.latest;
    this.persist();
    this.notify();
  }
  discard() {
    if (this.saving) throw new Error('Сохранение ещё выполняется');
    this.attempted = 0;
    this.ops = [];
    this.working = this.base = this.latest;
    this.persist();
    this.notify();
  }
  async save() {
    if (this.saving || !this.ops.length) return;
    if (this.base.revision !== this.latest.revision) throw new Error('Проверьте новую ревизию перед сохранением');
    const count = this.ops.length, generation = this.generation;
    this.attempted = count;
    this.persist();
    this.saving = true;
    this.notify();
    try {
      const saved = await this.client.replace(this.working);
      if (generation !== this.generation) return;
      this.attempted = 0;
      this.ops = this.ops.slice(count);
      this.base = saved;
      if (this.latest.revision <= saved.revision) this.latest = saved;
      this.working = this.ops.length ? this.ops.reduce(applyEdit, saved) : this.latest;
      if (!this.ops.length) this.base = this.latest;
      this.persist();
    } catch (error) {
      if (generation === this.generation) await this.refresh();
      throw error;
    } finally {
      this.saving = false;
      if (generation === this.generation) this.notify();
    }
  }
}
