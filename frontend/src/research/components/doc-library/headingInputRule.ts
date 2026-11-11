import { textblockTypeInputRule } from '@milkdown/kit/prose/inputrules'
import type { NodeType } from '@milkdown/kit/prose/model'

/** 行首输入 # + 空格直接设置标题级别；已有标题也按本次输入重设，保留原生撤销行为。 */
export function headingInputRule(heading: NodeType) {
  return textblockTypeInputRule(/^(#{1,6})\s$/, heading, match => ({ level: match[1]!.length }))
}
