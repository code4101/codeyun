/** Native Plate entry formatter. Keep semantics aligned with the backend's
 * document_organize.organize_entries; neither implementation mutates input.
 * Presentation stays in the editor, while GAI uses the same entry boundaries. */
type Block = Record<string, any>;
const COLLAPSE = 'codeyun-collapse';
const HEADINGS = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']);
const ENTRY = /^\s*(\d+|\+)、/;
const MENTION = /(?<![\p{L}\p{N}_@/])@(cc|cx|claude|codex|opencode)(?![\p{L}\p{N}_])/iu;
const SKIP = new Set(['a', 'link', 'code_block', 'code_line', 'code', 'pre']);
const SIMPLE_KEYS = new Set(['type', 'id', 'children', 'aiTaskId']);
const copy = <T,>(value: T): T => structuredClone(value);
function plainText(value: any): string {
  if (Array.isArray(value)) return value.map(plainText).join('\n');
  if (!value || typeof value !== 'object') return '';
  if (typeof value.text === 'string') return value.text;
  return (value.children ?? []).map(plainText).join('');
}
function eligibleText(value: any): string {
  if (!value || typeof value !== 'object' || SKIP.has(value.type) || value.code || value.aiTaskId) return '';
  if (typeof value.text === 'string') return value.text;
  return (value.children ?? []).map(eligibleText).join('');
}
function summary(block: Block): string | null {
  if (!block || block.listStyleType) return null;
  const text = block.type === COLLAPSE ? block.title || '' : block.type === 'p' ? plainText(block) : '';
  return ENTRY.test(text) ? text : null;
}
function ranges(blocks: readonly Block[]): [number, number][] {
  const result: [number, number, string | null][] = [];
  let current: [number, number, string | null] | undefined;
  blocks.forEach((block, index) => {
    if (!block || HEADINGS.has(block.type) || block.type === 'codeyun-conversation') current = undefined;
    else if (summary(block) !== null && !block.aiTaskId) {
      current = [index, index + 1, null]; result.push(current);
    } else if (current && (current[2] === null || block.aiTaskId === current[2])) current[1] = index + 1;
    else if (summary(block) !== null) { current = [index, index + 1, block.aiTaskId]; result.push(current); }
    else current = undefined;
  });
  return result.map(([start, end]): [number, number] => [start, end]);
}
function renumber(block: Block, number: number): Block {
  const text = block.type === COLLAPSE ? block.title || '' : plainText(block);
  const match = ENTRY.exec(text)!;
  if (match[1] === String(number)) return block;
  const start = match[0].lastIndexOf(match[1]);
  if (block.type === COLLAPSE) return { ...block, title: text.slice(0, start) + number + text.slice(start + match[1].length) };
  const result = copy(block);
  let offset = start, remaining = match[1].length, inserted = false;
  const walk = (node: Block) => {
    if (typeof node.text === 'string') {
      if (remaining && offset < node.text.length) {
        const take = Math.min(remaining, node.text.length - offset);
        node.text = node.text.slice(0, offset) + (inserted ? '' : number) + node.text.slice(offset + take);
        inserted = true; remaining -= take; offset = 0;
      } else if (remaining) offset -= node.text.length;
      return;
    }
    (node.children ?? []).forEach(walk);
  };
  walk(result);
  return result;
}
function simple(block: Block): boolean {
  return block.type === 'p' && Object.keys(block).every(key => SIMPLE_KEYS.has(key))
    && block.children.every((leaf: Block) => Object.keys(leaf).length === 1 && typeof leaf.text === 'string');
}
function organize(entry: Block[], number?: number): Block[] {
  const first = number ? renumber(entry[0], number) : entry[0];
  const body = copy(entry.slice(1));
  if (first.type === COLLAPSE) return [body.length ? { ...copy(first), children: [...copy(first.children), ...body] } : first];
  if (!body.length) return [first];
  const collapse: Block = { type: COLLAPSE, title: plainText(first).trim(), collapsed: true };
  if (simple(first)) {
    for (const key of ['id', 'aiTaskId']) if (first[key]) collapse[key] = first[key];
    collapse.children = body;
  } else collapse.children = [copy(first), ...body];
  return [collapse];
}
export function organizeBlocks(blocks: readonly Block[], only?: readonly number[]) {
  const targets = only === undefined ? null : new Set(only);
  const entries = new Map(ranges(blocks));
  const result: Block[] = [];
  let organized = 0, skipped = 0, counter = 0, index = 0;
  while (index < blocks.length) {
    const block = blocks[index], end = entries.get(index);
    if (end === undefined) {
      if (HEADINGS.has(block.type)) counter = 0;
      else if (block.type === 'codeyun-conversation') counter++;
      result.push(copy(block)); index++; continue;
    }
    const entry = blocks.slice(index, end);
    const number = entry[0].aiTaskId ? undefined : ++counter;
    if (targets && !entry.some((_, offset) => targets.has(index + offset))) result.push(...copy(entry));
    else if (entry.some(block => !block.aiTaskId && MENTION.test(eligibleText(block) + '\n' + (block.title || '')))) { skipped++; result.push(...copy(entry)); }
    else {
      const replaced = organize(entry, targets ? undefined : number);
      if (JSON.stringify(replaced) !== JSON.stringify(entry)) organized++;
      result.push(...copy(replaced));
    }
    index = end;
  }
  return { blocks: result, organized, skipped, changed: organized > 0 };
}
