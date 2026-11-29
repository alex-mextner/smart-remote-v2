import {newSharedObjectId, objectAppearances} from './floorhouse-inventory.mjs';

const viewKey = view => JSON.stringify([view.floorId, view.index]);
const template = document.createElement('template');
template.innerHTML = `<details><summary>Общие объекты и привязки</summary>
<div class="row">
<label>Название<input id="shared-name" maxlength="256" autocomplete="off"></label>
<label>Тип нового объекта<input id="shared-kind" maxlength="256" value="plant"></label>
<button id="create-shared">Создать общий объект</button>
<button id="rename-shared">Переименовать выбранный</button>
</div>
<div class="row">
<label>Элемент на плане<select id="appearance"></select></label>
<button id="attach-shared">Связать в черновике карточки</button>
<button id="detach-shared">Отвязать в черновике карточки</button>
</div>
<p id="binding-notice"></p>
<button id="delete-shared">Удалить из общей сцены…</button>
<button id="confirm-delete" hidden>Подтвердить удаление</button>
</details>`;

export class InventoryPanel {
  constructor(editor, container) {
    this.editor = editor;
    container.append(template.content.cloneNode(true));
    this.root = container;
    this.get = id => container.querySelector('#'+id);
    this.get('create-shared').onclick = () => editor.run(()=>this.create());
    this.get('rename-shared').onclick = () => editor.run(()=>this.rename());
    this.get('attach-shared').onclick = () => editor.run(()=>this.bind(false));
    this.get('detach-shared').onclick = () => editor.run(()=>this.bind(true));
    this.get('delete-shared').onclick = () => editor.run(()=>this.requestDelete());
    this.get('confirm-delete').onclick = () => editor.run(()=>this.remove());
    this.get('appearance').onchange = () => this.showBinding();
  }
  get id() { return this.editor.$('object').value; }
  get session() { return this.editor.session; }
  get context() { return this.editor._context; }
  authorize() {
    if (!this.context?.hass?.user?.is_admin || !this.session?.working) throw new Error('Общая сцена недоступна для записи');
  }
  create() {
    this.authorize();
    const id = newSharedObjectId();
    this.session.stage({mode:'create',id,kind:this.get('shared-kind').value,label:this.get('shared-name').value});
    this.editor.$('object').value = id;
    this.editor.invalidateQuery();
    this.editor.fields();
    this.selectionChanged();
    this.message('Новый объект в черновике. Сохраните сцену, затем свяжите элемент плана.');
  }
  rename() {
    this.authorize();
    this.session.stage({mode:'rename',id:this.id,label:this.get('shared-name').value});
  }
  selectionChanged() {
    this.pendingDelete = null;
    this.get('confirm-delete').hidden = true;
    const row = this.session?.working?.objects.find(row=>row.id===this.id);
    this.get('shared-name').value = row?.label ?? '';
    this.showBinding();
  }
  sync() {
    this.root.hidden = !this.context?.hass?.user?.is_admin;
    const rows = objectAppearances(this.context?.cardConfig);
    const select = this.get('appearance');
    const scene = this.session?.latest;
    const labels = new Map(scene?.objects.map(row=>[row.id,row.label]) ?? []);
    const key = JSON.stringify([rows,Array.from(labels)]);
    if (key !== this.signature) {
      const prior=select.value;
      this.signature=key;
      this.views=rows;
      const options=rows.map(row=>{
        const target=row.boundId ? (labels.get(row.boundId) ?? 'связь отсутствует') : 'только на плане';
        return new Option(row.label+' — '+target, viewKey(row));
      });
      select.replaceChildren(...options);
      if (rows.some(row=>viewKey(row)===prior)) select.value=prior;
      this.showBinding();
    }
    const selected = this.session?.working?.objects.find(row=>row.id===this.id);
    const selectionKey = JSON.stringify([selected?.id,selected?.label]);
    if (selectionKey!==this.selectionKey) {
      this.selectionKey=selectionKey;
      this.selectionChanged();
    }
  }
  showBinding() {
    const row=this.views?.find(view=>viewKey(view)===this.get('appearance').value);
    const options=this.context?.stageBinding && row;
    this.get('attach-shared').disabled = !options || !this.session?.latest?.objects.some(o=>o.id===this.id);
    this.get('detach-shared').disabled = !options || !row.boundId;
    if (row?.boundId && !this.session?.latest?.objects.some(o=>o.id===row.boundId)) {
      this.message('Связанный объект удалён. Элемент показан по данным карточки. Выберите новую связь или отвяжите элемент.');
    } else this.message('');
  }
  message(value) { this.get('binding-notice').textContent=value; }
  bind(detach) {
    this.authorize();
    const row=this.views?.find(view=>viewKey(view)===this.get('appearance').value);
    if (!row || !this.context.stageBinding) throw new Error('Выберите элемент плана');
    const id=detach ? null : this.id;
    if (id && !this.session.latest.objects.some(o=>o.id===id)) throw new Error('Сначала сохраните общий объект');
    if (id && !this.session.working.objects.some(o=>o.id===id)) throw new Error('Отмените удаление объекта перед привязкой');
    this.context.stageBinding(row,id);
    this.message('Связь изменена в черновике карточки. Нажмите «Сохранить» на панели редактора.');
  }
  inUse(id) {
    return [this.context?.cardConfig,this.context?.publishedCard].some(cfg=>objectAppearances(cfg).some(row=>row.boundId===id));
  }
  requestDelete() {
    this.authorize();
    if (!this.id) throw new Error('Выберите объект');
    if (this.inUse(this.id)) throw new Error('Сначала отвяжите элемент и сохраните карточку. Это сохранит объект в общей сцене.');
    this.pendingDelete=this.id;
    this.get('confirm-delete').hidden=false;
    this.message('Удаление уберёт объект, его положение и измерения после сохранения сцены.');
  }
  remove() {
    this.authorize();
    if (!this.pendingDelete || this.id!==this.pendingDelete || this.inUse(this.id)) throw new Error('Выберите объект и подтвердите удаление заново');
    const id=this.id;
    this.pendingDelete=null;
    this.get('confirm-delete').hidden=true;
    this.session.stage({mode:'delete',id});
    this.editor.invalidateQuery();
  }
  open(floorId,index) {
    this.root.querySelector('details').open=true;
    this.sync();
    if (floorId !== undefined) this.get('appearance').value=JSON.stringify([floorId,index]);
    this.showBinding();
    this.root.scrollIntoView({block:'nearest'});
  }
}
