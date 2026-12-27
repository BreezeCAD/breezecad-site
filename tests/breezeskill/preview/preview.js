import { makeViewport } from './viewport.js';

const byId = id => document.getElementById(id);
const toolbar = document.querySelector('.toolbar');
const panel = byId('panel');
const status = byId('status');
const loading = byId('loading');
const compact = matchMedia('(max-width: 720px)');
const coarse = matchMedia('(pointer: coarse)');
const format = new Intl.NumberFormat('ru', { maximumFractionDigits: 3 });
let defaultStatus = 'Модель обрабатывается в браузере';
const pending = new Map();
const edits = new Set(['app.new_part', 'app.open', 'doc.undo', 'doc.redo', 'sketch.create', 'sketch.add',
  'part.create_feature', 'part.edit_feature']);
const commands = new Set([...edits, 'doc.save', 'part.tree', 'part.feature_types', 'part.feature',
  'part.faces', 'part.edges', 'part.measure', 'part.properties', 'view.mesh', 'assembly.components']);
let worker, viewport, tree, editing, workerError;
let counter = 0, latest = Promise.resolve(), inFlight = 0, navigating = false;

function announce(message = defaultStatus, error = false) {
  status.textContent = message;
  status.classList.toggle('error', error);
}
function updateInput(touch) { document.body.dataset.input = touch ? 'touch' : 'mouse'; }
function togglePanel(show) {
  panel.hidden = !show;
  byId('tree-toggle').setAttribute('aria-expanded', String(show));
}
updateInput(coarse.matches);
togglePanel(!compact.matches);
coarse.addEventListener('change', event => updateInput(event.matches));
compact.addEventListener('change', event => togglePanel(!event.matches));
document.addEventListener('pointerdown', event => updateInput(event.pointerType !== 'mouse'), { passive: true });

// The model and the replay log are private to this tab. Never persist user bytes.
let journal = [], recovering = false, recoveryEnd = 0, stamp = '';
const stop = byId('stop-work');
function stopWork() {
  if (pending.size && !recovering) interrupt('Прервано');
}
stop.addEventListener('click', stopWork);
const stops = [...document.querySelectorAll('dialog .actions')].map(actions => {
  const button = document.createElement('button');
  button.type = 'button';
  button.hidden = true;
  button.textContent = 'Стоп';
  button.addEventListener('click', stopWork);
  actions.prepend(button);
  return button;
});
function setBusy() {
  const busy = !tree || inFlight > 0 || recovering || !!workerError;
  toolbar.inert = busy;
  byId('command').disabled = busy;
  byId('close').disabled = recovering || inFlight > 0;
  stop.hidden = !inFlight || recovering || !!workerError;
  for (const button of stops) button.hidden = stop.hidden;
}
function interrupt(message) {
  if (workerError) return;
  workerError = new Error(message);
  worker.terminate();
  for (const call of pending.values()) call.reject(workerError);
  pending.clear();
  setBusy();
}
function callWorker(request) {
  if (workerError) return Promise.reject(workerError);
  const id = ++counter;
  const ms = recovering ? Math.min(15000, recoveryEnd - performance.now()) : 15000;
  let timer;
  return new Promise((resolve, reject) => {
    timer = setTimeout(() => interrupt('Время операции истекло'), Math.max(ms,0));
    pending.set(id, { resolve, reject });
    try { worker.postMessage({ id, request }); }
    catch (error) {
      pending.delete(id);
      reject(error);
    }
  }).finally(() => clearTimeout(timer));
}
function launchWorker() {
  const source = new Worker(new URL('./kernel-worker.js', import.meta.url), { type: 'module' });
  worker = source;
  workerError = undefined;
  source.addEventListener('message', ({data}) => {
    if (worker !== source) return;
    const call = pending.get(data.id);
    if (!call) return;
    if (data.fatal) { interrupt(data.fatal); return; }
    pending.delete(data.id);
    if (data.error) call.reject(new Error(data.error));
    else call.resolve(data.data);
  });
  const fail = () => {
    if (worker !== source) return;
    const idle = !pending.size && !recovering && !inFlight && tree;
    interrupt('Ошибка Worker');
    if (idle) recover().catch(e => announce(e.message, true));
  };
  source.addEventListener('error', fail);
  source.addEventListener('messageerror', fail);
}
function signature(t) {
  return JSON.stringify([t.name,t.dirty,t.undo,t.redo,t.nodes.map(n=>[n.id,n.state,n.distance])]);
}
async function recover() {
  recovering = true;
  recoveryEnd = performance.now()+30000;
  revision = newRevision();
  loading.textContent = 'Восстанавливаем документ…';
  loading.hidden = false;
  setBusy();
  try {
    launchWorker();
    for (const request of journal) await callWorker(request);
    const restored = await callWorker({ command:'part.tree' });
    await refresh(restored, true);
    loading.hidden = true;
  } catch {
    interrupt('Ошибка восстановления');
    loading.textContent = 'Не удалось восстановить документ. Откройте последнюю скачанную копию после перезагрузки.';
    throw new Error(loading.textContent);
  } finally {
    recovering = false;
    setBusy();
  }
}
async function renderTree(next) {
  // The worker also serializes an unused distance for a through-all cut.
  const last = next.nodes.at(-1);
  if (next.kind === 'part' && last?.type === 'extrude') {
    const fields = await callWorker({ command: 'part.feature', id: last.id });
    if (fields.extent === 'throughAll') last.distance = '';
  }
  // Compare the same normalized distances as the acknowledged UI tree.
  if (recovering && stamp && signature(next) !== stamp)
    throw new Error('Состояние документа изменилось');
  tree = next;
  const assembly = next.kind === 'assembly';
  byId('document-name').textContent = (next.name || 'Новая деталь') + (next.dirty ? ' *' : '');
  byId('tree-title').textContent = assembly ? 'Дерево сборки' : 'Дерево модели';
  byId('empty-tree').hidden = next.nodes.length > 0;
  byId('empty-tree').textContent = assembly ? 'В сборке пока нет компонентов.' : 'Здесь появятся эскизы и операции.';
  byId('assembly-note').hidden = !assembly;
  byId('sketch').disabled = assembly;
  byId('extrude').disabled = assembly || !next.nodes.some(node => node.type === 'sketch');
  byId('save').disabled = assembly || (next.dirty && next.nodes.some(node => node.state !== 1));
  byId('undo').disabled = !next.undo;
  byId('redo').disabled = !next.redo;
  const nodes = next.nodes.map(node => {
    const li = document.createElement('li');
    const text = document.createElement(node.type === 'extrude' && node.distance ? 'button' : 'span');
    text.textContent = node.name;
    if (text.tagName === 'BUTTON') text.addEventListener('click', () => editExtrusion(node));
    li.append(text);
    if (node.message || node.distance || node.visible === false) {
      const detail = document.createElement('small');
      detail.textContent = node.message || node.distance || 'Скрыт';
      detail.classList.toggle('problem', Boolean(node.message));
      li.append(detail);
    }
    return li;
  });
  byId('tree').replaceChildren(...nodes);
}

async function refresh(result, fit) {
  await renderTree(result.tree || result);
  viewport.update(await callWorker({ command: 'view.mesh' }), fit);
  const failed = tree.kind === 'part' && tree.dirty && tree.nodes.find(node => node.state !== 1);
  if (failed) announce('Ошибка перестроения · ' + failed.name + '. Отмените правку перед сохранением.', true);
  else announce(tree.warnings?.[0]);
}

// This token detects stale commands. Feature IDs are local to a document.
const newRevision = () => Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
let revision = newRevision();
let skillBusy = false, skillStart;

function skillError(code, message) {
  return { version: 1, ok: false, error: { code, message } };
}

async function editableDepth() {
  const last = tree.nodes.at(-1);
  return last?.type === 'extrude' && Number.isSafeInteger(last.id) &&
    tree.nodes.every(node => node.state === 1) && /^\d+(?:\.\d+)? mm$/.test(last.distance) &&
    (await dispatch({ command: 'part.feature', id: last.id })).extent === 'distance';
}

async function runSkill(input) {
  let q;
  // v1 accepts scalar values only. Avoid deep copies of rejected fields.
  try {
    if (!input || typeof input !== 'object' || Array.isArray(input))
      return skillError('VERSION', 'Нужна версия 1');
    const fields = Object.keys(input);
    if (fields.length > 7) return skillError('FIELDS', 'Проверьте поля команды');
    q = Object.fromEntries(fields.map(key => [key, input[key]]));
  }
  catch { return skillError('INVALID', 'Нужен объект JSON'); }
  if (q.version !== 1)
    return skillError('VERSION', 'Нужна версия 1');
  const read = q.command === 'inspect';
  const plate = q.command === 'createPlate';
  const create = plate || q.command === 'createBlock';
  if (!read && !create && q.command !== 'setDepth')
    return skillError('COMMAND', 'Неизвестная команда BreezeSkill');
  const dims = read ? [] : create ? ['width', 'height', 'depth'] : ['mm'];
  if (plate) dims.push('diameter');
  const keys = read ? ['version', 'command'] : ['version', 'command', 'revision', ...dims];
  if (Object.keys(q).length !== keys.length || !keys.every(key => Object.hasOwn(q, key)))
    return skillError('FIELDS', 'Проверьте поля команды');
  if (dims.some(key => !Number.isFinite(q[key]) || q[key] < 0.001 || q[key] > 10000 ||
      Number(q[key].toFixed(3)) !== q[key]))
    return skillError('DIMENSION', 'Допустимо 0,001–10 000 мм с шагом 0,001');
  if (plate && q.diameter >= Math.min(q.width, q.height))
    return skillError('CLEARANCE', 'Диаметр должен быть меньше обеих сторон пластины');
  if (workerError || recovering || skillBusy || inFlight || !tree || tree.kind !== 'part')
    return skillError('BUSY', 'Дождитесь открытия детали');
  if (!read && q.revision !== revision) return skillError('STALE', 'Повторите inspect');
  if (create && tree.dirty) return skillError('DIRTY', 'Сначала скачайте текущую деталь');
  skillBusy = true;
  if (!read) skillStart = { journal: journal.slice(), stamp };
  try {
    if (q.command === 'setDepth' && !(await editableDepth()))
      return skillError('PROTECTED', 'Нужна последняя операция с заданной глубиной в мм');
    if (!read) {
      const prompt = create
        ? 'Закрыть текущую деталь и создать ' + (plate ? 'пластину ' : 'блок ') +
          [q.width, q.height, q.depth].join(' × ') + ' мм' +
          (plate ? ' со сквозным отверстием Ø' + q.diameter + ' мм?' : '?')
        : 'Изменить глубину последнего выдавливания на ' + q.mm + ' мм?';
      if (!window.confirm(prompt)) return skillError('CANCELLED', 'Отменено');
      if (create) {
        await dispatch({ command: 'app.new_part' });
        const sketch = await dispatch({ command: 'sketch.create', plane: 'XY',
          profile: { type: 'rectangle', a: [0, 0], b: [q.width, q.height] } });
        await dispatch({ command: 'part.create_feature', type: 'extrude',
          ...(plate ? { name: 'Пластина' } : {}),
          fields: { sketch: sketch.id, distance: q.depth + ' mm' } });
        if (plate) {
          const circle = await dispatch({ command: 'sketch.create', plane: 'XY',
            name: 'Окружность · Ø' + q.diameter + ' мм',
            profile: { type: 'circle', center: [q.width / 2, q.height / 2], radius: q.diameter / 2 } });
          await dispatch({ command: 'part.create_feature', type: 'extrude', name: 'Сквозной вырез',
            fields: { sketch: circle.id, operation: 'cut', extent: 'throughAll' } });
        }
      } else {
        await dispatch({ command: 'part.edit_feature', id: tree.nodes.at(-1).id,
          fields: { distance: q.mm + ' mm' } });
      }
    }
    const properties = await dispatch({ command: 'part.properties' });
    if (!read && (!properties || tree.nodes.some(node => node.state !== 1)))
      return skillError('MODEL', 'Проверьте дерево и отмените неудачную операцию');
    byId('skill-summary').textContent = properties
      ? properties.size.map(n => format.format(n)).join(' × ') + ' мм · ' +
        format.format(properties.volume) + ' мм³' : '';
    return { version: 1, ok: true, revision, editable: await editableDepth(),
      ids: tree.nodes.map(node => node.id), properties };
  } catch (error) {
    if (error.interrupted) return skillError(error.cancelled ? 'CANCELLED' : 'KERNEL', error.message);
    return skillError('KERNEL', 'Проверьте дерево. Часть операций могла сохраниться');
  } finally {
    skillStart = undefined;
    skillBusy = false;
  }
}

function execute(request) {
  if (skillBusy) return Promise.reject(new Error('Выполняется команда BreezeSkill'));
  return dispatch(request);
}

function dispatch(request) {
  if (!request || !commands.has(request.command)) return Promise.reject(new Error('Неизвестная команда'));
  if (workerError || recovering) return Promise.reject(new Error('Ядро недоступно'));
  const owner = worker;
  inFlight++;
  setBusy();
  const run = latest.then(async () => {
    if (worker !== owner) throw new Error('Повторите после восстановления');
    const reset = ['app.open', 'app.new_part'].includes(request.command);
    if (!reset && edits.has(request.command) && (journal.length >= 256 ||
        (journal.length >= 128 && request.command !== 'doc.undo')))
      throw new Error('Скачайте документ и откройте копию для продолжения');
    const result = await callWorker(request);
    if (edits.has(request.command)) {
      revision = newRevision();
      byId('skill-summary').textContent = '';
      await refresh(result, ['app.new_part', 'app.open', 'sketch.create', 'part.create_feature', 'sketch.add'].includes(request.command));
    }
    if (request.command === 'doc.save') await renderTree(await callWorker({ command: 'part.tree' }));
    if (request.command === 'part.measure') viewport.mark(result.from, result.to);
    if (reset) journal = [request];
    else if (edits.has(request.command)) journal.push(request);
    else if (request.command === 'doc.save' && journal.at(-1)?.command !== 'doc.save') journal.push(request);
    if (edits.has(request.command) || request.command === 'doc.save') stamp = signature(tree);
    return result;
  }).catch(async error => {
    if (worker === owner && workerError && !recovering) {
      if (skillStart) ({ journal, stamp } = skillStart);
      await recover();
      throw Object.assign(new Error(error.message + '. Предыдущие шаги восстановлены'),
        { interrupted: true, cancelled: error.message === 'Прервано' });
    }
    throw error;
  });
  latest = run.catch(error => announce(error.message, true));
  return run.finally(() => {
    inFlight--;
    setBusy();
  });
}

function action(button, fn) {
  byId(button).addEventListener('click', () => Promise.resolve().then(fn).catch(error => announce(error.message, true)));
}
function discardChanges() {
  return !tree?.dirty || window.confirm('Закрыть текущую модель без сохранения? Скачайте .bzc, чтобы сохранить изменения.');
}
function closePreview() {
  if (inFlight || recovering || !discardChanges()) return;
  navigating = true;
  location.assign(new URL('../', location.href));
}

action('close', closePreview);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !document.querySelector('dialog[open]') && !event.defaultPrevented) closePreview();
});
window.addEventListener('beforeunload', event => {
  if (!navigating && tree?.dirty) event.preventDefault();
});
action('tree-toggle', () => togglePanel(panel.hidden));
action('new', () => discardChanges() && execute({ command: 'app.new_part', discard: true }));
let openRevision;
action('open', () => {
  if (!discardChanges()) return;
  openRevision = revision;
  byId('file').click();
});
byId('file').addEventListener('change', async event => {
  const file = event.target.files[0];
  event.target.value = '';
  if (file) {
    try { await openFile(file, true, openRevision); }
    catch (error) { announce(error.message, true); }
  }
});
async function openFile(file, discard = false, expected = revision) {
  if (!/\.bzc$/i.test(file.name)) throw new Error('Только детали BZC');
  if (file.size > 8 * 1024 * 1024) throw new Error('Размер файла превышает 8 МиБ');
  const bytes = await file.arrayBuffer();
  if (expected !== revision || inFlight || skillBusy) throw new Error('Документ изменился. Выберите файл заново.');
  return execute({ command: 'app.open', name: file.name, bytes, discard });
}
function downloadPart(bytes) {
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = (tree.name || 'BreezeCAD') + '.bzc';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
action('save', async () => downloadPart(await execute({ command: 'doc.save' })));
action('undo', () => execute({ command: 'doc.undo' }));
action('redo', () => execute({ command: 'doc.redo' }));
action('fit', () => viewport.fit());
action('sketch', () => byId('sketch-dialog').showModal());
action('extrude', () => editExtrusion());

for (const cancel of document.querySelectorAll('[data-cancel]'))
  cancel.addEventListener('click', () => cancel.closest('dialog').close());

function submit(id, callback) {
  const form = byId(id);
  const result = document.createElement('output');
  form.insertBefore(result, form.querySelector('.actions'));
  form.addEventListener('submit', async event => {
    event.preventDefault();
    result.textContent = '';
    const button = form.querySelector('.primary');
    button.disabled = true;
    try {
      await callback(new FormData(form));
      form.closest('dialog').close();
    } catch (error) {
      result.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  form.closest('dialog').addEventListener('close', () => { result.textContent = ''; });
}

const sketchForm = byId('sketch-form');
sketchForm.elements.type.addEventListener('change', () => {
  const circle = sketchForm.elements.type.value === 'circle';
  byId('width-label').hidden = byId('height-label').hidden = circle;
  byId('radius-label').hidden = !circle;
  sketchForm.elements.width.disabled = sketchForm.elements.height.disabled = circle;
  sketchForm.elements.radius.disabled = !circle;
});
sketchForm.elements.type.dispatchEvent(new Event('change'));
submit('sketch-form', async data => {
  const type = data.get('type');
  const profile = type === 'circle'
    ? { type, center: [0, 0], radius: Number(data.get('radius')) }
    : { type, a: [0, 0], b: [Number(data.get('width')), Number(data.get('height'))] };
  await execute({ command: 'sketch.create', plane: data.get('plane'), profile });
});

function editExtrusion(node) {
  editing = node;
  const form = byId('extrude-form');
  byId('profile-label').hidden = Boolean(node);
  form.elements.sketch.disabled = Boolean(node);
  const sketches = tree.nodes.filter(item => item.type === 'sketch');
  form.elements.sketch.replaceChildren(...sketches.map(item => new Option(item.name, item.id)));
  if (sketches.length) form.elements.sketch.value = sketches.at(-1).id;
  form.elements.distance.value = node?.distance ?? '12 mm';
  byId('extrude-dialog').showModal();
}
submit('extrude-form', async data => {
  if (data.get('distance').length > 256) throw new Error('Слишком длинное выражение');
  const fields = { distance: data.get('distance') };
  if (editing) await execute({ command: 'part.edit_feature', id: editing.id, fields });
  else await execute({ command: 'part.create_feature', type: 'extrude',
    fields: { ...fields, sketch: Number(data.get('sketch')) } });
});

const measureForm = byId('measure-form');
const output = byId('measurement');
action('measure', async () => {
  const props = await execute({ command: 'part.properties' });
  byId('properties').textContent = props
    ? 'Габариты ' + props.size.map(n => format.format(n)).join(' × ') + ' мм · Объём ' + format.format(props.volume) + ' мм³'
    : 'В модели пока нет тел.';
  const faces = props ? await execute({ command: 'part.faces' }) : [];
  const edges = props ? await execute({ command: 'part.edges' }) : [];
  const options = [...faces.map(f => [
    'Грань ' + f.index + ' · ' + format.format(f.area) + ' мм²', 'face:' + f.index
  ]), ...edges.map(e => [
    'Ребро ' + e.index + ' · ' + format.format(e.length) + ' мм' +
      (e.radius > 0 ? ' · R' + format.format(e.radius) : ''), 'edge:' + e.index
  ])];
  for (const select of [measureForm.elements.a, measureForm.elements.b])
    select.replaceChildren(new Option('Выберите грань или ребро', ''), ...options.map(args => new Option(...args)));
  output.textContent = '';
  byId('measure-dialog').showModal();
});
measureForm.addEventListener('submit', event => event.preventDefault());
measureForm.addEventListener('change', async () => {
  const [a, b] = [measureForm.elements.a.value, measureForm.elements.b.value];
  if (!a || !b) { output.textContent = ''; return; }
  function item(value) {
    const [kind, index] = value.split(':');
    return { face: kind === 'face', index: Number(index) };
  }
  try {
    const result = await execute({ command: 'part.measure', a: item(a), b: item(b) });
    output.textContent = 'Расстояние ' + format.format(result.distance) + ' мм' +
      (result.angle === undefined ? '' : ' · Угол ' + format.format(result.angle * 180 / Math.PI) + '°');
  } catch (error) { output.textContent = error.message; }
});

const commandForm = byId('command-form');
const commandResult = byId('command-result');
action('plate-example', () => {
  commandForm.elements.request.value = JSON.stringify({
    version: 1, command: 'createPlate', revision, width: 80, height: 50, depth: 8, diameter: 20
  }, null, 2);
  commandResult.textContent = '';
  commandForm.elements.request.focus();
});
action('command', () => byId('command-dialog').showModal());
commandForm.addEventListener('submit', async event => {
  event.preventDefault();
  const button = commandForm.querySelector('button.primary');
  button.disabled = true;
  try {
    const raw = commandForm.elements.request.value;
    if (raw.length > 65536) {
      commandResult.textContent = JSON.stringify(skillError('TOO_LARGE', 'Лимит JSON — 65 536 единиц UTF-16'));
      return;
    }
    commandResult.textContent = JSON.stringify(await runSkill(JSON.parse(raw)), null, 2);
  } catch (error) {
    commandResult.textContent = JSON.stringify(skillError('INVALID', 'Проверьте синтаксис JSON'));
  } finally {
    button.disabled = false;
  }
});

async function start() {
  viewport = makeViewport(byId('view'));
  launchWorker();
  await refresh(await callWorker({ command: 'part.tree' }), true);
  const result = await fetch('./runtime/bracket.bzc');
  if (result.ok) await openFile(new File([await result.blob()], 'Кронштейн.bzc'));
  loading.hidden = true;
  setBusy();
  Object.defineProperty(window, 'BreezeCAD', { value: Object.freeze({
    skill: Object.freeze({ version: 1, run: runSkill }),
  }) });
}

function offlineStatus(available) {
  const idle = status.textContent === defaultStatus;
  defaultStatus = available ? 'Редактор доступен без сети' : 'Для повторного открытия нужна сеть';
  if (idle) announce();
}

async function prepareOffline() {
  if (!('serviceWorker' in navigator)) return offlineStatus(false);
  try {
    const registration = await navigator.serviceWorker.register(new URL('./offline.js', import.meta.url));
    const worker = registration.active || registration.installing || registration.waiting;
    if (!worker) return offlineStatus(false);
    if (worker.state !== 'activated') {
      await new Promise(resolve => {
        function checkState() {
          if (worker.state !== 'activated' && worker.state !== 'redundant') return;
          worker.removeEventListener('statechange', checkState);
          resolve();
        }
        worker.addEventListener('statechange', checkState);
        checkState();
      });
    }
    if (worker.state !== 'activated') return offlineStatus(false);
    const { port1, port2 } = new MessageChannel();
    const timeout = setTimeout(() => finish(false), 5000);
    function finish(ready) {
      clearTimeout(timeout);
      port1.close();
      offlineStatus(ready && navigator.serviceWorker.controller === worker);
    }
    port1.onmessage = event => finish(event.data === true);
    worker.postMessage('offline-ready', [port2]);
  } catch {
    // Denied storage or an unsupported browser must not block editing.
    offlineStatus(false);
  }
}

start().then(prepareOffline).catch(error => {
  loading.textContent = error.message;
  loading.hidden = false;
  announce(error.message, true);
});
