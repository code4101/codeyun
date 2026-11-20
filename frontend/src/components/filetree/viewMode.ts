/** 文件结构的显示方式：默认常规目录树，冰柱图是可切换的候选视图。按浏览器记住上次的选择，各页面共用一个。 */
import { ref } from 'vue'

export type TreeView = 'tree' | 'icicle'
export const TREE_VIEWS: { id: TreeView; label: string }[] = [{ id: 'tree', label: '目录树' }, { id: 'icicle', label: '冰柱图' }]
const KEY = 'filetree.view'

function stored(): TreeView {
  try { return localStorage.getItem(KEY) === 'icicle' ? 'icicle' : 'tree' } catch { return 'tree' }
}
const mode = ref<TreeView>(stored())

export function useTreeView() {
  return mode
}
export function setTreeView(v: TreeView) {
  mode.value = v
  try { localStorage.setItem(KEY, v) } catch { /* 只是偏好 */ }
}
