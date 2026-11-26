import { fetchCodexWorkloadForEntry, type CodexWorkloadTurn, type CodexWorkloadResponse } from '@/api/codexSessions'
import type { Device } from '@/api/deviceEntries'
import { ALL_HISTORY_DEVICES, historyTimestamp as toTimestamp, type HistorySource } from './historyIndex'
import { extractErrorMessage } from './historyMessageModel'

const CODEX_REMOTE_WORKLOAD_SOFT_TIMEOUT_MS = 6000

interface CodexDeviceSource {
  source_entry_id?: string;
  source_device_name?: string;
  source_root_dir?: string;
}

type CodexWorkloadTurnView = CodexWorkloadTurn & CodexDeviceSource;
type CodexWorkloadView = Omit<CodexWorkloadResponse, 'turns'> & {
  turns: CodexWorkloadTurnView[];
  root_dirs?: string[];
};

const formatDeviceLabel = (device?: Pick<Device, 'name' | 'device_id'> | null) => (
  device?.name || device?.device_id || ''
);

const getCodexWorkloadTimeoutMs = (device: Device) => (
  device.mode === 'remote' ? CODEX_REMOTE_WORKLOAD_SOFT_TIMEOUT_MS : undefined
);

const toSecondTimestamp = (value?: number | string | null) => toTimestamp(value) / 1000;

const buildWorkloadSegmentsFromTurns = (turns: CodexWorkloadTurnView[]): CodexWorkloadResponse['segments'] => {
  if (!turns.length) return [];

  const startCounts = new Map<number, number>();
  const endCounts = new Map<number, number>();
  const points = new Set<number>();
  turns.forEach((turn) => {
    const startAt = Number(turn.start_at || 0);
    const endAt = Math.max(Number(turn.end_at || startAt), startAt);
    startCounts.set(startAt, (startCounts.get(startAt) ?? 0) + 1);
    endCounts.set(endAt, (endCounts.get(endAt) ?? 0) + 1);
    points.add(startAt);
    points.add(endAt);
  });

  const sortedPoints = Array.from(points).sort((left, right) => left - right);
  const segments: CodexWorkloadResponse['segments'] = [];
  let concurrency = 0;
  sortedPoints.slice(0, -1).forEach((point, index) => {
    concurrency = Math.max(0, concurrency - (endCounts.get(point) ?? 0) + (startCounts.get(point) ?? 0));
    const nextPoint = sortedPoints[index + 1];
    if (nextPoint <= point || concurrency <= 0) return;
    segments.push({
      start_at: point,
      end_at: nextPoint,
      duration_seconds: nextPoint - point,
      concurrency,
    });
  });
  return segments;
};

const buildMergedWorkload = (
  entries: Array<{ device: Device; workload: CodexWorkloadResponse }>,
): CodexWorkloadView => {
  const rootDirs = Array.from(new Set(entries.map(item => item.workload.root_dir).filter(Boolean)));
  const turns = entries.flatMap(({ device, workload: itemWorkload }) => (
    itemWorkload.turns.map((turn) => ({
      ...turn,
      id: `${device.id}:${turn.id}`,
      source_entry_id: device.id,
      source_device_name: formatDeviceLabel(device),
      source_root_dir: itemWorkload.root_dir || undefined,
    }))
  )).sort((left, right) => (
    toTimestamp(left.start_at) - toTimestamp(right.start_at)
    || left.source_entry_id.localeCompare(right.source_entry_id)
    || (left.thread_id ?? '').localeCompare(right.thread_id ?? '')
    || (left.turn_index ?? 0) - (right.turn_index ?? 0)
  ));
  const segments = buildWorkloadSegmentsFromTurns(turns);
  return {
    root_dir: rootDirs.length === 1 ? rootDirs[0] : `${entries.length} 台设备各自默认 .codex`,
    total_threads: new Set(turns.map(turn => `${turn.source_entry_id}:${turn.thread_id}`)).size,
    total_turns: turns.length,
    skipped_threads: entries.reduce((sum, item) => sum + (item.workload.skipped_threads || 0), 0),
    max_concurrency: Math.max(0, ...segments.map(segment => segment.concurrency)),
    time_range_start: turns.length ? Math.min(...turns.map(turn => toSecondTimestamp(turn.start_at))) : null,
    time_range_end: turns.length ? Math.max(...turns.map(turn => toSecondTimestamp(turn.end_at))) : null,
    turns,
    segments,
    root_dirs: rootDirs,
  };
};

type CodexDeviceRequestFailure = {
  device: Device;
  error: unknown;
};

const createDeviceRequestFailure = (device: Device, error: unknown): CodexDeviceRequestFailure => ({
  device,
  error,
});

const compactFailureReason = (value: string, maxLength = 80) => {
  const compact = value.replace(/\s+/g, ' ').trim();
  if (compact.length <= maxLength) return compact;
  return `${compact.slice(0, maxLength)}...`;
};

const formatDeviceFailureDetails = (results: PromiseSettledResult<unknown>[], fallback: string) => {
  const rejected = results.filter((item): item is PromiseRejectedResult => item.status === 'rejected');
  if (!rejected.length) return '';

  const details = rejected.map((item, index) => {
    const reason = item.reason as Partial<CodexDeviceRequestFailure> | undefined;
    const device = reason?.device;
    const error = reason?.error ?? item.reason;
    const deviceLabel = formatDeviceLabel(device) || device?.id || `第 ${index + 1} 台设备`;
    const message = compactFailureReason(extractErrorMessage(error, fallback));
    return `${deviceLabel}（${message}）`;
  });
  return `${rejected.length} 台设备读取失败：${details.join('；')}`;
};

/** All-device aggregation waits independently for each device and preserves the online results. */
export async function readHistoryWorkload(source: HistorySource, signal: AbortSignal): Promise<CodexWorkloadResponse> {
  if (source.entryId !== ALL_HISTORY_DEVICES) {
    return fetchCodexWorkloadForEntry(source.devices[0]!.id, { rootDir: source.rootDir, signal })
  }
  const results = await Promise.allSettled(source.devices.map(async device => {
    try {
      const workload = await fetchCodexWorkloadForEntry(device.id, { timeoutMs: getCodexWorkloadTimeoutMs(device), signal })
      return { device, workload }
    } catch (error) {
      throw createDeviceRequestFailure(device, error)
    }
  }))
  signal.throwIfAborted()
  const fulfilled = results.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])
  if (!fulfilled.length) throw new Error(formatDeviceFailureDetails(results, '读取 Codex 工作强度失败') || '读取 Codex 工作强度失败')
  return buildMergedWorkload(fulfilled)
}
