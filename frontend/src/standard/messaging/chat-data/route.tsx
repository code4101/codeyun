import React, { useEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import styles from './chatData.module.css'

export default function ChatDataRoute({ account, navigation, route }: ReactRouteServices) {
  // An admitted route can remain mounted while the login page is loading.
  const [generation] = useState(account.getGeneration)
  const host = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading')

  useEffect(() => {
    const element = host.current
    if (!element || account.getGeneration() !== generation) return
    const controller = new AbortController()
    const { signal } = controller
    let unmount: (() => void) | undefined
    const dispose = () => {
      controller.abort()
      unmount?.()
      unmount = undefined
    }
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() !== generation) {
        dispose()
        setState('loading')
      }
    })
    setState('loading')
    void import('./mountChatCalendar').then(async ({ mountChatCalendar }) => {
      signal.throwIfAborted()
      unmount = await mountChatCalendar(element, account, navigation, route.fullPath, signal)
      if (signal.aborted) dispose()
      else setState('ready')
    }).catch(error => {
      if (signal.aborted) return
      console.error('Could not load the chat calendar', error)
      setState('failed')
    })
    return () => {
      unsubscribe()
      dispose()
    }
  }, [account, generation, navigation, route.fullPath])

  return <section className={styles.page} aria-labelledby="chat-data-title">
    <header className={styles.header}>
      <h2 id="chat-data-title">聊天数据</h2>
      <span>微信 / TIM 等聊天归档生成的日总结节点</span>
    </header>
    {state === 'loading' && <p className={styles.notice} role="status">正在加载聊天日历…</p>}
    {state === 'failed' && <p className={styles.notice} role="alert">
      聊天日历加载失败 <button type="button" onClick={() => window.location.reload()}>重新加载</button>
    </p>}
    <div className={styles.calendarHost} ref={host} hidden={state === 'failed'} />
  </section>
}
