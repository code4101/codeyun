import { decode } from '@msgpack/msgpack';
import { ZipReader, Uint8ArrayReader, Uint8ArrayWriter } from '@zip.js/zip.js';
import { stageToObjects, type Objects } from './graphObjects';

/** Same stable UUID boundary as codec.import_prg; no native Project is replaced. */
export async function readSaveObjects(bytes: Uint8Array): Promise<Objects> {
  const reader = new ZipReader(new Uint8ArrayReader(bytes));
  let result: Objects = {};
  try {
    for (const entry of await reader.getEntries()) {
      if (entry.directory) continue;
      const data = await entry.getData!(new Uint8ArrayWriter());
      if (entry.filename === 'stage.msgpack') result = { ...result, ...stageToObjects(decode(data) as any[]) };
      else if (['tags.msgpack', 'reference.msgpack', 'metadata.msgpack'].includes(entry.filename)) {
        const key = { 'tags.msgpack': '@tags', 'reference.msgpack': '@references', 'metadata.msgpack': '@metadata' }[entry.filename]!;
        result[key] = { value: decode(data) };
      } else if (entry.filename === 'README.md') result['@readme'] = { value: new TextDecoder().decode(data) };
      else if (entry.filename === 'gallery/index.msgpack') result['@gallery:index'] = decode(data) as any;
      else if (/^gallery\/items\/[^/\\]+\.msgpack$/.test(entry.filename))
        result['@gallery:item:' + entry.filename.slice(14, -8)] = decode(data) as any;
      else if (entry.filename.startsWith('attachments/')) {
        let binary = '';
        for (let i = 0; i < data.length; i += 8192) binary += String.fromCharCode(...data.subarray(i, i + 8192));
        result['@attachment:' + entry.filename.slice(12)] = { value: btoa(binary) };
      }
    }
  } finally { await reader.close(); }
  if (!result['@order']) throw new Error('合并结果缺少舞台');
  return result;
}
