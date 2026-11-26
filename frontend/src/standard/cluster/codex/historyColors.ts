import type { CodexThreadDetailThread, CodexThreadMessage } from '@/api/codexSessions'
import api from '@/api'
import { ensureNoteTypePaletteLoaded, type NoteTypePaletteItem } from '@/features/notes/nodeConfig'
import { historyTimestamp as toTimestamp, type HistoryThread } from './historyIndex'

const PROJECT_COLOR_PALETTE = [
  '#4f8ff7',
  '#5bb974',
  '#f0a24d',
  '#8a6fe8',
  '#e87979',
  '#4fb7b0',
  '#d4b443',
  '#5f7ee6',
  '#d870a8',
  '#7cb058',
];
const DAY_FADE_STOPS = [
  { days: 0, factor: 1 },
  { days: 1, factor: 0.9 },
  { days: 7, factor: 0.8 },
  { days: 30, factor: 0.65 },
  { days: 365, factor: 0.5 },
];

interface CodexNoteCategoryAssignment {
  key?: string | null;
  weight?: number | null;
}

interface CodexNoteProjectColorHint {
  title: string;
  categoryKey: string;
  updatedAt: number;
}

interface CodexNoteProjectColorNode {
  title?: string | null;
  primary_category?: string | null;
  note_categories?: CodexNoteCategoryAssignment[] | null;
  node_type?: string | null;
  note_types?: CodexNoteCategoryAssignment[] | null;
  updated_at?: number | null;
}

const hashText = (text: string) => {
  let hash = 0;
  for (const ch of text) {
    hash = ((hash << 5) - hash + ch.charCodeAt(0)) | 0;
  }
  return Math.abs(hash);
};

const normalizeProjectPaletteToken = (value?: string | null) => (
  String(value || '')
    .trim()
    .toLowerCase()
    .replace(/^custom_/, '')
    .replace(/[\s._\-|·/\\:]+/g, '')
);

const collectProjectPaletteCandidates = (...values: Array<string | null | undefined>) => {
  const seen = new Set<string>();
  const candidates: string[] = [];
  const addCandidate = (value?: string | null) => {
    const trimmed = String(value || '').trim();
    if (!trimmed || seen.has(trimmed)) return;
    seen.add(trimmed);
    candidates.push(trimmed);
  };

  values.forEach((value) => {
    const trimmed = String(value || '').trim();
    if (!trimmed) return;
    addCandidate(trimmed);
    trimmed.split(/[|·]/).forEach(part => addCandidate(part));
    const pathParts = trimmed.split(/[\\/]/).filter(Boolean);
    addCandidate(pathParts[pathParts.length - 1]);
  });
  return candidates;
};

const hexToRgb = (hex: string) => {
  const normalized = hex.replace('#', '');
  const value = normalized.length === 3
    ? normalized.split('').map(part => `${part}${part}`).join('')
    : normalized;
  const numeric = Number.parseInt(value, 16);
  return {
    r: (numeric >> 16) & 255,
    g: (numeric >> 8) & 255,
    b: numeric & 255,
  };
};

const parseColorToRgb = (color: string) => {
  if (color.startsWith('#')) {
    return hexToRgb(color);
  }

  const rgbMatch = color.match(/rgba?\(\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})/i);
  if (rgbMatch) {
    return {
      r: Number(rgbMatch[1]),
      g: Number(rgbMatch[2]),
      b: Number(rgbMatch[3]),
    };
  }

  return { r: 255, g: 255, b: 255 };
};

const rgbToCss = ({ r, g, b }: { r: number; g: number; b: number }) => `rgb(${r}, ${g}, ${b})`;

const mixColors = (backgroundColor: string, foregroundColor: string, factor: number) => {
  const clampedFactor = Math.max(0, Math.min(1, factor));
  const background = parseColorToRgb(backgroundColor);
  const foreground = parseColorToRgb(foregroundColor);
  const mixChannel = (backgroundValue: number, foregroundValue: number) => (
    Math.round(backgroundValue + (foregroundValue - backgroundValue) * clampedFactor)
  );
  return rgbToCss({
    r: mixChannel(background.r, foreground.r),
    g: mixChannel(background.g, foreground.g),
    b: mixChannel(background.b, foreground.b),
  });
};

const mixWithWhite = (hex: string, factor: number) => {
  const clampedFactor = Math.max(0, Math.min(1, factor));
  const { r, g, b } = hexToRgb(hex);
  const mixChannel = (value: number) => Math.round(255 + (value - 255) * clampedFactor);
  return `rgb(${mixChannel(r)}, ${mixChannel(g)}, ${mixChannel(b)})`;
};

const resolveRelativeLuminance = (color: string) => {
  const { r, g, b } = parseColorToRgb(color);
  const normalize = (channel: number) => {
    const value = channel / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  const red = normalize(r);
  const green = normalize(g);
  const blue = normalize(b);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
};

const resolveContrastRatio = (backgroundColor: string, foregroundColor: string) => {
  const backgroundLuminance = resolveRelativeLuminance(backgroundColor);
  const foregroundLuminance = resolveRelativeLuminance(foregroundColor);
  const lighter = Math.max(backgroundLuminance, foregroundLuminance);
  const darker = Math.min(backgroundLuminance, foregroundLuminance);
  return (lighter + 0.05) / (darker + 0.05);
};

const resolveContrastTextColor = (backgroundColor: string) => {
  const candidates = ['#0b1220', '#ffffff'];
  return candidates.reduce((best, candidate) => (
    resolveContrastRatio(backgroundColor, candidate) > resolveContrastRatio(backgroundColor, best)
      ? candidate
      : best
  ));
};

const resolveSurfaceTextTokens = (backgroundColor: string) => {
  const primary = resolveContrastTextColor(backgroundColor);
  const secondaryFactor = primary === '#ffffff' ? 0.78 : 0.72;
  const tertiaryFactor = primary === '#ffffff' ? 0.62 : 0.56;
  return {
    primary,
    secondary: mixColors(backgroundColor, primary, secondaryFactor),
    tertiary: mixColors(backgroundColor, primary, tertiaryFactor),
  };
};

const resolveUserFadeFactor = (timestamp?: number | string | null) => {
  const messageTimestamp = toTimestamp(timestamp);
  if (!messageTimestamp) return DAY_FADE_STOPS[0].factor;

  const daysAgo = Math.max(0, (Date.now() - messageTimestamp) / 86_400_000);
  for (let index = 1; index < DAY_FADE_STOPS.length; index += 1) {
    const previous = DAY_FADE_STOPS[index - 1];
    const current = DAY_FADE_STOPS[index];
    if (daysAgo <= current.days) {
      const progress = (daysAgo - previous.days) / (current.days - previous.days);
      return previous.factor + (current.factor - previous.factor) * progress;
    }
  }

  return DAY_FADE_STOPS[DAY_FADE_STOPS.length - 1].factor;
};

export const buildProjectColorKey = (
  primaryLabel?: string | null,
  secondaryLabel?: string | null,
  workspaceRoot?: string | null,
  fallbackScope?: string | null,
) => [
  primaryLabel,
  secondaryLabel,
  workspaceRoot || fallbackScope,
].filter(Boolean).join(' | ');

const resolveFallbackProjectBaseColor = (projectKey?: string | null) => {
  const paletteIndex = hashText(projectKey || 'codex-default-project') % PROJECT_COLOR_PALETTE.length;
  return PROJECT_COLOR_PALETTE[paletteIndex];
};

const resolveNoteProjectCategoryKey = (note: CodexNoteProjectColorNode) => (
  note.primary_category
  || note.note_categories?.find(item => item?.key)?.key
  || note.node_type
  || note.note_types?.find(item => item?.key)?.key
  || ''
);

export function createHistoryColors(noteTypePaletteItems: readonly NoteTypePaletteItem[] = [],
  noteProjectColorHints: readonly CodexNoteProjectColorHint[] = [],
) {
  const noteTypePaletteLookup = (() => {
    const lookup = new Map<string, NoteTypePaletteItem>();
    const addLookup = (key: string, item: NoteTypePaletteItem, replace = false) => {
      const normalized = normalizeProjectPaletteToken(key);
      if (normalized && (replace || !lookup.has(normalized))) {
        lookup.set(normalized, item);
      }
    };

    noteTypePaletteItems.forEach((item) => {
      addLookup(item.key, item);
      addLookup(item.label, item);
      const shouldPreferCategoryRoot = /(?:综合|总览|整体)$/.test(item.label);
      item.label
        .split(/[\/／>＞:：]/)
        .forEach(part => addLookup(part, item, shouldPreferCategoryRoot));
      if (item.key.startsWith('custom_')) {
        addLookup(item.key.slice('custom_'.length), item);
      }
    });
    return lookup;
  })();

  const noteTypePaletteByKey = (
    noteTypePaletteItems.reduce<Record<string, NoteTypePaletteItem>>((result, item) => {
      result[item.key] = item;
      return result;
    }, {})
  );

  const noteProjectExactPaletteLookup = (() => {
    const paletteByKey = noteTypePaletteByKey;
    const lookup = new Map<string, NoteTypePaletteItem>();
    noteProjectColorHints.forEach((hint) => {
      const normalizedTitle = normalizeProjectPaletteToken(hint.title);
      const paletteItem = paletteByKey[hint.categoryKey];
      if (normalizedTitle && paletteItem && !lookup.has(normalizedTitle)) {
        lookup.set(normalizedTitle, paletteItem);
      }
    });
    return lookup;
  })();

  const resolveNoteProjectPaletteItem = (candidates: string[]) => {
    const exactLookup = noteProjectExactPaletteLookup;
    for (const candidate of candidates) {
      const item = exactLookup.get(normalizeProjectPaletteToken(candidate));
      if (item) return item;
    }

    const paletteByKey = noteTypePaletteByKey;
    for (const candidate of candidates) {
      const normalizedCandidate = normalizeProjectPaletteToken(candidate);
      if (normalizedCandidate.length < 3) continue;

      const categoryScores = new Map<string, { score: number; updatedAt: number }>();
      noteProjectColorHints.forEach((hint) => {
        const normalizedTitle = normalizeProjectPaletteToken(hint.title);
        if (!normalizedTitle.includes(normalizedCandidate)) return;
        const current = categoryScores.get(hint.categoryKey) ?? { score: 0, updatedAt: 0 };
        current.score += normalizedTitle.startsWith(normalizedCandidate) ? 3 : 1;
        current.updatedAt = Math.max(current.updatedAt, hint.updatedAt);
        categoryScores.set(hint.categoryKey, current);
      });

      const bestCategoryKey = Array.from(categoryScores.entries()).sort((left, right) => {
        const scoreDiff = right[1].score - left[1].score;
        if (scoreDiff !== 0) return scoreDiff;
        return right[1].updatedAt - left[1].updatedAt;
      })[0]?.[0];
      const paletteItem = bestCategoryKey ? paletteByKey[bestCategoryKey] : null;
      if (paletteItem) return paletteItem;
    }
    return null;
  };

  const resolveProjectPaletteItem = (
    projectLabel?: string | null,
    projectSecondaryLabel?: string | null,
    projectKey?: string | null,
  ) => {
    const candidates = collectProjectPaletteCandidates(projectLabel, projectSecondaryLabel, projectKey);
    const notePaletteItem = resolveNoteProjectPaletteItem(candidates);
    if (notePaletteItem) return notePaletteItem;

    const lookup = noteTypePaletteLookup;
    for (const candidate of candidates) {
      const item = lookup.get(normalizeProjectPaletteToken(candidate));
      if (item) return item;
    }
    return null;
  };

  const resolveProjectBaseColor = (
    projectKey?: string | null,
    projectLabel?: string | null,
    projectSecondaryLabel?: string | null,
  ) => (
    resolveProjectPaletteItem(projectLabel, projectSecondaryLabel, projectKey)?.color
    || resolveFallbackProjectBaseColor(projectKey)
  );

  const resolveMessageSurfaceColor = (message: CodexThreadMessage, thread: CodexThreadDetailThread) => {
    if (message.role === 'assistant') {
      return message.phase === 'final_answer' ? '#ffffff' : '#f3f4f6';
    }

    const projectKey = buildProjectColorKey(
      thread?.project_label || thread?.group_label,
      thread?.project_secondary_label || thread?.group_secondary_label,
      thread?.workspace_root,
      thread?.cwd,
    );
    const fadeFactor = resolveUserFadeFactor(message.timestamp);
    return mixWithWhite(
      resolveProjectBaseColor(
        projectKey,
        thread?.project_label || thread?.group_label,
        thread?.project_secondary_label || thread?.group_secondary_label,
      ),
      fadeFactor,
    );
  };

  const getMessageSurfaceStyle = (message: CodexThreadMessage, thread: CodexThreadDetailThread) => {
    const backgroundColor = resolveMessageSurfaceColor(message, thread);
    const textTokens = resolveSurfaceTextTokens(backgroundColor);
    return {
      '--codex-message-surface-bg': backgroundColor,
      '--codex-surface-fg': textTokens.primary,
      '--codex-surface-muted': textTokens.secondary,
      '--codex-surface-subtle': textTokens.tertiary,
    };
  };

  const getThreadSurfaceStyle = (thread: HistoryThread) => {
    const projectKey = buildProjectColorKey(
      thread.project_label,
      thread.project_secondary_label,
      thread.workspace_root,
      thread.cwd,
    );
    const fadedColor = mixWithWhite(
      resolveProjectBaseColor(projectKey, thread.project_label, thread.project_secondary_label),
      resolveUserFadeFactor(thread.updated_at ?? thread.created_at),
    );
    const textTokens = resolveSurfaceTextTokens(fadedColor);
    return {
      '--codex-thread-surface-bg': fadedColor,
      '--codex-surface-fg': textTokens.primary,
      '--codex-surface-muted': textTokens.secondary,
      '--codex-surface-subtle': textTokens.tertiary,
    };
  };

  return { project: resolveProjectBaseColor, message: getMessageSurfaceStyle, thread: getThreadSurfaceStyle }
}

export type HistoryColors = ReturnType<typeof createHistoryColors>

export async function loadHistoryColors(force: boolean, signal: AbortSignal, publish: (colors: HistoryColors) => void) {
  const palette = await ensureNoteTypePaletteLoaded(force)
  signal.throwIfAborted()
  publish(createHistoryColors(palette))
  try {
    const { data } = await api.post<{ nodes: CodexNoteProjectColorNode[] }>('/notes/query', {
      scope: { mode: 'all' },
      rules: [],
      order_by: 'updated_at',
      order_desc: true,
      limit: 5000,
      include_edges: false,
    }, { signal })
    signal.throwIfAborted()
    const hints = (data.nodes || []).map(note => ({
      title: String(note.title || '').trim(),
      categoryKey: String(resolveNoteProjectCategoryKey(note) || '').trim(),
      updatedAt: Number(note.updated_at || 0),
    })).filter(hint => hint.title && hint.categoryKey)
    publish(createHistoryColors(palette, hints))
  } catch (error) {
    if (signal.aborted) throw error
    console.warn('Failed to load note project colors:', error)
  }
}
