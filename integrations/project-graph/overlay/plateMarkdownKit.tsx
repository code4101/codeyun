import { convertChildrenDeserialize, defaultRules, deserializeMd, MarkdownPlugin, type MdRules } from '@platejs/markdown';
import { ElementApi, getPluginType, KEYS, TextApi } from 'platejs';
import type { SlateEditor, TElement, Value } from 'platejs';
import { createPlatePlugin, PlateElement, type PlateElementProps } from 'platejs/react';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';

const rawBlock = 'codeyun-md-block';
const rawInline = 'codeyun-md-inline';
const lineBreak = 'codeyun-md-break';
const rawTypes = new Set(['html', 'definition', 'footnoteDefinition', 'footnoteReference', 'linkReference', 'imageReference']);
const frontmatterPattern = /^(?:\uFEFF)?---[ \t]*\r?\n((?:[^\n]*\n)*?)---[ \t]*(?:\r?\n|$)/;
type SourceNode = {
  type: string;
  value?: string;
  children?: SourceNode[];
  position?: { start: { offset?: number }; end: { offset?: number } };
};

/** Keep existing Markdown extensions that have no editable Plate counterpart. */
function preserveSource() {
  return (root: SourceNode, file: { toString(): string }) => {
    const source = file.toString();
    function visit(parent: SourceNode) {
      parent.children = parent.children?.map(node => {
        if (!rawTypes.has(node.type)) {
          visit(node);
          return node;
        }
        const start = node.position?.start.offset;
        const end = node.position?.end.offset;
        const value = start !== undefined && end !== undefined ? source.slice(start, end) : node.value ?? '';
        if (node.type === 'html' && /^<br\s*\/?>$/i.test(value.trim()) && parent.type !== 'root') {
          return { type: lineBreak, value };
        }
        const block = ['root', 'blockquote', 'listItem'].includes(parent.type);
        return { type: block ? rawBlock : rawInline, value };
      });
    }
    visit(root);
  };
}

function RawMarkdown(props: PlateElementProps<TElement & { source: string }>) {
  const inline = props.element.type !== rawBlock;
  return <PlateElement {...props} as={inline ? 'span' : 'div'}>
    <span contentEditable={false}>{props.element.type === lineBreak ? <br /> : <code style={{ whiteSpace: 'pre-wrap' }}>{props.element.source}</code>}</span>
    {props.children}
  </PlateElement>;
}

const rules: Record<string, NonNullable<MdRules[string]>> = {
  table: {
    deserialize(node, decoration, options) {
      const editor = options.editor!;
      const type = (key: string) => getPluginType(editor, key);
      return {
        type: type(KEYS.table), markdownAlign: node.align,
        children: node.children.map((row: { children: { children: Parameters<typeof convertChildrenDeserialize>[0] }[] }, index: number) => ({
          type: type(KEYS.tr),
          children: row.children.map(cell => {
            const children: ReturnType<typeof convertChildrenDeserialize> = [];
            const inline: typeof children = [];
            const flush = () => { if (inline.length) children.push({ type: type(KEYS.p), children: inline.splice(0) }); };
            for (const child of convertChildrenDeserialize(cell.children, decoration, options)) {
              if (TextApi.isText(child) || (ElementApi.isElement(child) && editor.api.isInline(child))) inline.push(child);
              else { flush(); children.push(child); }
            }
            flush();
            return { type: type(index === 0 ? KEYS.th : KEYS.td), children };
          }),
        })),
      };
    },
    serialize(node, options) {
      return { ...defaultRules.table!.serialize!(node, options), align: node.markdownAlign };
    },
  },
  img: {
    deserialize(node, decoration, options) {
      const image = defaultRules.img!.deserialize!({ ...node, alt: node.alt ?? '' }, decoration, options);
      return { ...image, markdownTitle: node.title ?? null };
    },
    serialize(node) {
      const alt = node.caption?.map((leaf: { text: string }) => leaf.text).join('') ?? '';
      return { type: 'paragraph', children: [{ type: 'image', alt, title: node.markdownTitle, url: node.url }] };
    },
  },
  code_block: {
    serialize(node, options) {
      const code = defaultRules.code_block!.serialize!(node, options);
      const header = node.frontmatter as { text: string; original: string } | undefined;
      if (!header) return code;
      return {
        type: 'html',
        value: code.value === header.text ? header.original : `---\n${code.value}\n---`,
      };
    },
  },
};
for (const type of [rawBlock, rawInline, lineBreak]) {
  rules[type] = {
    deserialize: ({ value }: { value: string }) => ({ type, source: value, children: [{ text: '' }] }),
    serialize: ({ source }: { source: string }) => ({ type: 'html', value: source }),
  };
}

export const CodeYunMarkdownKit = [
  createPlatePlugin({ key: rawBlock, node: { isElement: true, isVoid: true } }).withComponent(RawMarkdown),
  createPlatePlugin({ key: rawInline, node: { isElement: true, isInline: true, isVoid: true } }).withComponent(RawMarkdown),
  createPlatePlugin({ key: lineBreak, node: { isElement: true, isInline: true, isVoid: true } }).withComponent(RawMarkdown),
  MarkdownPlugin.configure({ options: { rules, remarkPlugins: [remarkGfm, remarkMath, preserveSource] } }),
];

/** YAML frontmatter can be edited in place as a code block and saves with its original delimiters. */
export function readMarkdownDocument(editor: SlateEditor, markdown: string): Value {
  const match = markdown.match(frontmatterPattern);
  const hasFrontmatter = match && /^[\w-]+\s*:/m.test(match[1]);
  const source = hasFrontmatter ? markdown.slice(match[0].length) : markdown;
  const body: Value = deserializeMd(editor, source, { withoutMdx: true }) ?? [];
  if (!body.length) {
    body.push(source.trim()
      ? { type: rawBlock, source, children: [{ text: '' }] }
      : { type: getPluginType(editor, KEYS.p), children: [{ text: '' }] });
  }
  if (!hasFrontmatter) return body;
  const text = match[1].replace(/\r?\n$/, '').replaceAll('\r\n', '\n');
  const header = defaultRules.code_block!.deserialize!({ type: 'code', lang: 'yaml', value: text }, {}, { editor });
  return [
    { ...header, frontmatter: { text, original: match[0].replace(/\r?\n$/, '') } },
    ...body,
  ];
}
