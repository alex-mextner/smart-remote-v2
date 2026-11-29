import {SpatialSceneClient, withMetricPosition, withSchematic} from './spatial-scene-client.mjs';

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const clone = value => structuredClone(value);

export function applyEdit(scene, edit) {
  return edit.mode === 'schematic'
    ? withSchematic(scene, edit.id, edit.layout)
    : withMetricPosition(scene, edit.id, edit.position, edit.measurement);
}

function target(scene, edit) {
  return edit.mode === 'schematic' ? scene.schematic?.[edit.id] :
    scene.objects.find(row => row.id === edit.id)?.metric;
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
    else this.storage?.setItem(this.key, JSON.stringify({base:this.base, ops:this.ops}));
  }
  rebase() {
    let old = this.base, next = this.latest;
    for (const edit of this.ops) {
      if (!same(target(old, edit), target(next, edit))) throw new Error('Геометрия этого объекта изменилась. Сверьте черновик с опубликованной сценой');
      old = applyEdit(old, edit);
      next = applyEdit(next, edit);
    }
    this.working = next;
    this.base = this.latest;
    this.persist();
    this.notify();
  }
  discard() {
    if (this.saving) throw new Error('Сохранение ещё выполняется');
    this.ops = [];
    this.working = this.base = this.latest;
    this.persist();
    this.notify();
  }
  async save() {
    if (this.saving || !this.ops.length) return;
    if (this.base.revision !== this.latest.revision) throw new Error('Проверьте новую ревизию перед сохранением');
    const count = this.ops.length, generation = this.generation;
    this.saving = true;
    this.notify();
    try {
      const saved = await this.client.replace(this.working);
      if (generation !== this.generation) return;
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
