import type { FeatureAccessDecision, FeatureAccessTreeItem } from '@/api/access'

export type PermissionViewState = Exclude<FeatureAccessDecision, 'inherit'>

export interface PermissionStateOption {
  value: PermissionViewState
  label: string
}

export const permissionStateOptions = [
  { value: 'allow', label: '可用' },
  { value: 'hidden', label: '隐藏' },
  { value: 'deny', label: '禁用' },
] as const satisfies readonly PermissionStateOption[]

export const isPermissionViewState = (
  decision: FeatureAccessDecision | undefined,
): decision is PermissionViewState => (
  decision === 'allow' || decision === 'hidden' || decision === 'deny'
)

export const resolvePermissionState = (
  item: Pick<FeatureAccessTreeItem, 'configured_decision' | 'effective_decision' | 'effective_value'>,
): PermissionViewState => {
  if (isPermissionViewState(item.configured_decision)) return item.configured_decision
  if (isPermissionViewState(item.effective_decision)) return item.effective_decision
  return item.effective_value ? 'allow' : 'deny'
}
