import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import { BookshelfCatalog } from './BookshelfCatalog'
import { createBookshelfPage } from './createBookshelfPage'
import './bookshelfPage.css'

type Controller = ReturnType<typeof createBookshelfPage>

function Catalog({ controller }: { controller: Controller }) {
  const model = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  return <BookshelfCatalog model={model} />
}

export default function BookshelfPage({ workspace, services, notify, themeClass }: {
  workspace: ReaderWorkspaceController
  services: ReactRouteServices
  notify: (kind: 'info' | 'error', message: string) => void
  themeClass: string
}) {
  const latest = useRef({ navigation: services.navigation, notify })
  latest.current = { navigation: services.navigation, notify }
  const [controller, setController] = useState<Controller | null>(null)
  useEffect(() => {
    const page = createBookshelfPage({
      account: services.account, workspace,
      resolve: path => latest.current.navigation.resolve(path),
      push: path => latest.current.navigation.push(path),
      notify: (kind, message) => latest.current.notify(kind, message),
    })
    setController(page)
    return () => page.dispose()
  }, [services.account, workspace])

  return <div className={`pdf-library-page library-reader-theme-dialog ${themeClass}`}>
    {controller && <Catalog controller={controller} />}
  </div>
}
