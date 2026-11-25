import React, { useId, useMemo, useState, type CSSProperties, type KeyboardEvent } from 'react';
import type { FanxiuInventoryItem } from '@/api/fanxiu/inventory';
import { formatItemOption, type FormationSlot } from './formationCards';
import { FormationOrderHandle, useFormationOrder, type Reorder } from './FormationOrder';

interface Choice {
  id: string;
  label: string;
}

function SlotPicker({ index, selected, choices, choose }: {
  index: number;
  selected: Choice | null;
  choices: Choice[];
  choose: (itemId: string | null) => void;
}) {
  const listId = useId();
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState('');
  const [highlight, setHighlight] = useState(0);
  const matches = choices.filter(choice => choice.label.toLocaleLowerCase('zh-CN').includes(query.trim().toLocaleLowerCase('zh-CN')));
  const active = Math.min(highlight, Math.max(0, matches.length - 1));
  const optionId = (position: number) => `${listId}-${position}`;

  function close() {
    setExpanded(false);
    setQuery('');
    setHighlight(0);
  }

  function pick(itemId: string | null) {
    choose(itemId);
    close();
  }

  function keyboard(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape' && expanded) {
      event.stopPropagation();
      close();
    } else if (event.key === 'Enter' && expanded && matches[active]) {
      event.preventDefault();
      pick(matches[active].id);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!expanded) {
        setExpanded(true);
        return;
      }
      if (!matches.length) return;
      const next = (active + matches.length + (event.key === 'ArrowDown' ? 1 : -1)) % matches.length;
      setHighlight(next);
      document.getElementById(optionId(next))?.scrollIntoView({ block: 'nearest' });
    }
  }

  return <div className="formation-slot-picker">
    <input type="text" role="combobox" aria-label={`第 ${index + 1} 个法宝槽`}
      aria-expanded={expanded} aria-controls={expanded ? listId : undefined} aria-autocomplete="list"
      aria-activedescendant={expanded && matches.length ? optionId(active) : undefined}
      autoComplete="off" placeholder={selected?.label ?? '请选择'} title={selected?.label}
      value={expanded ? query : selected?.label ?? ''}
      onFocus={() => setExpanded(true)} onClick={() => setExpanded(true)} onBlur={close} onKeyDown={keyboard}
      onChange={event => { setExpanded(true); setQuery(event.target.value); setHighlight(0); }} />
    {selected && <button type="button" className="formation-slot-clear" aria-label={`清除第 ${index + 1} 个法宝槽`}
      onMouseDown={event => event.preventDefault()} onClick={() => pick(null)}>×</button>}
    {expanded && <div className="formation-slot-options" id={listId} role="listbox" aria-label="可选法宝">
      {matches.map((choice, position) => <button type="button" tabIndex={-1} id={optionId(position)} key={choice.id}
        role="option" aria-selected={selected?.id === choice.id} className={position === active ? 'is-highlighted' : ''}
        onMouseDown={event => event.preventDefault()} onClick={() => pick(choice.id)}>{choice.label}</button>)}
      {!matches.length && <p>没有匹配的法宝</p>}
    </div>}
  </div>;
}

export function FormationSlots({ slots, inventory, available, choose, lock, reorder }: {
  slots: FormationSlot[];
  inventory: ReadonlyMap<string, FanxiuInventoryItem>;
  available: FanxiuInventoryItem[];
  choose: (index: number, itemId: string | null) => void;
  lock: (index: number) => void;
  reorder: Reorder;
}) {
  const list = useFormationOrder(slots.length > 1, reorder);
  const availableChoices = useMemo(() => available.map(item => ({ id: item.id, label: formatItemOption(item) })), [available]);
  const selected = slots.map(({ itemId }) => {
    const item = itemId ? inventory.get(itemId) : undefined;
    return itemId ? { id: itemId, label: item ? formatItemOption(item) : '法宝资料未加载' } : null;
  });
  const widest = Math.max(112, ...selected.map(choice => 48 + Array.from(choice?.label ?? '').length * 11));
  const style = { '--slot-width': `${Math.min(widest, 460)}px` } as CSSProperties;
  return <div ref={list} className="formation-slot-list" style={style}>
    {slots.map((slot, index) => {
      const current = selected[index];
      return <div className="formation-slot-row" key={`${index}:${slot.itemId ?? ''}`}>
        <FormationOrderHandle index={index} length={slots.length} reorder={reorder} />
        <SlotPicker index={index} selected={current} choices={current ? [current, ...availableChoices] : availableChoices}
          choose={itemId => choose(index, itemId)} />
        <button type="button" disabled={!slot.itemId} aria-pressed={slot.locked}
          aria-label={`${slot.locked ? '解锁' : '锁定'}第 ${index + 1} 个法宝槽`}
          onClick={() => lock(index)}>{slot.locked ? '已锁定' : '锁定'}</button>
      </div>;
    })}
  </div>;
}
