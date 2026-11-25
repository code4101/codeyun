export interface NoteTypeAssignment {
  key: string;
  weight: number;
}

export const NOTE_TYPE_WEIGHT_DEFAULT = 100;
export const NOTE_TYPE_WEIGHT_MIN = 0;
export const NOTE_TYPE_WEIGHT_MAX = 100;
export const NOTE_CATEGORY_UNCATEGORIZED = 'uncategorized';

const HEX_COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;
const LEGACY_COLOR_TYPE_PREFIX = 'legacy_color_';

export const normalizeNodeColor = (value: string | null | undefined) => {
  if (!value) return null;
  const trimmed = value.trim();
  if (!HEX_COLOR_RE.test(trimmed)) return null;
  if (trimmed.length === 4) {
    const [hash, r, g, b] = trimmed;
    return `${hash}${r}${r}${g}${g}${b}${b}`.toUpperCase();
  }
  return trimmed.toUpperCase();
};

export const buildLegacyColorTypeKey = (color: string | null | undefined) => {
  const normalized = normalizeNodeColor(color);
  if (!normalized) return null;
  return `${LEGACY_COLOR_TYPE_PREFIX}${normalized.slice(1).toLowerCase()}`;
};

export const isLegacyColorTypeKey = (key: string | null | undefined) => typeof key === 'string' && key.startsWith(LEGACY_COLOR_TYPE_PREFIX);

export const getLegacyColorFromTypeKey = (key: string | null | undefined) => {
  if (!isLegacyColorTypeKey(key)) return null;
  const suffix = String(key).slice(LEGACY_COLOR_TYPE_PREFIX.length).trim();
  if (suffix.length !== 6 || /[^0-9a-f]/i.test(suffix)) return null;
  return `#${suffix.toUpperCase()}`;
};

export const normalizeNoteTypeWeight = (value: unknown, fallback: number = NOTE_TYPE_WEIGHT_DEFAULT) => {
  const numeric = typeof value === 'number' ? value : Number(value);
  const normalized = Number.isFinite(numeric) ? Math.round(numeric) : fallback;
  return Math.min(NOTE_TYPE_WEIGHT_MAX, Math.max(NOTE_TYPE_WEIGHT_MIN, normalized));
};

export const normalizeNoteTypeAssignments = (
  value: unknown,
  fallbackType: string | null | undefined = NOTE_CATEGORY_UNCATEGORIZED,
  options: { allowEmpty?: boolean } = {}
): NoteTypeAssignment[] => {
  const list = Array.isArray(value) ? value : [];
  const normalized: NoteTypeAssignment[] = [];
  const indexByKey = new Map<string, number>();

  for (const item of list) {
    let key = '';
    let weight = NOTE_TYPE_WEIGHT_DEFAULT;

    if (item && typeof item === 'object' && !Array.isArray(item)) {
      key = typeof (item as any).key === 'string' ? (item as any).key.trim() : '';
      weight = normalizeNoteTypeWeight((item as any).weight);
    } else if (Array.isArray(item) && item.length >= 2) {
      key = typeof item[0] === 'string' ? item[0].trim() : '';
      weight = normalizeNoteTypeWeight(item[1]);
    }

    if (!key) continue;
    if (key === 'note' || key === 'doc' || key === 'memo') key = 'general';

    const existingIndex = indexByKey.get(key);
    if (existingIndex !== undefined) {
      normalized[existingIndex] = { key, weight };
      continue;
    }

    indexByKey.set(key, normalized.length);
    normalized.push({ key, weight });
  }

  if (normalized.length > 0) return normalized;

  if (options.allowEmpty) return [];

  const fallback = typeof fallbackType === 'string' && fallbackType.trim() ? fallbackType.trim() : NOTE_CATEGORY_UNCATEGORIZED;
  return [{ key: fallback, weight: NOTE_TYPE_WEIGHT_DEFAULT }];
};

export const createEffectiveNoteTypes = (
  noteTypes: unknown,
  fallbackType: string | null | undefined = 'general',
  legacyColor?: string | null
) => {
  const normalized = normalizeNoteTypeAssignments(noteTypes, fallbackType);
  const normalizedColor = normalizeNodeColor(legacyColor);
  const fallback = typeof fallbackType === 'string' && fallbackType.trim() ? fallbackType.trim() : 'general';
  if (!normalizedColor) return normalized;
  if (Array.isArray(noteTypes) && noteTypes.length > 0) {
    if (!(normalized.length === 1 && normalized[0].key === fallback && normalized[0].weight === NOTE_TYPE_WEIGHT_DEFAULT)) {
      return normalized;
    }
  }
  const legacyKey = buildLegacyColorTypeKey(normalizedColor);
  return legacyKey ? [{ key: legacyKey, weight: NOTE_TYPE_WEIGHT_DEFAULT }] : normalized;
};
