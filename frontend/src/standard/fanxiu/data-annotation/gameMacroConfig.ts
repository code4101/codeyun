const storageKey = 'fanxiu.dataAnnotation.gameMacro.config.v1'
const version = 2
const defaultDragDurationMs = 1500

export interface GameMacroConfig {
  readonly version: number
  readonly defaultShapeSize: number
  readonly dragDurationMode: 'real' | 'fixed'
  readonly defaultDragDurationMs: number
  readonly annotationMode: 'simple' | 'ai'
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))

export function normalizeGameMacroConfig(value: unknown): GameMacroConfig {
  const input = value && typeof value === 'object'
    ? value as Partial<GameMacroConfig> & { recordRealDragDuration?: unknown }
    : {}
  const size = Math.round(Number(input.defaultShapeSize))
  const duration = Math.round(Number(input.defaultDragDurationMs))
  const oldDefault = Math.round(Number(input.version)) !== version && duration === 300
  return {
    version,
    defaultShapeSize: Number.isFinite(size) ? clamp(size, 8, 240) : 50,
    dragDurationMode: input.dragDurationMode === 'fixed' || input.dragDurationMode === 'real'
      ? input.dragDurationMode
      : input.recordRealDragDuration === false ? 'fixed' : 'real',
    defaultDragDurationMs: Number.isFinite(duration) && !oldDefault ? clamp(duration, 50, 3000) : defaultDragDurationMs,
    annotationMode: input.annotationMode === 'ai' ? 'ai' : 'simple',
  }
}

export function loadGameMacroConfig(): GameMacroConfig {
  try {
    return normalizeGameMacroConfig(JSON.parse(localStorage.getItem(storageKey) ?? '{}'))
  } catch {
    return normalizeGameMacroConfig({})
  }
}

export function saveGameMacroConfig(config: GameMacroConfig): void {
  try { localStorage.setItem(storageKey, JSON.stringify(config)) } catch { /* Recording works without storage. */ }
}
