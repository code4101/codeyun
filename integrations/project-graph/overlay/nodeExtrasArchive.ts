import { decode, encode } from '@msgpack/msgpack';
import { ZipReader, ZipWriter, Uint8ArrayReader, Uint8ArrayWriter } from '@zip.js/zip.js';
import { injectExtras, NODE_EXTRAS } from './nodeExtras';

/** Rewrite stage.msgpack of a natively written PRG with the node extras
 * (see nodeExtras.ts); untouched when no node carries any. */
export async function writeNodeExtras(native: Uint8Array<ArrayBuffer>, captured: Record<string, any>): Promise<Uint8Array<ArrayBuffer>> {
  if (!Object.entries(captured).some(([id, value]) => !id.startsWith('@') && value && NODE_EXTRAS.some(key => value[key] !== undefined))) return native;
  const reader = new ZipReader(new Uint8ArrayReader(native)), writer = new ZipWriter(new Uint8ArrayWriter());
  try {
    for (const entry of await reader.getEntries()) {
      if (entry.directory) continue;
      let data = await entry.getData!(new Uint8ArrayWriter());
      if (entry.filename === 'stage.msgpack') {
        const stage = decode(data) as any[], next = injectExtras(stage, captured);
        if (next !== stage) data = encode(next);
      }
      await writer.add(entry.filename, new Uint8ArrayReader(data));
    }
  } finally { await reader.close(); }
  return await writer.close() as Uint8Array<ArrayBuffer>;
}
