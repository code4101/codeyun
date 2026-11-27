import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { getFanxiuResourceIconUrl } from '@/api/fanxiu/catalogCommon'
import type { FanxiuMailRecord } from '@/api/fanxiu/mail'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { buildFanxiuResourceHref } from '../resourceRenderer'
import { MailClaimRules } from './MailClaimRules'
import * as mail from './mailPresentation'
import { NativeCatalogSearch, normalizeWikiSearch, wikiQueryValue } from './NativeCatalogSearch'
import { useMailRewardCards, useWikiMailSnapshot } from './useWikiMailSnapshot'
import { PAGE_CONFIG_STORAGE_KEY } from './wikiTabs'
import './mailCatalog.css'

type MailPage = { page: number; size: number }
type MailView = Record<mail.MailSubTab, MailPage>
type StatusSelection = Record<mail.MailSubTab, mail.MailStatusFilter[]>
type MailSort = { key: mail.MailSortKey; direction: 'asc' | 'desc' }
const keys = { records: mail.MAIL_RECORD_STATUS_FILTER_STORAGE_KEY, summary: mail.MAIL_SUMMARY_STATUS_FILTER_STORAGE_KEY }

function readPages(): MailView {
  let saved = {}
  try { saved = JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}') ?? {} } catch { /* Use the defaults. */ }
  const read = (page: unknown, size: unknown) => ({ page: Math.max(1, Math.floor(Number(page)) || 1),
    size: mail.MAIL_PAGE_SIZE_OPTIONS.includes(Number(size)) ? Number(size) : mail.DEFAULT_MAIL_PAGE_SIZE })
  const { mailPage, mailPageSize, mailSummaryPage, mailSummaryPageSize } = saved as Record<string, unknown>
  return { records: read(mailPage, mailPageSize), summary: read(mailSummaryPage, mailSummaryPageSize) }
}

function readStatuses(): StatusSelection {
  try {
    const legacy = localStorage.getItem(mail.MAIL_STATUS_FILTER_STORAGE_KEY)
    return { records: mail.normalizeMailStatusFilters(localStorage.getItem(keys.records) ?? legacy),
      summary: mail.normalizeMailStatusFilters(localStorage.getItem(keys.summary) ?? legacy) }
  } catch {
    return { records: mail.normalizeMailStatusFilters(null), summary: mail.normalizeMailStatusFilters(null) }
  }
}

function RewardIcon({ src, name }: { src: string; name: string }) {
  const [attempt, setAttempt] = useState({ url: src, failed: false, tries: 0 })
  useEffect(() => {
    if (!attempt.failed || attempt.tries >= 5) return
    const retry = window.setTimeout(() => {
      const url = new URL(src, window.location.href)
      url.searchParams.set('_retry', String(Date.now()))
      setAttempt({ url: url.toString(), failed: false, tries: attempt.tries + 1 })
    }, [300, 700, 1500, 3000, 5000][attempt.tries])
    return () => window.clearTimeout(retry)
  }, [src, attempt])
  return <img src={attempt.url} alt={name} loading="eager" decoding="async" hidden={attempt.failed}
    onError={() => setAttempt(value => ({ ...value, failed: true }))} />
}

function RewardList({ items, cards, average = false }: { items: mail.MailReward[]; cards: mail.RewardCards; average?: boolean }) {
  const list = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = list.current
    const container = element?.parentElement
    if (!element || !container) return
    const update = () => {
      const capacity = Math.max(1, Math.floor(container.getBoundingClientRect().width / 44))
      const rows = Math.max(1, Math.ceil(items.length / capacity))
      element.style.gridTemplateColumns = `repeat(${Math.min(capacity, Math.ceil(items.length / rows))}, 44px)`
    }
    const observer = new ResizeObserver(update)
    observer.observe(container)
    update()
    return () => observer.disconnect()
  }, [items.length])

  return <div className="mail-reward-list" ref={list}>{items.map((item, index) => {
    const id = String(item.item_id || '').trim()
    const card = cards[id]
    const name = mail.mailRewardName(item, cards)
    const icon = getFanxiuResourceIconUrl(card?.icon || item.icon || card?.small_icon || item.small_icon)
    const count = average ? mail.mailAverageRewardAmountText(item) : mail.mailRewardAmountText(item)
    const label = mail.mailRewardLabel(item, cards) + (average ? `，平均 ${count}` : '')
    const contents = <><span className="mail-reward-icon-frame">{icon
      ? <RewardIcon key={icon} src={icon} name={name} />
      : <span className="mail-reward-icon-missing">?</span>}</span>
      {count !== '' && <span className="mail-reward-count">{count}</span>}</>
    return <span className="mail-reward-slot-wrap" key={`${id}-${index}`}>{id
      ? <a className="mail-reward-slot" href={buildFanxiuResourceHref('item', id)} aria-label={label}>{contents}</a>
      : <span className="mail-reward-slot" aria-label={label}>{contents}</span>}</span>
  })}</div>
}

function MailBodyDialog({ row, close }: { row: FanxiuMailRecord; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const title = row.title || row.normalized_title || '邮件正文'
  return <dialog ref={dialog} className="mail-content-dialog" aria-label={title} onClose={close}
    onClick={event => { if (event.target === event.currentTarget) dialog.current?.close() }}>
    <header><strong>{title}</strong>
      <button type="button" aria-label="关闭邮件正文" onClick={() => dialog.current?.close()}>×</button></header>
    <pre className="mail-content-body">{mail.mailContentText(row)}</pre>
  </dialog>
}

function visiblePage<Row>(items: Row[], preference: MailPage) {
  const count = Math.max(1, Math.ceil(items.length / preference.size))
  const page = Math.min(preference.page, count)
  const start = (page - 1) * preference.size
  return { page, start, items: items.slice(start, start + preference.size) }
}

export default function MailCatalog({ account, route, navigation }: ReactRouteServices) {
  const routeQuery = wikiQueryValue(route.query.q)
  const [query, setQuery] = useState(routeQuery)
  const [tab, setTab] = useState<mail.MailSubTab>('records')
  const [pages, setPages] = useState(readPages)
  const [statuses, setStatuses] = useState(readStatuses)
  const [sort, setSort] = useState<MailSort>({ key: 'time', direction: 'desc' })
  const [body, setBody] = useState<FanxiuMailRecord | null>(null)
  const snapshot = useWikiMailSnapshot(account)
  const { cards, load } = useMailRewardCards(account)
  const matching = useMemo(() => {
    const tokens = normalizeWikiSearch(query).toLowerCase().split(/\s+/).filter(Boolean)
    if (!tokens.length) return snapshot.records
    return snapshot.records.filter(row => {
      const text = mail.mailSearchText(row, cards)
      return tokens.every(token => text.includes(token))
    })
  }, [snapshot.records, query, cards])
  const records = useMemo(() => {
    const rows = matching.filter(row => statuses.records.includes(mail.mailStatusKey(row)))
    const index = new Map(snapshot.records.map((row, position) => [row, position]))
    return rows.sort((left, right) => {
      const order = sort.key === 'time' ? mail.mailTimeValue(left) - mail.mailTimeValue(right)
        : sort.key === 'index' ? 0 : mail.mailSortText(left, sort.key).localeCompare(mail.mailSortText(right, sort.key), 'zh-Hans-CN')
      return (order || index.get(left)! - index.get(right)!) * (sort.direction === 'asc' ? 1 : -1)
    })
  }, [matching, sort, statuses.records, snapshot.records])
  const summaries = useMemo(() => mail.summarizeMail(matching.filter(row => statuses.summary.includes(mail.mailStatusKey(row))), cards),
    [matching, statuses.summary, cards])
  const visibleRecords = visiblePage(records, pages.records)
  const visibleSummaries = visiblePage(summaries, pages.summary)
  const visible = tab === 'records' ? visibleRecords : visibleSummaries
  const activeTotal = tab === 'records' ? records.length : summaries.length
  const counts = { locked: 0, seen: 0, processed: 0 }
  for (const row of snapshot.records) counts[mail.mailStatusKey(row)] += 1
  const rewards = tab === 'records' ? visibleRecords.items.flatMap(mail.mailRewardItems)
    : visibleSummaries.items.flatMap(row => row.averageRewards)
  const rewardIds = JSON.stringify(uniqueRewardIds(rewards))
  useEffect(() => { load(JSON.parse(rewardIds)) }, [load, rewardIds])

  const lastRouteQuery = useRef(routeQuery)
  useEffect(() => {
    if (routeQuery === lastRouteQuery.current) return
    lastRouteQuery.current = routeQuery
    setQuery(routeQuery)
    resetPages()
  }, [routeQuery])
  useEffect(() => {
    if (snapshot.permissionDenied) setBody(null)
  }, [snapshot.permissionDenied])
  useEffect(() => {
    if (snapshot.loading || snapshot.permissionDenied) return
    setPages(previous => previous.records.page === visibleRecords.page && previous.summary.page === visibleSummaries.page
      ? previous : { records: { ...previous.records, page: visibleRecords.page }, summary: { ...previous.summary, page: visibleSummaries.page } })
    try {
      const saved = JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}') ?? {}
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({ ...saved, mailPage: visibleRecords.page, mailPageSize: pages.records.size,
        mailSummaryPage: visibleSummaries.page, mailSummaryPageSize: pages.summary.size }))
    } catch { /* The current view can still use the page preference. */ }
  }, [pages.records.size, pages.summary.size, visibleRecords.page, visibleSummaries.page, snapshot.loading, snapshot.permissionDenied])

  function resetPages() {
    setPages(current => ({ records: { ...current.records, page: 1 }, summary: { ...current.summary, page: 1 } }))
  }
  function filter(value: string) {
    setQuery(value)
    resetPages()
  }
  function search(value: string) {
    filter(value)
    if (route.query.q !== undefined) {
      const next = { ...route.query }
      if (value.trim()) next.q = value.trim()
      else delete next.q
      navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, query: next, hash: route.hash }))
    }
  }
  function toggleStatus(value: mail.MailStatusFilter) {
    const current = statuses[tab]
    const next = current.includes(value) ? current.filter(status => status !== value) : [...current, value]
    if (!next.length) return
    setStatuses({ ...statuses, [tab]: next })
    resetPages()
    try { localStorage.setItem(keys[tab], JSON.stringify(next)) } catch { /* Use the current selection. */ }
  }
  function sortButton(key: mail.MailSortKey, label: string): ReactNode {
    const active = sort.key === key
    return <button type="button" className={`storage-bag-sort-button${active ? ' active' : ''}`} aria-pressed={active}
      onClick={() => {
        setSort({ key, direction: active ? (sort.direction === 'asc' ? 'desc' : 'asc') : key === 'time' ? 'desc' : 'asc' })
        resetPages()
      }}>{label}{active ? (sort.direction === 'asc' ? ' ↑' : ' ↓') : ''}</button>
  }

  return <section className="wiki-mail-catalog" aria-label="邮件图鉴">
    <NativeCatalogSearch tab="mail" query={query} placeholder="搜索邮件名 / 时间 / 状态" loading={snapshot.loading}
      total={records.length === snapshot.records.length ? records.length : `${records.length}/${snapshot.records.length}`}
      resultUnit="封邮件" onChange={filter} onSearch={search} />
    <div className="mail-workspace" aria-busy={snapshot.loading}>
      <div className="mail-runtime-toolbar">
        <button type="button" className="mail-sub-tab" disabled={snapshot.loading || snapshot.syncing || snapshot.permissionDenied}
          onClick={() => void snapshot.sync()}>{snapshot.syncing ? '读取中…' : '从游戏更新'}</button>
        {snapshot.notice && <span className="mail-sync-notice" role={snapshot.notice.error ? 'alert' : 'status'}>{snapshot.notice.message}</span>}
      </div>
      {!!snapshot.records.length && <>
        <div className="mail-sub-tabs" role="tablist" aria-label="邮件视图">
          {mail.MAIL_SUB_TABS.map(view => <button type="button" role="tab" key={view.key} aria-selected={tab === view.key}
            className={`mail-sub-tab${tab === view.key ? ' active' : ''}`} onClick={() => setTab(view.key)}>{view.label}</button>)}
        </div>
        <section className="storage-bag-groups mail-groups"><div className="storage-bag-group-row">
          <span className="mail-status-heading"><span className="facet-label">状态</span><MailClaimRules /></span>
          {mail.MAIL_STATUS_OPTIONS.map(option => {
            const active = statuses[tab].includes(option.key)
            return <button type="button" key={option.key} aria-pressed={active}
              className={`facet-option mail-status-filter-${option.key}${active ? ' active' : ''}`} onClick={() => toggleStatus(option.key)}>
              <span className="facet-option-label">{option.label}</span><small>{counts[option.key]}</small></button>
          })}
        </div></section>
        <section className="storage-bag-table-wrap mail-table-wrap">
          {tab === 'records' ? <table className="storage-bag-table mail-table">
            <thead><tr><th className="mail-index-status-head"><span className="mail-index-status-head-inner">
              {sortButton('index', '#')}<span className="mail-title-time-separator">/</span>{sortButton('status', '状态')}
            </span></th><th><span className="mail-title-time-head">
              {sortButton('title', '邮件名')}<span className="mail-title-time-separator">/</span>{sortButton('time', '时间')}
            </span></th><th>附件</th></tr></thead>
            <tbody>{visibleRecords.items.map((row, position) => {
              const status = mail.mailStatusKey(row)
              const items = mail.mailRewardItems(row)
              const unknown = mail.mailRewardsUnknown(row)
              const title = row.title || row.normalized_title || '-'
              return <tr key={mail.mailRecordKey(row)}><td className="mail-index-status-cell">
                <span className="storage-bag-index-cell">{visibleRecords.start + position + 1}</span>
                <span className={`mail-status-button status-${status}`}>{mail.mailStatusLabel(status)}</span>
              </td><td className="mail-title-time-cell">
                {mail.mailContentText(row) ? <button type="button" className="mail-title-link" onClick={() => setBody(row)}>{title}</button>
                  : <div className="mail-title-cell">{title}</div>}
                <div className="mail-time-cell">{mail.mailTimeText(row)}</div>
              </td><td className="mail-rewards-cell">{items.length
                ? <RewardList items={items} cards={cards} />
                : <span className={`mail-reward-empty${unknown ? ' unknown' : ''}`}
                  title={unknown ? mail.mailRewardsUnknownTitle(row) : undefined}>{mail.mailRewardsEmptyText(row)}</span>}</td></tr>
            })}</tbody>
          </table> : <table className="storage-bag-table mail-summary-table">
            <thead><tr><th>邮件名 / 初规则分布</th><th>平均附件</th></tr></thead>
            <tbody>{visibleSummaries.items.map((row, position) => <tr key={row.title}><td className="mail-summary-title-cell">
              <div className="mail-summary-title-line"><span className="mail-summary-index">{visibleSummaries.start + position + 1}</span>
                <span className="mail-title-cell">{row.title}</span></div>
              <div className="mail-summary-status-line"><span className="mail-status-distribution">
                {mail.mailStatusDistributionParts(row.initialStatusCounts).map((part, index) => <React.Fragment key={part.status}>
                  {index > 0 && <span className="mail-status-separator">/</span>}
                  <span className={`mail-status-pill status-${mail.MAIL_STATUS_OPTIONS.find(option => option.status === part.status)?.key || 'seen'}${part.status !== row.initialStatus ? ' muted' : ''}`}>{part.text}</span>
                </React.Fragment>)}
              </span></div>
            </td><td className="mail-rewards-cell">{row.averageRewards.length
              ? <RewardList items={row.averageRewards} cards={cards} average />
              : <span className="mail-reward-empty">-</span>}</td></tr>)}</tbody>
          </table>}
          {activeTotal > mail.MAIL_MIN_PAGE_SIZE && <div className="mail-pagination"><StandardPagination total={activeTotal}
            page={visible.page} pageSize={pages[tab].size} pageSizeOptions={mail.MAIL_PAGE_SIZE_OPTIONS}
            onPageChange={page => setPages({ ...pages, [tab]: { ...pages[tab], page } })}
            onPageSizeChange={size => setPages({ ...pages, [tab]: { page: 1, size } })} /></div>}
          {!activeTotal && <div className="empty-state">没有匹配的邮件{tab === 'records' ? '记录' : '汇总'}</div>}
        </section>
      </>}
      {!snapshot.loading && !snapshot.notice && !snapshot.records.length && <div className="empty-state">
        还没有当前邮件快照；点击“从游戏更新”读取动态模型。
      </div>}
    </div>
    {body && !snapshot.permissionDenied && <MailBodyDialog key={mail.mailRecordKey(body)} row={body} close={() => setBody(null)} />}
  </section>
}

function uniqueRewardIds(rewards: mail.MailReward[]) {
  return [...new Set(rewards.map(item => String(item.item_id || '').trim()).filter(Boolean))]
}
