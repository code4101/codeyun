import type { FanxiuInventoryItem, FanxiuInventoryType } from '@/api/fanxiu/inventory';

type QualityFamily = '珍品' | '绝品' | '仙品' | '神品';
type QualityMatchMode = 'any' | 'family' | 'eq' | 'gte';
type NumberMatchMode = 'any' | 'eq' | 'gte';
type FormationRequirementKind = 'count' | 'rank_sum' | 'tags_each' | 'effect_count' | 'effect_ref' | 'formation_rank' | 'formation_rank_and';

interface FormationRequirementMatcher {
  namesAny: string[];
  type: FanxiuInventoryType | '';
  qualityMode: QualityMatchMode;
  qualityFamily: QualityFamily | '';
  qualityValue: number | null;
  rankMode: NumberMatchMode;
  rankValue: number | null;
}

export interface FormationRequirement {
  id: string;
  text: string;
  effectText: string;
  effectDetail: string;
  parseError: string;
  kind: FormationRequirementKind;
  matcher: FormationRequirementMatcher;
  tags: string[];
  effectMarker: string;
  formationRankThreshold: number | null;
  nestedRequirement: ParsedRequirementDraft | null;
  threshold: number;
}

export interface RequirementState {
  requirement: FormationRequirement;
  triggered: boolean;
  invalid: boolean;
  pending: boolean;
  progressText: string;
}

type ParsedRequirementDraft = {
  kind: FormationRequirementKind;
  matcher?: Partial<FormationRequirementMatcher>;
  tags?: string[];
  effectMarker?: string;
  formationRankThreshold?: number;
  nestedRequirement?: ParsedRequirementDraft | null;
  threshold: number;
};

const QUALITY_LABELS = [
  '珍品',
  '绝品',
  '仙品一星',
  '仙品二星',
  '仙品三星',
  '仙品四星',
  '仙品五星',
  '仙品六星',
  '神品一星',
  '神品二星',
  '神品三星',
  '神品四星',
  '神品五星',
  '神品六星',
  '神品七星',
  '神品八星',
  '神品九星',
  '神品十星',
] as const;

function stringifyRequirement(raw: Partial<FormationRequirement>): string {
  const kind: FormationRequirementKind = raw.kind === 'rank_sum'
    || raw.kind === 'tags_each'
    || raw.kind === 'effect_count'
    || raw.kind === 'effect_ref'
    || raw.kind === 'formation_rank'
    || raw.kind === 'formation_rank_and'
    ? raw.kind
    : 'count';
  if (kind === 'formation_rank') {
    const formationRankThreshold = Math.max(1, Number(raw.formationRankThreshold || 1) || 1);
    return `阵法神通达到${formationRankThreshold}阶`;
  }
  if (kind === 'formation_rank_and') {
    const formationRankThreshold = Math.max(1, Number(raw.formationRankThreshold || 1) || 1);
    const nestedText = raw.nestedRequirement ? stringifyParsedRequirementDraft(raw.nestedRequirement) : '';
    return nestedText ? `阵法神通达到${formationRankThreshold}阶并且${nestedText}` : '';
  }
  if (kind === 'effect_count') {
    const threshold = Math.max(1, Number(raw.threshold || 1) || 1);
    return `点亮${threshold}条件法效果激活技能`;
  }

  if (kind === 'effect_ref') {
    const marker = normalizeEffectMarkerToken(raw.effectMarker);
    return marker ? `点亮阵法效果${marker}激活技能` : '';
  }

  if (kind === 'tags_each') {
    const tags = Array.isArray(raw.tags)
      ? raw.tags.map(item => String(item || '').trim()).filter(Boolean)
      : [];
    if (!tags.length) return '';
    const threshold = Math.max(1, Number(raw.threshold || 1) || 1);
    return `入阵带${tags.join('和')}词缀的法宝各${threshold}个`;
  }

  const matcher = normalizeRequirementMatcher(raw.matcher);
  const qualityText = matcher.qualityMode === 'family'
    ? matcher.qualityFamily
    : matcher.qualityMode === 'eq'
      ? getQualityLabel(matcher.qualityValue)
      : matcher.qualityMode === 'gte'
        ? `${getQualityLabel(matcher.qualityValue)}以上`
        : '';
  const rankText = matcher.rankMode === 'eq'
    ? `${matcher.rankValue ?? ''}阶`
    : matcher.rankMode === 'gte'
      ? `${matcher.rankValue ?? ''}阶以上`
      : '';
  const typeText = matcher.type ? `${matcher.type}` : '';
  const nameText = matcher.namesAny.length ? matcher.namesAny.join('或') : '';
  const matcherSuffix = nameText ? nameText : typeText ? `${typeText}法宝` : '法宝';
  const subjectText = `${qualityText}${rankText}${matcherSuffix}`;
  const threshold = Math.max(1, Number(raw.threshold || 1) || 1);

  if (kind === 'rank_sum') {
    if (!qualityText && !rankText && !typeText && !nameText) {
      return `入阵法宝的阶数合计${threshold}阶`;
    }
    return `入阵${subjectText}合计${threshold}阶`;
  }

  return `入阵${threshold}个${subjectText}`;
}

export function stringifyParsedRequirementDraft(raw: ParsedRequirementDraft): string {
  return stringifyRequirement(raw as Partial<FormationRequirement>);
}

export function normalizeRequirement(raw: Partial<FormationRequirement>): FormationRequirement {
  const text = typeof raw.text === 'string'
    ? normalizeRequirementRawText(raw.text)
    : stringifyRequirement(raw);
  const parsed = text ? parseRequirementText(text) : null;
  const kind: FormationRequirementKind = parsed?.kind || (
    raw.kind === 'rank_sum'
    || raw.kind === 'tags_each'
    || raw.kind === 'effect_count'
    || raw.kind === 'effect_ref'
    || raw.kind === 'formation_rank'
    || raw.kind === 'formation_rank_and'
      ? raw.kind
      : 'count'
  );
  return {
    id: String(raw.id || buildRequirementId()),
    text,
    effectText: normalizeRequirementEffectText(raw.effectText),
    effectDetail: normalizeRequirementEffectDetail(raw.effectDetail),
    parseError: text && !parsed ? '无法解析' : '',
    kind,
    matcher: kind === 'tags_each' || kind === 'effect_count' || kind === 'effect_ref' || kind === 'formation_rank' || kind === 'formation_rank_and'
      ? createDefaultMatcher()
      : normalizeRequirementMatcher(parsed?.matcher),
    tags: kind === 'tags_each' && Array.isArray(parsed?.tags)
      ? [...new Set(parsed.tags.map(item => String(item || '').trim()).filter(Boolean))]
      : [],
    effectMarker: kind === 'effect_ref'
      ? normalizeEffectMarkerToken(parsed?.effectMarker || raw.effectMarker)
      : '',
    formationRankThreshold: kind === 'formation_rank' || kind === 'formation_rank_and'
      ? Math.max(1, Number(parsed?.formationRankThreshold || raw.formationRankThreshold || 1) || 1)
      : null,
    nestedRequirement: kind === 'formation_rank_and'
      ? normalizeParsedRequirementDraft(parsed?.nestedRequirement || raw.nestedRequirement || null)
      : null,
    threshold: Math.max(1, Number(parsed?.threshold || 1) || 1),
  };
}

function normalizeParsedRequirementDraft(raw: ParsedRequirementDraft | null | undefined): ParsedRequirementDraft | null {
  if (!raw) return null;
  if (raw.kind === 'formation_rank') {
    return {
      kind: 'formation_rank',
      formationRankThreshold: Math.max(1, Number(raw.formationRankThreshold || 1) || 1),
      threshold: 1,
    };
  }
  if (raw.kind === 'formation_rank_and') {
    return null;
  }
  if (raw.kind === 'tags_each') {
    const tags = Array.isArray(raw.tags)
      ? [...new Set(raw.tags.map(item => String(item || '').trim()).filter(Boolean))]
      : [];
    if (!tags.length) return null;
    return {
      kind: 'tags_each',
      tags,
      threshold: Math.max(1, Number(raw.threshold || 1) || 1),
    };
  }
  if (raw.kind === 'effect_count') {
    return {
      kind: 'effect_count',
      threshold: Math.max(1, Number(raw.threshold || 1) || 1),
    };
  }
  if (raw.kind === 'effect_ref') {
    const effectMarker = normalizeEffectMarkerToken(raw.effectMarker);
    if (!effectMarker) return null;
    return {
      kind: 'effect_ref',
      effectMarker,
      threshold: 1,
    };
  }
  return {
    kind: raw.kind === 'rank_sum' ? 'rank_sum' : 'count',
    matcher: normalizeRequirementMatcher(raw.matcher),
    threshold: Math.max(1, Number(raw.threshold || 1) || 1),
  };
}

function normalizeRequirementMatcher(raw?: Partial<FormationRequirementMatcher>): FormationRequirementMatcher {
  const qualityMode: QualityMatchMode = raw?.qualityMode === 'family' || raw?.qualityMode === 'eq' || raw?.qualityMode === 'gte'
    ? raw.qualityMode
    : 'any';
  const rankMode: NumberMatchMode = raw?.rankMode === 'eq' || raw?.rankMode === 'gte'
    ? raw.rankMode
    : 'any';
  return {
    namesAny: Array.isArray(raw?.namesAny)
      ? [...new Set(raw.namesAny.map(item => String(item || '').trim()).filter(Boolean))]
      : [],
    type: raw?.type === '攻击' || raw?.type === '防御' || raw?.type === '灵力' || raw?.type === '辅助'
      ? raw.type
      : '',
    qualityMode,
    qualityFamily: raw?.qualityFamily === '珍品' || raw?.qualityFamily === '绝品' || raw?.qualityFamily === '仙品' || raw?.qualityFamily === '神品'
      ? raw.qualityFamily
      : '',
    qualityValue: Number.isInteger(raw?.qualityValue) ? Number(raw?.qualityValue) : null,
    rankMode,
    rankValue: Number.isInteger(raw?.rankValue) ? Number(raw?.rankValue) : null,
  };
}

function createDefaultMatcher(): FormationRequirementMatcher {
  return {
    namesAny: [],
    type: '',
    qualityMode: 'any',
    qualityFamily: '',
    qualityValue: null,
    rankMode: 'any',
    rankValue: null,
  };
}

export function createDefaultRequirement(): FormationRequirement {
  return {
    id: buildRequirementId(),
    text: '',
    effectText: '',
    effectDetail: '',
    parseError: '',
    kind: 'count',
    matcher: createDefaultMatcher(),
    tags: [],
    effectMarker: '',
    formationRankThreshold: null,
    nestedRequirement: null,
    threshold: 1,
  };
}

export function normalizeRequirementMergeKey(text: string) {
  return normalizeRequirementRawText(text).replace(/\s+/g, '').trim();
}

function normalizeRequirementRawText(text: string | null | undefined) {
  return String(text || '')
    .trim()
    .replace(/\s*[（(]?\s*\d+\s*\/\s*\d+\s*[)）]?\s*$/, '')
    .trim();
}

export function normalizeEffectMarkerToken(text: string | null | undefined) {
  const normalized = String(text || '').trim();
  if (!normalized) return '';
  const markerMatch = normalized.match(/[【\[]([^】\]]+)[】\]]/);
  if (markerMatch?.[1]) {
    return `【${markerMatch[1].trim()}】`;
  }
  return normalized;
}

export function normalizeRequirementEffectText(text: string | null | undefined) {
  const normalized = String(text || '').trim();
  if (!normalized) return '';
  return normalized
    .replace(/[［\[]/g, '【')
    .replace(/[］\]]/g, '】')
    .replace(/\s*[:：]\s*/g, '')
    .replace(/【\s*/g, '【')
    .replace(/\s*】/g, '】')
    .trim();
}

export function normalizeRequirementEffectDetail(text: string | null | undefined) {
  const lines = String(text || '')
    .split(/\r?\n+/)
    .map(line => line.trim())
    .filter(Boolean);
  return [...new Set(lines)].join('\n');
}

function getItemTags(item: Pick<FanxiuInventoryItem, 'main_use'>) {
  return [...new Set(
    String(item.main_use || '')
      .split(/[，,]/)
      .map(text => text.trim())
      .filter(Boolean),
  )];
}

export function itemHasTag(item: Pick<FanxiuInventoryItem, 'main_use'>, tag: string) {
  if (!tag.trim()) return false;
  return getItemTags(item).includes(tag.trim());
}

export function extractEffectMarkers(effectText: string) {
  const markers: string[] = [];
  for (const match of String(effectText || '').matchAll(/[【\[]([^】\]]+)[】\]]/g)) {
    const marker = normalizeEffectMarkerToken(match[0]);
    if (marker && !markers.includes(marker)) {
      markers.push(marker);
    }
  }
  return markers;
}

function isBaseRequirementKind(kind: FormationRequirementKind) {
  return kind === 'count' || kind === 'rank_sum' || kind === 'tags_each';
}

export function isEffectBearingRequirementKind(kind: FormationRequirementKind) {
  return kind !== 'effect_count' && kind !== 'effect_ref';
}

export function getQualityLabel(value: number | null | undefined) {
  if (!Number.isInteger(value) || value == null || value < 0 || value >= QUALITY_LABELS.length) return '';
  return QUALITY_LABELS[value];
}

function getQualityFamily(value: number | null | undefined): QualityFamily | null {
  const label = getQualityLabel(value);
  if (!label) return null;
  if (label.startsWith('神品')) return '神品';
  if (label.startsWith('仙品')) return '仙品';
  if (label === '绝品') return '绝品';
  return '珍品';
}

function getQualityValueByText(text: string): number | null {
  const normalized = text.trim();
  if (normalized === '珍品') return 0;
  if (normalized === '绝品') return 1;
  if (normalized === '仙品') return QUALITY_LABELS.indexOf('仙品一星');
  if (normalized === '神品') return QUALITY_LABELS.indexOf('神品一星');
  const direct = QUALITY_LABELS.indexOf(normalized as typeof QUALITY_LABELS[number]);
  return direct >= 0 ? direct : null;
}

function normalizeRequirementNameToken(text: string | null | undefined) {
  return String(text || '')
    .replace(/\s+/g, '')
    .replace(/[·•・]/g, '·')
    .trim();
}

export function matchesRequirementMatcher(item: FanxiuInventoryItem, matcher: FormationRequirementMatcher) {
  if (matcher.namesAny.length) {
    const normalizedItemName = normalizeRequirementNameToken(item.name);
    const hasMatchedName = matcher.namesAny.some(name => normalizeRequirementNameToken(name) === normalizedItemName);
    if (!hasMatchedName) return false;
  }
  if (matcher.type && item.type !== matcher.type) return false;

  const quality = typeof item.quality === 'number' ? item.quality : null;
  if (matcher.qualityMode === 'family') {
    const family = getQualityFamily(quality);
    if (!family || family !== matcher.qualityFamily) return false;
  } else if (matcher.qualityMode === 'eq') {
    if (quality == null || quality !== matcher.qualityValue) return false;
  } else if (matcher.qualityMode === 'gte') {
    if (quality == null || matcher.qualityValue == null || quality < matcher.qualityValue) return false;
  }

  if (matcher.rankMode === 'eq') {
    if (matcher.rankValue == null || item.rank !== matcher.rankValue) return false;
  } else if (matcher.rankMode === 'gte') {
    if (matcher.rankValue == null || item.rank < matcher.rankValue) return false;
  }

  return true;
}

function getBaseRequirementState(requirement: FormationRequirement, items: FanxiuInventoryItem[]): RequirementState {
  if (requirement.kind === 'count') {
    const count = items.filter(item => matchesRequirementMatcher(item, requirement.matcher)).length;
    return {
      requirement,
      triggered: count >= requirement.threshold,
      invalid: false,
      pending: false,
      progressText: `${count}/${requirement.threshold}`,
    };
  }

  if (requirement.kind === 'rank_sum') {
    const rankSum = items
      .filter(item => matchesRequirementMatcher(item, requirement.matcher))
      .reduce((sum, item) => sum + item.rank, 0);
    return {
      requirement,
      triggered: rankSum >= requirement.threshold,
      invalid: false,
      pending: false,
      progressText: `${rankSum}/${requirement.threshold}阶`,
    };
  }

  const progress = requirement.tags.map(tag => {
    const count = items.filter(item => itemHasTag(item, tag)).length;
    return `${tag} ${count}/${requirement.threshold}`;
  });
  return {
    requirement,
    triggered: requirement.tags.every(tag =>
      items.filter(item => itemHasTag(item, tag)).length >= requirement.threshold,
    ),
    invalid: false,
    pending: false,
    progressText: progress.join(' · '),
  };
}

export function getRequirementState(
  requirement: FormationRequirement,
  items: FanxiuInventoryItem[],
  cardRank = 1,
  allRequirements: FormationRequirement[] = [requirement],
): RequirementState {
  if (!requirement.text.trim()) {
    return {
      requirement,
      triggered: false,
      invalid: false,
      pending: true,
      progressText: '待填写',
    };
  }

  if (requirement.parseError) {
    return {
      requirement,
      triggered: false,
      invalid: true,
      pending: false,
      progressText: requirement.parseError,
    };
  }

  if (isBaseRequirementKind(requirement.kind)) {
    return getBaseRequirementState(requirement, items);
  }

  if (requirement.kind === 'formation_rank') {
    const requiredRank = Math.max(1, Number(requirement.formationRankThreshold || 1) || 1);
    return {
      requirement,
      triggered: cardRank >= requiredRank,
      invalid: false,
      pending: false,
      progressText: `${cardRank}/${requiredRank}阶`,
    };
  }

  if (requirement.kind === 'formation_rank_and') {
    const requiredRank = Math.max(1, Number(requirement.formationRankThreshold || 1) || 1);
    if (!requirement.nestedRequirement || !isBaseRequirementKind(requirement.nestedRequirement.kind)) {
      return {
        requirement,
        triggered: false,
        invalid: true,
        pending: false,
        progressText: '无法解析',
      };
    }
    const nestedRequirement = normalizeRequirement({
      text: stringifyParsedRequirementDraft(requirement.nestedRequirement),
      effectText: requirement.effectText,
    });
    const nestedState = getRequirementState(nestedRequirement, items, cardRank, allRequirements);
    const rankSatisfied = cardRank >= requiredRank;
    return {
      requirement,
      triggered: rankSatisfied && nestedState.triggered,
      invalid: nestedState.invalid,
      pending: false,
      progressText: `${cardRank}/${requiredRank}阶 · ${nestedState.progressText}`,
    };
  }

  const effectBearingRequirements = allRequirements.filter(entry =>
    entry.id !== requirement.id
    && entry.text.trim()
    && !entry.parseError
    && isEffectBearingRequirementKind(entry.kind),
  );
  const effectBearingStates = effectBearingRequirements.map(entry => getRequirementState(entry, items, cardRank, allRequirements));

  if (requirement.kind === 'effect_count') {
    const triggeredCount = effectBearingStates.filter(state => state.triggered && state.requirement.effectText.trim()).length;
    return {
      requirement,
      triggered: triggeredCount >= requirement.threshold,
      invalid: false,
      pending: false,
      progressText: `${triggeredCount}/${requirement.threshold}`,
    };
  }

  const targetMarker = normalizeEffectMarkerToken(requirement.effectMarker);
  if (!targetMarker) {
    return {
      requirement,
      triggered: false,
      invalid: true,
      pending: false,
      progressText: '无法解析',
    };
  }

  const triggered = effectBearingStates.some(state =>
    state.triggered && extractEffectMarkers(state.requirement.effectText).includes(targetMarker),
  );
  return {
    requirement,
    triggered,
    invalid: false,
    pending: false,
    progressText: `${targetMarker} ${triggered ? 1 : 0}/1`,
  };
}

function buildRequirementId() {
  return `formation-requirement-${Math.random().toString(36).slice(2, 10)}`;
}

export function buildRequirementsFromRawConditions(rawConditionsText: string) {
  return rawConditionsText
    .split(/\r?\n/)
    .map(text => text.trim())
    .filter(Boolean)
    .map(label => normalizeRequirement({ text: label }));
}

function parseRequirementText(label: string): ParsedRequirementDraft | null {
  const normalized = normalizeRequirementRawText(label).replace(/\s+/g, '');
  if (!normalized) return null;

  const formationRankAndRequirement = parseFormationRankAndRequirement(normalized);
  if (formationRankAndRequirement) return formationRankAndRequirement;

  const formationRankRequirement = parseFormationRankRequirement(normalized);
  if (formationRankRequirement) return formationRankRequirement;

  const effectCountRequirement = parseEffectCountRequirement(normalized);
  if (effectCountRequirement) return effectCountRequirement;

  const effectReferenceRequirement = parseEffectReferenceRequirement(normalized);
  if (effectReferenceRequirement) return effectReferenceRequirement;

  if (!/^(入阵|上阵)/.test(normalized)) return null;
  if (normalized.includes('词缀的法宝各1个')) {
    const body = normalized.replace(/^(入阵|上阵)带/, '').replace(/词缀的法宝各1个$/, '');
    const tags = body.split('和').map(text => text.trim()).filter(Boolean);
    if (!tags.length) return null;
    return {
      kind: 'tags_each',
      tags,
      threshold: 1,
    };
  }

  if (normalized.includes('合计') || normalized.includes('阶数达到') || normalized.includes('阶数合计')) {
    return parseLegacyRankSumRequirement(normalized);
  }

  return parseLegacyCountRequirement(normalized);
}

function parseFormationRankRequirement(text: string): ParsedRequirementDraft | null {
  const match = text.match(/^阵法神通达到([零一二三四五六七八九十百两0-9]+)阶$/);
  if (!match?.[1]) return null;
  return {
    kind: 'formation_rank',
    formationRankThreshold: parseFlexibleNumber(match[1]),
    threshold: 1,
  };
}

function parseFormationRankAndRequirement(text: string): ParsedRequirementDraft | null {
  const match = text.match(/^阵法神通达到([零一二三四五六七八九十百两0-9]+)阶并且(.+)$/);
  if (!match?.[1] || !match?.[2]) return null;
  const nestedText = normalizeFormationNestedRequirementText(match[2]);
  const nestedRequirement = parseRequirementText(nestedText) ?? parseFormationRankNestedFallback(nestedText);
  if (!nestedRequirement || !isBaseRequirementKind(nestedRequirement.kind)) return null;
  return {
    kind: 'formation_rank_and',
    formationRankThreshold: parseFlexibleNumber(match[1]),
    nestedRequirement,
    threshold: 1,
  };
}

function normalizeFormationNestedRequirementText(text: string) {
  return text.replace(/^(?:并且|且)+/, '').trim();
}

function parseFormationRankNestedFallback(text: string): ParsedRequirementDraft | null {
  const normalized = normalizeFormationNestedRequirementText(text);

  const countMatch = normalized.match(/^(入阵|上阵)([零一二三四五六七八九十百两0-9]+)个(.+)$/);
  if (countMatch?.[2] && countMatch?.[3]) {
    const matcher = parseLegacyMatcherDescriptor(countMatch[3].trim());
    if (matcher) {
      return {
        kind: 'count',
        threshold: parseFlexibleNumber(countMatch[2]),
        matcher,
      };
    }
  }

  const rankSumMatch = normalized.match(/^(入阵|上阵)(.+?)合计([零一二三四五六七八九十百两0-9]+)阶$/);
  if (rankSumMatch?.[2] && rankSumMatch?.[3]) {
    const matcherText = rankSumMatch[2].trim();
    const matcher = matcherText ? parseLegacyMatcherDescriptor(matcherText) : createDefaultMatcher();
    if (matcher) {
      return {
        kind: 'rank_sum',
        threshold: parseFlexibleNumber(rankSumMatch[3]),
        matcher,
      };
    }
  }

  return null;
}

function parseEffectCountRequirement(text: string): ParsedRequirementDraft | null {
  const match = text.match(/^点亮([零一二三四五六七八九十百两0-9]+)(?:条|个|项)?(?:条件法效果|阵法效果)激活技能$/);
  if (!match?.[1]) return null;
  return {
    kind: 'effect_count',
    threshold: parseFlexibleNumber(match[1]),
  };
}

function parseEffectReferenceRequirement(text: string): ParsedRequirementDraft | null {
  const markerMatch = text.match(/^点亮阵法效果(.+?)激活技能$/);
  if (!markerMatch?.[1]) return null;
  const effectMarker = normalizeEffectMarkerToken(markerMatch[1]);
  if (!effectMarker) return null;
  return {
    kind: 'effect_ref',
    effectMarker,
    threshold: 1,
  };
}

function parseLegacyCountRequirement(text: string): ParsedRequirementDraft | null {
  let body = text.replace(/^(入阵|上阵)/, '');
  let minCount = 1;

  const countMatch = body.match(/^([零一二三四五六七八九十百两0-9]+)个(.+)$/);
  if (countMatch) {
    minCount = parseFlexibleNumber(countMatch[1]);
    body = countMatch[2];
  }

  const matcher = parseLegacyMatcherDescriptor(body);
  if (!matcher) return null;
  return {
    kind: 'count',
    threshold: minCount,
    matcher,
  };
}

function parseLegacyRankSumRequirement(text: string): ParsedRequirementDraft | null {
  const targetMatch = text.match(/([零一二三四五六七八九十百两0-9]+)阶$/);
  if (!targetMatch) return null;
  const threshold = parseFlexibleNumber(targetMatch?.[1] || '0');
  let body = text.replace(/^(入阵|上阵)/, '').replace(/([零一二三四五六七八九十百两0-9]+)阶$/, '');
  body = body
    .replace(/^法宝的?合计阶数达到/, '')
    .replace(/^法宝的?合计阶数/, '')
    .replace(/^法宝的?阶数合计/, '')
    .replace(/法宝合计$/, '')
    .replace(/法宝的?$/, '')
    .trim();

  const matcher = body ? parseLegacyMatcherDescriptor(body) : createDefaultMatcher();
  if (!matcher) return null;
  return {
    kind: 'rank_sum',
    threshold,
    matcher,
  };
}

function parseLegacyMatcherDescriptor(input: string) {
  let text = input
    .replace(/法宝/g, '')
    .replace(/型/g, '')
    .replace(/的/g, '')
    .trim();

  const matcher = createDefaultMatcher();
  const qualityConstraint = extractLegacyQualityConstraint(text);
  text = qualityConstraint.text;
  Object.assign(matcher, qualityConstraint.matcher);

  const rankMinMatch = text.match(/([零一二三四五六七八九十百两0-9]+)阶以上/);
  if (rankMinMatch) {
    matcher.rankMode = 'gte';
    matcher.rankValue = parseFlexibleNumber(rankMinMatch[1]);
    text = text.replace(rankMinMatch[0], '');
  } else {
    const rankExactMatch = text.match(/([零一二三四五六七八九十百两0-9]+)阶/);
    if (rankExactMatch) {
      matcher.rankMode = 'gte';
      matcher.rankValue = parseFlexibleNumber(rankExactMatch[1]);
      text = text.replace(rankExactMatch[0], '');
    }
  }

  const typeMatch = text.match(/(攻击|防御|灵力|辅助)/);
  if (typeMatch) {
    matcher.type = typeMatch[1] as FanxiuInventoryType;
    text = text.replace(typeMatch[0], '');
  }

  text = text.replace(/^以上/, '').trim();
  if (/[带需达各加增触发阵词缀条件]/.test(text)) return null;
  if (text) {
    matcher.namesAny = text.split('或').map(part => part.trim()).filter(Boolean);
  }

  return matcher;
}

function extractLegacyQualityConstraint(text: string): {
  text: string;
  matcher: Partial<FormationRequirementMatcher>;
} {
  const qualityTokens = [
    ...QUALITY_LABELS.map(label => `${label}以上`),
    '神品以上',
    '仙品以上',
    '绝品以上',
    '珍品以上',
    ...QUALITY_LABELS,
    '神品',
    '仙品',
    '绝品',
    '珍品',
  ].sort((left, right) => right.length - left.length);

  for (const token of qualityTokens) {
    if (!text.includes(token)) continue;
    const nextText = text.replace(token, '').trim();
    const base = token.endsWith('以上') ? token.slice(0, -2) : token;
    const exact = getQualityValueByText(base);
    return {
      text: nextText,
      matcher: exact == null ? {} : { qualityMode: 'gte', qualityValue: exact },
    };
  }

  return { text, matcher: {} };
}

function parseFlexibleNumber(input: string) {
  const normalized = String(input || '').trim();
  if (/^\d+$/.test(normalized)) return Number(normalized);

  const digits: Record<string, number> = {
    零: 0,
    一: 1,
    二: 2,
    两: 2,
    三: 3,
    四: 4,
    五: 5,
    六: 6,
    七: 7,
    八: 8,
    九: 9,
  };
  const units: Record<string, number> = {
    十: 10,
    百: 100,
  };

  let result = 0;
  let section = 0;
  let current = 0;

  for (const char of normalized) {
    if (digits[char] != null) {
      current = digits[char];
      continue;
    }
    if (units[char] != null) {
      const unit = units[char];
      if (current === 0) current = 1;
      section += current * unit;
      current = 0;
    }
  }

  result += section + current;
  return result;
}
