import { useRef } from 'react';
import { ImagePlus } from 'lucide-react';
import { insertImageFromFiles } from '@platejs/media';
import { ImagePlugin } from '@platejs/media/react';
import { type TImageElement } from 'platejs';
import { PlateElement, type PlateElementProps, createPlatePlugin, useEditorRef, useEditorReadOnly, useSelected } from 'platejs/react';
import { FixedToolbar } from '@/components/ui/fixed-toolbar';
import { FixedToolbarButtons } from '@/components/ui/fixed-toolbar-buttons';
import { ToolbarButton } from '@/components/ui/toolbar';
import { CollapseButton } from './plateCollapseKit';
import { OrganizeButton } from './plateOrganization';
import { ConversationButton } from './plateConversationKit';

// Images are never kept as data URLs in the Plate value (they bloated PRG and
// document bodies): paste, drop and the toolbar all read the file, then the
// host uploads it to the attachment store and the value keeps only its URL.
type ImageUploader = (dataUrl: string) => Promise<string>;
let uploader: ImageUploader | undefined;
/** Set by the frame entry; the host answers with the stored attachment URL. */
export function setImageUploader(value: ImageUploader) { uploader = value; }
async function uploadImage(dataUrl: string | ArrayBuffer) {
  if (typeof dataUrl !== 'string' || !dataUrl.startsWith('data:')) return String(dataUrl);
  if (!uploader) throw new Error('图片上传不可用');
  return uploader(dataUrl);
}
function BodyImage(props: PlateElementProps<TImageElement>) {
  const selected = useSelected();
  const readOnly = useEditorReadOnly();
  return <PlateElement {...props}>
    <span contentEditable={false} style={{ display: 'inline-block', position: 'relative', maxWidth: '100%', verticalAlign: 'top' }}>
      <img src={props.element.url} alt={props.element.name as string || ''}
        style={{ display: 'block', maxWidth: '100%', height: 'auto' }} />
      {/* Inset overlay keeps both contrasting rings above the image, even at
          clipped editor edges or beside another image, without changing layout. */}
      {selected && !readOnly && <span aria-hidden="true" data-image-selection="true" style={{
        position: 'absolute', inset: 0, pointerEvents: 'none',
        outline: '3px solid #111', outlineOffset: -5, boxShadow: 'inset 0 0 0 2px #fff',
      }} />}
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
      if (event.currentTarget.files?.length) insertImageFromFiles(editor, event.currentTarget.files);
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
  render: { beforeEditable: BodyToolbar },
})];
