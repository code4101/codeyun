import type { FanxiuInventoryItem } from '@/api/fanxiu/inventory';
import { buildRequirementsFromRawConditions, getQualityLabel, getRequirementState, normalizeRequirement,
  normalizeRequirementMergeKey, type FormationRequirement } from './formationRules';

export interface FormationSlot {
  itemId: string | null;
  locked: boolean;
}

export interface FormationCard {
  id: string;
  presetKey: string | null;
  name: string;
  rank: number;
  remark: string;
  coreNames: string[];
  presetDefaultsInitialized: boolean;
  slots: FormationSlot[];
  requirements: FormationRequirement[];
}

interface LegacyFormationCardStoragePayload {
  version?: number;
  cards?: Array<{
    id?: string;
    templateId?: string;
    slots?: Array<{ itemId?: string | null; locked?: boolean }>;
  }>;
}

interface LegacyTemplateDraft {
  id: string;
  name: string;
  coreNames: string[];
  rawConditionsText: string;
}

interface LegacyTemplateStoragePayload {
  version?: number;
  templates?: Array<Partial<LegacyTemplateDraft> & { rawConditions?: string[] }>;
}

const DEFAULT_SORT_PROGRAM = ['quality', 'rank', 'shenlian', 'date'] as const;
const FORMATION_STORAGE_VERSION = 6;

const PRESET_FORMATIONS: Array<{
  key: string;
  name: string;
  coreNames: string[];
  rawConditions: string[];
}> = [
  {
    key: 'baji-fenguang',
    name: '八极分光阵',
    coreNames: ['狼首玉如意', '朱雀环'],
    rawConditions: [
      '入阵1个绝品法宝',
      '入阵1个仙品法宝',
      '入阵2个仙品法宝',
      '入阵4个绝品2阶法宝',
      '入阵8个法宝',
      '入阵8个绝品法宝',
      '入阵法宝的阶数合计12阶',
      '入阵绝品以上法宝合计16阶',
      '入阵绝品以上法宝合计24阶',
      '入阵绝品以上法宝合计30阶',
    ],
  },
  {
    key: 'diandao-wuxing',
    name: '颠倒五行阵',
    coreNames: ['乌龙夺', '引魂钟'],
    rawConditions: [
      '入阵1个仙品法宝',
      '入阵5个仙品法宝',
      '入阵1个三阶攻击法宝',
      '入阵1个仙品攻击法宝',
      '入阵1个仙品三星法宝',
      '入阵2个绝品三阶法宝',
      '入阵1个四十九阶以上法宝',
      '入阵法宝的合计阶数达到20阶',
      '入阵带灵犀和追击词缀的法宝各1个',
      '入阵带持续和召唤词缀的法宝各1个',
    ],
  },
  {
    key: 'beidou-liangyi',
    name: '北斗两仪阵',
    coreNames: ['古开山斧', '三尖两刃'],
    rawConditions: [
      '入阵1个仙品法宝',
      '入阵1个仙品三星法宝',
      '入阵1个仙品四星法宝',
      '入阵2个仙品四星法宝',
      '入阵4个神品一星法宝',
      '入阵仙品以上法宝合计18阶',
      '入阵法宝的阶数合计24阶',
      '入阵仙品以上法宝合计27阶',
      '入阵仙品以上法宝合计36阶',
      '入阵2个49阶以上法宝',
    ],
  },
  {
    key: 'miaoyi-zhenlong',
    name: '妙弈珍珑棋阵',
    coreNames: ['妙弈珍珑棋'],
    rawConditions: [
      '上阵2个仙品法宝',
      '上阵4个仙品法宝',
      '上阵6个仙品法宝',
      '上阵8个仙品法宝',
      '入阵仙品以上法宝合计五十阶',
      '入阵仙品以上法宝合计六十阶',
      '入阵1个仙品白玉棋石',
      '入阵1个仙品黑邃棋石',
      '入阵1个神品白玉棋石或黑邃棋石',
      '入阵1个神品妙弈珍珑棋',
    ],
  },
  {
    key: 'wanmu-zhenling',
    name: '万木真灵阵',
    coreNames: ['观天镜', '映影晶'],
    rawConditions: [
      '入阵绝品以上法宝合计二十八阶',
      '入阵2个仙品以上的防御型法宝',
      '入阵2个仙品以上的灵力型法宝',
      '入阵仙品以上法宝合计二十阶',
      '入阵仙品观天镜',
      '入阵仙品映影晶',
      '入阵2个仙品四星以上灵力型法宝',
      '入阵2个神品一星法宝',
      '入阵2个三十七阶以上法宝',
      '入阵3个四十九阶以上法宝',
    ],
  },
];

/** Reopen the existing browser storage, including template-backed and version 3–5 cards. */
export function readFormationCards(storage: Storage | undefined, scope: string): FormationCard[] {
  try {
    const raw = storage?.getItem(formationStorageKey(scope));
    if (raw) {
      const parsed = JSON.parse(raw) as LegacyFormationCardStoragePayload & { cards?: Partial<FormationCard>[] };
      if (Array.isArray(parsed?.cards) && Number(parsed.version) >= 3) {
        const cards = parsed.cards.map(normalizeCard);
        return Number(parsed.version) === FORMATION_STORAGE_VERSION ? cards : migrateFormationCards(cards);
      }
      const legacyCards = migrateLegacyCards(parsed, loadLegacyTemplateMap(storage, scope));
      if (legacyCards.length) return migrateFormationCards(legacyCards);
    }
  } catch {
    // Invalid data and unavailable browser storage use the same defaults.
  }
  return PRESET_FORMATIONS.map(template => createPresetCard(template));
}

export function writeFormationCards(storage: Storage | undefined, scope: string, cards: FormationCard[]) {
  storage?.setItem(formationStorageKey(scope), JSON.stringify({ version: FORMATION_STORAGE_VERSION, cards }));
}

function formationStorageKey(scope: string) {
  return `fanxiu:magic-treasure-formations:${scope}`;
}

function migrateLegacyCards(payload: LegacyFormationCardStoragePayload, legacyTemplateMap: Map<string, LegacyTemplateDraft>) {
  const rawCards = Array.isArray(payload?.cards) ? payload.cards : [];
  if (!rawCards.length) return [];

  return rawCards.map(rawCard => {
    const templateId = String(rawCard.templateId || '').trim();
    const template = legacyTemplateMap.get(templateId);
    return normalizeCard({
      id: rawCard.id,
      presetKey: PRESET_FORMATIONS.some(item => item.key === templateId) ? templateId : null,
      name: template?.name || '未命名阵图',
      coreNames: template?.coreNames || [],
      slots: rawCard.slots?.map(slot => ({ itemId: slot.itemId ?? null, locked: Boolean(slot.locked) })),
      requirements: template ? buildRequirementsFromRawConditions(template.rawConditionsText) : [],
    });
  });
}

function getPresetFormation(key: string) {
  return PRESET_FORMATIONS.find(item => item.key === key) || null;
}

function getActiveRequirementTexts(card: FormationCard) {
  return card.requirements
    .map(requirement => normalizeRequirementMergeKey(requirement.text))
    .filter(Boolean);
}

function getPresetRequirementMatchScore(card: FormationCard, presetKey: string) {
  const preset = getPresetFormation(presetKey);
  if (!preset) return 0;
  const activeTexts = new Set(getActiveRequirementTexts(card));
  if (!activeTexts.size) return 0;
  let score = 0;
  for (const rawCondition of preset.rawConditions) {
    if (activeTexts.has(normalizeRequirementMergeKey(rawCondition))) {
      score += 1;
    }
  }
  return score;
}

function buildPresetRequirementsByKey(presetKey: string) {
  const preset = getPresetFormation(presetKey);
  return preset ? buildRequirementsFromRawConditions(preset.rawConditions.join('\n')) : [];
}

function migrateFormationCards(sourceCards: FormationCard[]) {
  const cardsToMigrate = sourceCards.map(card => normalizeCard(card));
  const diandaoCard = cardsToMigrate.find(card => card.presetKey === 'diandao-wuxing');
  const beidouCard = cardsToMigrate.find(card => card.presetKey === 'beidou-liangyi');
  if (!diandaoCard || !beidouCard) return cardsToMigrate;

  const diandaoAsDiandao = getPresetRequirementMatchScore(diandaoCard, 'diandao-wuxing');
  const diandaoAsBeidou = getPresetRequirementMatchScore(diandaoCard, 'beidou-liangyi');
  const beidouAsBeidou = getPresetRequirementMatchScore(beidouCard, 'beidou-liangyi');
  const beidouAsDiandao = getPresetRequirementMatchScore(beidouCard, 'diandao-wuxing');

  const diandaoLooksLikeBeidou = diandaoAsBeidou >= 4 && diandaoAsBeidou > diandaoAsDiandao;
  const beidouLooksLikeDiandao = beidouAsDiandao >= 4 && beidouAsDiandao > beidouAsBeidou;

  if (diandaoLooksLikeBeidou && beidouLooksLikeDiandao) {
    const swappedRequirements = diandaoCard.requirements;
    diandaoCard.requirements = beidouCard.requirements;
    beidouCard.requirements = swappedRequirements;
    return cardsToMigrate;
  }

  const beidouHasMeaningfulData = getActiveRequirementTexts(beidouCard).length >= 3;
  if (diandaoLooksLikeBeidou && !beidouHasMeaningfulData) {
    beidouCard.requirements = diandaoCard.requirements;
    diandaoCard.requirements = buildPresetRequirementsByKey('diandao-wuxing');
  }

  const miaoyiIndex = cardsToMigrate.findIndex(card => card.presetKey === 'miaoyi-zhenlong');
  const wanmuIndex = cardsToMigrate.findIndex(card => card.presetKey === 'wanmu-zhenling');
  if (miaoyiIndex >= 0 && wanmuIndex >= 0 && miaoyiIndex > wanmuIndex) {
    const [miaoyiCard] = cardsToMigrate.splice(miaoyiIndex, 1);
    if (miaoyiCard) {
      cardsToMigrate.splice(wanmuIndex, 0, miaoyiCard);
    }
  }

  return cardsToMigrate;
}

function loadLegacyTemplateMap(storage: Storage | undefined, scope: string) {
  const defaults = new Map(
    PRESET_FORMATIONS.map(template => [template.key, {
      id: template.key,
      name: template.name,
      coreNames: [...template.coreNames],
      rawConditionsText: template.rawConditions.join('\n'),
    } satisfies LegacyTemplateDraft]),
  );
  const raw = storage?.getItem(`fanxiu:magic-treasure-formation-templates:${scope}`);
  if (!raw) return defaults;

  try {
    const parsed = JSON.parse(raw) as LegacyTemplateStoragePayload;
    const templates = Array.isArray(parsed?.templates) ? parsed.templates : [];
    for (const template of templates) {
      const normalized = normalizeLegacyTemplateDraft(template);
      defaults.set(normalized.id, normalized);
    }
  } catch {
    return defaults;
  }

  return defaults;
}

function normalizeLegacyTemplateDraft(
  raw: Partial<LegacyTemplateDraft> & { rawConditions?: string[] },
): LegacyTemplateDraft {
  const rawConditionsText = typeof raw.rawConditionsText === 'string'
    ? raw.rawConditionsText
    : Array.isArray(raw.rawConditions)
      ? raw.rawConditions.join('\n')
      : '';

  return {
    id: String(raw.id || buildCardId()),
    name: String(raw.name || '未命名阵图').trim() || '未命名阵图',
    coreNames: Array.isArray(raw.coreNames)
      ? raw.coreNames.map(item => String(item || '').trim()).filter(Boolean)
      : [],
    rawConditionsText,
  };
}

function normalizeCard(raw: Partial<FormationCard>): FormationCard {
  const rank = Number(raw.rank);
  const slots = Array.from({ length: 8 }, (_, index) => {
    const slot = raw.slots?.[index];
    return {
      itemId: typeof slot?.itemId === 'string' ? slot.itemId : null,
      locked: Boolean(slot?.locked),
    };
  });

  return {
    id: String(raw.id || buildCardId()),
    presetKey: typeof raw.presetKey === 'string' && raw.presetKey.trim() ? raw.presetKey : null,
    name: String(raw.name || '未命名阵图').trim() || '未命名阵图',
    rank: Number.isFinite(rank) ? Math.max(0, Math.floor(rank)) : 1,
    remark: typeof raw.remark === 'string' ? raw.remark.trim() : '',
    coreNames: Array.isArray(raw.coreNames)
      ? [...new Set(raw.coreNames.map(item => String(item || '').trim()).filter(Boolean))]
      : getPresetFormation(typeof raw.presetKey === 'string' ? raw.presetKey : '')?.coreNames || [],
    presetDefaultsInitialized: Boolean(raw.presetDefaultsInitialized),
    slots,
    requirements: Array.isArray(raw.requirements)
      ? raw.requirements.map(normalizeRequirement)
      : [],
  };
}

export function createBlankCard(existingCards: FormationCard[]) {
  return normalizeCard({
    name: `新阵图${existingCards.filter(card => !card.presetKey).length + 1}`,
    rank: 1,
    presetDefaultsInitialized: true,
  });
}

function createPresetCard(
  template: { key: string; name: string; coreNames: string[]; rawConditions: string[] },
) {
  return normalizeCard({
    id: `formation-${template.key}`,
    presetKey: template.key,
    name: template.name,
    rank: 1,
    remark: '',
    coreNames: template.coreNames,
    requirements: buildRequirementsFromRawConditions(template.rawConditions.join('\n')),
  });
}

export function reconcileCardsWithInventory(cards: FormationCard[], inventory: FanxiuInventoryItem[]) {
  const validItemIds = new Set(inventory.map(item => item.id));
  return cards.map(card => {
    const nextCard = {
      ...card,
      slots: card.slots.map(slot => ({
        itemId: slot.itemId && validItemIds.has(slot.itemId) ? slot.itemId : null,
        locked: Boolean(slot.itemId && validItemIds.has(slot.itemId) && slot.locked),
      })),
    };

    if (!nextCard.presetDefaultsInitialized && nextCard.presetKey) {
      const hasFilledSlots = nextCard.slots.some(slot => Boolean(slot.itemId));
      if (hasFilledSlots) {
        nextCard.presetDefaultsInitialized = true;
      } else {
        const presetSlots = buildPresetDefaultSlots(nextCard.presetKey, inventory);
        if (presetSlots.some(slot => Boolean(slot.itemId))) {
          nextCard.slots = presetSlots;
          nextCard.presetDefaultsInitialized = true;
        }
      }
    }

    return nextCard;
  });
}

function buildPresetDefaultSlots(presetKey: string, inventory: FanxiuInventoryItem[]) {
  const preset = getPresetFormation(presetKey);
  const slots: FormationSlot[] = Array.from({ length: 8 }, () => ({ itemId: null, locked: false }));
  if (!preset?.coreNames.length) return slots;

  const usedIds = new Set<string>();
  const sortedInventory = [...inventory].sort(compareMagicTreasureItems);
  preset.coreNames.forEach((name, index) => {
    if (index >= slots.length) return;
    const matchedItem = sortedInventory.find(item => item.name === name && !usedIds.has(item.id));
    if (!matchedItem) return;
    usedIds.add(matchedItem.id);
    slots[index] = { itemId: matchedItem.id, locked: true };
  });
  return slots;
}

function buildCardId() {
  return `formation-${Math.random().toString(36).slice(2, 10)}`;
}

export function formatItemOption(item: FanxiuInventoryItem) {
  const parts = [
    item.name,
    item.type,
    getQualityLabel(item.quality),
    item.rank ? `${item.rank}阶` : '',
  ].filter(Boolean);
  return parts.join(' · ');
}

export function compareMagicTreasureItems(left: FanxiuInventoryItem, right: FanxiuInventoryItem) {
  for (const field of DEFAULT_SORT_PROGRAM) {
    if (field === 'quality') {
      const diff = (right.quality ?? -1) - (left.quality ?? -1);
      if (diff !== 0) return diff;
      continue;
    }
    if (field === 'rank') {
      const diff = right.rank - left.rank;
      if (diff !== 0) return diff;
      continue;
    }
    if (field === 'shenlian') {
      const diff = right.shenlian - left.shenlian;
      if (diff !== 0) return diff;
      continue;
    }
    if (field === 'date') {
      const diff = right.date.localeCompare(left.date);
      if (diff !== 0) return diff;
    }
  }
  return left.name.localeCompare(right.name, 'zh-CN');
}

export function getCardItems(card: FormationCard, inventory: ReadonlyMap<string, FanxiuInventoryItem>) {
  return card.slots.flatMap(slot => {
    const item = slot.itemId && inventory.get(slot.itemId);
    return item ? [item] : [];
  });
}

export function getCardState(card: FormationCard, inventory: ReadonlyMap<string, FanxiuInventoryItem>) {
  const items = getCardItems(card, inventory);
  const requirementStates = card.requirements.map(requirement => getRequirementState(requirement, items, card.rank, card.requirements));
  const activeRequirementStates = requirementStates.filter(state => state.requirement.text.trim());
  const triggeredCount = requirementStates.filter(state => state.triggered).length;
  return {
    items,
    requirementStates,
    triggeredCount,
    activeRequirementCount: activeRequirementStates.length,
    filledCount: items.length,
  };
}

export function getEffectiveRequirements(card: FormationCard) {
  return card.requirements.filter(requirement => requirement.text.trim() && !requirement.parseError);
}
