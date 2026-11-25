import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { fetchAttendanceWjxDataSheetLocation } from '@/api/attendance'
import type { ReactRouteServices } from '@/router/reactRoute'

export default function QuestionnaireDataRoute({ account, navigation }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const [attempt, setAttempt] = useState(0)
  const [failed, setFailed] = useState<{ generation: number; attempt: number; message: string } | null>(null)

  useEffect(() => {
    const request = new AbortController()
    const isCurrent = () => !request.signal.aborted && generation === account.getGeneration()
    void fetchAttendanceWjxDataSheetLocation(request.signal).then(location => {
      if (!isCurrent()) return
      const query = new URLSearchParams({ sheet: String(location.sheet_id) })
      navigation.replace(`/workbook/${location.workbook_id}?${query}`)
    }).catch(error => {
      if (isCurrent()) setFailed({ generation, attempt, message: errorMessage(error) || '打开问卷数据表失败' })
    })
    return () => request.abort()
  }, [account, navigation, generation, attempt])

  if (failed?.generation === generation && failed.attempt === attempt) {
    return <section>
      <p role="alert">{failed.message}</p>
      <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button>
    </section>
  }
  return <p role="status">正在打开问卷数据表…</p>
}
