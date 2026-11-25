import { fetchDevices } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import {
  ensureFanxiuDataAnnotationDoctorWatch, getFanxiuDataAnnotationDoctorWatchLatest, getFanxiuGameStateInspectionStatus,
  getFanxiuInfoWindowStatus, getFanxiuKernelSchedulerPlan, getFanxiuKernelSchedulerStatus,
  getFanxiuKernelSchedulerTasks, getFanxiuSubtaskTree, restartFanxiuKernelSchedulerDevice,
  runNowFanxiuKernelSchedulerTask, saveFanxiuKernelSchedulerTasks, setFanxiuInfoWindowSettings,
  setFanxiuKernelSchedulerBehaviorTree, setFanxiuKernelSchedulerGuard, setFanxiuKernelSchedulerGuardGroup,
  setFanxiuKernelSchedulerSettings, setFanxiuKernelSchedulerTaskNextTime,
  type FanxiuDataAnnotationDoctorWatchLatestResponse, type FanxiuGameStateInspectionStatus,
  type FanxiuInfoWindowControlStatus, type FanxiuInfoWindowSettings, type FanxiuKernelSchedulerPlanResponse,
  type FanxiuKernelSchedulerStatus, type FanxiuKernelSchedulerTaskItem, type FanxiuSubtaskTreeResponse,
} from '@/api/fanxiu/scheduler'
import { createSchedulerCellHistory } from './cellHistoryStore'
import { canRunTaskEarly, schedulerJobs } from './schedulerPresentation'

type Job = FanxiuKernelSchedulerTaskItem
type Subtasks = { tree?: FanxiuSubtaskTreeResponse; loading: boolean; error?: string }
type Snapshot = {
  entryId: string
  status: FanxiuKernelSchedulerStatus | null
  tasks: Job[]
  subtasks: Record<string, Subtasks>
  expanded: ReadonlySet<string>
  plan: FanxiuKernelSchedulerPlanResponse | null
  inspection: FanxiuGameStateInspectionStatus | null
  infoWindow: FanxiuInfoWindowControlStatus | null
  doctor: Partial<FanxiuDataAnnotationDoctorWatchLatestResponse> | null
  engineering: boolean
  loading: boolean
  pending: string
  feedback: { error: boolean; text: string } | null
}

export function createSchedulerController(entryId: string) {
  const lifetime = new AbortController()
  const { signal } = lifetime
  const history = createSchedulerCellHistory()
  const listeners = new Set<() => void>()
  let state: Snapshot = {
    entryId, status: null, tasks: [], subtasks: {}, expanded: new Set(), plan: null, inspection: null,
    infoWindow: null, doctor: null, engineering: true, loading: true, pending: '', feedback: null,
  }
  let polling = false
  let tick = 0
  let timer: number | undefined
  let frame: number | undefined
  let writeRevision = 0
  let doctorPending = false
  let lastDoctorEnsure = 0

  function update(fields: Partial<Snapshot>) {
    if (signal.aborted) return
    state = { ...state, ...fields }
    listeners.forEach(listener => listener())
  }

  function report(text: string, error = false) { update({ feedback: { text, error } }) }

  function setSubtask(id: string, item: Subtasks) {
    update({ subtasks: { ...state.subtasks, [id]: item } })
  }

  async function refreshSubtask(id: string) {
    const previous = state.subtasks[id]
    if (signal.aborted || previous?.loading) return
    setSubtask(id, { ...previous, loading: true })
    try {
      setSubtask(id, { tree: await getFanxiuSubtaskTree(id, signal), loading: false })
    } catch (failure) {
      setSubtask(id, { ...previous, loading: false, error: errorMessage(failure) })
    }
  }

  function toggleSubtask(id: string) {
    const expanded = new Set(state.expanded)
    if (expanded.has(id)) expanded.delete(id)
    else { expanded.add(id); void refreshSubtask(id) }
    update({ expanded })
  }

  async function read<T>(request: () => Promise<T>, apply: (value: T) => void) {
    if (signal.aborted) return
    const revision = writeRevision
    const value = await request()
    if (!signal.aborted && revision === writeRevision) apply(value)
  }

  function refreshStatus() {
    const entry = state.entryId
    return read(() => getFanxiuKernelSchedulerStatus(entry, { includeLogs: false, includeCellLogs: false, signal }),
      status => { if (state.entryId === entry) update({ status }) })
  }
  const refreshTasks = () => read(() => getFanxiuKernelSchedulerTasks(signal), result => update({
    tasks: result.tasks || [], engineering: result.job_group_enabled ?? state.engineering,
  }))
  const refreshPlan = () => read(() => getFanxiuKernelSchedulerPlan(signal), plan => update({
    plan, engineering: plan.job_group_enabled ?? state.engineering,
  }))
  const refreshInspection = () => read(() => getFanxiuGameStateInspectionStatus(signal), inspection => update({ inspection }))
  function refreshInfo() {
    const entry = state.entryId
    return read(() => getFanxiuInfoWindowStatus(entry, signal), infoWindow => { if (state.entryId === entry) update({ infoWindow }) })
  }
  const refreshDoctor = () => read(() => getFanxiuDataAnnotationDoctorWatchLatest(signal), doctor => update({ doctor }))

  async function refreshScheduler() {
    let applied = false
    await read(() => Promise.all([getFanxiuKernelSchedulerTasks(signal), getFanxiuKernelSchedulerPlan(signal)]), ([result, plan]) => {
      update({ tasks: result.tasks || [], plan, engineering: result.job_group_enabled ?? plan.job_group_enabled ?? true })
      applied = true
    })
    if (applied) await Promise.allSettled(schedulerJobs(state.tasks).filter(task => task.aggregate).map(task => refreshSubtask(task.id)))
  }

  async function ensureDoctor() {
    const now = Date.now()
    if (signal.aborted || doctorPending || state.doctor?.heartbeat?.active || now - lastDoctorEnsure < 30_000) return
    doctorPending = true
    lastDoctorEnsure = now
    try {
      const ensured = await ensureFanxiuDataAnnotationDoctorWatch()
      const latest = ensured.latest
      if (latest && typeof latest === 'object' && ('exists' in latest || 'heartbeat' in latest || 'snapshot' in latest || 'message' in latest)) {
        update({ doctor: latest as Partial<FanxiuDataAnnotationDoctorWatchLatestResponse> })
      }
    } catch (failure) {
      if (!signal.aborted) console.warn('ensure doctor watch failed', failure)
    } finally { doctorPending = false }
  }

  async function settle(tasks: Promise<unknown>[]) {
    const results = await Promise.allSettled(tasks)
    for (const result of results) {
      if (!signal.aborted && result.status === 'rejected') console.warn('scheduler refresh failed', result.reason)
    }
  }

  async function start() {
    const devices = settle([fetchDevices(signal).then(items => {
      if (state.entryId) return
      const machine = items.find(item => item.name === 'codepc_mf' || item.id.includes('codepc_mf')) ?? items[0]
      if (!machine) return
      update({ entryId: machine.id })
      return settle([refreshStatus(), refreshInfo()])
    })])
    await settle([refreshStatus(), refreshTasks(), refreshInfo()])
    update({ loading: false })
    if (signal.aborted) return
    frame = window.requestAnimationFrame(() => { void history.refresh() })
    void settle([refreshPlan(), refreshInspection(), refreshDoctor().then(ensureDoctor)])
    await devices
    if (!signal.aborted) timer = window.setInterval(() => { void poll() }, 1500)
  }

  function canPoll() {
    const { pending } = state
    return !signal.aborted && (!pending || pending === 'device-restart' || pending.startsWith('run-'))
  }

  async function poll() {
    if (polling || !canPoll()) return
    polling = true
    tick += 1
    try {
      await settle([refreshStatus()])
      if (!canPoll()) return
      if (state.expanded.size && (state.status?.running || tick % 3 === 0)) {
        await Promise.allSettled([...state.expanded].map(refreshSubtask))
      }
      if (canPoll() && tick % 10 === 0) {
        await settle([history.refresh({ latestOnly: true }), refreshScheduler(), refreshInspection(), refreshInfo(), refreshDoctor()])
        if (!state.pending) void ensureDoctor()
      }
    } finally { polling = false }
  }

  async function execute(name: string, action: (entryId: string) => Promise<void>, needsDevice = true) {
    if (state.pending || signal.aborted) return false
    if (needsDevice && !state.entryId) { report('未找到 mf 设备入口', true); return false }
    writeRevision += 1
    update({ pending: name, feedback: null })
    try {
      await action(state.entryId)
      return !signal.aborted
    } catch (failure) {
      report(errorMessage(failure), true)
      return false
    } finally { update({ pending: '' }) }
  }

  async function refreshAfterWrite({ status = false, ensure = false }: { status?: boolean; ensure?: boolean } = {}) {
    if (signal.aborted) return
    await settle([history.refresh(), refreshScheduler(), refreshDoctor(), refreshInspection(), ...(status ? [refreshStatus()] : [])])
    if (ensure) void ensureDoctor()
  }

  function changeRuntime(name: string, action: (entryId: string) => Promise<FanxiuKernelSchedulerStatus>) {
    return execute(name, async entry => {
      update({ status: await action(entry) })
      await refreshAfterWrite({ ensure: true })
    })
  }

  return {
    history, start,
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    dispose() {
      lifetime.abort()
      window.clearInterval(timer)
      if (frame != null) window.cancelAnimationFrame(frame)
      history.dispose()
      listeners.clear()
    },
    refreshSubtask, toggleSubtask,
    sequenceSaved() { writeRevision += 1; report('触发时间编排已保存'); void settle([refreshScheduler()]) },
    toggleKernel() {
      return changeRuntime('kernel-toggle', entry => setFanxiuKernelSchedulerBehaviorTree(entry, !(state.status?.behavior_tree_enabled ?? true)))
    },
    restart() {
      return execute('device-restart', async entry => {
        const result = await restartFanxiuKernelSchedulerDevice(entry)
        writeRevision += 1
        update({ status: result.scheduler })
        report(result.message || '模拟器已重启')
        await refreshAfterWrite({ ensure: true })
      })
    },
    toggleGuardGroup() {
      return changeRuntime('guard-group', entry => setFanxiuKernelSchedulerGuardGroup(entry, !(state.status?.guard_group_enabled ?? true)))
    },
    toggleGuard(id: string) {
      return changeRuntime(`guard:${id}`, entry => setFanxiuKernelSchedulerGuard(entry, !state.status?.guard_items?.[id]?.enabled, 2, id))
    },
    changeOwner(engineering: boolean) {
      if (engineering === state.engineering) return
      return execute('scheduler-owner', async entry => {
        const result = await setFanxiuKernelSchedulerSettings(engineering, entry)
        update({ tasks: result.tasks || [], engineering: result.job_group_enabled ?? true })
        await refreshAfterWrite({ status: true })
      }, false)
    },
    setInfoSetting(key: keyof FanxiuInfoWindowSettings, value: boolean) {
      const previous = state.infoWindow
      if (!previous?.settings) return
      return execute('info-window', async entry => {
        const settings = { ...previous.settings, [key]: value }
        update({ infoWindow: { ...previous, settings } })
        try { update({ infoWindow: await setFanxiuInfoWindowSettings(entry, settings) }) }
        catch (failure) { update({ infoWindow: previous }); throw failure }
      }, false)
    },
    setJobLevel(job: Job, level: number) {
      return execute(`level:${job.id}`, async () => {
        await saveFanxiuKernelSchedulerTasks([{ id: job.id, dispatch_level: level }])
        report(`${job.label}已设为 ${level} 级`)
        await settle([refreshScheduler()])
      }, false)
    },
    setNextTime(job: Job, time: string | null) {
      return execute(`next-time:${job.id}`, async entry => {
        const result = await setFanxiuKernelSchedulerTaskNextTime(entry, job.id, time)
        update({ tasks: state.tasks.map(item => item.id === job.id
          ? { ...item, next_time: result.next_time, original_next_time: result.next_time, schedule_bias_minutes: 0 } : item) })
        report(time ? `${job.label}已设置执行时间` : `${job.label}已取消执行`)
        if (!signal.aborted) void settle([refreshStatus(), refreshPlan()])
      })
    },
    runJob(job: Job, time: 'planned' | 'current') {
      if (time === 'planned' && !canRunTaskEarly(job)) {
        report(job.next_time ? '该作业已经到期，请使用立即运行' : '该作业没有计划时间，不能提前运行', true)
        return
      }
      return execute(`run-${time}:${job.id}`, async entry => {
        const result = await runNowFanxiuKernelSchedulerTask(entry, job.id, {}, true, time)
        // The request waits for the Cell to finish. Drop reads from before its terminal writeback.
        writeRevision += 1
        if (result.status === 'error' || result.status === 'stopped') report(result.error || result.message || `${job.label}运行失败`, true)
        else report(`${job.label}已提交运行（按${time === 'planned' ? '计划' : '当前'}时间）`)
        await refreshAfterWrite({ status: true })
      })
    },
  }
}

export type SchedulerController = ReturnType<typeof createSchedulerController>
