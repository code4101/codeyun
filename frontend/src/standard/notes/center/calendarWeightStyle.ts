import { getReadableTextColor, mixWeightedColors, toHex } from '../../../features/color-tools/colorMath.ts';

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

/** Color the content and the progress outline independently, including on filled cards. */
export function getCalendarWeightVisual(level: number, categoryColor = '#000000') {
  const fill = level >= 2
    ? mixWeightedColors([{ color: categoryColor, weight: 82 }, { color: '#FFFFFF', weight: 18 }])
    : null;
  const fontSize = level >= 5 ? 17 : level >= 4 ? 14 : 12;
  return {
    color: level < 0 ? '#70757e' : fill ? getReadableTextColor(fill) : categoryColor,
    backgroundColor: fill ? toHex(fill) : 'transparent',
    progressColor: categoryColor,
    fontWeight: level === 1 || level >= 3 ? 700 : 400,
    fontSize,
    height: Math.max(20, Math.ceil(fontSize * 1.25) + 4),
  };
}
