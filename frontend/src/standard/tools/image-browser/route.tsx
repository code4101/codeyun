import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { RouteLink } from '@/router/RouteLink'
import type { ReactRouteServices } from '@/router/reactRoute'
import { LocalGallery } from './LocalGallery'
import { restoreGalleryPreferences, saveGalleryPreferences } from './galleryPreferences'
import {
  collectLocalMedia, ensureWritePermission, getDirectoryPicker, revokeLocalMedia, type LocalMedia,
} from './localMedia'
import styles from './imageBrowser.module.css'

type Notice = { message: string; tone: 'info' | 'warning' | 'error' }

export default function ImageBrowser({ account, navigation }: ReactRouteServices) {
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [preferences, setPreferences] = useState(restoreGalleryPreferences)
  const [items, setItems] = useState<LocalMedia[]>([])
  const [source, setSource] = useState({ name: '未选择目录', revision: 0 })
  const [notice, setNotice] = useState<Notice | null>(null)
  const [loading, setLoading] = useState(false)
  const liveItems = useRef<LocalMedia[]>([])
  const lifetime = useRef<AbortController | null>(null)
  const picking = useRef(false)
  const pickerAvailable = Boolean(getDirectoryPicker())

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => {
      controller.abort()
      revokeLocalMedia(liveItems.current)
      liveItems.current = []
    }
  }, [])

  useEffect(() => { saveGalleryPreferences(preferences) }, [preferences])

  function replaceItems(next: LocalMedia[]) {
    liveItems.current = next
    setItems(next)
  }

  async function chooseDirectory() {
    const picker = getDirectoryPicker()
    const signal = lifetime.current?.signal
    if (!picker || !signal || picking.current) return
    picking.current = true
    setLoading(true)
    setNotice(null)
    try {
      const directory = await picker({ id: 'codeyun-image-browser', mode: 'readwrite', startIn: 'pictures' })
      signal.throwIfAborted()
      const granted = await ensureWritePermission(directory)
      signal.throwIfAborted()
      if (!granted) {
        setNotice({ message: '未授予目录读写权限，无法启用本地删除', tone: 'error' })
        return
      }

      const next = await collectLocalMedia(directory, signal)
      if (signal.aborted) {
        revokeLocalMedia(next)
        return
      }
      revokeLocalMedia(liveItems.current)
      replaceItems(next)
      setSource(previous => ({ name: directory.name, revision: previous.revision + 1 }))
      setNotice(next.length
        ? { message: `已加载 ${next.length} 个文件`, tone: 'info' }
        : { message: '所选目录里没有当前可识别的文件类型', tone: 'warning' })
    } catch (error) {
      if (!signal.aborted && !(error instanceof DOMException && ['AbortError', 'SecurityError'].includes(error.name))) {
        console.error('Failed to read directory', error)
        setNotice({ message: '读取目录失败，请检查浏览器权限或控制台日志', tone: 'error' })
      }
    } finally {
      picking.current = false
      if (!signal.aborted) setLoading(false)
    }
  }

  async function removeMedia(item: LocalMedia) {
    const signal = lifetime.current?.signal
    if (!signal || signal.aborted || !liveItems.current.some(media => media.url === item.url)) {
      return { error: '此文件已不在当前目录列表中' }
    }
    try {
      const granted = await ensureWritePermission(item.parentHandle)
      signal.throwIfAborted()
      if (!granted) return { error: '没有目录写权限，无法删除本地文件' }
      await item.parentHandle.removeEntry(item.fileHandle.name)
      if (signal.aborted) return { error: '浏览窗口已关闭' }
      revokeLocalMedia([item])
      replaceItems(liveItems.current.filter(media => media.url !== item.url))
      setNotice({ message: '本地文件已删除', tone: 'info' })
      return { error: '' }
    } catch (error) {
      if (!signal.aborted) console.error('Failed to delete local file', error)
      return { error: '删除本地文件失败，请检查目录权限或文件是否已被占用' }
    }
  }

  function updateMetadata(item: LocalMedia, width: number, height: number, duration: number | null) {
    const current = liveItems.current.find(media => media.url === item.url)
    if (!current) return
    const next = { ...current, width: width || null, height: height || null, duration }
    if (current.width === next.width && current.height === next.height && current.duration === duration) return
    replaceItems(liveItems.current.map(media => media === current ? next : media))
  }

  return <div className={styles.page}>
    <section className={styles.hero}>
      <div className={styles.heroCopy}>
        <span className={styles.eyebrow}>综合工具</span>
        <h1>本地文件浏览</h1>
        <p>选择本地目录后，可在浏览器预览其中的图片和视频。文件仅在本地读取。</p>
      </div>
      <div className={styles.actions}>
        {items.length > 0 && <button type="button" aria-expanded={preferences.showSidebar}
          onClick={() => setPreferences(current => ({ ...current, showSidebar: !current.showSidebar }))}>
          {preferences.showSidebar ? '收起侧栏' : '展开侧栏'}
        </button>}
        {token && <RouteLink className={styles.buttonLink} to="/cluster/files" navigation={navigation}>
          浏览设备文件
        </RouteLink>}
        <button type="button" className={styles.primary} disabled={!pickerAvailable || loading}
          onClick={() => void chooseDirectory()}>
          {loading ? '正在读取目录…' : items.length ? '更换文件目录' : '选择文件目录'}
        </button>
      </div>
    </section>
    <p className={`${styles.notice} ${!pickerAvailable ? styles.warning : ''}`}>
      {pickerAvailable ? '目录读写授权支持在当前页面删除本地文件。'
        : '当前环境不支持目录授权。请使用 Chromium 或 Edge，并通过 localhost 或 HTTPS 打开。'}
    </p>
    {notice && <p role={notice.tone === 'error' ? 'alert' : 'status'}
      className={`${styles.notice} ${styles[notice.tone]}`}>{notice.message}</p>}
    <LocalGallery items={items} sourceLabel={source.name} sourceRevision={source.revision} preferences={preferences}
      onPreferences={setPreferences} onDelete={removeMedia} onMetadata={updateMetadata} />
  </div>
}
