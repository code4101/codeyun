import React from 'react'
import styles from './forbiddenScreen.module.css'

interface Props {
  isAuthenticated: boolean
  goBack: () => void
  goToAccountEntry: () => void
}

export default function ForbiddenScreen({ isAuthenticated, goBack, goToAccountEntry }: Props) {
  return (
    <main className={styles.page}>
      <section className={styles.card} aria-labelledby="access-denied-title">
        <div className={styles.code}>403</div>
        <h1 id="access-denied-title">当前账号无权访问该功能</h1>
        <p>请登录带有对应功能权限的账号使用。</p>
        <div className={styles.actions}>
          <button type="button" className={styles.primary} onClick={goBack}>返回上一页</button>
          <button type="button" onClick={goToAccountEntry}>{isAuthenticated ? '回到首页' : '前往登录'}</button>
        </div>
      </section>
    </main>
  )
}
