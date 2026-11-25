import React, { useEffect, useLayoutEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { getFanxiuMagicTreasureHall, type FanxiuInventoryItem } from '@/api/fanxiu/inventory';
import { errorMessage } from '@/api/httpErrors';
import type { ReactRouteServices } from '@/router/reactRoute';
import {
  compareMagicTreasureItems, createBlankCard, getCardState, getEffectiveRequirements, readFormationCards,
  reconcileCardsWithInventory, writeFormationCards, type FormationCard,
} from './formationCards';
import { createDefaultRequirement } from './formationRules';
import { moveFormationEntry } from './FormationOrder';
import { FormationRequirements } from './FormationRequirements';
import { FormationSlots } from './FormationSlots';
import { useFormationRecipes } from './useFormationRecipes';
import type { SmartRecipeState } from './formationRecipes';
import './formations.css';

function browserStorage() {
  try { return window.localStorage; } catch { return undefined; }
}

export default function FormationsRoute({ account }: ReactRouteServices) {
  const { token, user, profileFailed } = useSyncExternalStore(account.subscribe, account.getSnapshot);
  // A signed-in session must resolve its owner before opening any editable browser data.
  if (token && !user) {
    return <main className="fanxiu-formations" aria-label="法宝阵图">
      {profileFailed ? <p role="alert">无法确认当前账号。<button type="button"
        onClick={() => void account.fetchUserProfile()}>重试</button></p> : <p role="status">正在确认当前账号…</p>}
    </main>;
  }
  const scope = String(user?.id ?? user?.username ?? 'fanxiu');
  return <FormationsPage key={`${account.getGeneration()}:${scope}`} scope={scope} />;
}

type ChangeCard = (update: (card: FormationCard) => FormationCard) => void;

function FormationsPage({ scope }: { scope: string }) {
  const [storage] = useState(browserStorage);
  const [cards, setCards] = useState(() => readFormationCards(storage, scope));
  const [inventory, setInventory] = useState<ReadonlyMap<string, FanxiuInventoryItem>>(() => new Map());
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [storageError, setStorageError] = useState(!storage);

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setLoadError('');
    void getFanxiuMagicTreasureHall(request.signal).then(snapshot => {
      if (request.signal.aborted) return;
      const items = [...snapshot.fabao, ...snapshot.xiantiangubao, ...snapshot.houtiangubao];
      setInventory(new Map(items.map(item => [item.id, item])));
      setCards(previous => reconcileCardsWithInventory(previous, items));
      setLoading(false);
    }, error => {
      if (request.signal.aborted) return;
      setLoadError(errorMessage(error) || '加载法宝仓库失败');
      setLoading(false);
    });
    return () => request.abort();
  }, [refresh]);

  useLayoutEffect(() => {
    try { writeFormationCards(storage, scope, cards); }
    catch { setStorageError(true); }
  }, [cards, storage, scope]);

  const available = useMemo(() => {
    const used = new Set(cards.flatMap(card => card.slots.map(slot => slot.itemId)));
    return Array.from(inventory.values()).filter(item => !used.has(item.id)).sort(compareMagicTreasureItems);
  }, [cards, inventory]);
  const recipes = useFormationRecipes(cards, inventory, !loading);

  const editCard = (cardId: string, update: Parameters<ChangeCard>[0]) => {
    setCards(previous => previous.map(card => card.id === cardId ? update(card) : card));
  };

  return <main className="fanxiu-formations" aria-label="法宝阵图">
    <section className="formation-toolbar" aria-label="阵图工具">
      <div className="formation-actions">
        <button type="button" className="formation-primary" onClick={() => setCards(previous => [...previous, createBlankCard(previous)])}>
          新增空白卡片
        </button>
        <button type="button" disabled={loading} onClick={() => setRefresh(previous => previous + 1)}>刷新法宝</button>
      </div>
      <span>阵图 {cards.length} 张，法宝 {inventory.size} 个，未使用 {available.length} 个</span>
    </section>

    {loadError && <p className="formation-alert" role="alert">{loadError}</p>}
    {storageError && <p className="formation-alert" role="alert">浏览器无法保存阵图设置。</p>}
    {loading && <p className="formation-loading" role="status">法宝仓库加载中…</p>}
    {!cards.length && !loading && <p className="formation-loading">先新增一个阵图卡片，再配置触发条件</p>}
    <div className="formation-card-list">
      {cards.map(card => <FormationEditor key={card.id} card={card} inventory={inventory} available={available}
        recipeState={recipes?.[card.id]} edit={update => editCard(card.id, update)}
        remove={() => setCards(previous => previous.filter(entry => entry.id !== card.id))} />)}
    </div>
  </main>;
}

function recipeStatus(state: SmartRecipeState | undefined) {
  if (!state || state.status === 'idle') return '等待自动计算';
  if (state.status === 'computing') return '正在快速计算…';
  if (state.status === 'optimizing') return `已有较优方案，后台优化中 · 第 ${state.revision} 版`;
  if (state.status === 'unavailable') return '当前没有可用配方';
  return `当前最优 · 第 ${state.revision} 版`;
}

function FormationEditor({ card, inventory, available, recipeState, edit, remove }: {
  card: FormationCard;
  inventory: ReadonlyMap<string, FanxiuInventoryItem>;
  available: FanxiuInventoryItem[];
  recipeState: SmartRecipeState | undefined;
  edit: ChangeCard;
  remove: () => void;
}) {
  const [notice, setNotice] = useState('');
  const result = useMemo(() => getCardState(card, inventory), [card, inventory]);
  const summary = `${result.filledCount}/8 · 已触发 ${result.triggeredCount}/${result.activeRequirementCount}`;
  const recipes = recipeState?.recipes ?? [];

  function apply(recipeId: string | undefined) {
    const recipe = recipes.find(entry => entry.id === recipeId);
    if (!recipe) return;
    const nextItems = recipe.itemIds.flatMap(id => {
      const item = inventory.get(id);
      return item ? [item] : [];
    }).sort(compareMagicTreasureItems);
    let next = 0;
    const slots = card.slots.map(slot => slot.itemId ? slot : { ...slot, itemId: nextItems[next++]?.id ?? null });
    const nextState = getCardState({ ...card, slots }, inventory);
    edit(current => ({ ...current, slots }));
    setNotice(`已应用智能配方，触发 ${nextState.triggeredCount}/${nextState.activeRequirementCount} 条条件`);
  }

  return <article className="formation-card" aria-label={card.name || '未命名阵图'}>
    <header className="formation-card-header">
      <div className="formation-title-block">
        <div className="formation-title-row">
          <input className="formation-card-name" aria-label="阵图名称" value={card.name}
            onChange={event => { const name = event.target.value; edit(current => ({ ...current, name })); }} />
          <label className="formation-rank-field">
            <input type="number" min={0} step={1} aria-label="阵图阶数" value={card.rank}
              onChange={event => {
                const rank = Math.max(0, Math.floor(Number(event.target.value) || 0));
                edit(current => ({ ...current, rank }));
              }} /> 阶
          </label>
          <input className="formation-card-remark" aria-label="阵图备注" placeholder="备注" value={card.remark}
            onChange={event => { const remark = event.target.value; edit(current => ({ ...current, remark })); }} />
        </div>
        <div className="formation-card-summary">{summary}</div>
      </div>
      <div className="formation-actions">
        <div className="formation-recipe-control">
          <div className="formation-recipe-main">
            <button type="button" disabled={!recipes.length} onClick={() => apply(recipes[0]?.id)}>智能放置</button>
            <small>{recipeStatus(recipeState)}</small>
          </div>
          {recipes.length > 1 && <div className="formation-recipe-list">
            {recipes.map((recipe, index) => <button type="button" key={recipe.id}
              onClick={() => apply(recipe.id)}>
              方案 {index + 1} · 触发 {recipe.triggeredCount}/{getEffectiveRequirements(card).length}
            </button>)}
          </div>}
        </div>
        <button type="button" onClick={() => edit(current => ({
          ...current, slots: current.slots.map(slot => slot.locked ? slot : { ...slot, itemId: null }),
        }))}>清空未锁定</button>
        <button type="button" className="formation-danger" aria-label={`删除${card.name || '未命名阵图'}`}
          onClick={remove}>删除</button>
      </div>
    </header>
    {notice && <p className="formation-notice" role="status">{notice}</p>}
    <div className="formation-card-body">
      <section aria-label="法宝槽位" className="formation-slot-panel">
        <FormationSlots slots={card.slots} inventory={inventory} available={available}
          choose={(index, itemId) => edit(current => ({ ...current, slots: current.slots.map((slot, position) =>
            index === position ? { itemId, locked: Boolean(itemId && slot.locked) } : slot) }))}
          lock={index => edit(current => ({ ...current, slots: current.slots.map((slot, position) =>
            index === position && slot.itemId ? { ...slot, locked: !slot.locked } : slot) }))}
          reorder={(from, to) => edit(current => ({ ...current, slots: moveFormationEntry(current.slots, from, to) }))} />
      </section>
      <section aria-label="触发条件" className="formation-rule-panel">
        <div className="formation-rule-header">
          <h2>触发条件</h2>
          <button type="button" className="formation-primary" onClick={() => {
            const requirement = createDefaultRequirement();
            edit(current => ({ ...current, requirements: [...current.requirements, requirement] }));
          }}>添加条件</button>
        </div>
        <FormationRequirements states={result.requirementStates}
          edit={(id, update) => edit(current => ({ ...current, requirements: current.requirements.map(
            requirement => requirement.id === id ? update(requirement) : requirement,
          ) }))}
          remove={id => edit(current => ({ ...current, requirements: current.requirements.filter(requirement => requirement.id !== id) }))}
          reorder={(from, to) => edit(current => ({ ...current, requirements: moveFormationEntry(current.requirements, from, to) }))} />
      </section>
    </div>
  </article>;
}
