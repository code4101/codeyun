import type { CSSProperties } from 'react'
import { fromHex, getReadableTextColor, toHex, type RgbColor, type StandardColor } from '@/features/color-tools/colorToolkit'

export const colorStateKey = 'color_tools_state_v1'
export const defaultHex = '#87CEEB'
export interface MixColor { id: number; hex: string; weight: number }
export interface ColorWorkspace {
  currentHex: string
  mixFillHex: string
  mixEntries: MixColor[]
}

let colorId = 0
export const newMixColor = (hex: string, weight = 100) => ({ id: ++colorId, hex, weight })
export function mixWeight(value: unknown) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.max(0, Math.min(100, Math.round(number))) : 0
}

export function readColorWorkspace(): ColorWorkspace {
  const defaults = () => ({ currentHex: defaultHex, mixFillHex: defaultHex, mixEntries: [newMixColor(defaultHex)] })
  try {
    const saved = JSON.parse(localStorage.getItem(colorStateKey) ?? 'null')
    if (saved?.version !== 1) return defaults()
    const currentHex = toHex(fromHex(saved.currentHex || defaultHex))
    const mixFillHex = toHex(fromHex(saved.mixFillHex || defaultHex))
    const mixEntries = (Array.isArray(saved.mixEntries) ? saved.mixEntries : []).flatMap((entry: Partial<MixColor> | null) => {
      try { return [newMixColor(toHex(fromHex(entry?.hex || defaultHex)), mixWeight(entry?.weight))] }
      catch { return [] }
    })
    const [first] = mixEntries
    // Migrate the old built-in example, while preserving deliberate user palettes.
    if (first && mixEntries.length === 1 && (currentHex === '#7B2D54' || currentHex === defaultHex)
        && mixFillHex === '#FFFFFF' && first.hex === currentHex && first.weight === 100) return defaults()
    return { currentHex, mixFillHex, mixEntries }
  } catch { return defaults() }
}

export function saveColorWorkspace({ mixEntries, ...rest }: ColorWorkspace) {
  try {
    localStorage.setItem(colorStateKey, JSON.stringify({ version: 1, ...rest, mixEntries: mixEntries.map(({ hex, weight }) => ({ hex, weight })) }))
  } catch { /* Keep editing when storage is unavailable. */ }
}

export function secondaryColorName(color: StandardColor) {
  const english = color.enNames[0]
  return english && english !== color.displayName ? english : ''
}

export function colorCardStyle(hex: string, rgb: RgbColor = fromHex(hex)): CSSProperties {
  const foreground = getReadableTextColor(rgb)
  const darkText = foreground === '#111827'
  return { background: hex, color: foreground, '--sim-fg': foreground,
    '--sim-fg-muted': darkText ? 'rgba(17,24,39,0.72)' : 'rgba(255,255,255,0.84)',
    '--sim-chip-bg': darkText ? 'rgba(255,255,255,0.56)' : 'rgba(15,23,42,0.22)',
    '--sim-chip-border': darkText ? 'rgba(17,24,39,0.24)' : 'rgba(255,255,255,0.46)' } as CSSProperties
}
