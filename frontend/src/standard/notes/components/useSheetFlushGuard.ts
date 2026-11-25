import { useEffect, type RefObject } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { RouteNavigation } from '@/router/reactRoute'
import type { NoteSheetGridHandle } from './noteSheetGridContract'

export function useSheetFlushGuard(
  navigation: RouteNavigation,
  grid: RefObject<NoteSheetGridHandle | null>,
  onError: (message: string) => void,
  skip?: (destination: string) => boolean,
) {
  useEffect(() => navigation.beforeLeave?.(async destination => {
    if (skip?.(destination)) return true
    try {
      await grid.current?.flush()
      return true
    } catch (error) {
      onError(errorMessage(error) || '工作表尚未保存')
      return false
    }
  }), [navigation, grid, onError, skip])
}
