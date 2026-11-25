import React, { useEffect, useRef } from 'react';

export type Reorder = (from: number, to: number) => void;

export function useFormationOrder(enabled: boolean, reorder: Reorder) {
  const list = useRef<HTMLDivElement>(null);
  const action = useRef(reorder);
  action.current = reorder;

  useEffect(() => {
    const element = list.current;
    if (!enabled || !element) return;
    let disposed = false;
    let cleanup: (() => void) | undefined;
    void import('sortablejs').then(({ default: Sortable }) => {
      if (disposed) return;
      const sortable = Sortable.create(element, {
        handle: '.formation-order-handle',
        ghostClass: 'formation-row-ghost',
        animation: 150,
        onEnd({ item, oldIndex, newIndex }) {
          if (oldIndex == null || newIndex == null || oldIndex === newIndex) return;
          // React owns the list. Restore the DOM before committing the card update.
          const siblings = Array.from(element.children).filter(child => child !== item);
          element.insertBefore(item, siblings[oldIndex] ?? null);
          action.current(oldIndex, newIndex);
        },
      });
      cleanup = () => sortable.destroy();
    }).catch(() => { /* Keyboard reordering is available without the drag module. */ });
    return () => {
      disposed = true;
      cleanup?.();
    };
  }, [enabled]);
  return list;
}

export function FormationOrderHandle({ index, length, reorder }: {
  index: number;
  length: number;
  reorder: Reorder;
}) {
  const number = String(index + 1).padStart(length >= 10 ? String(length).length : 1, '0');
  return <button type="button" className="formation-order-handle"
    aria-label={`调整顺序，当前第 ${number} 项`} title="拖动或用上下方向键调整顺序"
    onKeyDown={event => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      event.preventDefault();
      reorder(index, index + (event.key === 'ArrowUp' ? -1 : 1));
    }}>{number}</button>;
}

export function moveFormationEntry<T>(entries: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= entries.length || to >= entries.length) return entries;
  const reordered = [...entries];
  const [item] = reordered.splice(from, 1);
  reordered.splice(to, 0, item);
  return reordered;
}
