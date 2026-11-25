import type { FanxiuInventoryItem } from '@/api/fanxiu/inventory';
import { compareMagicTreasureItems, getCardItems, getEffectiveRequirements, type FormationCard } from './formationCards';
import { extractEffectMarkers, getRequirementState, isEffectBearingRequirementKind, itemHasTag, matchesRequirementMatcher,
  normalizeEffectMarkerToken, normalizeRequirement, stringifyParsedRequirementDraft, type FormationRequirement } from './formationRules';

type SmartRecipeStatus = 'idle' | 'computing' | 'optimizing' | 'ready' | 'unavailable';

interface SmartRecipe {
  id: string;
  itemIds: string[];
  triggeredCount: number;
}

export interface SmartRecipeState {
  status: SmartRecipeStatus;
  revision: number;
  recipes: SmartRecipe[];
}

/**
 * Publish a fast greedy result, then compare combinations in short batches so the
 * editor remains responsive. A card or inventory change cancels the old search.
 */
export async function calculateSmartRecipes(
  card: FormationCard,
  inventory: ReadonlyMap<string, FanxiuInventoryItem>,
  unusedItems: FanxiuInventoryItem[],
  signal: AbortSignal,
  publish: (state: SmartRecipeState) => void,
) {
  const baseItems = getCardItems(card, inventory);
  const pickCount = card.slots.filter(slot => !slot.itemId).length;
  const requirements = getEffectiveRequirements(card);
  const candidates = buildSearchCandidatePool(unusedItems, requirements, card.rank, pickCount);
  if (!pickCount || candidates.length < pickCount) {
    publish({ status: 'unavailable', recipes: [], revision: 0 });
    return;
  }

  let recipes: SmartRecipe[] = [];
  let revision = 0;
  const publishCandidate = (items: FanxiuInventoryItem[]) => {
    const id = items.map(item => item.id).sort().join('|');
    if (recipes.some(recipe => recipe.id === id)) return;
    const recipe = {
      id,
      itemIds: items.map(item => item.id),
      triggeredCount: requirements.filter(requirement => (
        getRequirementState(requirement, [...baseItems, ...items], card.rank, requirements).triggered
      )).length,
    };
    const next = [...recipes, recipe].sort((left, right) => {
      const leftItems = left.itemIds.map(itemId => inventory.get(itemId)).filter((item): item is FanxiuInventoryItem => Boolean(item));
      const rightItems = right.itemIds.map(itemId => inventory.get(itemId)).filter((item): item is FanxiuInventoryItem => Boolean(item));
      return -compareSolutionSets([...baseItems, ...leftItems], [...baseItems, ...rightItems], card.rank, requirements);
    }).slice(0, 3);
    if (next[0]?.id === recipes[0]?.id && recipes.length >= 3) return;
    recipes = next;
    revision += 1;
  };

  const quick = buildQuickRecipe(baseItems, candidates, pickCount, card.rank, requirements);
  if (quick) publishCandidate(quick);
  publish({ status: 'optimizing', recipes, revision });

  const combinations = iterateCandidateCombinations(candidates, pickCount);
  const optimizationStartedAt = performance.now();
  let exhausted = false;
  while (!exhausted && !signal.aborted && performance.now() - optimizationStartedAt < 5000) {
    const previousRevision = revision;
    const sliceStartedAt = performance.now();
    while (performance.now() - sliceStartedAt < 4) {
      const next = combinations.next();
      if (next.done) {
        exhausted = true;
        break;
      }
      publishCandidate(next.value);
    }
    if (previousRevision !== revision) publish({ status: 'optimizing', recipes, revision });
    if (!exhausted) await new Promise<void>(resolve => setTimeout(resolve, 16));
  }
  if (!signal.aborted) publish({ status: recipes.length ? 'ready' : 'unavailable', recipes, revision });
}

function buildQuickRecipe(
  baseItems: FanxiuInventoryItem[],
  candidates: FanxiuInventoryItem[],
  pickCount: number,
  cardRank: number,
  requirements: FormationRequirement[],
) {
  const selected: FanxiuInventoryItem[] = [];
  const remaining = [...candidates];
  while (selected.length < pickCount && remaining.length) {
    let bestIndex = 0;
    for (let index = 1; index < remaining.length; index += 1) {
      const left = [...baseItems, ...selected, remaining[index]];
      const right = [...baseItems, ...selected, remaining[bestIndex]];
      if (compareSolutionSets(left, right, cardRank, requirements) > 0) bestIndex = index;
    }
    selected.push(remaining.splice(bestIndex, 1)[0]);
  }
  return selected.length === pickCount ? selected : null;
}

function* iterateCandidateCombinations(candidates: FanxiuInventoryItem[], pickCount: number) {
  function* choose(startIndex: number, selected: FanxiuInventoryItem[]): Generator<FanxiuInventoryItem[]> {
    if (selected.length === pickCount) {
      yield [...selected];
      return;
    }
    const remainingNeeded = pickCount - selected.length;
    for (let index = startIndex; index <= candidates.length - remainingNeeded; index += 1) {
      selected.push(candidates[index]);
      yield* choose(index + 1, selected);
      selected.pop();
    }
  }
  yield* choose(0, []);
}

function buildSearchCandidatePool(
  candidates: FanxiuInventoryItem[],
  requirements: FormationRequirement[],
  cardRank: number,
  pickCount: number,
) {
  if (pickCount <= 0) return [];
  const sorted = [...candidates].sort(compareMagicTreasureItems);
  if (sorted.length <= 18) return sorted;

  const relevant = sorted.filter(item =>
    requirements.some(requirement => couldItemHelpRequirement(item, requirement, cardRank, requirements)),
  );
  const chosen: FanxiuInventoryItem[] = [];
  const added = new Set<string>();
  for (const item of relevant) {
    if (added.has(item.id)) continue;
    chosen.push(item);
    added.add(item.id);
    if (chosen.length >= 12) break;
  }
  for (const item of sorted) {
    if (added.has(item.id)) continue;
    chosen.push(item);
    added.add(item.id);
    if (chosen.length >= Math.max(12, pickCount * 3)) break;
  }
  return chosen.sort(compareMagicTreasureItems);
}

function couldItemHelpRequirement(
  item: FanxiuInventoryItem,
  requirement: FormationRequirement,
  cardRank = 1,
  allRequirements: FormationRequirement[] = [requirement],
): boolean {
  if (requirement.kind === 'formation_rank_and') {
    const requiredRank = Math.max(1, Number(requirement.formationRankThreshold || 1) || 1);
    if (cardRank < requiredRank || !requirement.nestedRequirement) return false;
    const nestedRequirement = normalizeRequirement({
      text: stringifyParsedRequirementDraft(requirement.nestedRequirement),
      effectText: requirement.effectText,
    });
    return couldItemHelpRequirement(item, nestedRequirement, cardRank, allRequirements);
  }
  if (requirement.kind === 'tags_each') {
    return requirement.tags.some(tag => itemHasTag(item, tag));
  }
  if (requirement.kind === 'formation_rank') {
    return false;
  }
  if (requirement.kind === 'effect_count') {
    return allRequirements.some(entry =>
      entry.id !== requirement.id
      && isEffectBearingRequirementKind(entry.kind)
      && entry.effectText.trim()
      && couldItemHelpRequirement(item, entry, cardRank, allRequirements),
    );
  }
  if (requirement.kind === 'effect_ref') {
    const targetMarker = normalizeEffectMarkerToken(requirement.effectMarker);
    if (!targetMarker) return false;
    return allRequirements.some(entry =>
      entry.id !== requirement.id
      && isEffectBearingRequirementKind(entry.kind)
      && extractEffectMarkers(entry.effectText).includes(targetMarker)
      && couldItemHelpRequirement(item, entry, cardRank, allRequirements),
    );
  }
  return matchesRequirementMatcher(item, requirement.matcher);
}

function compareSolutionSets(
  leftItems: FanxiuInventoryItem[],
  rightItems: FanxiuInventoryItem[],
  cardRank: number,
  requirements: FormationRequirement[],
) {
  const leftTriggered = requirements.filter(requirement => getRequirementState(requirement, leftItems, cardRank, requirements).triggered).length;
  const rightTriggered = requirements.filter(requirement => getRequirementState(requirement, rightItems, cardRank, requirements).triggered).length;
  if (leftTriggered !== rightTriggered) return leftTriggered - rightTriggered;

  const leftSorted = [...leftItems].sort(compareMagicTreasureItems);
  const rightSorted = [...rightItems].sort(compareMagicTreasureItems);
  for (let index = 0; index < Math.min(leftSorted.length, rightSorted.length); index += 1) {
    const diff = compareMagicTreasureItems(leftSorted[index], rightSorted[index]);
    if (diff !== 0) return -diff;
  }

  const leftRankSum = leftItems.reduce((sum, item) => sum + item.rank, 0);
  const rightRankSum = rightItems.reduce((sum, item) => sum + item.rank, 0);
  return leftRankSum - rightRankSum;
}
