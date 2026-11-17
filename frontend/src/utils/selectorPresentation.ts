import type { CSSProperties } from 'vue';

/** Property sheets retain semantic hues without rendering every input as a filled node. */
export function selectorFieldStyle(style: CSSProperties, field: boolean): CSSProperties {
  if (!field) return style;
  const accent = typeof style.borderColor === 'string' ? style.borderColor : '#4269c8';
  return { ...style, backgroundImage: 'none', borderStyle: 'solid', borderWidth: '1px',
    backgroundColor: `color-mix(in srgb, ${accent} 8%, white)`,
    borderColor: `color-mix(in srgb, ${accent} 45%, #dcdfe6)`,
    color: `color-mix(in srgb, ${accent} 72%, #1f2937)` };
}
