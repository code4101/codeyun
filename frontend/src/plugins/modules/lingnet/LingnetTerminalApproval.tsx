import React, { useLayoutEffect, useRef } from 'react'
import type { TerminalDigitKey } from '@lingnet/apiClient'
import type { TerminalChoice } from '@lingnet/chat/terminalChoice'
import './lingnetTerminalApproval.css'

export default function LingnetTerminalApproval({ screen, revision, choice, answer }: {
  screen: string
  revision: number
  choice: TerminalChoice | null
  answer(key: TerminalDigitKey): void
}) {
  const raw = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = raw.current
    if (element) element.scrollTop = element.scrollHeight
  }, [screen, revision, choice])

  if (!choice) return <div className="screen lingnet-terminal-screen" ref={raw}>
    <pre>{screen || '读取终端画面…'}</pre>
  </div>
  return <div className="choice lingnet-terminal-choice">
    {choice.question && <div className="choice-question">{choice.question}</div>}
    <div className="choice-options">
      {choice.options.map(({ key, label, selected }) =>
        <button type="button" key={key} className={selected ? 'choice-option selected' : 'choice-option'}
          onClick={() => answer(key)}>{label}</button>)}
    </div>
  </div>
}
