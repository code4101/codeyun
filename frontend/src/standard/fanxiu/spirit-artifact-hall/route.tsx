import React, { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { getFanxiuSpiritArtifactHall, type FanxiuSpiritArtifactHallSnapshot } from '@/api/fanxiu/inventory'
import { syncFanxiuBusinessStorageBag } from '@/api/fanxiu/storageBag'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ArtifactOverview, SourceMatrix } from './ArtifactTables'
import { projectSpiritArtifactHall } from './spiritArtifactPresentation'
import styles from './spiritArtifactHall.module.css'

export default function SpiritArtifactHallRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const canSync = Boolean(user && (user.is_superuser || user.username === '凡修手游'))
  return <SpiritArtifactHall key={account.getGeneration()} canSync={canSync} />
}

function SpiritArtifactHall({ canSync }: { canSync: boolean }) {
  const [snapshot, setSnapshot] = useState<FanxiuSpiritArtifactHallSnapshot | null>(null)
  const [syncedBag, setSyncedBag] = useState<FanxiuSpiritArtifactHallSnapshot['storage_bag_items']>()
  const { run, busy, error, notice } = useCatalogAction()
  const view = useMemo(() => projectSpiritArtifactHall(snapshot, syncedBag), [snapshot, syncedBag])
  const complete = Boolean(snapshot?.runtime_complete)
  const source = snapshot?.runtime_source
  const equipped = snapshot?.runtime_equipped_count ?? 0
  const timestamp = Number(snapshot?.runtime_updated_at ?? 0)

  const readSnapshot = useCallback(async (signal: AbortSignal) => {
    const response = await getFanxiuSpiritArtifactHall(signal)
    if (!signal.aborted) {
      setSnapshot(response)
      setSyncedBag(undefined)
    }
  }, [])

  useEffect(() => { void run(readSnapshot) }, [run, readSnapshot])

  useEffect(() => {
    if (!complete) return
    // 定时刷新只读取持久化快照。同步储物袋须由用户显式触发。
    const timer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return
      void run(async signal => {
        try {
          await readSnapshot(signal)
        } catch {
          // 后台读取失败保留当前快照。
        }
      })
    }, 10000)
    return () => window.clearInterval(timer)
  }, [complete, run, readSnapshot])

  function syncStorageBag() {
    if (!canSync) return
    void run(async signal => {
      const result = await syncFanxiuBusinessStorageBag(signal)
      if (!result.ok) throw new Error(result.reason || '同步储物袋失败')
      signal.throwIfAborted()
      const response = await getFanxiuSpiritArtifactHall(signal)
      if (!signal.aborted) setSyncedBag(response.storage_bag_items ?? [])
      return '储物袋数量与自选奖励已同步'
    })
  }

  return <div className={styles.page} aria-busy={busy}>
    <h1 className={styles.title}>道具仓库 · {view.artifacts.length} 灵器</h1>
    <div className={styles.toolbar}>
      {complete ? <>
        <button type="button" disabled={busy} onClick={() => { void run(readSnapshot) }}>刷新数据库快照</button>
        <span className={styles.runtimeTag} title={source}>
          {source === 'lua_main_state_server_sync' ? '服务器装配引用' : '游戏运行态主槽'} · {equipped}/{view.artifacts.length * 6}
        </span>
        {timestamp > 0 && <span className={styles.runtimeTime}>
          快照：{new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false })}
        </span>}
        <span className={styles.runtimeTime}>刷新仅读取已保存快照，实时进度以游戏同步结果为准</span>
      </> : <span className={styles.waitingTag}>
        {snapshot?.runtime_error ? '运行态不可用，显示已保存数据' : '等待游戏运行态'}
      </span>}
      {!snapshot && busy && <span className={styles.runtimeTime} role="status">正在读取灵器数据…</span>}
      {notice && <span className={styles.runtimeTime} role="status">{notice}</span>}
    </div>
    {error && <p className={styles.alert} role="alert">{error}
      {!snapshot && <button type="button" disabled={busy} onClick={() => { void run(readSnapshot) }}>重试读取</button>}
    </p>}

    <section className={styles.panel} aria-labelledby="spirit-artifact-market">
      <header className={styles.panelHeading}>
        <h2 id="spirit-artifact-market">仙市 / 珍宝阁</h2>
        <span>灵器铸形元魄：{view.currency}</span>
        {view.marketAvailable && <span>{view.costDescription}</span>}
      </header>
      {view.marketAvailable
        ? <SourceMatrix label="珍宝阁灵器" rows={view.marketRows} />
        : <p className={styles.empty}>暂无珍宝阁灵器清单</p>}
    </section>

    <section className={styles.panel} aria-labelledby="spirit-artifact-bag">
      <header className={styles.panelHeading}>
        <h2 id="spirit-artifact-bag">储物袋</h2>
        <button type="button" disabled={!canSync || busy} onClick={syncStorageBag}
          title={canSync ? undefined : '凡修手游账号或管理员可同步储物袋'}>同步储物袋</button>
      </header>
      {view.bag.length ? <div className={styles.bagList}>
        {view.bag.map(group => <div key={group.title} className={styles.bagGroup}>
          <div className={styles.bagHeading}>
            <h3>{group.order} {group.title}</h3>
            {!group.isRealmGroup && <span>数量：{group.quantity}</span>}
          </div>
          <SourceMatrix label={group.title} rows={group.rows} showQuantity={group.isRealmGroup} />
        </div>)}
      </div> : <p className={styles.empty}>暂无储物袋自选箱</p>}
    </section>

    <section className={styles.panel} aria-labelledby="spirit-artifact-overview">
      <header className={styles.panelHeading}><h2 id="spirit-artifact-overview">灵器总览</h2></header>
      <ArtifactOverview artifacts={view.artifacts} />
    </section>
  </div>
}
