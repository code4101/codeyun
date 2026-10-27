import { useState } from 'react';
import { ListTree } from 'lucide-react';
import { type Value } from 'platejs';
import { useEditorRef, useEditorReadOnly, type PlateEditor } from 'platejs/react';
import { ToolbarButton } from '@/components/ui/toolbar';
import { organizeBlocks } from './documentOrganization';

/** One history batch, using the same editable value and normal save pipeline. */
export function organizeEditor(editor: PlateEditor) {
  const result = organizeBlocks(editor.children);
  if (!result.changed) return result;
  editor.tf.withNewBatch(() => editor.tf.withoutNormalizing(() => {
    editor.tf.deselect();
    for (let index = editor.children.length - 1; index >= 0; index--) editor.tf.removeNodes({ at: [index] });
    editor.tf.insertNodes(result.blocks as Value, { at: [0] });
  }));
  // Closed content must not retain an invisible caret. Its editable header also
  // routes Ctrl+Z to this editor's history (plateCollapseKit).
  requestAnimationFrame(() => {
    const first = editor.children[0];
    if (first.type === 'codeyun-collapse' && first.collapsed) {
      editor.tf.deselectDOM();
      (editor.api.toDOMNode(first)?.querySelector('.codeyun-collapse-title') as HTMLInputElement | null)?.focus();
    } else editor.tf.focus({ at: editor.api.start([0])! });
  });
  return result;
}

export function OrganizeButton() {
  const editor = useEditorRef();
  const readOnly = useEditorReadOnly();
  const [message, setMessage] = useState('');
  if (readOnly) return null;
  return <>
    <ToolbarButton aria-label="整理当前文档" tooltip="按编号整理为折叠条目，可撤销"
      onMouseDown={event => event.preventDefault()} onClick={() => {
        const result = organizeEditor(editor);
        setMessage(`${result.changed ? `已整理 ${result.organized} 条` : '无需整理'}${result.skipped ? `，保留 ${result.skipped} 条待执行任务` : ''}`);
      }}><ListTree /><span>整理</span></ToolbarButton>
    {message && <span role="status" style={{ fontSize: 11, marginInline: 4 }}>{message}</span>}
  </>;
}
