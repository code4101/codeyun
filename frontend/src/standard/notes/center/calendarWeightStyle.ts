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
  return Number.isFinite(weight) ? Math.max(0, weight - start) : 0;
}
