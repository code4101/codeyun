import React, { useEffect, useRef, useState, useSyncExternalStore, type PointerEvent } from 'react'
import { isAxiosError } from 'axios'
import api from '@/api'
import type { ReactRouteServices } from '@/router/reactRoute'
import { createUuid } from '@/utils/randomId'
import './sharedGame.css'

type GameStatus = { view: boolean; control: boolean; busy: boolean; message: string }
type Point = { x: number; y: number; width: number; height: number }
const endpoint = '/fanxiu/shared-game'
const idleStatus = { view: false, control: false, busy: false, message: '正在连接游戏' }

function messageFor(error: unknown, fallback: string) {
  const detail = isAxiosError<{ detail?: unknown }>(error) ? error.response?.data?.detail : null
  return typeof detail === 'string' && detail ? detail : fallback
}

function imagePoint(event: PointerEvent<HTMLImageElement>): Point | null {
  const img = event.currentTarget
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height || !img.naturalWidth || !img.naturalHeight) return null
  const clamp = (value: number) => Math.min(.999999, Math.max(0, value))
  return { x: clamp((event.clientX - rect.left) / rect.width), y: clamp((event.clientY - rect.top) / rect.height),
    width: img.naturalWidth, height: img.naturalHeight }
}

export default function SharedGameRoute({ account }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <SharedGame key={generation} account={account} generation={generation} />
}

function SharedGame({ account, generation }: Pick<ReactRouteServices, 'account'> & { generation: number }) {
  const [status, setStatus] = useState<GameStatus>(idleStatus)
  const [message, setMessage] = useState(idleStatus.message)
  const [src, setSrc] = useState('')
  const [interactive, setInteractive] = useState(false)
  const latest = useRef<GameStatus>(idleStatus)
  const inputEnabled = useRef(false)
  const sending = useRef(false)
  const start = useRef<{ id: number; point: Point } | null>(null)
  const lifetime = useRef<AbortController | null>(null)

  function stopInput() {
    inputEnabled.current = false
    start.current = null
    setInteractive(false)
  }

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    let timer: number | undefined
    let displayed = ''
    const { signal } = controller
    const active = () => !signal.aborted && generation === account.getGeneration()
    function showFrame(url: string) {
      if (displayed) URL.revokeObjectURL(displayed)
      displayed = url
      setSrc(url)
    }
    async function refresh() {
      try {
        const { data } = await api.get<GameStatus>(`${endpoint}/status`, { signal })
        if (!active()) return
        latest.current = data
        setStatus(data)
        setMessage(data.message)
        if (!data.view || !data.control || data.busy) stopInput()
        if (!data.view) { showFrame(''); return }
        const frame = await api.get<Blob>(`${endpoint}/frame`, { responseType: 'blob', signal })
        if (active()) showFrame(URL.createObjectURL(frame.data))
      } catch (error) {
        if (!active()) return
        stopInput()
        const denied = isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0)
        if (denied) showFrame('')
        latest.current = denied ? idleStatus : { ...latest.current, control: false }
        setStatus(latest.current)
        setMessage(messageFor(error, '画面连接暂时中断，正在重试'))
      } finally {
        if (active()) timer = window.setTimeout(refresh, 1500)
      }
    }
    void refresh()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      if (displayed) URL.revokeObjectURL(displayed)
    }
  }, [account, generation])

  const hasControl = () => latest.current.control && latest.current.view && !latest.current.busy
    && lifetime.current && !lifetime.current.signal.aborted && account.getGeneration() === generation
  const canControl = () => inputEnabled.current && hasControl()

  function startInput(event: PointerEvent<HTMLImageElement>) {
    if (!event.isPrimary || event.button !== 0 || !canControl() || sending.current) return
    const point = imagePoint(event)
    if (!point) return
    start.current = { id: event.pointerId, point }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  async function finishInput(event: PointerEvent<HTMLImageElement>) {
    const gesture = start.current
    if (!gesture || gesture.id !== event.pointerId) return
    start.current = null
    if (sending.current || !canControl()) return
    const from = gesture.point
    const to = imagePoint(event)
    if (!to || to.width !== from.width || to.height !== from.height) return

    const drag = Math.hypot((to.x - from.x) * from.width, (to.y - from.y) * from.height) > 12
      const payload = { ...from, request_id: createUuid(), ...(drag ? { end_x: to.x, end_y: to.y } : {}) }
    const signal = lifetime.current?.signal
    const active = () => !signal?.aborted && account.getGeneration() === generation
    sending.current = true
    try {
      await api.post(`${endpoint}/input`, payload, { timeout: 0, signal })
      if (active()) setMessage('操作已执行')
    } catch (error) {
      if (!active()) return
      if (isAxiosError(error) && [401, 403, 409].includes(error.response?.status ?? 0)) stopInput()
      setMessage(messageFor(error, '操作结果不明，请查看画面，勿重复点击'))
    } finally {
      sending.current = false
    }
  }

  return <section className="shared-game" aria-labelledby="shared-game-title">
    <header>
      <h2 id="shared-game-title">凡修游戏共享</h2>
      <p role="status">{message}</p>
      {status.control && <label>
        <input type="checkbox" checked={interactive} disabled={status.busy || !status.view || !src}
          onChange={event => {
            if (!event.target.checked || !hasControl()) { stopInput(); return }
            inputEnabled.current = true
            setInteractive(true)
          }} /> 手动操作（点击、拖拽）
      </label>}
      {status.busy && <p className="shared-game-hint">自动任务正在运行，当前可观看。</p>}
    </header>
    {src ? <div className="shared-game-screen">
      <img src={src} alt="当前游戏画面" draggable={false} onPointerDown={startInput} onPointerUp={finishInput}
        onPointerCancel={() => { start.current = null }} onLostPointerCapture={() => { start.current = null }} />
    </div> : <p>登录后，请在微信群报 CodeYun 用户名，由群主授权加入白名单。</p>}
  </section>
}
