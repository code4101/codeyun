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
 * Resolve the effective category foreground color for a note, taking the new
 * anchor system into account.
 *
 * Rules:
 *   weight <= -1 → gray (no anchor color)
 *   weight == 0  → black (no anchor color)
 *   weight == 1  → c1 derived from anchor RGB stored in custom_fields
 *                  (the backend copies the anchor's RGB onto matched children)
 *                  fallback: bold black if no RGB found
 *   weight >= 2  → c0 derived from own anchor RGB; background uses c2
 *
 * The legacy palette-based categoryColor is used as a last fallback for
 * notes that predate the new system.
 */
export function resolveAnchorCategoryColor(
  weight: number,
  customFields: any[] | null | undefined,
  legacyCategoryColor?: string,
): { foreground: string; background: string | null } {
  const w = Number.isFinite(weight) ? Math.trunc(weight) : 0;

  if (w <= 0) {
    return { foreground: w < 0 ? '#70757e' : '#111827', background: null };
  }

  const rgb = getAnchorRgbFromCustomFields(customFields);
  if (!rgb) {
    if (w >= 2 && legacyCategoryColor) {
      // Anchor node with legacy palette color but no AI RGB yet — derive from palette.
      const triple = deriveAnchorColorTriple(legacyCategoryColor);
      return { foreground: triple.c0, background: triple.c2 };
    }
    // weight=1 child with no anchor match, or anchor with no color at all → black bold.
    return { foreground: '#111827', background: null };
  }

  const baseHex = anchorScoresToHex(rgb.r, rgb.g, rgb.b);
  const triple = deriveAnchorColorTriple(baseHex);

  return w >= 2
    ? { foreground: triple.c0, background: triple.c2 }
    : { foreground: triple.c1, background: null };
}

/**
 * Color the content and the progress outline independently, including on filled cards.
 *
 * When customFields is supplied the new anchor-color system is used to derive
 * foreground/background from the AI-generated RGB scores stored on the note.
 * legacyCategoryColor is the existing palette-resolved color and acts as the
 * fallback for notes that have no anchor RGB yet.
 */
export function getCalendarWeightVisual(
  level: number,
  legacyCategoryColor = '#000000',
  weight?: number,
  customFields?: any[] | null,
) {
  const fontSize = level >= 5 ? 22 : level >= 4 ? 20 : level >= 3 ? 18 : level >= 2 ? 16 : level >= 1 ? 14 : level >= 0 ? 12 : 10;

  if (weight !== undefined && customFields !== undefined) {
    const { foreground, background } = resolveAnchorCategoryColor(
      weight,
      customFields,
      legacyCategoryColor,
    );
    return {
      color: foreground,
      backgroundColor: background ?? 'transparent',
      progressColor: foreground,
      fontWeight: level === 1 || level >= 3 ? 700 : 400,
      fontSize,
      height: Math.max(20, Math.ceil(fontSize * 1.25) + 4),
    };
  }

  // Legacy path: level-only logic, no anchor fields available.
  const fill = level >= 2
    ? mixWeightedColors([{ color: legacyCategoryColor, weight: 82 }, { color: '#FFFFFF', weight: 18 }])
    : null;
  return {
    color: level < 0 ? '#70757e' : fill ? getReadableTextColor(fill) : legacyCategoryColor,
    backgroundColor: fill ? toHex(fill) : 'transparent',
    progressColor: legacyCategoryColor,
    fontWeight: level === 1 || level >= 3 ? 700 : 400,
    fontSize,
    height: Math.max(20, Math.ceil(fontSize * 1.25) + 4),
  };
}
