import React, { useEffect, useState, type FormEvent } from 'react'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import {
  countRange, generatePasswords, historyKey, historyLimit, lengthRange,
  passwordAlphabet, readPasswordHistory, type HistoryEntry, type PasswordOptions,
} from './passwords'
import styles from './passwordGenerator.module.css'

const initialOptions: PasswordOptions = {
  useLower: true, useUpper: true, useNumbers: true, useSpecial: true,
  specialChars: '!@#$%', excludeEnabled: false, excludeChars: 'iIl1oO0',
}

const characterOptions = [
  ['useLower', 'a-z'], ['useUpper', 'A-Z'], ['useNumbers', '0-9'], ['useSpecial', '特殊字符'],
] as const

interface Batch {
  passwords: string[]
  entropy: number
}

export function PasswordGeneratorScreen() {
  const [options, setOptions] = useState(initialOptions)
  const [length, setLength] = useState('16')
  const [count, setCount] = useState('1')
  const [record, setRecord] = useState(false)
  const [history, setHistory] = useState<HistoryEntry[]>([])
  const [historyOpen, setHistoryOpen] = useState(false)
  const [batch, setBatch] = useState<Batch | null>(null)
  const [feedback, setFeedback] = useState<{ text: string; error?: boolean } | null>(null)

  useEffect(() => {
    if (!historyOpen) return
    const sync = () => {
      try { setHistory(readPasswordHistory(window.localStorage)) }
      catch { setHistory([]) }
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key === historyKey || event.key === null) sync()
    }
    sync()
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [historyOpen])

  function updateOption<Key extends keyof PasswordOptions>(key: Key, value: PasswordOptions[Key]) {
    setOptions(previous => ({ ...previous, [key]: value }))
  }

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    try {
      const alphabet = passwordAlphabet(options)
      const passwords = generatePasswords(alphabet, Number(length), Number(count))
      setBatch({ passwords, entropy: Number(length) * Math.log2(alphabet.length) })
      if (record) {
        try {
          const storage = window.localStorage
          const date = new Date().toLocaleString()
          const next = [...passwords.map(password => ({ password, date })), ...readPasswordHistory(storage)].slice(0, historyLimit)
          storage.setItem(historyKey, JSON.stringify(next))
          setHistory(next)
        } catch {
          setFeedback({ text: '密码已生成，保存本机历史失败。', error: true })
        }
      }
    } catch (error) {
      setFeedback({ text: error instanceof RangeError ? error.message : '生成失败，请重试。', error: true })
    }
  }

  async function copy(password: string) {
    try {
      await copyTextToClipboard(password)
      setFeedback({ text: '复制成功。' })
    } catch {
      setFeedback({ text: '复制失败，请手动复制。', error: true })
    }
  }

  function clearHistory() {
    try {
      window.localStorage.removeItem(historyKey)
      setHistory([])
      setFeedback({ text: '历史记录已清空。' })
    } catch {
      setFeedback({ text: '清空本机历史失败。', error: true })
    }
  }

  return <section className={styles.panel} aria-labelledby="password-generator-title">
    <h1 id="password-generator-title">随机密码生成</h1>
    <form onSubmit={generate}>
      <fieldset>
        <legend>所用字符</legend>
        <div className={styles.controls}>
          {characterOptions.map(([key, label]) => <label key={key}>
            <input type="checkbox" checked={options[key]} onChange={event => updateOption(key, event.target.checked)} />
            {label}
          </label>)}
          <input aria-label="自定义特殊字符" type="text" disabled={!options.useSpecial}
            value={options.specialChars} onChange={event => updateOption('specialChars', event.target.value)} />
        </div>
      </fieldset>
      <fieldset>
        <legend>排除字符</legend>
        <div className={styles.controls}>
          <label>
            <input type="checkbox" checked={options.excludeEnabled} onChange={event => updateOption('excludeEnabled', event.target.checked)} />
            启用
          </label>
          <input aria-label="要排除的字符" type="text" disabled={!options.excludeEnabled}
            value={options.excludeChars} onChange={event => updateOption('excludeChars', event.target.value)} />
        </div>
      </fieldset>
      <fieldset>
        <legend>密码设置</legend>
        <div className={styles.controls}>
          <label>长度 <input type="number" {...lengthRange} required value={length} onChange={event => setLength(event.target.value)} /> 位</label>
          <label>数量 <input type="number" {...countRange} required value={count} onChange={event => setCount(event.target.value)} /> 个</label>
        </div>
      </fieldset>
      <div className={styles.controls}>
        <button type="submit" className={styles.primary}>生成密码</button>
        <label><input type="checkbox" checked={record} onChange={event => setRecord(event.target.checked)} />记录到本机历史</label>
      </div>
    </form>
    {feedback && <p className={feedback.error ? styles.error : styles.status} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
    {batch && <section aria-label="生成结果" className={styles.results}>
      <p className={styles.entropy}>每个密码的随机强度约 {Math.floor(batch.entropy)} 比特</p>
      {batch.passwords.map((password, index) => <div className={styles.passwordRow} key={index}>
        <input aria-label={`密码 ${index + 1}`} readOnly value={password} />
        <button type="button" aria-label={`复制密码 ${index + 1}`} onClick={() => void copy(password)}>复制</button>
      </div>)}
    </section>}
    <details className={styles.history} onToggle={event => setHistoryOpen(event.currentTarget.open)}>
      <summary>本机历史</summary>
      {historyOpen && (history.length ? <>
        <div className={styles.historyHeader}>
          <span>最近保存的 {history.length} 条</span>
          <button type="button" onClick={clearHistory}>清空记录</button>
        </div>
        <ul className={styles.historyList}>
          {history.map(({ password, date }, index) => <li key={index}>
            <div className={styles.passwordRow}>
              <input aria-label={`历史密码 ${index + 1}`} readOnly value={password} />
              <button type="button" aria-label={`复制历史密码 ${index + 1}`} onClick={() => void copy(password)}>复制</button>
            </div>
            <small>{date}</small>
          </li>)}
          <li className={styles.scrollSpace} aria-hidden="true" />
        </ul>
      </> : <p>暂无本机历史。</p>)}
    </details>
  </section>
}
