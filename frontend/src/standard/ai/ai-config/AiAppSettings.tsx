import React, { useEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { createAiAppState, type AiAppRuntimeConfig } from '@/features/ai/aiAppState'
import { createAiProviderState } from '@/features/ai/aiProviderState'
import { useControlledSortable } from '@/utils/useControlledSortable'
import { createWorkspaceState } from '@/utils/workspaceState'
import { buildAppTree, loadAppTreeOrder, saveAppTreeOrder, type AppDefinitionGroup } from './appTree'
import AiAppChoice from './AiAppChoice'
import './aiAppSettings.css'

const diaryTasks = [
  { id: 'summary', label: '日记总结模型' },
  { id: 'taxonomy', label: '笔记分类模型' },
  { id: 'month-title', label: '月份标题模型' },
  { id: 'year-title', label: '年度标题模型' },
]
const followsAccountModel = (providerId: string) => ['codex', 'codex-cli', 'custom-codex-cli'].includes(providerId)

function moveOrder(ids: string[], from: number, to: number) {
  const result = [...ids]
  const [id] = result.splice(from, 1)
  if (id !== undefined) result.splice(to, 0, id)
  return result
}

function configError(error: unknown) {
  const response = error as { response?: { data?: { detail?: unknown } }; message?: unknown }
  const detail = response?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  return typeof response?.message === 'string' ? response.message : '请求失败'
}

function useAppSettings(account: AccountSession) {
  const authenticated = Boolean(useSyncExternalStore(account.subscribe, account.getSnapshot).token)
  const [stores, setStores] = useState<{
    apps: ReturnType<typeof createAiAppState>
    providers: ReturnType<typeof createAiProviderState>
  } | null>(null)
  const [loadError, setLoadError] = useState('')
  const [retry, requestRetry] = useReducer(value => value + 1, 0)
  const [, render] = useReducer(value => value + 1, 0)

  useEffect(() => {
    const workspace = createWorkspaceState()
    const apps = createAiAppState(workspace)
    const providers = createAiProviderState(workspace)
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const stopAccount = account.subscribe(() => {
      if (account.getGeneration() !== generation) lifetime.abort()
    })
    workspace.watch([
      () => apps.definitions, () => apps.appConfigs, () => apps.loadedForAuthState,
      () => providers.providers, () => providers.providerConfigs,
    ], () => render())
    setStores({ apps, providers })
    setLoadError('')
    void (async () => {
      try {
        await providers.loadProviders(authenticated, lifetime.signal)
        await apps.loadAppConfigs(authenticated, lifetime.signal)
      } catch (error) {
        if (!lifetime.signal.aborted) setLoadError(configError(error))
      }
    })()
    return () => {
      lifetime.abort()
      stopAccount()
      workspace.dispose()
    }
  }, [account, authenticated, retry])
  return { stores, loadError, requestRetry }
}

export default function AiAppSettings({ account }: { account: AccountSession }) {
  const { stores, loadError, requestRetry } = useAppSettings(account)
  if (!stores) return <p role="status">正在加载配置…</p>
  return <AppEditor account={account} {...stores} loadError={loadError} retry={requestRetry} />
}

function AppEditor({ account, apps, providers, loadError, retry }: {
  account: AccountSession
  apps: ReturnType<typeof createAiAppState>
  providers: ReturnType<typeof createAiProviderState>
  loadError: string
  retry: () => void
}) {
  const [order, setOrder] = useState(loadAppTreeOrder)
  const [selected, setSelected] = useState('note-taxonomy')
  const [expanded, setExpanded] = useState<Set<string> | undefined>()
  const [saveError, setSaveError] = useState('')
  const saveRevision = useRef(0)
  const tree = useRef<HTMLDivElement>(null)
  const groups = useMemo(() => buildAppTree(apps.definitions, order), [apps.definitions, order])
  const appId = apps.getDefinition(selected) ? selected : groups[0]?.children[0]?.id || 'note-taxonomy'
  useEffect(() => {
    const groupIds = groups.map(group => group.key)
    setExpanded(previous => new Set(previous?.size ? groupIds.filter(id => previous.has(id)) : groupIds))
    setSelected(previous => apps.getDefinition(previous) ? previous : groups[0]?.children[0]?.id || 'note-taxonomy')
  }, [apps, groups])
  const definition = apps.getDefinition(appId)
  const config = apps.getAppConfig(appId)
  const providerFor = (item: AiAppRuntimeConfig) => item.provider.trim() || providers.defaultProviderId || providers.providers[0]?.id || ''
  const providerId = providerFor(config)
  const modelOptions = providers.getEffectiveModels(providerId).map(name => ({ value: name, label: name }))
  const hasConnection = Boolean(providerId) && providers.hasEffectiveConnection(providerId)
  const accountModel = followsAccountModel(providerId)
  const ready = accountModel || (hasConnection && Boolean(config.model.trim() || modelOptions[0]))
  const statusReady = accountModel || (hasConnection && Boolean(config.model.trim() || providers.getEffectiveModel(providerId)))
  const status = config.enabled ? (statusReady ? '已就绪' : '待配置') : '已停用'
  const disabled = !definition || apps.loadedForAuthState === null

  function changeOrder(next: typeof order) {
    setOrder(next)
    saveAppTreeOrder(next)
  }
  function reorderGroups(from: number, to: number) {
    changeOrder({ ...order, groups: moveOrder(groups.map(group => group.key), from, to) })
  }
  useControlledSortable(tree, groups.length > 1, '.app-tree-group', reorderGroups,
    'app-tree-ghost', '.app-group-order-handle')

  function summary(id: string) {
    const item = apps.getAppConfig(id)
    const sourceId = providerFor(item)
    const source = providers.getProviderById(sourceId)
    const model = item.model.trim() || providers.getEffectiveModel(sourceId)
    if (!source) return model || '未绑定来源'
    return `${source.label} / ${model || (followsAccountModel(sourceId) ? '跟随账号默认模型' : '未选模型')}`
  }
  function update(patch: Partial<AiAppRuntimeConfig>) {
    if (disabled) return
    const generation = account.getGeneration()
    const revision = ++saveRevision.current
    setSaveError('')
    const isCurrent = () => account.getGeneration() === generation
    void apps.updateAppConfig(appId, patch, isCurrent).catch(error => {
      if (isCurrent() && revision === saveRevision.current) setSaveError(configError(error))
    })
  }

  return <div className="ai-app-settings">
    <div className="workspace-grid">
      <aside className="provider-panel">
        <section className="panel-card">
          <div className="app-tree" ref={tree}>
            {groups.map((group, index) => <AppGroup key={group.key} group={group}
              index={index} total={groups.length} reorderGroups={reorderGroups}
              expanded={expanded?.has(group.key) ?? true}
              toggle={() => {
                const next = new Set(expanded ?? groups.map(item => item.key))
                if (next.has(group.key)) next.delete(group.key)
                else next.add(group.key)
                setExpanded(next)
              }}
              selected={appId} select={setSelected} summary={summary}
              reorderItems={(from, to) => changeOrder({ ...order,
                items: { ...order.items, [group.key]: moveOrder(group.children.map(item => item.id), from, to) },
              })} />)}
          </div>
        </section>
      </aside>
      <section className="editor-panel">
        <section className="panel-card">
          <header className="panel-header">
            <div><p className="panel-kicker">应用设置</p><h2>{definition?.label || '应用配置'}</h2></div>
            <div className="panel-header-actions">
              <span className="app-status" data-state={status}>{status}</span>
              <span className="app-status app-status-local">本地设置</span>
            </div>
          </header>
          <AiAppChoice label="AI来源" value={providerId} placeholder="选择一个已配置来源" disabled={disabled}
            options={providers.providers.map(source => ({ value: source.id, label: source.label }))}
            onChange={provider => update({ provider, model: config.provider.trim() === provider ? config.model : '' })} />
          <div className="app-model-row">
            <AiAppChoice key={providerId} label="模型" value={config.model} options={modelOptions} disabled={disabled}
              custom placeholder="留空则跟随来源首选模型" onChange={model => update({ model })} />
            <button type="button" disabled={disabled} onClick={() => update({ model: '' })}>跟随首选</button>
          </div>
          {appId === 'codex-diary' && diaryTasks.map(task => <AiAppChoice key={`${appId}:${providerId}:${task.id}`}
            label={task.label} value={config.task_models?.[task.id] || ''} options={modelOptions}
            disabled={disabled} custom placeholder="跟随上方默认模型"
            onChange={model => update({ task_models: { ...apps.getAppConfig(appId).task_models, [task.id]: model } })} />)}
          {definition?.description.trim() && <div className="status-alert">{definition.description.trim()}</div>}
          {!ready && <div className="status-alert app-warning">请先为这个应用绑定一个已可用的来源和模型。</div>}
          {loadError && <div className="status-alert app-warning" role="alert">{loadError} <button type="button" onClick={retry}>重试</button></div>}
          {saveError && <div className="status-alert app-warning" role="alert">保存配置失败：{saveError}</div>}
        </section>
      </section>
    </div>
  </div>
}

function OrderHandle({ index, total, kind, move }: {
  index: number
  total: number
  kind: 'group' | 'item'
  move: (from: number, to: number) => void
}) {
  const title = kind === 'group' ? '拖拽调整分组顺序' : '拖拽调整业务顺序'
  return <button type="button" className={`sortable-order-handle size-xs app-${kind}-order-handle`}
    title={title} aria-label={title} onKeyDown={event => {
      if (!event.altKey || !['ArrowUp', 'ArrowDown'].includes(event.key)) return
      event.preventDefault()
      const next = index + (event.key === 'ArrowUp' ? -1 : 1)
      if (next >= 0 && next < total) move(index, next)
    }}>{String(index + 1).padStart(total >= 10 ? String(total).length : 1, '0')}</button>
}

function AppGroup({ group, index, total, reorderGroups, expanded, toggle, selected, select, summary, reorderItems }: {
  group: AppDefinitionGroup
  index: number
  total: number
  reorderGroups: (from: number, to: number) => void
  expanded: boolean
  toggle: () => void
  selected: string
  select: (id: string) => void
  summary: (id: string) => string
  reorderItems: (from: number, to: number) => void
}) {
  const list = useRef<HTMLDivElement>(null)
  useControlledSortable(list, expanded && group.children.length > 1, '.app-tree-item', reorderItems,
    'app-tree-ghost', '.app-item-order-handle')
  return <div className="app-tree-group">
    <div className="app-tree-group-header">
      <OrderHandle index={index} total={total} kind="group" move={reorderGroups} />
      <button type="button" className="app-tree-group-toggle" aria-expanded={expanded} onClick={toggle}>
        <span className={`app-tree-caret${expanded ? ' expanded' : ''}`} aria-hidden="true">›</span>
        <span className="app-tree-group-label">{group.label}</span>
        <span className="app-tree-count">{group.children.length}</span>
      </button>
    </div>
    {expanded && <div className="provider-list app-list" ref={list}>
      {group.children.map((item, position) => <div key={item.id} className={`provider-item app-tree-item${selected === item.id ? ' active' : ''}`}>
        <OrderHandle index={position} total={group.children.length} kind="item" move={reorderItems} />
        <button type="button" className="app-tree-item-button" aria-pressed={selected === item.id} onClick={() => select(item.id)}>
          <span className="provider-item-main">
            <span className="provider-item-label">{item.label}</span>
            <span className="provider-item-model">{summary(item.id)}</span>
          </span>
        </button>
      </div>)}
    </div>}
  </div>
}
