import { CircleCheck, CircleClose, Hide } from '@element-plus/icons-vue'
import type { Component } from 'vue'

import type { FeatureAccessDecision, FeatureAccessTreeItem } from '@/api/access'

export type PermissionViewState = Exclude<FeatureAccessDecision, 'inherit'>

export interface PermissionStateOption {
  value: PermissionViewState
  label: string
  icon: Component
}

export const permissionStateOptions = [
  { value: 'allow', label: '可用', icon: CircleCheck },
  { value: 'hidden', label: '隐藏', icon: Hide },
  { value: 'deny', label: '禁用', icon: CircleClose },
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