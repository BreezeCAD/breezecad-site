import { checkArchive } from './archive.js';
import createKernel from './runtime/breezecad-web.mjs';

async function loadKernel() {
  const response = await fetch(new URL('./runtime/breezecad-web.wasm.gz', import.meta.url));
  if (!response.ok) throw new Error('Не удалось загрузить геометрическое ядро');
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
  const wasmBinary = await new Response(stream).arrayBuffer();
  const compiled = await WebAssembly.compile(wasmBinary);
  return createKernel({ instantiateWasm(imports, receive) {
    const instance = new WebAssembly.Instance(compiled, imports);
    memory = Object.values(instance.exports).find(value => value instanceof WebAssembly.Memory);
    if (!memory) throw new Error('Нет счётчика памяти WASM');
    receive(instance, compiled);
    return instance.exports;
  }});
}

let memory;
const kernel = loadKernel();
const overBudget = () => memory && memory.buffer.byteLength > 256*1024*1024;
function run(module, command) {
  const raw = module.ccall('bz_web_request', 'string', ['string'], [JSON.stringify(command)]);
  if (overBudget() || raw.length > 16*1024*1024) throw new RangeError('Лимит ответа или памяти ядра');
  const response = JSON.parse(raw);
  if (!response.ok) throw new Error(response.error);
  return response.data;
}

function clean(fs, directory) {
  for (const name of fs.readdir(directory)) {
    if (name === '.' || name === '..') continue;
    const path = directory + '/' + name;
    if (fs.isDir(fs.stat(path).mode)) clean(fs, path);
    else fs.unlink(path);
  }
  fs.rmdir(directory);
}

// The history's saved position identifies the exact source archive.
// Rebuilding resolves face anchors. Do not serialize a read-only visit.
let savedPart;
self.addEventListener('message', async event => {
  const { id, request } = event.data;
  try {
    const module = await kernel;
    let data;
    const transfer = [];
    if (request.command === 'app.open') {
      const ext = request.name?.match(/\.(bzc)$/i)?.[1].toLowerCase();
      if (!ext || !(request.bytes instanceof ArrayBuffer)) throw new Error('Выберите деталь BZC');
      await checkArchive(request.bytes, ext);
      const directory = '/tmp/input-' + id;
      const path = directory + '/model.' + ext;
      module.FS.mkdir(directory);
      try {
        module.FS.writeFile(path, new Uint8Array(request.bytes));
        data = run(module, { command: 'app.open', path, directory: directory + '/project',
          name: request.name.replace(/\.[^.]+$/, ''), discard: request.discard });
        savedPart = ext === 'bzc' && data.kind === 'part' ? request.bytes : undefined;
      } finally {
        clean(module.FS, directory);
      }
    } else if (request.command === 'doc.save') {
      const tree = run(module, { command: 'part.tree' });
      if (tree.dirty && tree.nodes.some(node => node.state !== 1))
        throw new Error('Отмените правку с ошибкой перед сохранением');
      if (savedPart && !tree.dirty) {
        data = savedPart;
      } else {
        const path = '/tmp/model.bzc';
        run(module, { command: 'doc.save', path });
        savedPart = undefined;
        try {
          data = module.FS.readFile(path).buffer;
          savedPart = data;
        } finally {
          module.FS.unlink(path);
        }
      }
      // Structured clone delivers a copy. Keep one snapshot until replacement.
    } else {
      data = run(module, request);
      if (request.command === 'app.new_part') savedPart = undefined;
      if (request.command === 'view.mesh') {
        data = { triangles: Float32Array.from(data.triangles), segments: Float32Array.from(data.segments) };
        transfer.push(data.triangles.buffer, data.segments.buffer);
      }
    }
    self.postMessage({ id, data }, transfer);
  } catch (error) {
    if (overBudget() || error instanceof RangeError || error instanceof WebAssembly.RuntimeError)
      self.postMessage({ id, fatal: 'Лимит памяти или ошибка WASM' });
    else self.postMessage({ id, error: error.message || String(error) });
  }
});
