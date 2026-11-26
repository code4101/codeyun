export { createWorkspaceState as createSheetWorkspaceState } from '../../../utils/workspaceState.ts'

/** Publish a new snapshot whenever a single field of a draft changes. */
export function setSheetField<T extends object, K extends keyof T>(state: { value: T }, key: K, value: T[K]) {
  const current = state.value
  if (!Object.is(current[key], value)) state.value = { ...current, [key]: value }
}
