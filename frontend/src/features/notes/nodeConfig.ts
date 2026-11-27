import { fetchNoteCategoryPalette, updateNoteCategoryPalette, type NoteCategoryPaletteResponse } from '@/api/noteTypes';
import { fromHex, getReadableTextColor, mixWeightedColors, toHex } from '@/features/color-tools/colorMath';
import {
  getNoteTypePaletteLoadPromiseState,
  getNoteTypePaletteState,
  setNoteTypePaletteItems,
  setNoteTypePaletteLoadPromiseState,
} from '@/features/notes/noteTypePaletteState';

import {
  getLegacyColorFromTypeKey,
  isLegacyColorTypeKey,
  normalizeNodeColor,
  normalizeNoteTypeAssignments,
  NOTE_CATEGORY_UNCATEGORIZED,
  type NoteTypeAssignment,
} from './noteTypeAssignments';

export * from './noteTypeAssignments';
export { resetNoteTypePaletteState } from '@/features/notes/noteTypePaletteState';

export interface NodeTypeItem {
  id: string;
  label: string;
  description: string;
  baseColor: string;
  lightColor: string;
  order?: number;
  builtin?: boolean;
  source?: 'builtin' | 'custom' | 'legacy' | 'import';
  generatedFromColor?: string | null;
  colorless?: boolean;
  anchorStartAt?: number;
}

export interface NoteFormItem {
  id: string;
  label: string;
  description: string;
}

export interface NoteTypePaletteItem {
  key: string;
  label: string;
  color: string | null;
  description?: string;
  order: number;
  builtin: boolean;
  source: 'builtin' | 'custom' | 'legacy' | 'import';
  generatedFromColor?: string | null;
  usageCount?: number;
  anchorStartAt?: number;
}

export const NODE_TYPES: Record<string, NodeTypeItem> = {
  uncategorized: { id: 'uncategorized', label: '未分类', description: '尚未归入其他分类', baseColor: '#FFFFFF', lightColor: '#FFFFFF', order: -10, builtin: true, source: 'builtin', colorless: true },
  general: { id: 'general', label: '综合', description: '默认综合分类', baseColor: '#606266', lightColor: '#F4F4F5', order: 0, builtin: true, source: 'builtin' },
  project: { id: 'project', label: '项目', description: '长期性工作，非具体任务容器', baseColor: '#7B1FA2', lightColor: '#F3E5F5', order: 10, builtin: true, source: 'builtin' },
  module: { id: 'module', label: '模块', description: '项目的组成部分', baseColor: '#BA68C8', lightColor: '#FAF4FB', order: 20, builtin: true, source: 'builtin' },
  task: { id: 'task', label: '任务', description: '具体的执行事项', baseColor: '#409EFF', lightColor: '#ECF5FF', order: 30, builtin: true, source: 'builtin' },
  bug: { id: 'bug', label: '缺陷', description: '需要修复的问题', baseColor: '#F56C6C', lightColor: '#FEF0F0', order: 40, builtin: true, source: 'builtin' }
};

export const NOTE_FORMS: Record<string, NoteFormItem> = {
  note: { id: 'note', label: '笔记', description: '普通笔记形态' },
  document: { id: 'document', label: '文档', description: '偏正文排版的文档形态' },
  memo: { id: 'memo', label: '备忘', description: '更短平快的便签形态' },
  music: { id: 'music', label: '音乐', description: '音乐作品、专辑或音频素材' },
  video: { id: 'video', label: '影视', description: '电影、剧集、视频或影像资料' },
  game: { id: 'game', label: '游戏', description: '游戏作品、攻略记录或游玩资料' },
  book: { id: 'book', label: '书籍', description: '书籍、电子书或长篇阅读材料' }
};

export const NODE_TYPE_ORDER = ['uncategorized', 'general', 'project', 'module', 'task', 'bug'];
export const NOTE_FORM_ORDER = ['note', 'document', 'memo', 'music', 'video', 'game', 'book'];

const CUSTOM_NOTE_TYPE_PREFIX = 'custom_';
const NOTE_TYPE_PALETTE_CACHE_KEY = 'codeyun:note-type-palette:v1';
const NOTE_TYPE_PALETTE_CACHE_TTL_MS = 60 * 60 * 1000;

interface NoteTypePaletteCachePayload {
  authKey: string;
  savedAt: number;
  items: NoteTypePaletteItem[];
}

const paletteItems = () => getNoteTypePaletteState().items as Readonly<Record<string, NoteTypePaletteItem>>;

const hashToken = (value: string | null) => {
  if (!value) return 'anonymous';
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `token:${(hash >>> 0).toString(36)}:${value.length}`;
};

const getPaletteAuthKey = () => {
  if (typeof window === 'undefined') {
    return 'anonymous';
  }
  return hashToken(window.localStorage.getItem('token'));
};

const mixWithWhite = (hex: string, ratio: number) => {
  const normalized = normalizeNodeColor(hex);
  if (!normalized) return '#FFFFFF';
  const amount = Math.min(1, Math.max(0, ratio));
  const r = Number.parseInt(normalized.slice(1, 3), 16);
  const g = Number.parseInt(normalized.slice(3, 5), 16);
  const b = Number.parseInt(normalized.slice(5, 7), 16);
  const mix = (channel: number) => Math.round(channel * (1 - amount) + 255 * amount);
  return `#${[mix(r), mix(g), mix(b)].map(channel => channel.toString(16).padStart(2, '0')).join('')}`.toUpperCase();
};

const getBuiltinType = (key: string | null | undefined) => {
  let normalizedKey = typeof key === 'string' && key.trim() ? key.trim() : 'general';
  if (normalizedKey === 'note' || normalizedKey === 'doc' || normalizedKey === 'memo') normalizedKey = 'general';
  return NODE_TYPES[normalizedKey] ?? null;
};

const toPaletteItem = (
  value: Partial<NoteTypePaletteItem> & { key: string },
  fallbackOrder: number = 0
): NoteTypePaletteItem | null => {
  let key = String(value.key || '').trim();
  if (!key) return null;
  if (key === 'note') key = 'general';
  if (key === 'doc' || key === 'memo') return null;
  const builtin = Boolean(value.builtin) || Boolean(getBuiltinType(key));
  const color = key === NOTE_CATEGORY_UNCATEGORIZED
    ? null
    : normalizeNodeColor(value.color) ?? getLegacyColorFromTypeKey(key) ?? getBuiltinType(key)?.baseColor ?? NODE_TYPES.general.baseColor;
  const label = String(value.label || '').trim() || (isLegacyColorTypeKey(key) ? `旧色${(getLegacyColorFromTypeKey(key) || '#606266').slice(1)}` : getBuiltinType(key)?.label || key);
  const source = builtin ? 'builtin' : isLegacyColorTypeKey(key) ? 'legacy' : (value.source ?? 'custom');
  const generatedFromColor = normalizeNodeColor(value.generatedFromColor) ?? (source === 'legacy' ? getLegacyColorFromTypeKey(key) : null);
  const description = String(value.description ?? '').trim();
  const numericOrder = Number.isFinite(Number(value.order)) ? Math.trunc(Number(value.order)) : fallbackOrder;
  const usageCount = Number.isFinite(Number((value as any).usageCount)) ? Math.max(0, Number((value as any).usageCount)) : 0;
  return {
    key,
    label,
    color,
    description,
    order: numericOrder,
    builtin,
    source,
    generatedFromColor,
    usageCount,
    anchorStartAt: Number.isFinite(value.anchorStartAt) ? value.anchorStartAt : undefined
  };
};

export const normalizeNoteTypePaletteItems = (value: unknown) => {
  const list = Array.isArray(value) ? value : [];
  const normalized: NoteTypePaletteItem[] = [];
  const seen = new Set<string>();
  list.forEach((item, index) => {
    if (!item || typeof item !== 'object') return;
    const normalizedItem = toPaletteItem(item as Partial<NoteTypePaletteItem> & { key: string }, index * 10);
    if (!normalizedItem || seen.has(normalizedItem.key)) return;
    seen.add(normalizedItem.key);
    normalized.push(normalizedItem);
  });
  return normalized;
};

const readPaletteResponse = (response: NoteCategoryPaletteResponse) => normalizeNoteTypePaletteItems(response.items.map(item => ({
  ...item,
  generatedFromColor: item.generated_from_color,
  usageCount: item.usage_count,
  anchorStartAt: typeof item.anchor_start_at === 'number' ? item.anchor_start_at * 1000 : undefined,
})));

const applyPaletteItems = (items: NoteTypePaletteItem[]) => {
  setNoteTypePaletteItems(items.reduce<Record<string, NoteTypePaletteItem>>((result, item) => {
    result[item.key] = item;
    return result;
  }, {}));
};

const readCachedPaletteItems = (): NoteTypePaletteItem[] | null => {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(NOTE_TYPE_PALETTE_CACHE_KEY);
    if (!raw) {
      return null;
    }
    const payload = JSON.parse(raw) as Partial<NoteTypePaletteCachePayload>;
    if (
      payload.authKey !== getPaletteAuthKey()
      || typeof payload.savedAt !== 'number'
      || !Array.isArray(payload.items)
      || Date.now() - payload.savedAt > NOTE_TYPE_PALETTE_CACHE_TTL_MS
    ) {
      return null;
    }
    const normalized = normalizeNoteTypePaletteItems(payload.items);
    return normalized.length > 0 ? normalized : null;
  } catch {
    return null;
  }
};

const writeCachedPaletteItems = (items: NoteTypePaletteItem[]) => {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    const payload: NoteTypePaletteCachePayload = {
      authKey: getPaletteAuthKey(),
      savedAt: Date.now(),
      items,
    };
    window.localStorage.setItem(NOTE_TYPE_PALETTE_CACHE_KEY, JSON.stringify(payload));
  } catch {
    // localStorage may be unavailable or full; the network path remains the source of truth.
  }
};

export const ensureNoteTypePaletteLoaded = async (force: boolean = false) => {
  const paletteLoadPromise = getNoteTypePaletteLoadPromiseState() as Promise<NoteTypePaletteItem[]> | null;
  // Share the in-flight request even for forced refreshes. A palette is global
  // page state, so parallel selectors should not issue duplicate requests.
  if (paletteLoadPromise) return paletteLoadPromise;
  if (!force && getNoteTypePaletteState().loaded) return Object.values(paletteItems());
  const generation = getNoteTypePaletteState().generation;
  if (!force) {
    const cachedItems = readCachedPaletteItems();
    if (cachedItems) {
      // The cache only accelerates first paint. Continue to revalidate against
      // the backend so newly added/renamed/recolored categories converge now,
      // instead of remaining incomplete for the full cache TTL.
      applyPaletteItems(cachedItems);
    }
  }
  const nextLoadPromise = fetchNoteCategoryPalette()
    .then(response => {
      const normalized = readPaletteResponse(response);
      if (getNoteTypePaletteState().generation === generation) {
        applyPaletteItems(normalized);
        writeCachedPaletteItems(normalized);
      }
      return normalized;
    })
    .finally(() => {
      if (getNoteTypePaletteLoadPromiseState() === nextLoadPromise) setNoteTypePaletteLoadPromiseState(null);
    });
  setNoteTypePaletteLoadPromiseState(nextLoadPromise as Promise<unknown[]>);
  return nextLoadPromise;
};

export const saveNoteTypePalette = async (items: NoteTypePaletteItem[]) => {
  const generation = getNoteTypePaletteState().generation;
  const payload = normalizeNoteTypePaletteItems(items);
  const response = await updateNoteCategoryPalette(payload.map(item => ({
    key: item.key,
    label: item.label,
    color: item.color,
    description: item.description || null,
    order: item.order,
    builtin: item.builtin,
    source: item.source,
    generated_from_color: item.generatedFromColor ?? null,
    usage_count: item.usageCount ?? 0
  })));
  const normalized = readPaletteResponse(response);
  if (getNoteTypePaletteState().generation === generation) {
    applyPaletteItems(normalized);
    writeCachedPaletteItems(normalized);
  }
  return normalized;
};

export const derivePrimaryNodeType = (
  noteTypes: unknown,
  fallbackType: string | null | undefined = NOTE_CATEGORY_UNCATEGORIZED
) => {
  const normalized = normalizeNoteTypeAssignments(noteTypes, fallbackType);
  if (!normalized.length) return typeof fallbackType === 'string' && fallbackType.trim() ? fallbackType.trim() : NOTE_CATEGORY_UNCATEGORIZED;

  let best = normalized[0];
  for (const item of normalized.slice(1)) {
    if (item.weight > best.weight) best = item;
  }
  return best.key;
};

const createDefaultTypeItem = (key: string): NodeTypeItem => {
  const builtin = getBuiltinType(key);
  if (builtin) return builtin;

  const legacyColor = getLegacyColorFromTypeKey(key);
  if (legacyColor) {
    return {
      id: key,
      label: `旧色${legacyColor.slice(1)}`,
      description: '从旧颜色字段兼容生成的类型',
      baseColor: legacyColor,
      lightColor: mixWithWhite(legacyColor, 0.88),
      order: 2000,
      builtin: false,
      source: 'legacy',
      generatedFromColor: legacyColor
    };
  }

  return {
    id: key,
    label: key,
    description: '自定义分类',
    baseColor: NODE_TYPES.general.baseColor,
    lightColor: NODE_TYPES.general.lightColor,
    order: 1000,
    builtin: false,
    source: 'custom',
    generatedFromColor: null
  };
};

export const getDefaultNodeTypeConfig = (typeKey: string | null | undefined) => {
  const normalizedKey = typeof typeKey === 'string' && typeKey.trim() ? typeKey.trim() : 'general';
  return createDefaultTypeItem(normalizedKey);
};

const resolvePaletteType = (typeKey: string | null | undefined): NodeTypeItem => {
  const normalizedKey = typeof typeKey === 'string' && typeKey.trim() ? typeKey.trim() : 'general';
  const base = getDefaultNodeTypeConfig(normalizedKey);
  const override = paletteItems()[normalizedKey];
  if (!override) return base;
  const baseColor = normalizeNodeColor(override.color) ?? base.baseColor;
    return {
      ...base,
      label: override.label || base.label,
      baseColor,
      lightColor: mixWithWhite(baseColor, 0.88),
    order: override.order,
    builtin: override.builtin,
    source: override.source,
    anchorStartAt: override.anchorStartAt,
    generatedFromColor: override.generatedFromColor ?? base.generatedFromColor
  };
};

const hexToRgb = (hex: string) => {
  const normalized = normalizeNodeColor(hex) ?? '#FFFFFF';
  return {
    r: Number.parseInt(normalized.slice(1, 3), 16),
    g: Number.parseInt(normalized.slice(3, 5), 16),
    b: Number.parseInt(normalized.slice(5, 7), 16)
  };
};

const rgbToHex = (rgb: { r: number; g: number; b: number }) => (
  `#${[rgb.r, rgb.g, rgb.b].map(channel => Math.round(channel).toString(16).padStart(2, '0')).join('')}`.toUpperCase()
);

const relativeLuminance = (hex: string) => {
  const { r, g, b } = hexToRgb(hex);
  const normalize = (channel: number) => {
    const value = channel / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return normalize(r) * 0.2126 + normalize(g) * 0.7152 + normalize(b) * 0.0722;
};

const contrastRatio = (foreground: string, background: string) => {
  const fg = relativeLuminance(foreground);
  const bg = relativeLuminance(background);
  const lighter = Math.max(fg, bg);
  const darker = Math.min(fg, bg);
  return (lighter + 0.05) / (darker + 0.05);
};

const ensureReadableForeground = (foreground: string, background: string) => {
  const normalizedForeground = normalizeNodeColor(foreground) ?? NODE_TYPES.general.baseColor;
  const normalizedBackground = normalizeNodeColor(background) ?? '#FFFFFF';
  if (contrastRatio(normalizedForeground, normalizedBackground) >= 3) return normalizedForeground;
  return getReadableTextColor(hexToRgb(normalizedBackground));
};

export const resolveNoteTypesColor = (
  noteTypes: unknown,
  fallbackType: string | null | undefined = 'general'
) => {
  const normalized = normalizeNoteTypeAssignments(noteTypes, fallbackType);
  const coloredAssignments = normalized.filter(item => !resolvePaletteType(item.key).colorless);
  if (!coloredAssignments.length) return null;

  const mixedColor = mixWeightedColors(
    coloredAssignments.map(item => ({
      color: resolvePaletteType(item.key).baseColor,
      weight: item.weight
    })),
    { fillColor: '#FFFFFF', fillToWeight: 100 }
  );

  return mixedColor ? toHex(mixedColor) : null;
};

export const getNodeTheme = (
  typeStr: string | null | undefined,
  customColor?: string | null,
  noteTypes?: unknown
) => {
  const hasExplicitNoteTypes = Array.isArray(noteTypes) && noteTypes.length > 0;
  const primaryType = hasExplicitNoteTypes ? derivePrimaryNodeType(noteTypes, typeStr || 'general') : (typeStr || 'general');
  const type = resolvePaletteType(primaryType);
  const resolvedTypeColor = hasExplicitNoteTypes ? resolveNoteTypesColor(noteTypes, primaryType) : null;
  const normalizedCustomColor = normalizeNodeColor(customColor);
  const baseColor = resolvedTypeColor ?? normalizedCustomColor;
  if (!baseColor) return type;

  return {
    ...type,
    baseColor,
    lightColor: mixWithWhite(baseColor, 0.88),
    colorless: false,
  };
};

export const getNodeBaseStyleFromTheme = (type: NodeTypeItem) => ({
  borderColor: '#ebeef5',
  backgroundColor: '#ffffff',
  color: ensureReadableForeground(type.baseColor, '#ffffff'),
  borderWidth: '1px',
  borderStyle: 'solid',
  fontWeight: 'normal',
  textDecoration: 'none',
  opacity: '1',
});

export const getNodeStyle = (
  typeStr: string | null | undefined,
  customColor?: string | null,
  noteTypes?: unknown,
) => getNodeBaseStyleFromTheme(getNodeTheme(typeStr, customColor, noteTypes));

export const getOrderedNodeTypes = (noteStartAt?: number | null) => {
  const keys = getNoteTypePaletteState().loaded
    ? Object.keys(paletteItems())
    : NODE_TYPE_ORDER;
  const merged = new Map<string, NodeTypeItem>();
  keys.forEach(key => merged.set(key, resolvePaletteType(key)));
  const distance = (item: NodeTypeItem, startAt: number) => {
    if (item.id === NOTE_CATEGORY_UNCATEGORIZED) return -1;
    if (item.anchorStartAt === undefined) return Infinity;
    return Math.abs(item.anchorStartAt - startAt);
  };
  return Array.from(merged.values()).sort((left, right) => {
    if (typeof noteStartAt === 'number' && Number.isFinite(noteStartAt)) {
      const leftDistance = distance(left, noteStartAt);
      const rightDistance = distance(right, noteStartAt);
      if (leftDistance !== rightDistance) return leftDistance - rightDistance;
    }
    const leftOrder = Number.isFinite(left.order) ? Number(left.order) : 1000;
    const rightOrder = Number.isFinite(right.order) ? Number(right.order) : 1000;
    if (leftOrder !== rightOrder) return leftOrder - rightOrder;
    return left.label.localeCompare(right.label, 'zh-Hans-CN');
  });
};

export const getEditableNoteTypePaletteItems = () => {
  if (getNoteTypePaletteState().loaded) {
    return Object.values(paletteItems())
      .map(item => ({ ...item }))
      .sort((left, right) => {
        if (left.order !== right.order) return left.order - right.order;
        return left.label.localeCompare(right.label, 'zh-Hans-CN');
      });
  }
  return getOrderedNodeTypes().map(type => ({
    key: type.id,
    label: type.label,
    color: type.colorless ? null : type.baseColor,
    description: type.description,
    order: Number.isFinite(type.order) ? Number(type.order) : 1000,
    builtin: Boolean(type.builtin),
    source: type.source ?? (type.builtin ? 'builtin' : 'custom'),
    generatedFromColor: type.generatedFromColor ?? null,
    usageCount: 0
  }));
};

export const createCustomNoteType = (label: string = '新类型') => {
  const key = `${CUSTOM_NOTE_TYPE_PREFIX}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const customTypes = getEditableNoteTypePaletteItems().filter(item => !item.builtin);
  const highestOrder = customTypes.reduce((max, item) => Math.max(max, item.order), 900);
  return {
    key,
    label,
    color: '#409EFF',
    description: '',
    order: highestOrder + 10,
    builtin: false,
    source: 'custom' as const,
    generatedFromColor: null,
    usageCount: 0
  };
};

export const getOrderedNoteForms = () => NOTE_FORM_ORDER.map(k => NOTE_FORMS[k]).filter(Boolean);
export const getNodeTypeConfig = (type: string) => resolvePaletteType(type);
export const getNoteFormConfig = (noteForm: string | null | undefined) => NOTE_FORMS[noteForm || 'note'] || NOTE_FORMS.note;
