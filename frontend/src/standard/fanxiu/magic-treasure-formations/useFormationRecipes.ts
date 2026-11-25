import { useEffect, useMemo, useState } from 'react';
import type { FanxiuInventoryItem } from '@/api/fanxiu/inventory';
import { calculateSmartRecipes, type SmartRecipeState } from './formationRecipes';
import type { FormationCard } from './formationCards';

export function useFormationRecipes(
  cards: FormationCard[],
  inventory: ReadonlyMap<string, FanxiuInventoryItem>,
  ready: boolean,
) {
  const input = useMemo(() => ({ cards, inventory, ready }), [cards, inventory, ready]);
  const [result, setResult] = useState<{ input: typeof input; states: Record<string, SmartRecipeState> }>();

  useEffect(() => {
    if (!input.ready) return;
    const lifetime = new AbortController();
    const used = new Set(input.cards.flatMap(card => card.slots.map(slot => slot.itemId)));
    const available = Array.from(input.inventory.values()).filter(item => !used.has(item.id));
    const timers = input.cards.map(card => setTimeout(() => {
      const publish = (state: SmartRecipeState) => {
        if (lifetime.signal.aborted) return;
        setResult(previous => lifetime.signal.aborted ? previous : ({
          input,
          states: { ...(previous?.input === input ? previous.states : {}), [card.id]: state },
        }));
      };
      publish({ status: 'computing', recipes: [], revision: 0 });
      void calculateSmartRecipes(card, input.inventory, available, lifetime.signal, publish);
    }, 80));
    return () => {
      lifetime.abort();
      timers.forEach(clearTimeout);
    };
  }, [input]);

  return result?.input === input ? result.states : undefined;
}
