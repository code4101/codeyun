const sortFields = {
  weight: { label: '权重', value: (note: SortableDayNote) => Number(note.weight) || 0 },
  time: { label: '时间', value: (note: SortableDayNote) => note.start_at || note.created_at || 0 },
};

interface SortableDayNote {
  weight?: number | null;
  start_at?: number | null;
  created_at?: number | null;
}

export interface CalendarDaySortRule {
  field: keyof typeof sortFields;
  direction: 'asc' | 'desc';
}

export const calendarDaySortFields = (Object.keys(sortFields) as CalendarDaySortRule['field'][]).map(field => ({
  field, label: sortFields[field].label,
}));

export const defaultCalendarDaySort = (): CalendarDaySortRule[] => [
  { field: 'weight', direction: 'desc' },
  { field: 'time', direction: 'asc' },
];

export function normalizeCalendarDaySort(value: unknown): CalendarDaySortRule[] {
  const rules: CalendarDaySortRule[] = [];
  if (Array.isArray(value)) {
    for (const item of value) {
      if (!item || !Object.prototype.hasOwnProperty.call(sortFields, item.field)
        || !['asc', 'desc'].includes(item.direction)) continue;
      if (!rules.some(rule => rule.field === item.field)) rules.push({ field: item.field, direction: item.direction });
    }
  }
  return rules.length ? rules : defaultCalendarDaySort();
}

/** Compare in rule order; exact ties retain the input order via stable Array.sort. */
export function createCalendarDayComparator(rules: readonly CalendarDaySortRule[]) {
  const keys = rules.map(({ field, direction }) => ({ value: sortFields[field].value, sign: direction === 'asc' ? 1 : -1 }));
  return (a: SortableDayNote, b: SortableDayNote): number => {
    for (const { value, sign } of keys) {
      const diff = value(a) - value(b);
      if (diff) return diff * sign;
    }
    return 0;
  };
}
