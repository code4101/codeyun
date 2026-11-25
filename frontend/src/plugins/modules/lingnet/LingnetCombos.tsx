import React from 'react'
import type { LingnetHostApi } from './lingnetHostApi'
import { useLingnetCombos } from './useLingnetCombos'
import { ComboFeedback } from './LingnetComboDialog'
import { LingnetComboApps } from './LingnetComboApps'
import { LingnetComboMatrix } from './LingnetComboMatrix'
import { LingnetComboSupply } from './LingnetComboSupply'
import { ComboScroll } from './ComboScroll'
import './lingnetCombos.css'

export default function LingnetCombos({ api, signal, active }: { api: LingnetHostApi; signal: AbortSignal; active: boolean }) {
  const state = useLingnetCombos(api, signal)
  const { view, loading, error, notice, retry } = state
  const props = { ...state, api, signal, active }
  return <section className="lingnet-combos" aria-label="AI 搭配" aria-busy={state.pending || undefined}>
    <ComboScroll className="combo-page-scroll">
    {!view && loading && <p role="status">正在读取搭配…</p>}
    <div className="combo-page-feedback">
      {error && <p role="alert">{error} <button type="button" disabled={state.pending} onClick={retry}>重试</button></p>}
      {notice && <p role="status">{notice}</p>}
    </div>
    {view && <ComboFeedback.Provider value={{ error, notice }}>
      {view.errors.map((issue, index) => <p key={index} role="alert">{issue}</p>)}
      <LingnetComboApps {...props} view={view} />
      <LingnetComboMatrix {...props} view={view} />
      <LingnetComboSupply {...props} view={view} />
    </ComboFeedback.Provider>}
    </ComboScroll>
  </section>
}
