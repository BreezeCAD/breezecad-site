// Standard single-volume ZIP used by BreezeCAD. Validate the declared
// allocation budget before miniz opens the file. The kernel checks CRC/data.
export async function checkArchive(bytes, ext) {
  if (ext !== 'bzc' || bytes.byteLength > 8*1024*1024) throw new Error('Только BZC до 8 МиБ');
  const invalid = () => { throw new Error('Неподдерживаемая структура архива BreezeCAD'); };
  const v = new DataView(bytes);
  const u16 = i => v.getUint16(i, true);
  const u32 = i => v.getUint32(i, true);
  const end = bytes.byteLength - 22;
  if (end < 0 || u32(end) !== 0x06054b50 || u32(end + 4) || u16(end + 20)) invalid();
  const count = u16(end + 10);
  let pos = u32(end + 16);
  if (!count || count > 256 || u16(end + 8) !== count || pos + u32(end + 12) !== end) invalid();
  const start = pos;
  const names = new Set();
  const mib = 1024 * 1024;
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let total = 0;
  for (let i = 0; i < count; i++) {
    if (pos + 46 > end || u32(pos) !== 0x02014b50 || u16(pos + 34)) invalid();
    const flags = u16(pos + 8), method = u16(pos + 10);
    const compressed = u32(pos + 20), size = u32(pos + 24);
    const length = u16(pos + 28), offset = u32(pos + 42);
    if (flags & ~0x80e || ![0,8].includes(method) || (!method && size !== compressed) ||
        !length || length > 255 || pos + 46 + length > end || offset + 30 > start ||
        u32(offset) !== 0x04034b50 || u16(offset + 6) !== flags || u16(offset + 8) !== method ||
        u16(offset + 26) !== length || offset + 30 + length + u16(offset + 28) + compressed > start) invalid();
    // With a data descriptor the writer can leave local sizes unset.
    if (!(flags & 8) && (u32(offset + 14) !== u32(pos + 16) ||
        u32(offset + 18) !== compressed || u32(offset + 22) !== size)) invalid();
    const raw = new Uint8Array(bytes, pos + 46, length);
    if (!raw.every((b, j) => b === v.getUint8(offset + 30 + j))) invalid();
    const name = decoder.decode(raw);
    if (names.has(name.toLowerCase()) || /[\\:\x00-\x1f]/.test(name) ||
        name.split('/').some(p => !p || p === '.' || p === '..')) invalid();
    names.add(name.toLowerCase());
    if (!['manifest.json', 'document.json', 'preview.png'].includes(name))
      throw new Error('Неизвестная запись в BZC — ' + name);
    const limit = name === 'manifest.json' ? 65536 : name === 'preview.png' ? 4*mib : 8*mib;
    if (size > limit) throw new Error('Превышен лимит распаковки — ' + name);
    const first = offset + 30 + length + u16(offset + 28);
    const entry = new Blob([new Uint8Array(bytes, first, compressed)]).stream();
    const reader = (method ? entry.pipeThrough(new DecompressionStream('deflate-raw')) : entry).getReader();
    const data = new Uint8Array(Math.min(size, 8*mib - total));
    let used = 0;
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        total += value.byteLength;
        if (total > 8*mib || used + value.byteLength > size)
          throw new Error('Превышен лимит распаковки — ' + name);
        data.set(value, used);
        used += value.byteLength;
      }
    } finally { await reader.cancel().catch(() => {}); }
    if (used !== size) invalid();
    if (name === 'preview.png') {
      if (![137,80,78,71,13,10,26,10].every((n,i) => data[i] === n)) invalid();
    } else {
      const text = decoder.decode(data);
      // Bound JSON structure before parsing. Escaped quotes must stay inside strings.
      let quoted = false, depth = 0;
      for (let j=0; j<text.length; j++) {
        const c = text[j];
        if (quoted && c === '\\') { j++; continue; }
        if (c === '"') quoted = !quoted;
        if (quoted) continue;
        if ((c === '{' || c === '[') && ++depth > 64)
          throw new Error('Слишком большая вложенность JSON');
        if (c === '}' || c === ']') depth--;
      }
      const item = JSON.parse(text);
      if (name === 'manifest.json') {
        if (item?.format !== 'bzc' || item.formatVersion !== 1 || item.documentType !== 'part' ||
            item.content?.document !== 'document.json') throw new Error('Поддерживаются только детали BZC v1');
      } else if (!Array.isArray(item?.features) || item.features.length > 512) {
        throw new Error('Ожидается деталь до 512 операций');
      }
    }
    pos += 46 + length + u16(pos + 30) + u16(pos + 32);
  }
  if (pos !== end || (ext === 'bzc' && (!names.has('manifest.json') || !names.has('document.json')))) invalid();
}
