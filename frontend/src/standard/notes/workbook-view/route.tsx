import { useLayoutEffect } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { legacyWorkbookTarget } from './workbookTarget'

export default function NotesWorkbookRedirect({ route, navigation }: ReactRouteServices) {
  const destination = legacyWorkbookTarget(route)
  useLayoutEffect(() => {
    navigation.replace(destination)
  }, [navigation, destination])
  return null
}
