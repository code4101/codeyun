import { getReadableTextColor, mixWeightedColors, toHex } from '../../../features/color-tools/colorMath.ts';
import {
  anchorScoresToHex,
  deriveAnchorColorTriple,
  getAnchorRgbFromCustomFields,
} from '../../../features/color-tools/noteAnchorColor.ts';

export const calendarWeightStyleViews = [
  { value: 'month', label: '月', start: 0 },
  { value: 'year', label: '年', start: 1 },
  { value: 'volume', label: '卷', start: 2 },
  { value: 'era', label: '纪', start: 3 },
] as const;

export type CalendarScale = typeof calendarWeightStyleViews[number]['value'];
export type CalendarWeightStyleStarts = Record<CalendarScale, number>;

export function normalizeCalendarWeightStyleStarts(value?: unknown): CalendarWeightStyleStarts {
  const saved = value as Partial<Record<CalendarScale, unknown>> | null | undefined;
  return Object.fromEntries(calendarWeightStyleViews.map(({ value: view, start }) => {
    const raw = saved?.[view];
    return [view, typeof raw === 'number' && Number.isSafeInteger(raw) && raw >= 0 ? raw : start];
  })) as CalendarWeightStyleStarts;
}

/** Only visual emphasis is shifted. Queries, sorting, and packing keep the original weight. */
export function getCalendarWeightStyleLevel(weight: number, start: number): number {
  return Math.max(-1, (Number.isFinite(weight) ? Math.trunc(weight) : 0) - start);
}

/**
 * Read c0/c1/c2 from the same category color for the anchor and its children.
 * An anchor can use its own RGB before its palette entry becomes available.
 * Children may have obsolete copies of anchor RGB, so their fields are ignored.
 */
export function resolveAnchorCategoryColor(
  weight: number,
  customFields: any[] | null | undefined,
  categoryColor?: string,
  anchorKey?: string,
): { foreground: string; background: string | null } {
  const w = Number.isFinite(weight) ? Math.trunc(weight) : 0;

  if (w <= 0) {
    return { foreground: w < 0 ? '#70757e' : '#111827', background: null };
  }

  const rgb = w >= 2 && !anchorKey ? getAnchorRgbFromCustomFields(customFields) : null;
  const baseHex = rgb ? anchorScoresToHex(rgb.r, rgb.g, rgb.b) : w >= 2 || anchorKey ? categoryColor : undefined;
  if (!baseHex) return { foreground: '#111827', background: null };
  const triple = deriveAnchorColorTriple(baseHex, anchorKey);

  return w >= 2
    ? { foreground: triple.c0, background: triple.c2 }
    : { foreground: triple.c1, background: null };
}

/**
 * Color the content and the progress outline independently, including on filled cards.
 */
export function getCalendarWeightVisual(
  level: number,
  categoryColor?: string,
  weight?: number,
  customFields?: any[] | null,
  anchorKey?: string,
) {
  const fontSize = level >= 5 ? 22 : level >= 4 ? 20 : level >= 3 ? 18 : level >= 2 ? 16 : level >= 1 ? 14 : level >= 0 ? 12 : 10;
  const typography = {
    fontWeight: level >= 3 ? 700 : 400,
    fontSize,
    height: Math.max(20, Math.ceil(fontSize * 1.25) + 4),
  };

  if (weight !== undefined && customFields !== undefined) {
    const { foreground, background } = resolveAnchorCategoryColor(
      weight,
      customFields,
      categoryColor,
      anchorKey,
    );
    return {
      color: foreground,
      backgroundColor: background ?? 'transparent',
      progressColor: foreground,
      ...typography,
    };
  }

  const legacyCategoryColor = categoryColor ?? '#000000';
  const fill = level >= 2
    ? mixWeightedColors([{ color: legacyCategoryColor, weight: 82 }, { color: '#FFFFFF', weight: 18 }])
    : null;
  return {
    color: level < 0 ? '#70757e' : fill ? getReadableTextColor(fill) : legacyCategoryColor,
    backgroundColor: fill ? toHex(fill) : 'transparent',
    progressColor: legacyCategoryColor,
    ...typography,
  };
}
