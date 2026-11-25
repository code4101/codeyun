import React, { useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DeferredNoteView } from '../../notes/center/DeferredNoteView'
import styles from './chatData.module.css'

const loadCalendar = () => import('./ChatCalendarView')

export default function ChatDataRoute(services: ReactRouteServices) {
  const { account } = services
  // The old route may remain mounted while the login bundle loads.
  const [generation] = useState(account.getGeneration)
  const current = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <section className={styles.page} aria-labelledby="chat-data-title">
    <header className={styles.header}>
      <h2 id="chat-data-title">聊天数据</h2>
      <span>微信 / TIM 等聊天归档生成的日总结节点</span>
    </header>
    <div className={styles.calendarHost}>
      {current === generation && <DeferredNoteView load={loadCalendar}
        label="聊天日历" viewProps={services} stateClassName={styles.notice} />}
    </div>
  </section>
}
