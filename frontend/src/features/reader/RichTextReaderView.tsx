import React, { useLayoutEffect, useRef } from 'react'
import { mountRichTextDocumentReader, type RichTextReaderActions, type RichTextReaderProps } from './mountRichTextDocumentReader'

export function RichTextReaderView({ actions, ...input }: RichTextReaderProps & { actions?: Partial<RichTextReaderActions> }) {
  const host = useRef<HTMLDivElement>(null)
  const reader = useRef<ReturnType<typeof mountRichTextDocumentReader> | undefined>(undefined)
  const latest = useRef(actions)
  latest.current = actions
  useLayoutEffect(() => {
    const instance = mountRichTextDocumentReader(host.current!, {
      linkActivate: value => latest.current?.linkActivate?.(value),
      annotationCreate: value => latest.current?.annotationCreate?.(value),
      annotationActivate: value => latest.current?.annotationActivate?.(value),
      annotationDelete: value => latest.current?.annotationDelete?.(value),
      contentChange: value => latest.current?.contentChange?.(value),
    })
    reader.current = instance
    return () => { reader.current = undefined; instance.dispose() }
  }, [])
  useLayoutEffect(() => { reader.current?.update(input) })
  return <div ref={host} className="rich-text-reader-shell" />
}
