import type { JsonBodyProjection } from '../web/forward-python.mts'

export const calendarWorkloadPath = '/api/notes/calendar/workload'

function dailyTotals(value: unknown): value is Record<string, number> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.values(value).every(seconds => typeof seconds === 'number' && Number.isFinite(seconds))
}

/** Build the public calendar view from the authenticated, owner-scoped aggregates. */
export const calendarWorkloadProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.calendar-workload-snapshot+json',
  nativeHeader: 'X-CodeYun-Calendar-Workload',
  maxBytes: 512 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { timezone, archived_day_seconds: archived, lingnet_day_seconds: live, lingnet_available: available } = body as {
      timezone?: unknown
      archived_day_seconds?: unknown
      lingnet_day_seconds?: unknown
      lingnet_available?: unknown
    }
    if (typeof timezone !== 'string' || typeof available !== 'boolean' || !dailyTotals(archived) || !dailyTotals(live)) {
      throw new Error('Invalid calendar workload snapshot')
    }
    return {
      source: 'calendar',
      timezone,
      // The frozen history wins on overlap so the same run is never counted twice.
      day_seconds: { ...live, ...archived },
      codex_history_days: Object.keys(archived).sort(),
      lingnet_available: available,
    }
  },
}
