import {InventoryPanel} from './floorhouse-inventory-panel.mjs';
import {newBindingIds, confirmBindingTargets} from './floorhouse-inventory.mjs';
import {FloorhouseSession} from './floorhouse-session.mjs';

const template = document.createElement('template');
template.innerHTML = `
<style>
:host([hidden]){display:none}:host{display:block;font:inherit;color:inherit}section{border:1px solid var(--divider-color,#bbb);border-radius:.6em;padding:.75em;display:grid;grid-template-columns:minmax(0,1fr);gap:.65em}
h3,p{margin:0}label{display:grid;grid-template-columns:minmax(0,1fr);min-width:0;max-width:100%;gap:.2em}.row,.fields{display:flex;flex-wrap:wrap;gap:.5em;align-items:end}.fields label{flex:1 1 7em}
input,select,button{font:inherit;max-width:100%;box-sizing:border-box;min-height:2.25em}.fields input,.fields select{width:100%}button{cursor:pointer}
[hidden]{display:none!important}.pad{height:7em;position:relative;border:1px dashed currentColor;overflow:hidden;touch-action:none}
.handle{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);touch-action:none;user-select:none}
pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:12em;overflow:auto}
</style>
<section><h3>Общая сцена</h3><output id="status" role="status">Загрузка…</output>
<div class="row"><label>Объект<select id="object"></select></label><label>Режим<select id="mode"><option value="schematic">План</option><option value="metric">Измерения</option></select></label></div>
<div id="inventory"></div>
<form id="form" hidden><div id="fields" class="fields"></div><div class="pad" id="pad"><button type="button" class="handle">Переместить</button></div>
<button>В черновик</button></form>
<div class="row"><button id="save">Сохранить сцену</button><button id="merge">Сверить ревизии</button><button id="discard">Отбросить черновик</button><button id="import-legacy" hidden>Восстановить старый черновик</button></div>
<details><summary>Найти растения рядом с объектом</summary><label>Радиус, м<input id="radius" type="number" min=".001" step="any" value="3"></label><button id="near">Найти</button><pre id="results"></pre></details>
<details><summary>Черновик и опубликованная сцена</summary><pre id="diff"></pre></details></section>`;

function plantSummary(row) {
  const geometryAge = row.geometry_age_s == null ? 'возраст измерения неизвестен' :
    'измерено ' + Math.round(row.geometry_age_s) + ' с назад';
  const values = Object.entries(row.readings ?? {}).map(([name, reading]) => {
    const value = reading.value == null ? 'нет данных' : [reading.value, reading.unit].filter(Boolean).join(' ');
    const age = reading.age_s == null ? '' : ', обновлено ' + Math.round(reading.age_s) + ' с назад';
    return name + ': ' + value + age;
  });
  return [row.label, row.distance_m.toFixed(2) + ' м', geometryAge, ...values].join(' · ');
}

export class FloorhouseSceneEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:'open'}).append(template.content.cloneNode(true));
    this.$ = id => this.shadowRoot.getElementById(id);
    this.inventory = new InventoryPanel(this,this.$('inventory'));
    this.$('object').onchange = () => {this.invalidateQuery(); this.fields(); this.inventory.selectionChanged();};
    this.$('radius').oninput = () => this.invalidateQuery();
    this.$('mode').onchange = () => this.fields();
    this.$('form').onsubmit = event => {event.preventDefault(); this.run(() => this.stage());};
    this.$('save').onclick = () => this.run(() => this.session.save());
    this.$('merge').onclick = () => this.run(async () => {await this.session.refresh(); this.session.rebase();});
    this.$('discard').onclick = () => this.run(() => {this.session.discard(); this.fields();});
    this.$('import-legacy').onclick = () => this.run(() => this.session.importLegacyDraft());
    this.$('near').onclick = () => this.run(() => this.nearby());
    this.drag();
  }
  set context(value) {
    const prior = this._context;
    this._context = value;
    if (!prior || value?.hass?.connection !== prior?.hass?.connection ||
      ['sceneId','cardId','dashboard'].some(key => value?.[key] !== prior?.[key])) {
      if (this.isConnected) this.connect();
    }
    this.permissions();
    this.inventory.sync();
  }
  connectedCallback() { this.connect(); }
  disconnectedCallback() { this.stop(); }
  stop() {
    const old = this.session;
    this.endPlanDrag?.();
    this.session = undefined;
    this.generation = (this.generation ?? 0)+1;
    old?.close().catch(() => {});
  }
  connect() {
    this.stop();
    const c = this._context;
    const gen = this.generation;
    this.$('results').textContent = '';
    this.$('diff').textContent = '';
    this.$('fields').replaceChildren();
    this.$('object').replaceChildren();
    this.$('status').textContent = 'Загрузка…';
    this.lastScene = undefined;
    this.fieldsKey = undefined;
    for (const id of ['save','merge','discard','near']) this.$(id).disabled = true;
    this.$('import-legacy').hidden = true;
    if (!c?.hass) {
      this.$('status').textContent = 'Нет подключения к общей сцене';
      return;
    }
    let storage, legacyStorage;
    try { storage = window.sessionStorage; } catch { /* storage may be disabled */ }
    try { legacyStorage = window.localStorage; } catch { /* storage may be disabled */ }
    this.run(async () => {
      this.session = new FloorhouseSession(c.hass,{...c, storage, legacyStorage, notify:error => {
        if (gen !== this.generation) return;
        if (error) this.$('status').textContent = error.message ?? String(error);
        else this.update();
      }});
      await this.session.open();
    });
  }
  permissions() {
    const readOnly = !this._context?.hass?.user?.is_admin;
    this.$('form').hidden = readOnly || !this.$('object').value;
    for(const id of ['save','discard','merge']) this.$(id).hidden = readOnly;
  }
  async run(fn) {
    const gen = this.generation;
    try { await fn(); } catch (error) {
      if (gen === this.generation) this.$('status').textContent = error.message ?? String(error);
    }
  }
  update() {
    const s = this.session;
    if (!s?.working) return;
    if (this.lastScene !== s.latest) {
      if (this.lastScene?.revision !== s.latest.revision) this.invalidateQuery();
      this.lastScene = s.latest;
      this.dispatchEvent(new CustomEvent('floorhouse-scene',{detail:s.latest}));
    }
    this.emitDraft(s.working);
    const select = this.$('object'), id = select.value;
    select.replaceChildren(...s.working.objects.map(row => new Option(row.label ?? row.id,row.id)));
    if (s.working.objects.some(o => o.id === id)) select.value=id;
    const stale = s.stale;
    this.$('status').textContent = [
      'Ревизия ' + s.latest.revision,
      stale && 'Черновик устарел',
      s.ops.length && 'Есть правки',
      s.draftWarning,
    ].filter(Boolean).join(' · ');
    this.$('save').disabled = !s.ops.length || stale || s.saving;
    this.$('discard').disabled = !s.ops.length || s.saving;
    this.$('merge').disabled = !stale || s.saving;
    this.$('near').disabled = false;
    this.$('import-legacy').hidden = !this._context.hass.user?.is_admin || !s.canImportLegacyDraft;
    this.$('diff').textContent = s.ops.length ? JSON.stringify({base:s.base.revision, edits:s.ops, latest:s.latest.revision,
      published:s.latest.objects.find(o=>o.id===select.value), schematic:s.latest.schematic?.[select.value]},null,2) : '';
    const selected = s.working.objects.find(row=>row.id===select.value);
    const key = JSON.stringify([select.value,s.base.revision,s.ops.length,
      selected?.metric,s.working.schematic?.[select.value]]);
    if (this.fieldsKey !== key) { this.fieldsKey=key; this.fields(); }
    this.permissions();
    this.inventory.sync();
  }
  fields() {
    const scene = this.session?.working, row = scene?.objects.find(o=>o.id===this.$('object').value);
    const group = this.$('fields');
    group.replaceChildren();
    if (!row) { this.$('pad').hidden = true; return; }
    const layout = scene.schematic?.[row.id] ?? {}, m = row.metric ?? {};
    const metric = this.$('mode').value === 'metric';
    this.$('pad').hidden = metric;
    const add = (name,title,value,optional=false,type='number') => {
      const label=document.createElement('label'), input=document.createElement('input');
      label.textContent=title; input.name=name; input.type=type; input.required=!optional;
      if(type==='number') input.step='any';
      input.value=value ?? ''; label.append(input); group.append(label);
      return input;
    };
    if (!metric) {
      for(const [key,title] of [['x','X'],['y','Y'],['width','Ширина'],['height','Высота'],['rotation_deg','Поворот, °']])
        add(key,title,layout[key],key==='rotation_deg');
      return;
    }
    const coordinates = ['X','Y','Z'].map((key,index)=>add(key,key+' (м)',m.position_m?.[index],index===2));
    const label=document.createElement('label'), frame=document.createElement('select');
    label.textContent='Система координат'; frame.name='frame_id';
    frame.append(...scene.frames.map(f=>new Option(f.id,f.id)));
    frame.value=m.frame_id ?? scene.root_frame_id; label.append(frame); group.append(label);
    add('accuracy_m','Погрешность, м',m.accuracy_m); add('method','Метод',m.provenance?.method,false,'text');
    add('source_id','Источник',m.provenance?.source_id,false,'text');
    const timestamp = add('timestamp','Время измерения',m.provenance?.timestamp);
    for (const coordinate of coordinates) {
      coordinate.oninput = () => { timestamp.value = ''; };
    }
    add('clock_id','Шкала времени',m.provenance?.clock_id,false,'text');
  }
  stage() {
    if(!this._context.hass.user?.is_admin) throw new Error('Для записи нужны права администратора');
    const f = new FormData(this.$('form')), id=this.$('object').value, mode=this.$('mode').value;
    if(mode==='schematic') {
      const layout=Object.fromEntries([...f].filter(([,v])=>v!=='').map(([k,v])=>[k,Number(v)]));
      this.session.stage({mode,id,layout});
    } else {
      if (!f.get('timestamp')) throw new Error('Укажите время измерения изменённых координат');
      const position=['X','Y','Z'].filter(k=>f.get(k)!=='').map(k=>Number(f.get(k)));
      this.session.stage({mode,id,position,measurement:{frame_id:f.get('frame_id'),accuracy_m:Number(f.get('accuracy_m')),
        provenance:{method:f.get('method'),source_id:f.get('source_id'),timestamp:Number(f.get('timestamp')),clock_id:f.get('clock_id')}}});
    }
  }
  drag() {
    const pad=this.$('pad'), handle=pad.querySelector('button');
    let start;
    handle.onpointerdown = e => {
      const form=this.$('form');
      if (!form.elements.x || !form.elements.y || !form.reportValidity() || !this._context?.hass?.user?.is_admin) return;
      start={clientX:e.clientX,clientY:e.clientY,x:form.elements.x.valueAsNumber,y:form.elements.y.valueAsNumber,id:e.pointerId};
      handle.setPointerCapture(e.pointerId);
    };
    handle.onpointermove = e => {
      if (!start || start.id!==e.pointerId || !this.$('form').elements.x) return;
      const scale=this._context?.cellPx || 32;
      this.$('form').elements.x.value=start.x+Math.round((e.clientX-start.clientX)/scale);
      this.$('form').elements.y.value=start.y+Math.round((e.clientY-start.clientY)/scale);
    };
    handle.onpointerup = e => {
      if(start?.id!==e.pointerId) return;
      const changed=this.$('form').elements.x.valueAsNumber!==start.x || this.$('form').elements.y.valueAsNumber!==start.y;
      start=null;
      if(changed) this.run(()=>this.stage());
    };
    handle.onpointercancel = () => {start=null;this.fields();};
  }
  emitDraft(scene) {
    if(!this.session) return;
    const {cardId,dashboard}=this.session;
    this.dispatchEvent(new CustomEvent('floorhouse-scene-draft',{detail:{scene,cardId,dashboard}}));
  }
  startObjectDrag(event, id, cell, appearance) {
    const s=this.session;
    if (!s?.working?.objects.some(row=>row.id===id)) return false;
    const layout=s.working.schematic?.[id] ?? appearance;
    if (!layout || !this._context?.hass.user?.is_admin || !(cell>0)) return false;
    if (event.button !== 0) return false;
    event.preventDefault();
    event.stopPropagation();
    this.endPlanDrag?.();
    if(this.$('object').value!==id) this.invalidateQuery();
    this.$('object').value=id;
    this.$('mode').value='schematic';
    this.fields();
    const base=s.working, startX=event.clientX, startY=event.clientY;
    const delta=(pixel,start)=>Math.round((pixel-start)/cell*4)/4;
    const values=e=>({x:layout.x+delta(e.clientX,startX),y:layout.y+delta(e.clientY,startY)});
    const move=e=>{
      if(e.pointerId!==event.pointerId || s.working!==base) return;
      this.emitDraft({...base,schematic:{...base.schematic,[id]:{...layout,...values(e)}}});
    };
    const stop=()=>{
      document.removeEventListener('pointermove',move);
      document.removeEventListener('pointerup',finish);
      document.removeEventListener('pointercancel',cancel);
      this.endPlanDrag=null;
      this.emitDraft(s.working);
    };
    const finish=e=>{
      if(e.pointerId!==event.pointerId) return;
      stop();
      if(s.working!==base) return;
      const point=values(e);
      if(point.x!==layout.x || point.y!==layout.y) this.run(()=>s.stage({mode:'schematic',id,layout:base.schematic?.[id] ? point : {...layout,...point}}));
    };
    const cancel=e=>{if(e.pointerId===event.pointerId) stop();};
    this.endPlanDrag=stop;
    document.addEventListener('pointermove',move);
    document.addEventListener('pointerup',finish);
    document.addEventListener('pointercancel',cancel);
    return true;
  }
  async validateBindingSave(before, after) {
    if (!newBindingIds(before,after).length) return;
    const session = this.session;
    if (!session) throw new Error('Проверьте соединение с общей сценой перед сохранением привязки');
    const fresh = await session.client.get();
    if (this.session !== session || fresh.scene_id !== session.sceneId) throw new Error('Карточка сменилась');
    confirmBindingTargets(before,after,session.latest.revision > fresh.revision ? session.latest : fresh);
  }
  openInventory(floorId,index) { this.inventory.open(floorId,index); }
  async saveDraft() {
    const s=this.session;
    if (!s?.ops.length) return false;
    if (s.saving) throw new Error('Сцена уже сохраняется');
    await s.save();
    return true;
  }
  invalidateQuery() {
    this.querySequence = (this.querySequence ?? 0) + 1;
    this.$('results').textContent = '';
  }
  async nearby() {
    this.invalidateQuery();
    const seq=this.querySequence;
    const s=this.session, scene=s.latest, id=this.$('object').value, m=scene.objects.find(o=>o.id===id)?.metric;
    if(!m) throw new Error('Сначала укажите измеренную точку объекта');
    const rows=await s.client.nearby({origin:m.position_m,radius_m:this.$('radius').valueAsNumber,frame_id:m.frame_id,kind:'plant'});
    if(seq!==this.querySequence || s!==this.session || this.$('object').value!==id) return;
    this.$('results').textContent = rows.length ? rows.map(plantSummary).join('\n') : 'Растений в радиусе нет';
  }
}
if (!customElements.get('floorhouse-scene-editor')) customElements.define('floorhouse-scene-editor',FloorhouseSceneEditor);
