import { BasicBlocksKit } from "@/components/editor/plugins/basic-blocks-kit";
import { BasicMarksKit } from "@/components/editor/plugins/basic-marks-kit";
import { CodeBlockKit } from "@/components/editor/plugins/code-block-kit";
import { CodeYunMarkdownCodeBlockKit } from './plateCodeBlockKit';
import { BodyImageKit, BodyToolbarKit, MarkdownBodyToolbarKit, ImageFeedbackKit } from './plateImageKit';
import { FloatingToolbarKit } from "@/components/editor/plugins/floating-toolbar-kit";
import { FontKit } from "@/components/editor/plugins/font-kit";
import { LinkKit } from "@/components/editor/plugins/link-kit";
import { ListKit } from "@/components/editor/plugins/list-kit";
import { MathKit } from "@/components/editor/plugins/math-kit";
import { TableKit } from "@/components/editor/plugins/table-kit";
import { Editor, EditorContainer } from "@/components/ui/editor";
import { type TLinkElement, TrailingBlockPlugin, Value } from "platejs";
import { gapIndex, gapNeedsParagraph, isEmptyParagraph, stripTrailingPlaceholder } from './plateTrailing';
import { Plate, PlateElement, type PlateElementProps, useEditorReadOnly, usePlateEditor } from "platejs/react";
import { getLinkAttributes } from '@platejs/link';
import { MarkdownKit } from '@/components/editor/plugins/markdown-kit';
import { CodeYunMarkdownKit, readMarkdownDocument } from './plateMarkdownKit';
import { insertOptimisticImages, waitForImageUploads } from './plateImageUploads';
import { CollapseKit } from './plateCollapseKit';
import { ConversationKit } from './plateConversationKit';
import { organizeEditor } from './plateOrganization';
import { SuggestionPlugin } from '@platejs/suggestion/react';
import { useLayoutEffect } from 'react';

function BodyLink(props: PlateElementProps<TLinkElement>) {
  const readOnly = useEditorReadOnly();
  // Resolve browser-relative URLs before Plate's scheme validation; the stored
  // document stays unchanged and unsafe schemes still lose their href.
  let url = props.element.url;
  try { url = new URL(url, document.baseURI).href; } catch { /* Plate rejects invalid URLs. */ }
  const attributes = getLinkAttributes(props.editor, { ...props.element, url });
  return <PlateElement {...props} as="a"
    className="text-primary decoration-primary font-medium underline underline-offset-4"
    attributes={{ ...props.attributes, ...attributes,
      // Stored targets (including _self and named frames) never navigate the body.
      target: '_blank', rel: 'noopener noreferrer',
      onMouseOver: event => event.stopPropagation(),
      onClick: event => {
        if (!readOnly || !attributes.href) return;
        event.preventDefault();
        window.open(event.currentTarget.href, '_blank', 'noopener,noreferrer');
      },
    }}>{props.children}</PlateElement>;
}

const BodyLinkKit = LinkKit.map(plugin => plugin.configure({
  options: { defaultLinkAttributes: { target: '_blank', rel: 'noopener noreferrer' } },
}).withComponent(BodyLink));

/** Shared body editor: no project, node identity, filesystem or save queue.
 * Both PG nodes and Notes supply their own content and persistence callbacks.
 * Reuses upstream plugin kits; verify this small composition when upgrading PG. */
export default function PlateDocumentEditor({ value, onChange, readOnly = false, onReady, markdown = false, hideToolbar = false }: {
  value: Value | string; onChange: (value: Value) => void; readOnly?: boolean; markdown?: boolean; hideToolbar?: boolean;
  onReady?: (getValue: () => Value, organize: () => { changed: boolean; organized: number; skipped: number }, getMarkdown: () => string, waitForImages: () => Promise<void>) => void;
}) {
  const editor = usePlateEditor({
    plugins: [
      ...(hideToolbar ? ImageFeedbackKit : [...FloatingToolbarKit, ...(markdown ? MarkdownBodyToolbarKit : BodyToolbarKit)]),
      ...BodyImageKit,
      ...(markdown ? [] : [...CollapseKit, ...ConversationKit]),
      // Upstream insert/convert toolbar transforms call withoutSuggestions,
      // even when suggestion mode is off. Supply that public API dependency.
      SuggestionPlugin,
      ...BasicMarksKit,
      ...BasicBlocksKit,
      ...FontKit,
      ...TableKit,
      ...MathKit,
      ...(markdown ? CodeYunMarkdownCodeBlockKit : CodeBlockKit),
      ...ListKit,
      ...BodyLinkKit,
      ...(markdown ? CodeYunMarkdownKit : MarkdownKit),
      // A final image/table/equation always has an editable line after it.
      TrailingBlockPlugin.configure({ options: { type: 'p' } }),
    ],
    value: typeof value === 'string' ? editor => readMarkdownDocument(editor, value) : value,
  });
  useLayoutEffect(() => {
    const getValue = () => stripTrailingPlaceholder(editor.children as Value) as Value;
    onReady?.(getValue, () => {
      if (readOnly) throw new Error('当前正文为只读');
      return organizeEditor(editor);
    }, () => editor.api.markdown.serialize({ value: getValue() }), () => waitForImageUploads(editor));
  }, [editor, onReady, readOnly]);
  return <Plate editor={editor} readOnly={readOnly} onValueChange={({ value }) => { if (!readOnly) onChange(stripTrailingPlaceholder(value as any) as Value); }}>
    {/* The iframe viewport bounds the container, so it scrolls and the sticky toolbar stays pinned. */}
    <EditorContainer className="h-dvh"><Editor variant="nodeDetails" onMouseDown={event => {
      // Clicks in the gaps between top-level blocks (around images) or below the end land on the root.
      if (readOnly || event.target !== event.currentTarget) return;
      const blocks = Array.from(event.currentTarget.children).filter(item => item.getAttribute('data-slate-node') === 'element');
      if (blocks.length !== editor.children.length) return;
      const index = gapIndex(blocks.map(item => item.getBoundingClientRect()), event.clientY);
      if (index === null) return;
      const info = (node: any) => node ? { void: editor.api.isVoid(node), emptyParagraph: isEmptyParagraph(node) } : null;
      const before = editor.children[index - 1], after = editor.children[index];
      event.preventDefault();
      if (gapNeedsParagraph(info(before), info(after))) editor.tf.insertNodes({ type: 'p', children: [{ text: '' }] } as any, { at: [index], select: true });
      else if (after && (isEmptyParagraph(after as any) || !before)) editor.tf.select(editor.api.start([index])!);
      else editor.tf.select(editor.api.end([index - 1])!);
      editor.tf.focus();
    }} onKeyDown={event => {
      // Enter on a selected image (or other void block) starts a paragraph after it.
      if (readOnly || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || !editor.selection) return;
      const top = editor.selection.anchor.path[0], node = editor.children[top];
      if (!node || !editor.api.isVoid(node)) return;
      event.preventDefault();
      editor.tf.insertNodes({ type: 'p', children: [{ text: '' }] } as any, { at: [top + 1], select: true });
    }} onDrop={event => {
      if (!readOnly && Array.from(event.dataTransfer.files).some(file => file.type.startsWith('image/'))) {
        event.preventDefault();
        insertOptimisticImages(editor, event.dataTransfer.files);
        return true;
      }
    }} onPaste={event => {
      const files = event.clipboardData.files;
      if (!readOnly && Array.from(files).some(file => file.type.startsWith('image/'))) {
        // Handle binary clipboard images before text/Markdown deserializers.
        event.preventDefault();
        insertOptimisticImages(editor, files);
        return true;
      }
    }} /></EditorContainer>
  </Plate>;
}
