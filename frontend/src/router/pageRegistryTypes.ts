import type { UiPresentationOptions } from './uiPresentation'
import type { ReactRouteLoader } from './reactRoute'

export interface AppPageDefinition extends UiPresentationOptions {
  /** workspace 自己分配 Pane；document 使用 Shell 内的单个文档 Pane。 */
  pageLayout?: 'workspace' | 'document'
  routeName: string
  canonicalPath: string
  permissionKey?: string
  skipFeatureAccess?: boolean
  requiresAuth?: boolean
  requiresAdmin?: boolean
  ipadOnly?: boolean
  menuPath?: string | null
  react: ReactRouteLoader
}
