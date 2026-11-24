import React from 'react'
import styles from './homeScreen.module.css'

export default function HomeScreen({ openContact }: { openContact: () => void }) {
  return (
    <section className={styles.page} aria-labelledby="home-title">
      <div>
        <h1 id="home-title">CodeYun</h1>
        <p className={styles.subtitle}>code4101的百宝箱云平台</p>
        <div className={styles.links}>
          <a href="https://github.com/code4101/codeyun" target="_blank" rel="noopener noreferrer">GitHub</a>
          <button type="button" onClick={openContact}>联系作者</button>
        </div>
        <p className={styles.notice}>免责声明：本站为个人实验项目，不对数据隐私及备份安全负责。请勿存储敏感信息，并定期自行备份。</p>
      </div>
    </section>
  )
}
