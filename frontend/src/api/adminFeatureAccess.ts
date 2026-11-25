import api from '@/api'
import type { FeatureAccessContext } from '@/api/access'

export const moveFeatureDirectoryNode = async (
  key: string,
  targetKey: string,
  position: 'before' | 'after' | 'inside',
  signal?: AbortSignal,
): Promise<void> => {
  await api.post('/admin/feature-access/directory/move', { key, target_key: targetKey, position }, { signal })
}

export const fetchAdminAnonymousFeatureAccessContext = async (signal?: AbortSignal): Promise<FeatureAccessContext> => {
  const response = await api.get('/admin/feature-access/subjects/anonymous', { signal })
  return response.data
}

export const fetchAdminUserFeatureAccessContext = async (
  userId: number,
  signal?: AbortSignal,
): Promise<FeatureAccessContext> => {
  const response = await api.get(`/admin/feature-access/subjects/users/${userId}`, { signal })
  return response.data
}

export const updateAdminAnonymousFeatureAccessContext = async (
  overrides: Record<string, string>,
  applyToDescendants?: string,
  signal?: AbortSignal,
): Promise<FeatureAccessContext> => {
  const response = await api.put('/admin/feature-access/subjects/anonymous', { overrides, apply_to_descendants: applyToDescendants }, { signal })
  return response.data
}

export const updateAdminUserFeatureAccessContext = async (
  userId: number,
  overrides: Record<string, string>,
  applyToDescendants?: string,
  signal?: AbortSignal,
): Promise<FeatureAccessContext> => {
  const response = await api.put(`/admin/feature-access/subjects/users/${userId}`, { overrides, apply_to_descendants: applyToDescendants }, { signal })
  return response.data
}
