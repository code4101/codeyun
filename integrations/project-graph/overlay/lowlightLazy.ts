/** Upstream code-block kits call `createLowlight(all)`, which puts every
 * highlight.js grammar (~190 languages) on the first screen. Start with the
 * common grammars and register the rest once their chunk has loaded; blocks in
 * a rare language render plain until then. */
import { createLowlight as create } from 'codeyun-lowlight/lib/index.js';
import { grammars as common } from 'codeyun-lowlight/lib/common.js';

export { common };
export const all = common;
export function createLowlight(grammars?: Parameters<typeof create>[0]) {
  const lowlight = create(grammars);
  if (grammars === all) void import('codeyun-lowlight/lib/all.js').then(module => lowlight.register(module.grammars));
  return lowlight;
}
