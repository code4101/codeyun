import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { FanxiuKernelSchedulerTaskItem, FanxiuSubtaskNode } from '@/api/fanxiu/scheduler'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { SchedulerCellHistory } from './SchedulerCellHistory'
import { JobDetailsDialog, JobTimeDialog } from './SchedulerDialogs'
import { SchedulerJobRows } from './SchedulerJobRows'
import { SchedulerRuntimeStatus } from './SchedulerRuntimeStatus'
import { SchedulerTimeSequence } from './SchedulerTimeSequence'
import { createSchedulerController, type SchedulerController } from './schedulerController'
import {
  canRunTaskEarly, defaultInfoWindowSettings, describeJob, doctorPresentation, kernelPresentation,
  scheduledRows, schedulerJobs, taskDispatchLevel, taskDispatchLevelClass,
} from './schedulerPresentation'
import './schedulerPage.css'

type Job = FanxiuKernelSchedulerTaskItem
type Menu = { x: number; y: number; scope: 'job' | 'guard'; id: string; title: string; job?: Job }

export default function SchedulerRoute({ account, route, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const parameter = route.query.entry_id
  const entryId = (typeof parameter === 'string' ? parameter : parameter?.[0]) || ''
  if (!session.token) return null
  return <SchedulerSession key={JSON.stringify([account.getGeneration(), entryId])} entryId={entryId} navigation={navigation} />
}

function SchedulerSession({ entryId, navigation }: { entryId: string; navigation: RouteNavigation }) {
  const [controller, setController] = useState<SchedulerController | null>(null)
  useEffect(() => {
    const created = createSchedulerController(entryId)
    setController(created)
    void created.start()
    return created.dispose
  }, [entryId])
  return controller ? <SchedulerPage controller={controller} navigation={navigation} />
    : <p role="status">正在读取调度器</p>
}

function useContextRows(selector: string) {
  const ref = useRef<HTMLTableSectionElement>(null)
  useLayoutEffect(() => {
    const host = ref.current
    return host ? registerContextMenuSurface(host, { selector }) : undefined
  }, [selector])
  return ref
}

function SchedulerPage({ controller, navigation }: { controller: SchedulerController; navigation: RouteNavigation }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const [dailyExpanded, setDailyExpanded] = useState(false)
  const [selectedId, setSelectedId] = useState('')
  const [timeJob, setTimeJob] = useState<Job | null>(null)
  const [sequence, setSequence] = useState(false)
  const [menu, setMenu] = useState<Menu | null>(null)
  const guards = useContextRows('.scheduler-guard-row')
  const jobsBody = useContextRows('.scheduler-job-row')
  const kernel = kernelPresentation(view.status)
  const guardEnabled = view.status?.guard_group_enabled ?? true
  const jobRows = scheduledRows(schedulerJobs(view.tasks), dailyExpanded)
  const selected = view.tasks.find(task => task.id === selectedId)
  const doctor = doctorPresentation(view.doctor)
  const blocker = view.plan?.blocking_overlays?.find(item => Boolean(item.blocking))?.message
  const schedulerMessage = view.status?.message?.trim()
  const secondary = schedulerMessage !== '-' && schedulerMessage !== String(view.status?.kernel?.execution_state || 'dead').trim() ? schedulerMessage : ''

  useEffect(() => {
    if (!menu) return
    function dismiss(event: MouseEvent) {
      if (!(event.target instanceof Element) || !event.target.closest('.scheduler-context-menu')) setMenu(null)
    }
    function escape(event: KeyboardEvent) { if (event.key === 'Escape') setMenu(null) }
    window.addEventListener('click', dismiss)
    window.addEventListener('keydown', escape)
    return () => { window.removeEventListener('click', dismiss); window.removeEventListener('keydown', escape) }
  }, [menu])

  function showMenu(event: MouseEvent, item: Omit<Menu, 'x' | 'y'>) {
    setMenu({ ...item, x: Math.max(8, Math.min(event.clientX, window.innerWidth - 250)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - (item.job ? 310 : 48))) })
  }

  function openLogs(scope: Menu['scope'], id: string, title: string, subtask?: string) {
    const params = new URLSearchParams({ scope, item_id: id, title })
    if (view.entryId) params.set('entry_id', view.entryId)
    if (subtask) params.set('subtask_id', subtask)
    navigation.push(`/fanxiu/kernel-scheduler/logs?${params}`)
  }

  function openJobLogs(job: Job) { openLogs('job', job.id, job.label) }
  function openSubtaskLogs(node: FanxiuSubtaskNode) { openLogs('job', node.task_id, node.label, node.id) }
  function openAnnotation() {
    const path = doctor.target?.path
    const params = new URLSearchParams({ entry_id: view.entryId })
    if (path?.startsWith('/') && !path.startsWith('//')) {
      for (const [key, value] of Object.entries(doctor.target?.query || {})) params.set(key, value)
      navigation.push(`${path}?${params}`)
    } else if (doctor.annotationTitle) {
      params.set('focus_image_title', doctor.annotationTitle)
      navigation.push(`/fanxiu/data-annotation?${params}`)
    }
  }

  const busy = Boolean(view.pending)
  const subtaskEntries = Object.entries(view.subtasks)
  return <div className="scheduler-page">
    <header className="scheduler-header">
      <div>
        <div className="scheduler-title"><h2>Kernel 调度器</h2></div>
        <div className="scheduler-header-controls">
          <button type="button" className={`scheduler-control kernel-toggle-button is-${kernel.state}`}
            disabled={busy || kernel.state === 'loading'} title={kernel.title} onClick={() => void controller.toggleKernel()}>
            {view.pending === 'kernel-toggle' ? '处理中…' : kernel.text}
          </button>
          <button type="button" className="scheduler-control" disabled={busy} onClick={() => {
            if (window.confirm('重启会中断当前作业并重新启动游戏，是否继续？')) void controller.restart()
          }}>{view.pending === 'device-restart' ? '正在重启…' : '重启模拟器'}</button>
        </div>
      </div>
    </header>

    <main className="scheduler-main" aria-busy={view.loading}>
      {view.feedback && <p className={`scheduler-feedback ${view.feedback.error ? 'is-error' : ''}`}
        role={view.feedback.error && !timeJob ? 'alert' : 'status'}>{view.feedback.text}</p>}
      <SchedulerRuntimeStatus inspection={view.inspection} renderer={view.infoWindow?.renderer}
        settings={view.infoWindow?.settings ?? defaultInfoWindowSettings} ready={Boolean(view.infoWindow?.settings)}
        saving={busy} setSetting={controller.setInfoSetting} />

      <section className="scheduler-section">
        <div className="section-title group-section-title">
          <h3>守护</h3><button className={`enable-dot group-enable-dot ${guardEnabled ? 'enabled' : ''}`} type="button"
            aria-label="切换守护组启用状态" aria-pressed={guardEnabled} disabled={busy || !view.status}
            title={guardEnabled ? '守护组已开启' : '守护组已关闭'} onClick={() => void controller.toggleGuardGroup()} />
        </div>
        <CatalogViewport className="scheduler-table" label="守护列表">
          <table className="scheduler-native-table is-guard-table">
            <colgroup><col className="col-index" /><col className="col-name" /><col className="col-exec" /><col className="col-enable" /></colgroup>
            <thead><tr><th>序号</th><th>名称</th><th>备注</th><th>启用</th></tr></thead>
            <tbody ref={guards}>{Object.entries(view.status?.guard_items || {}).map(([key, item], index) => {
              const id = item.id || key
              const label = item.label || id || '未命名守护'
              return <tr className="scheduler-guard-row" key={id} onContextMenu={event => {
                event.preventDefault(); event.stopPropagation()
                showMenu(event.nativeEvent, { scope: 'guard', id, title: label })
              }}>
                <td><span className="index-pill">{index + 1}</span></td>
                <td title={label}><strong>{label}</strong></td><td title={item.message}>{item.message || '-'}</td>
                <td><button type="button" className={`enable-dot ${item.enabled ? 'enabled' : ''}`} disabled={busy}
                  aria-label={`切换${label}启用状态`} aria-pressed={item.enabled} title="切换启用"
                  onClick={() => void controller.toggleGuard(id)} /></td>
              </tr>
            })}</tbody>
          </table>
        </CatalogViewport>
      </section>
      <section className="scheduler-section">
        <div className="section-title group-section-title">
          <div className="job-title"><h3>作业</h3><button type="button" className="scheduler-link" disabled={busy}
            title="编排同一原始时间的作业顺序" onClick={() => setSequence(true)}>时间编排</button></div>
          <div className="section-actions">
            <label className="scheduler-control-label" htmlFor="scheduler-owner">调度器</label>
            <SchedulerHelp />
            <select id="scheduler-owner" className="scheduler-control scheduler-owner-select" disabled={busy || view.loading}
              value={view.engineering ? 'engineering' : 'ai'} title={view.engineering ? '工程自动提交到期 Cell' : '工程暂停自动提交'}
              onChange={event => void controller.changeOwner(event.currentTarget.value === 'engineering')}>
              <option value="ai">AI</option><option value="engineering">工程</option>
            </select>
          </div>
        </div>
        <CatalogViewport className="scheduler-table" label="作业列表">
          <table className="scheduler-native-table is-job-table">
            <thead><tr><th>作业</th><th>状态</th><th>下次运行</th></tr></thead>
            <tbody className="scheduler-job-body" ref={jobsBody}>
              <SchedulerJobRows {...jobRows} expandedTasks={view.expanded}
                trees={Object.fromEntries(subtaskEntries.map(([id, item]) => [id, item.tree]))}
                loading={Object.fromEntries(subtaskEntries.map(([id, item]) => [id, item.loading]))}
                errors={Object.fromEntries(subtaskEntries.map(([id, item]) => [id, item.error]))}
                describe={describeJob} toggleDaily={() => setDailyExpanded(value => !value)} toggleTask={controller.toggleSubtask} inspect={setSelectedId}
                openMenu={(event, job) => showMenu(event, { scope: 'job', id: job.id, title: job.label, job })}
                openLogs={openJobLogs} openSubtaskLogs={openSubtaskLogs} refresh={controller.refreshSubtask} />
            </tbody>
          </table>
        </CatalogViewport>
      </section>

      <section className="scheduler-section scheduler-state-section">
        <div className="section-title"><h3>运行状态</h3></div>
        <div className="scheduler-state-row">
          {typeof blocker === 'string' && blocker && <div className="scheduler-blocking" title={blocker}>{blocker}</div>}
          {doctor.visible && <div className={`scheduler-doctor ${doctor.severityClass}`} title={doctor.summary}>
            <span>巡检 {doctor.severityText}</span><span className={doctor.active ? 'is-ok' : 'is-error'}>{doctor.heartbeat}</span>
            {doctor.counts && <span>{doctor.counts}</span>}{doctor.checkedAt && <span>巡检 {doctor.checkedAt}</span>}
          </div>}
          {doctor.action && <div className="scheduler-blocking scheduler-blocking-action" title={doctor.action}>
            <span>{doctor.action}</span>{doctor.annotationTitle && <button type="button" className="scheduler-control" onClick={openAnnotation}>打开补标</button>}
          </div>}
          {secondary && <div className="scheduler-message" title={secondary}>{secondary}</div>}
        </div>
      </section>
      <section className="scheduler-section"><SchedulerCellHistory history={controller.history} /></section>
    </main>

    {timeJob && <JobTimeDialog key={timeJob.id} job={timeJob} busy={busy} close={() => setTimeJob(null)} save={async time =>
      await controller.setNextTime(timeJob, time) ? null : controller.getSnapshot().feedback?.text || '设置时间失败'} />}
    {selected && <JobDetailsDialog key={selected.id} job={selected} tree={view.subtasks[selected.id]?.tree}
      loading={Boolean(view.subtasks[selected.id]?.loading)} close={() => setSelectedId('')}
      openLogs={() => openJobLogs(selected)} refresh={() => void controller.refreshSubtask(selected.id)} />}
    {sequence && <SchedulerTimeSequence close={() => setSequence(false)} saved={() => {
      setSequence(false); controller.sequenceSaved()
    }} />}
    {menu && <SchedulerContextMenu menu={menu} busy={busy} close={() => setMenu(null)}
      openLogs={() => openLogs(menu.scope, menu.id, menu.title)} openTime={setTimeJob}
      run={controller.runJob} clear={job => void controller.setNextTime(job, null)} level={controller.setJobLevel} />}
  </div>
}

function SchedulerContextMenu({ menu, busy, close, openLogs, openTime, run, clear, level }: {
  menu: Menu; busy: boolean; close: () => void; openLogs: () => void; openTime: (job: Job) => void
  run: SchedulerController['runJob']; clear: (job: Job) => void; level: SchedulerController['setJobLevel']
}) {
  const job = menu.job
  const planned = job ? canRunTaskEarly(job) : false
  return <div className="scheduler-context-menu" style={{ left: menu.x, top: menu.y }}>
    {job && <>
      <button type="button" disabled={busy || !planned}
        title={planned ? '立即运行，并把业务时间模拟为原下次触发时间后 1 分钟' : job.next_time ? '该作业已经到期，请使用立即运行' : '该作业没有计划时间'}
        onClick={() => { close(); void run(job, 'planned') }}>提前运行（按计划时间）</button>
      <button type="button" disabled={busy} onClick={() => { close(); void run(job, 'current') }}>立即运行（按当前时间）</button>
      <button type="button" disabled={busy} onClick={() => { close(); clear(job) }}>取消执行</button>
      <button type="button" disabled={busy} onClick={() => { close(); openTime(job) }}>执行时间…</button>
      <div className="level-menu"><span>调度级别</span><div>{[0, 1, 2, 3, 4, 5].map(value => {
        const selected = taskDispatchLevel(job) === value
        return <button key={value} type="button" className={`${taskDispatchLevelClass({ dispatch_level: value })} ${selected ? 'is-selected' : ''}`}
          disabled={busy} aria-pressed={selected} aria-label={`设为${value}级`} onClick={() => { close(); void level(job, value) }}>{value}</button>
      })}</div></div>
    </>}
    <button type="button" onClick={() => { close(); openLogs() }}>日志</button>
  </div>
}

function SchedulerHelp() {
  return <details className="scheduler-help">
    <summary title="查看调度器说明" aria-label="查看调度器说明">?</summary>
    <div className="scheduler-help-doc">
      <h4>调度来源</h4>
      <p>工程模式自动提交到期 Cell。切换到 AI 会停止当前工程 Cell，并暂停后续工程提交。</p>
      <p>AI 或人工提交的普通 Cell 会继续运行。两种模式共用同一个 Kernel Cell 入口。</p>
      <p>工程模式下异常可请求本机 CC。AI 模式下异常交给当前 AI 处理。</p>
      <h4>手动运行</h4>
      <p><strong>提前运行（按计划时间）</strong>立即提交作业，业务时间为原下次触发时间后 1 分钟。</p>
      <p><strong>立即运行（按当前时间）</strong>窗口判断和下次触发时间均以当前时间为准。</p>
    </div>
  </details>
}
