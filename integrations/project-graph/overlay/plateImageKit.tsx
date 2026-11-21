import { useRef, useState, type PointerEvent } from 'react';
import { ImagePlus } from 'lucide-react';
import { ImagePlugin } from '@platejs/media/react';
import { type TImageElement } from 'platejs';
import { PlateElement, type PlateElementProps, createPlatePlugin, useEditorRef, useEditorReadOnly, useSelected } from 'platejs/react';
import { FixedToolbar } from '@/components/ui/fixed-toolbar';
import { FixedToolbarButtons } from '@/components/ui/fixed-toolbar-buttons';
import { ToolbarButton } from '@/components/ui/toolbar';
import { CollapseButton } from './plateCollapseKit';
import { uploadImage, insertOptimisticImages, ImageUploadPreviews, useLocalImagePreview } from './plateImageUploads';
export { setImageUploader } from './plateImageUploads';
import { OrganizeButton } from './plateOrganization';
import { ConversationButton } from './plateConversationKit';

// Images are never kept as data URLs in the Plate value (they bloated PRG and
// document bodies): paste, drop and the toolbar all read the file, then the
// host uploads it to the attachment store and the value keeps only its URL.
function BodyImage(props: PlateElementProps<TImageElement>) {
  const editor = useEditorRef();
  const src = useLocalImagePreview(editor, props.element.url);
  const selected = useSelected();
  const readOnly = useEditorReadOnly();
  const width = typeof props.element.width === 'number' || typeof props.element.width === 'string' ? props.element.width : undefined;
  const image = useRef<HTMLImageElement>(null);
  const [previewWidth, setPreviewWidth] = useState<number | null>(null);
  const drag = useRef<{ pointer: number; x: number; y: number; width: number; height: number; scale: number; max: number; next: number } | null>(null);
  // Preview locally; one model operation on release gives one undo step and
  // uses the same persistence path in PG bodies and independent documents.
  const startResize = (event: PointerEvent<HTMLSpanElement>) => {
    if (readOnly || event.button !== 0 || !image.current) return;
    event.preventDefault(); event.stopPropagation();
    const element = image.current, rect = element.getBoundingClientRect();
    if (!rect.width || !rect.height || !element.offsetWidth) return;
    const scale = rect.width / element.offsetWidth;
    drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY,
      width: element.offsetWidth, height: rect.height / scale, scale,
      max: element.parentElement?.parentElement?.clientWidth || element.offsetWidth, next: element.offsetWidth };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const moveResize = (event: PointerEvent<HTMLSpanElement>) => {
    const current = drag.current;
    if (!current || current.pointer !== event.pointerId) return;
    event.preventDefault(); event.stopPropagation();
    const ratio = current.height / current.width;
    // Project onto the image diagonal so either horizontal or vertical drag
    // resizes proportionally, including inside a scaled graph panel.
    const delta = ((event.clientX - current.x) + (event.clientY - current.y) * ratio) / (1 + ratio * ratio) / current.scale;
    current.next = Math.round(Math.min(current.max, Math.max(Math.min(48, current.max), current.width + delta)));
    setPreviewWidth(current.next);
  };
  const finishResize = (event: PointerEvent<HTMLSpanElement>, commit: boolean) => {
    const current = drag.current;
    if (!current || current.pointer !== event.pointerId) return;
    event.preventDefault(); event.stopPropagation();
    drag.current = null;
    if (commit && !readOnly && current.next !== current.width) {
      const at = editor.api.findPath(props.element);
      if (at) editor.tf.withNewBatch(() => editor.tf.setNodes({ width: current.next }, { at }));
    }
    setPreviewWidth(null);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };
  return <PlateElement {...props}>
    <span contentEditable={false} style={{ display: 'inline-block', position: 'relative', maxWidth: '100%', verticalAlign: 'top' }}>
      <img ref={image} src={src} alt={props.element.name as string || ''} draggable={false}
        style={{ display: 'block', width: previewWidth ?? width, maxWidth: '100%', height: 'auto' }} />
      {/* Inset overlay keeps both contrasting rings above the image, even at
          clipped editor edges or beside another image, without changing layout. */}
      {selected && !readOnly && <span aria-hidden="true" data-image-selection="true" style={{
        position: 'absolute', inset: 0, pointerEvents: 'none',
        outline: '3px solid #111', outlineOffset: -5, boxShadow: 'inset 0 0 0 2px #fff',
      }} />}
      {selected && !readOnly && <span role="separator" aria-label="拖拽缩放图片" title="拖拽缩放图片"
        data-image-resize="true" onPointerDown={startResize} onPointerMove={moveResize}
        onPointerUp={event => finishResize(event, true)} onPointerCancel={event => finishResize(event, false)}
        onLostPointerCapture={event => finishResize(event, false)}
        style={{ position: 'absolute', right: 0, bottom: 0, width: 14, height: 14,
          background: '#409eff', border: '2px solid #fff', boxShadow: '0 0 0 1px #111',
          cursor: 'nwse-resize', touchAction: 'none', userSelect: 'none' }} />}
    </span>
    {props.children}
  </PlateElement>;
}

function ImageButton() {
  const editor = useEditorRef();
  const readOnly = useEditorReadOnly();
  const input = useRef<HTMLInputElement>(null);
  if (readOnly) return null;
  return <>
    <ToolbarButton tooltip="插入图片" aria-label="插入图片"
      onMouseDown={event => event.preventDefault()} onClick={() => input.current?.click()}>
      <ImagePlus />
    </ToolbarButton>
    <input ref={input} type="file" accept="image/*" multiple hidden onChange={event => {
      if (event.currentTarget.files?.length) insertOptimisticImages(editor, event.currentTarget.files);
      event.currentTarget.value = '';
    }} />
  </>;
}

export const BodyImageKit = [ImagePlugin.configure({ options: { uploadImage } }).withComponent(BodyImage)];
function BodyToolbar() {
  const readOnly = useEditorReadOnly();
  if (readOnly) return null;
  return <FixedToolbar><ImageButton /><CollapseButton /><ConversationButton /><OrganizeButton /><FixedToolbarButtons /></FixedToolbar>;
}
export const BodyToolbarKit = [createPlatePlugin({
  key: 'fixed-toolbar',
  render: { beforeEditable: BodyToolbar, afterEditable: ImageUploadPreviews },
})];
export const MarkdownBodyToolbarKit = [createPlatePlugin({
  key: 'fixed-toolbar',
  render: { beforeEditable: () => <FixedToolbar><ImageButton /></FixedToolbar>, afterEditable: ImageUploadPreviews },
})];
export const ImageFeedbackKit = [createPlatePlugin({
  key: 'markdown-image-feedback',
  render: { afterEditable: ImageUploadPreviews },
})];
