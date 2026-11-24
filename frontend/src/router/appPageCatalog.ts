import { pluginPageRegistry } from '@/plugins'
import { standardPageRegistry } from '@/standard'
import type { AppPageDefinition } from './pageRegistryTypes'

export const pageRegistry: AppPageDefinition[] = [...standardPageRegistry, ...pluginPageRegistry]
