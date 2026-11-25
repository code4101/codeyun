import React, { useCallback, useEffect, useRef, useState } from 'react'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import { ColorValues } from './ColorValues'
import { ColorMix } from './ColorMix'
import { ColorPalette } from './ColorPalette'
import { ImageColors } from './ImageColors'
import { readColorWorkspace, saveColorWorkspace } from './colorWorkspace'
import './colorTools.css'

export default function ColorTools() {
  const [state, setState] = useState(readColorWorkspace)
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => saveColorWorkspace(state), [state])
  useEffect(() => () => clearTimeout(timer.current), [])

  const show = useCallback((text: string, error = false) => {
    clearTimeout(timer.current)
    setNotice({ text, error })
    timer.current = setTimeout(() => setNotice(null), 3500)
  }, [])
  const reportError = useCallback((text: string) => show(text, true), [show])
  const select = useCallback((hex: string) => setState(current => ({ ...current, currentHex: hex })), [])
  const copy = useCallback((text: string) => {
    void copyTextToClipboard(text).then(() => show('复制成功'), () => reportError('复制失败，请手动复制'))
  }, [show, reportError])

  return <main className="color-tools-page">
    <header className="page-hero"><div className="hero-copy"><h1>颜色色卡与算法实验台</h1></div></header>
    <ColorValues hex={state.currentHex} onChange={select} copy={copy} reportError={reportError} />
    <ColorMix currentHex={state.currentHex} fill={state.mixFillHex} entries={state.mixEntries} copy={copy}
      onFill={hex => setState(current => ({ ...current, mixFillHex: hex }))}
      onEntries={update => setState(current => ({ ...current, mixEntries: update(current.mixEntries) }))} />
    <ImageColors copy={copy} reportError={reportError} />
    <ColorPalette hex={state.currentHex} onSelect={select} copy={copy} />
    {notice && <output className="color-notice" role={notice.error ? 'alert' : 'status'}>{notice.text}</output>}
  </main>
}
