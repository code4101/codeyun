import type { DragEvent } from 'react'
import { useRef, useState } from 'react'
import { moveTo } from '@lingnet/combosPresentation'

export function useComboReorder() {
  const source = useRef<{ group: string; id: string } | null>(null)
  const [over, setOver] = useState('')
  function reset() { source.current = null; setOver('') }

  return (group: string, id: string, ids: string[], disabled: boolean, save: (next: string[]) => void) => ({
    draggable: !disabled && ids.length > 1,
    'data-drag-over': over === `${group}:${id}`,
    onDragStart(event: DragEvent) {
      event.stopPropagation()
      if (disabled || ids.length < 2) { event.preventDefault(); return }
      source.current = { group, id }
      event.dataTransfer.setData('text/plain', id)
      event.dataTransfer.effectAllowed = 'move'
    },
    onDragOver(event: DragEvent) {
      if (disabled || source.current?.group !== group || !ids.includes(source.current.id)) return
      event.preventDefault()
      event.stopPropagation()
      event.dataTransfer.dropEffect = 'move'
      setOver(`${group}:${id}`)
    },
    onDragEnd: reset,
    onDrop(event: DragEvent) {
      if (disabled || source.current?.group !== group) return
      event.preventDefault()
      event.stopPropagation()
      const next = moveTo(ids, source.current.id, id)
      reset()
      if (next) save(next)
    },
  })
}
