import type { JsonBodyProjection } from '../web/forward-python.mts'

export const accountUsagePath = '/api/resources/account-usage'

type UsagePart = { label: string; count: number; bytes: number; retained_bytes: number }
type UsageMeasurement = {
  key: string
  title: string
  resource_count: number
  file_bytes: number
  external_reference_bytes: number
  unknown_external_size_count: number
  unavailable_count: number
  parts: UsagePart[]
}
type AccountUsageMeasurement = {
  owner_id: number
  generated_at: number
  categories: UsageMeasurement[]
  notes: string[]
}

/** Aggregate logical bytes from this account's authorized provider measurements. */
export const accountUsageProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.account-usage-snapshot+json',
  nativeHeader: 'X-CodeYun-Account-Usage',
  maxBytes: 64 * 1024,
  loopbackOnly: true,
  transform(body) {
    const measurement = body as AccountUsageMeasurement
    let totalBytes = 0
    const categories = measurement.categories.map(category => {
      let dataBytes = 0
      let retainedBytes = 0
      for (const part of category.parts) {
        dataBytes += part.bytes
        retainedBytes += part.retained_bytes
      }
      const total = dataBytes + category.file_bytes
      totalBytes += total
      return { ...category, data_bytes: dataBytes, retained_bytes: retainedBytes, total_bytes: total }
    })
    return { ...measurement, categories, total_bytes: totalBytes }
  },
}
