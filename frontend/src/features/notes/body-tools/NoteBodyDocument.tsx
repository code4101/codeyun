import React, { useLayoutEffect, useRef } from 'react'
import type { RichTextDocument } from '@/components/rich-text/document'
import { mountRichTextDocumentReader, type RichTextReaderActions } from '@/features/reader/mountRichTextDocumentReader'

export function NoteBodyDocument({ document, onLinkActivate }: {
  document: RichTextDocument
  onLinkActivate?: RichTextReaderActions['linkActivate']
}) {
  const host = useRef<HTMLDivElement>(null)
  const reader = useRef<ReturnType<typeof mountRichTextDocumentReader> | undefined>(undefined)
  const onLink = useRef(onLinkActivate)

  useLayoutEffect(() => {
    if (!host.current) return
    const instance = mountRichTextDocumentReader(host.current, {
      linkActivate: payload => onLink.current?.(payload),
      annotationCreate: () => {},
      annotationActivate: () => {},
      annotationDelete: () => {},
      contentChange: () => {},
    })
    reader.current = instance
    return () => {
      reader.current = undefined
      instance.dispose()
    }
  }, [])
  useLayoutEffect(() => {
    onLink.current = onLinkActivate
    reader.current?.update({ document })
  }, [document, onLinkActivate])

  return <div ref={host} className="rich-text-reader-shell" />
}
