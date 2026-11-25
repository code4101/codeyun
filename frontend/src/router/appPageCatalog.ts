import { pluginPageRegistry } from '@/plugins'
import { standardPageRegistry } from '@/standard'
import type { AppPageDefinition } from './pageRegistryTypes'
import { resourcePages } from './resourcePages'

export const pageRegistry: AppPageDefinition[] = [...standardPageRegistry, ...pluginPageRegistry, ...resourcePages]
