import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  createAttendanceAccount, deleteAttendanceAccount, fetchAttendanceConfigsBootstrap,
  updateAttendanceAccount, updateAttendanceConfig, updateAttendanceCourseDataFlowConfig,
} from '@/api/attendance-configs'
import type { AttendanceAccount, AttendanceConfigsBootstrapResponse } from '@/api/attendance-configs'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import { AccountDialog, AccountPanel, FlowPanel, OrderPanel, type AccountDraft } from './ConfigurationPanels'
import { deviceOptions, flowDraft, orderDraft, orderPayload, stepRunners } from './configModel'
import styles from './configs.module.css'

markBootPerf('attendance-configs.module')

type Operation = 'load' | 'flow' | 'order' | 'account'
type AccountAction = { kind: 'edit'; account: AttendanceAccount | null } | { kind: 'delete'; account: AttendanceAccount }

function ConfigPage({ account, generation }: { account: ReactRouteServices['account']; generation: number }) {
  const [data, setData] = useState<AttendanceConfigsBootstrapResponse | null>(null)
  const [flow, setFlow] = useState<ReturnType<typeof flowDraft> | null>(null)
  const [order, setOrder] = useState<ReturnType<typeof orderDraft> | null>(null)
  const [action, setAction] = useState<AccountAction | null>(null)
  const [operation, setOperation] = useState<Operation | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const pending = useRef<AbortController | null>(null)

  useLayoutEffect(() => {
    // The Vue bootstrap cache included the questionnaire account password.
    try { sessionStorage.removeItem('codeyun.attendance-configs.bootstrap.v1') } catch { /* Storage may be blocked. */ }
    const unsubscribe = account.subscribe(() => {
      if (generation !== account.getGeneration()) pending.current?.abort()
    })
    return () => { unsubscribe(); pending.current?.abort(); pending.current = null }
  }, [account, generation])

  const run = useCallback(async <T,>(kind: Operation, request: (signal: AbortSignal) => Promise<T>, apply: (result: T) => void) => {
    if (pending.current || generation !== account.getGeneration()) return
    const controller = new AbortController()
    const { signal } = controller
    pending.current = controller
    setOperation(kind)
    setError('')
    setNotice('')
    const active = () => !signal.aborted && generation === account.getGeneration()
    try {
      const result = await request(signal)
      if (active()) apply(result)
    } catch (failure) {
      if (active()) setError(errorMessage(failure) || '考勤配置请求失败')
    } finally {
      if (pending.current === controller) pending.current = null
      if (active()) setOperation(null)
    }
  }, [account, generation])

  const load = useCallback(() => {
    void run('load', signal => markBootPerfAsync('attendance-configs.fetch-bootstrap', () => fetchAttendanceConfigsBootstrap(signal)), result => {
      setData(result)
      setFlow(flowDraft(result.course_data_flow_config))
      setOrder(orderDraft(result.config))
      markBootPerf('attendance-configs.state-ready', {
        accountCount: result.accounts.length,
        deviceCount: result.devices.length,
        stepRunnerCount: result.course_data_flow_config.course_data_flow.step_runners?.length ?? 0,
      })
    })
  }, [run])
  useEffect(load, [load])

  function saveFlow() {
    if (!flow) return
    void run('flow', signal => updateAttendanceCourseDataFlowConfig({
      browser_device_entry_id: flow.browser,
      data_device_entry_id: flow.host,
      step_device_entry_ids: flow.steps,
    }, signal), config => {
      setData(previous => previous && { ...previous, course_data_flow_config: config })
      setFlow(flowDraft(config))
      setNotice('课程数据配置已保存')
    })
  }

  function saveOrder() {
    if (!order) return
    void run('order', signal => updateAttendanceConfig(orderPayload(order), signal), config => {
      setData(previous => previous && { ...previous, config })
      setOrder(orderDraft(config))
      setNotice('采集与订单配置已保存')
    })
  }

  function openAction(next: AccountAction | null) {
    setAction(next)
    setError('')
    setNotice('')
  }

  function saveAccount({ id, ...payload }: AccountDraft) {
    void run('account', signal => id ? updateAttendanceAccount(id, payload, signal) : createAttendanceAccount(payload, signal), saved => {
      setData(previous => previous && { ...previous, accounts: [saved] })
      setAction(null)
      setNotice(id ? '账号已更新' : '账号已创建')
    })
  }

  function removeAccount(id: string) {
    void run('account', signal => deleteAttendanceAccount(id, signal), () => {
      setData(previous => previous && { ...previous, accounts: [] })
      setAction(null)
      setNotice('账号已删除')
    })
  }

  const questionnaireAccount = data?.accounts[0] ?? null
  const devices = data ? deviceOptions(data.devices, data.config, data.course_data_flow_config) : []
  return <main className={styles.page}>
    <h1>考勤配置</h1>
    {notice && <p role="status" className={styles.notice}>{notice}</p>}
    {error && !action && <div className={styles.notice}>
      <p className={styles.error} role="alert">{error}</p>
      {!data && <button type="button" onClick={load}>重试</button>}
    </div>}
    {!data && !error && <p role="status">正在加载考勤配置…</p>}
    {data && flow && order && <div className={styles.grid}>
      <FlowPanel draft={flow} devices={devices} runners={stepRunners(data.course_data_flow_config)}
        busy={operation === 'flow'} disabled={operation !== null} change={setFlow} submit={saveFlow} />
      <OrderPanel draft={order} devices={devices} configured={data.config.service.order_operation_password_configured}
        busy={operation === 'order'} disabled={operation !== null} change={setOrder} submit={saveOrder} />
      <AccountPanel account={questionnaireAccount} disabled={operation !== null}
        edit={() => openAction({ kind: 'edit', account: questionnaireAccount })}
        remove={() => { if (questionnaireAccount) openAction({ kind: 'delete', account: questionnaireAccount }) }} />
    </div>}
    {action && <AccountDialog action={action} busy={operation === 'account'} error={error} close={() => openAction(null)}
      save={saveAccount} remove={removeAccount} />}
  </main>
}

export default function AttendanceConfigRoute({ account }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <ConfigPage key={generation} account={account} generation={generation} />
}
