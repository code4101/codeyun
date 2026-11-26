import type { CodexWorkloadResponse } from '@/api/codexSessions'
import { buildProjectColorKey, type HistoryColors } from './historyColors'
import { historyTimestamp as toTimestamp } from './historyIndex'
import { formatCount, formatDateTime } from './historyMessageModel'

const WORKLOAD_CHART_WIDTH = 1000;
const WORKLOAD_CHART_HEIGHT = 136;
const WORKLOAD_MAX_TICKS = 5;
const HOUR_MS = 3_600_000;
const DAY_MS = 86_400_000;
export const WORKLOAD_CHART_PADDING = {
  top: 10,
  right: 12,
  bottom: 26,
  left: 12,
};
export const WORKLOAD_GRANULARITY_OPTIONS: Array<{ label: string; value: CodexWorkloadGranularity }> = [
  { label: '实时区间', value: 'detail' },
  { label: '按天', value: 'day' },
  { label: '按周', value: 'week' },
  { label: '按月', value: 'month' },
];
const WORKLOAD_AGGREGATED_METRIC_OPTIONS = [
  { label: '轮次', value: 'turn_count' as const },
  { label: '累计工时', value: 'duration' as const },
  { label: '峰值并发', value: 'concurrency' as const },
];
export const WORKLOAD_METRIC_OPTIONS: Record<CodexWorkloadGranularity, Array<{ label: string; value: CodexWorkloadMetric }>> = {
  detail: [
    { label: '并发工作数', value: 'concurrency' },
    { label: '累计工时', value: 'duration' },
  ],
  day: WORKLOAD_AGGREGATED_METRIC_OPTIONS,
  week: WORKLOAD_AGGREGATED_METRIC_OPTIONS,
  month: WORKLOAD_AGGREGATED_METRIC_OPTIONS,
};

interface CodexWorkloadChartBar {
  key: string;
  clipId: string;
  x: number;
  y: number;
  width: number;
  height: number;
  title: string;
  slices: CodexWorkloadChartBarSlice[];
}

interface CodexWorkloadChartBarSlice {
  key: string;
  y: number;
  height: number;
  fill: string;
  title: string;
}

interface CodexWorkloadChartTick {
  key: string;
  x: number;
  label: string;
  showLabel?: boolean;
}

interface CodexWorkloadChartGuide {
  key: string;
  y: number;
  label: string;
}

export interface CodexWorkloadChartModel {
  viewBox: string;
  chartWidth: number;
  chartHeight: number;
  baselineY: number;
  bars: CodexWorkloadChartBar[];
  guides: CodexWorkloadChartGuide[];
  ticks: CodexWorkloadChartTick[];
  hasActivity: boolean;
  peakValue: number;
  unitLabel: string;
}

type CodexAggregatedWorkloadGranularity = 'day' | 'week' | 'month';
export type CodexWorkloadGranularity = 'detail' | CodexAggregatedWorkloadGranularity;
export type CodexWorkloadMetric = 'concurrency' | 'turn_count' | 'duration';
type CodexWorkloadTickUnit = 'hour' | 'day' | 'week' | 'month';

const formatWorkloadProjectLabel = (
  projectLabel?: string | null,
  projectSecondaryLabel?: string | null,
) => {
  const parts = [projectLabel, projectSecondaryLabel].filter(Boolean);
  return parts.join(' · ') || '未归类项目';
};

const buildWorkloadTurnProjectKey = (turn: CodexWorkloadResponse['turns'][number]) => (
  buildProjectColorKey(
    turn.project_label || turn.group_label,
    turn.project_secondary_label,
    turn.workspace_root,
    turn.group_label,
  ) || 'codex-default-project'
);

const startOfLocalDayMs = (timestamp: number) => {
  const date = new Date(timestamp);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
};

const startOfLocalWeekMs = (timestamp: number) => {
  const date = new Date(timestamp);
  const weekOffset = (date.getDay() + 6) % 7;
  date.setDate(date.getDate() - weekOffset);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
};

const startOfLocalMonthMs = (timestamp: number) => {
  const date = new Date(timestamp);
  date.setDate(1);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
};

const addLocalDays = (timestamp: number, days: number) => {
  const date = new Date(timestamp);
  date.setDate(date.getDate() + days);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
};

const addLocalWeeks = (timestamp: number, weeks: number) => addLocalDays(timestamp, weeks * 7);

const addLocalMonths = (timestamp: number, months: number) => {
  const date = new Date(timestamp);
  date.setMonth(date.getMonth() + months, 1);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
};

const isAggregatedWorkloadGranularity = (
  granularity: CodexWorkloadGranularity,
): granularity is CodexAggregatedWorkloadGranularity => granularity !== 'detail';

const getWorkloadGranularityLabel = (granularity: CodexWorkloadGranularity) => {
  if (granularity === 'day') return '天';
  if (granularity === 'week') return '周';
  if (granularity === 'month') return '月';
  return '实时区间';
};

const getWorkloadPeakLabel = (granularity: CodexWorkloadGranularity) => {
  if (granularity === 'day') return '单日峰值';
  if (granularity === 'week') return '单周峰值';
  if (granularity === 'month') return '单月峰值';
  return '峰值';
};

const startOfWorkloadBucketMs = (
  timestamp: number,
  granularity: CodexAggregatedWorkloadGranularity,
) => {
  if (granularity === 'day') return startOfLocalDayMs(timestamp);
  if (granularity === 'week') return startOfLocalWeekMs(timestamp);
  return startOfLocalMonthMs(timestamp);
};

const addWorkloadBuckets = (
  timestamp: number,
  granularity: CodexAggregatedWorkloadGranularity,
  count = 1,
) => {
  if (granularity === 'day') return addLocalDays(timestamp, count);
  if (granularity === 'week') return addLocalWeeks(timestamp, count);
  return addLocalMonths(timestamp, count);
};

const countWorkloadBuckets = (
  rangeStartMs: number,
  rangeEndExclusiveMs: number,
  granularity: CodexAggregatedWorkloadGranularity,
) => {
  let total = 0;
  for (
    let currentMs = rangeStartMs;
    currentMs < rangeEndExclusiveMs;
    currentMs = addWorkloadBuckets(currentMs, granularity, 1)
  ) {
    total += 1;
  }
  return Math.max(total, 1);
};

const getAllowedWorkloadTickUnits = (granularity: CodexWorkloadGranularity): CodexWorkloadTickUnit[] => {
  if (granularity === 'detail') return ['hour', 'day', 'week', 'month'];
  if (granularity === 'day') return ['day', 'week', 'month'];
  if (granularity === 'week') return ['week', 'month'];
  return ['month'];
};

const getPreferredWorkloadTickUnits = (
  totalRangeMs: number,
): Array<{ unit: CodexWorkloadTickUnit; penalty: number }> => {
  if (totalRangeMs <= DAY_MS) {
    return [{ unit: 'hour', penalty: 0 }];
  }
  if (totalRangeMs <= 7 * DAY_MS) {
    return [{ unit: 'day', penalty: 0 }];
  }
  if (totalRangeMs <= 60 * DAY_MS) {
    return [{ unit: 'week', penalty: 0 }];
  }
  return [
    { unit: 'month', penalty: 0 },
    { unit: 'week', penalty: 1.5 },
  ];
};

const getWorkloadTickStepCandidates = (unit: CodexWorkloadTickUnit) => {
  if (unit === 'hour') return [1, 2, 3, 4, 5, 6, 8, 12];
  if (unit === 'day') return [1, 2, 3, 4, 5, 7];
  if (unit === 'week') return [1, 2, 3, 4, 6, 8];
  return [1, 2, 3, 4, 6, 12];
};

const alignWorkloadTickBoundary = (timestamp: number, unit: CodexWorkloadTickUnit) => {
  const date = new Date(timestamp);
  if (unit === 'hour') {
    date.setMinutes(0, 0, 0);
    if (date.getTime() < timestamp) {
      date.setHours(date.getHours() + 1);
    }
    return date.getTime();
  }
  if (unit === 'day') {
    date.setHours(0, 0, 0, 0);
    if (date.getTime() < timestamp) {
      date.setDate(date.getDate() + 1);
    }
    return date.getTime();
  }
  if (unit === 'week') {
    const aligned = startOfLocalWeekMs(timestamp);
    return aligned < timestamp ? addLocalWeeks(aligned, 1) : aligned;
  }
  const aligned = startOfLocalMonthMs(timestamp);
  return aligned < timestamp ? addLocalMonths(aligned, 1) : aligned;
};

const addWorkloadTickStep = (timestamp: number, unit: CodexWorkloadTickUnit, step: number) => {
  if (unit === 'hour') {
    const date = new Date(timestamp);
    date.setHours(date.getHours() + step, 0, 0, 0);
    return date.getTime();
  }
  if (unit === 'day') return addLocalDays(timestamp, step);
  if (unit === 'week') return addLocalWeeks(timestamp, step);
  return addLocalMonths(timestamp, step);
};

const collectAlignedWorkloadTickTimestamps = (
  rangeStartMs: number,
  rangeEndMs: number,
  unit: CodexWorkloadTickUnit,
  step: number,
) => {
  const timestamps: number[] = [];
  for (
    let timestamp = alignWorkloadTickBoundary(rangeStartMs, unit);
    timestamp <= rangeEndMs;
    timestamp = addWorkloadTickStep(timestamp, unit, step)
  ) {
    timestamps.push(timestamp);
  }
  return timestamps;
};

const formatDateOnly = (timestamp: number) => {
  const date = new Date(timestamp);
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
};

const formatDurationHours = (hours: number) => {
  if (!Number.isFinite(hours)) return '0';
  return hours >= 10 ? hours.toFixed(1) : hours.toFixed(2).replace(/\.?0+$/, '');
};

const formatWorkloadMetricValue = (value: number, metric: CodexWorkloadMetric) => {
  if (metric === 'duration') {
    return formatDurationHours(value);
  }
  return String(Math.round(value));
};

const formatAverageWorkloadMetricValue = (value: number, metric: CodexWorkloadMetric) => {
  if (metric === 'duration') {
    return formatDurationHours(value);
  }
  if (!Number.isFinite(value)) return '0';
  if (Math.abs(value - Math.round(value)) < 0.01) {
    return String(Math.round(value));
  }
  return value >= 10
    ? value.toFixed(1).replace(/\.?0+$/, '')
    : value.toFixed(2).replace(/\.?0+$/, '');
};

const resolveWorkloadMetricUnit = (metric: CodexWorkloadMetric) => {
  if (metric === 'duration') return '小时';
  if (metric === 'turn_count') return '轮次';
  return '并发';
};

const toSecondsTimestamp = (timestampMs: number) => Number((timestampMs / 1000).toFixed(3));

const formatWorkloadTickLabel = (
  timestamp: number,
  unit: CodexWorkloadTickUnit,
) => {
  const date = new Date(toTimestamp(timestamp));
  if (Number.isNaN(date.getTime())) return '';
  if (unit === 'hour') {
    return [
      String(date.getHours()).padStart(2, '0'),
      String(date.getMinutes()).padStart(2, '0'),
    ].join(':');
  }
  if (unit === 'day' || unit === 'week') {
    return `${date.getMonth() + 1}/${date.getDate()}`;
  }
  if (unit === 'month') {
    return `${date.getFullYear()}/${date.getMonth() + 1}`;
  }
  return '';
};

const buildFallbackWorkloadTicks = (
  rangeStartMs: number,
  rangeEndMs: number,
  plotWidth: number,
  totalRangeMs: number,
  granularity: CodexWorkloadGranularity = 'detail',
) => {
  const fallbackUnit = getAllowedWorkloadTickUnits(granularity)[0] ?? 'day';
  const fallbackTickCount = 2;
  return Array.from({ length: fallbackTickCount }, (_, index) => {
    const ratio = index / (fallbackTickCount - 1);
    const timestamp = rangeStartMs + totalRangeMs * ratio;
    return {
      key: `fallback-${index}-${timestamp}`,
      x: WORKLOAD_CHART_PADDING.left + ratio * plotWidth,
      label: formatWorkloadTickLabel(timestamp, fallbackUnit),
    };
  });
};

const buildWorkloadChartTicks = (
  timestamps: number[],
  unit: CodexWorkloadTickUnit,
  rangeStartMs: number,
  plotWidth: number,
  totalRangeMs: number,
  step: number,
  maxLabels = timestamps.length,
) => {
  const visibleLabelIndexes = new Set<number>();
  if (timestamps.length <= maxLabels) {
    timestamps.forEach((_, index) => visibleLabelIndexes.add(index));
  } else {
    const labelStep = Math.max(1, Math.ceil(timestamps.length / maxLabels));
    for (let index = 0; index < timestamps.length; index += labelStep) {
      visibleLabelIndexes.add(index);
    }
    visibleLabelIndexes.add(timestamps.length - 1);
  }

  return timestamps.map((timestamp, index) => ({
    key: `aligned-${unit}-${step}-${timestamp}`,
    x: WORKLOAD_CHART_PADDING.left + ((timestamp - rangeStartMs) / totalRangeMs) * plotWidth,
    label: formatWorkloadTickLabel(timestamp, unit),
    showLabel: visibleLabelIndexes.has(index),
  }));
};

const buildForcedWorkloadTicks = (
  rangeStartMs: number,
  rangeEndMs: number,
  plotWidth: number,
  totalRangeMs: number,
  unit: CodexWorkloadTickUnit,
) => {
  const timestamps = collectAlignedWorkloadTickTimestamps(rangeStartMs, rangeEndMs, unit, 1);
  if (timestamps.length < 2) {
    return null;
  }
  return buildWorkloadChartTicks(
    timestamps,
    unit,
    rangeStartMs,
    plotWidth,
    totalRangeMs,
    1,
    WORKLOAD_MAX_TICKS,
  );
};

const buildAlignedWorkloadTicks = (
  rangeStartMs: number,
  rangeEndMs: number,
  plotWidth: number,
  totalRangeMs: number,
  granularity: CodexWorkloadGranularity = 'detail',
) => {
  if (granularity === 'day') {
    const weeklyTicks = buildForcedWorkloadTicks(
      rangeStartMs,
      rangeEndMs,
      plotWidth,
      totalRangeMs,
      'week',
    );
    if (weeklyTicks) return weeklyTicks;
  }

  if (granularity === 'week') {
    const monthlyTicks = buildForcedWorkloadTicks(
      rangeStartMs,
      rangeEndMs,
      plotWidth,
      totalRangeMs,
      'month',
    );
    if (monthlyTicks) return monthlyTicks;
  }

  const allowedUnits = getAllowedWorkloadTickUnits(granularity);
  const preferredUnits = getPreferredWorkloadTickUnits(totalRangeMs);
  const basePenalty = 4;
  const unitPenaltyMap = new Map<CodexWorkloadTickUnit, number>(
    preferredUnits.map(({ unit, penalty }) => [unit, penalty]),
  );
  const candidateUnits = [
    ...preferredUnits.map(item => item.unit).filter(unit => allowedUnits.includes(unit)),
    ...allowedUnits.filter(unit => !unitPenaltyMap.has(unit)),
  ];

  let bestCandidate: {
    unit: CodexWorkloadTickUnit;
    step: number;
    timestamps: number[];
    score: number;
  } | null = null;

  for (const unit of candidateUnits) {
    const penalty = unitPenaltyMap.get(unit) ?? basePenalty;
    for (const step of getWorkloadTickStepCandidates(unit)) {
      const timestamps = collectAlignedWorkloadTickTimestamps(rangeStartMs, rangeEndMs, unit, step);
      if (timestamps.length < 2) continue;
      const score = Math.abs(timestamps.length - 5) + penalty + step * 0.01;
      if (!bestCandidate || score < bestCandidate.score) {
        bestCandidate = { unit, step, timestamps, score };
      }
    }
  }

  if (!bestCandidate) {
    return buildFallbackWorkloadTicks(rangeStartMs, rangeEndMs, plotWidth, totalRangeMs, granularity);
  }

  return buildWorkloadChartTicks(
    bestCandidate.timestamps,
    bestCandidate.unit,
    rangeStartMs,
    plotWidth,
    totalRangeMs,
    bestCandidate.step,
  );
};

const buildWorkloadGuides = (
  peakValue: number,
  plotHeight: number,
  baselineY: number,
  metric: CodexWorkloadMetric,
) => {
  const safePeak = peakValue > 0 ? peakValue : 1;
  const candidates = [
    safePeak,
    safePeak / 2,
    ...(safePeak >= 1 ? [1] : []),
  ]
    .map(value => Number(value.toFixed(2)))
    .filter((value, index, array) => array.findIndex(item => Math.abs(item - value) < 0.01) === index)
    .sort((left, right) => right - left);
  return candidates.map((value) => ({
    key: String(value),
    y: baselineY - (value / safePeak) * plotHeight,
    label: formatWorkloadMetricValue(value, metric),
  }));
};

const buildWorkloadBucketTitleRange = (
  startMs: number,
  endExclusiveMs: number,
  granularity: CodexAggregatedWorkloadGranularity,
) => {
  if (granularity === 'day') {
    return formatDateOnly(startMs);
  }
  if (granularity === 'month') {
    const date = new Date(startMs);
    return `${date.getFullYear()}/${date.getMonth() + 1}`;
  }
  return `${formatDateOnly(startMs)} - ${formatDateOnly(endExclusiveMs - 1)}`;
};

const resolveSegmentWorkHours = (segment: CodexWorkloadResponse['segments'][number]) => (
  (segment.duration_seconds / 3600) * segment.concurrency
);

const calculateAggregatedWorkloadTotalValue = (
  data: CodexWorkloadResponse | null,
  granularity: CodexAggregatedWorkloadGranularity,
  metric: CodexWorkloadMetric,
) => {
  if (!data) return 0;
  if (metric === 'turn_count') {
    return data.turns.length;
  }
  if (metric === 'duration') {
    return data.turns.reduce((sum, turn) => sum + (turn.duration_seconds || 0) / 3600, 0);
  }

  const bucketPeaks = new Map<number, number>();
  data.segments.forEach((segment) => {
    const segmentStartMs = toTimestamp(segment.start_at);
    const segmentEndMs = toTimestamp(segment.end_at);
    for (
      let currentBucketStartMs = startOfWorkloadBucketMs(segmentStartMs, granularity);
      currentBucketStartMs < segmentEndMs;
      currentBucketStartMs = addWorkloadBuckets(currentBucketStartMs, granularity, 1)
    ) {
      bucketPeaks.set(
        currentBucketStartMs,
        Math.max(bucketPeaks.get(currentBucketStartMs) ?? 0, segment.concurrency),
      );
    }
  });

  return Array.from(bucketPeaks.values()).reduce((sum, value) => sum + value, 0);
};

export interface WorkloadBounds { startMs: number; endMs: number }
export type WorkloadDateRange = [Date, Date] | null

export function workloadBounds(workload: CodexWorkloadResponse | null): WorkloadBounds | null {
  if (!workload?.turns.length) return null
  const startMs = startOfLocalDayMs(Math.min(...workload.turns.map(turn => toTimestamp(turn.start_at))))
  const endMs = startOfLocalDayMs(Math.max(...workload.turns.map(turn =>
    Math.max(toTimestamp(turn.start_at), toTimestamp(turn.end_at) - 1))))
  return { startMs, endMs }
}

const buildDefaultWorkloadDateRange = (bounds: { startMs: number; endMs: number }): [Date, Date] => {
  const defaultEndMs = bounds.endMs;
  const defaultStartMs = Math.max(
    bounds.startMs,
    startOfLocalDayMs(addLocalMonths(addLocalDays(defaultEndMs, 1), -1)),
  );
  return [new Date(defaultStartMs), new Date(defaultEndMs)];
};

const selectWorkloadRange = (bounds: WorkloadBounds | null, dates: WorkloadDateRange) => {
  if (!bounds) return null;

  if (!dates) {
    return {
      startMs: bounds.startMs,
      endDayMs: bounds.endMs,
      endExclusiveMs: addLocalDays(bounds.endMs, 1),
    };
  }

  const rawStartMs = startOfLocalDayMs(dates[0].getTime());
  const rawEndMs = startOfLocalDayMs(dates[1].getTime());
  const startMs = Math.min(
    Math.max(rawStartMs, bounds.startMs),
    bounds.endMs,
  );
  const endDayMs = Math.max(
    startMs,
    Math.min(rawEndMs, bounds.endMs),
  );

  return {
    startMs,
    endDayMs,
    endExclusiveMs: addLocalDays(endDayMs, 1),
  };
}

export function clampWorkloadDates(dates: [Date, Date], bounds: WorkloadBounds): [Date, Date] {
  const range = selectWorkloadRange(bounds, dates)!
  return [new Date(range.startMs), new Date(range.endDayMs)]
}

export function resolveWorkloadDates(dates: WorkloadDateRange, bounds: WorkloadBounds | null): WorkloadDateRange {
  if (!bounds) return null
  return dates ? clampWorkloadDates(dates, bounds) : buildDefaultWorkloadDateRange(bounds)
}

const filterWorkloadData = (
  data: CodexWorkloadResponse | null,
  range: { startMs: number; endDayMs: number; endExclusiveMs: number } | null,
  granularity: CodexWorkloadGranularity,
  metric: CodexWorkloadMetric,
): CodexWorkloadResponse | null => {
  if (!data || !range) return data;

  const turns = data.turns
    .filter((turn) => {
      const turnStartMs = toTimestamp(turn.start_at);
      const turnEndMs = toTimestamp(turn.end_at);
      if (isAggregatedWorkloadGranularity(granularity) && metric === 'turn_count') {
        return turnStartMs >= range.startMs && turnStartMs < range.endExclusiveMs;
      }
      return turnEndMs > range.startMs && turnStartMs < range.endExclusiveMs;
    })
    .map((turn) => {
      const turnStartMs = toTimestamp(turn.start_at);
      const turnEndMs = toTimestamp(turn.end_at);
      const clippedStartMs = Math.max(turnStartMs, range.startMs);
      const clippedEndMs = Math.min(turnEndMs, range.endExclusiveMs);
      return {
        ...turn,
        start_at: toSecondsTimestamp(clippedStartMs),
        end_at: toSecondsTimestamp(Math.max(clippedEndMs, clippedStartMs)),
        duration_seconds: Math.max((clippedEndMs - clippedStartMs) / 1000, 0),
      };
    });

  const segments = data.segments
    .filter((segment) => {
      const segmentStartMs = toTimestamp(segment.start_at);
      const segmentEndMs = toTimestamp(segment.end_at);
      return segmentEndMs > range.startMs && segmentStartMs < range.endExclusiveMs;
    })
    .map((segment) => {
      const segmentStartMs = toTimestamp(segment.start_at);
      const segmentEndMs = toTimestamp(segment.end_at);
      const clippedStartMs = Math.max(segmentStartMs, range.startMs);
      const clippedEndMs = Math.min(segmentEndMs, range.endExclusiveMs);
      return {
        ...segment,
        start_at: toSecondsTimestamp(clippedStartMs),
        end_at: toSecondsTimestamp(Math.max(clippedEndMs, clippedStartMs)),
        duration_seconds: Math.max((clippedEndMs - clippedStartMs) / 1000, 0),
      };
    })
    .filter(segment => segment.duration_seconds > 0);

  return {
    ...data,
    total_turns: turns.length,
    total_threads: new Set(turns.map(turn => turn.thread_id)).size,
    max_concurrency: Math.max(0, ...segments.map(segment => segment.concurrency)),
    time_range_start: turns.length ? Math.min(...turns.map(turn => Number(turn.start_at))) : null,
    time_range_end: turns.length ? Math.max(...turns.map(turn => Number(turn.end_at))) : null,
    turns,
    segments,
  };
};

const buildWorkloadChartModel = (
  data: CodexWorkloadResponse | null,
  granularity: CodexWorkloadGranularity,
  metric: CodexWorkloadMetric,
  projectColor: HistoryColors['project'],
): CodexWorkloadChartModel | null => {
  if (!data) {
    return null;
  }

  const chartWidth = WORKLOAD_CHART_WIDTH;
  const chartHeight = WORKLOAD_CHART_HEIGHT;
  const plotWidth = chartWidth - WORKLOAD_CHART_PADDING.left - WORKLOAD_CHART_PADDING.right;
  const plotHeight = chartHeight - WORKLOAD_CHART_PADDING.top - WORKLOAD_CHART_PADDING.bottom;
  const baselineY = WORKLOAD_CHART_PADDING.top + plotHeight;
  const rangeStart = data.time_range_start ?? data.segments[0]?.start_at ?? data.turns[0]?.start_at ?? null;
  const rangeEnd = data.time_range_end ?? data.segments[data.segments.length - 1]?.end_at ?? data.turns[data.turns.length - 1]?.end_at ?? null;
  if (rangeStart === null || rangeEnd === null) {
    return {
      viewBox: `0 0 ${chartWidth} ${chartHeight}`,
      chartWidth,
      chartHeight,
      baselineY,
      bars: [],
      guides: [],
      ticks: [],
      hasActivity: false,
      peakValue: 0,
      unitLabel: resolveWorkloadMetricUnit(metric),
    };
  }

  const normalizedTurns = data.turns.map(turn => ({
    ...turn,
    startMs: toTimestamp(turn.start_at),
    endMs: toTimestamp(turn.end_at),
    projectKey: buildWorkloadTurnProjectKey(turn),
    projectPrimaryLabel: turn.project_label || turn.group_label,
    projectSecondaryLabel: turn.project_secondary_label,
    projectLabel: formatWorkloadProjectLabel(turn.project_label, turn.project_secondary_label),
  }));

  if (isAggregatedWorkloadGranularity(granularity)) {
    const bucketRangeStartMs = startOfWorkloadBucketMs(toTimestamp(rangeStart), granularity);
    const bucketRangeEndExclusiveMs = addWorkloadBuckets(
      startOfWorkloadBucketMs(Math.max(bucketRangeStartMs, toTimestamp(rangeEnd) - 1), granularity),
      granularity,
      1,
    );
    const totalRangeMs = Math.max(bucketRangeEndExclusiveMs - bucketRangeStartMs, DAY_MS);
    const buckets = new Map<number, {
      startMs: number;
      endMs: number;
      total: number;
      projects: Map<string, { key: string; label: string; count: number; fill: string }>;
    }>();

    for (
      let currentMs = bucketRangeStartMs;
      currentMs < bucketRangeEndExclusiveMs;
      currentMs = addWorkloadBuckets(currentMs, granularity, 1)
    ) {
      buckets.set(currentMs, {
        startMs: currentMs,
        endMs: addWorkloadBuckets(currentMs, granularity, 1),
        total: 0,
        projects: new Map(),
      });
    }

    const ensureBucketProject = (
      bucket: {
        projects: Map<string, { key: string; label: string; count: number; fill: string }>;
      },
      turn: typeof normalizedTurns[number],
    ) => {
      const existing = bucket.projects.get(turn.projectKey);
      if (existing) return existing;
      const created = {
        key: turn.projectKey,
        label: turn.projectLabel,
        count: 0,
        fill: projectColor(turn.projectKey, turn.projectPrimaryLabel, turn.projectSecondaryLabel),
      };
      bucket.projects.set(turn.projectKey, created);
      return created;
    };

    if (metric === 'turn_count') {
      normalizedTurns.forEach((turn) => {
        const bucket = buckets.get(startOfWorkloadBucketMs(turn.startMs, granularity));
        if (!bucket) return;
        bucket.total += 1;
        ensureBucketProject(bucket, turn).count += 1;
      });
    } else if (metric === 'duration') {
      normalizedTurns.forEach((turn) => {
        for (
          let currentBucketStartMs = startOfWorkloadBucketMs(turn.startMs, granularity);
          currentBucketStartMs < turn.endMs;
          currentBucketStartMs = addWorkloadBuckets(currentBucketStartMs, granularity, 1)
        ) {
          const bucket = buckets.get(currentBucketStartMs);
          if (!bucket) continue;
          const bucketEndMs = addWorkloadBuckets(currentBucketStartMs, granularity, 1);
          const overlapMs = Math.max(0, Math.min(turn.endMs, bucketEndMs) - Math.max(turn.startMs, currentBucketStartMs));
          if (!overlapMs) continue;
          const overlapHours = overlapMs / HOUR_MS;
          bucket.total += overlapHours;
          ensureBucketProject(bucket, turn).count += overlapHours;
        }
      });
    } else {
      data.segments.forEach((segment) => {
        const segmentStartMs = toTimestamp(segment.start_at);
        const segmentEndMs = toTimestamp(segment.end_at);
        for (
          let currentBucketStartMs = startOfWorkloadBucketMs(segmentStartMs, granularity);
          currentBucketStartMs < segmentEndMs;
          currentBucketStartMs = addWorkloadBuckets(currentBucketStartMs, granularity, 1)
        ) {
          const bucket = buckets.get(currentBucketStartMs);
          if (!bucket || segment.concurrency <= bucket.total) continue;
          bucket.total = segment.concurrency;
          bucket.projects.clear();
          normalizedTurns
            .filter(turn => turn.startMs < segmentEndMs && turn.endMs > segmentStartMs)
            .forEach((turn) => {
              ensureBucketProject(bucket, turn).count += 1;
            });
        }
      });
    }

    const peakValue = Math.max(0, ...Array.from(buckets.values()).map(bucket => bucket.total));
    const normalizedPeak = peakValue > 0 ? peakValue : 1;
    const bars = Array.from(buckets.values())
      .filter(bucket => bucket.total > 0)
      .map((bucket, index) => {
        const rawX = WORKLOAD_CHART_PADDING.left + ((bucket.startMs - bucketRangeStartMs) / totalRangeMs) * plotWidth;
        const rawWidth = ((bucket.endMs - bucket.startMs) / totalRangeMs) * plotWidth;
        const gap = Math.min(8, rawWidth * 0.28);
        const x = rawX + gap / 2;
        const width = Math.max(rawWidth - gap, 4);
        const height = (bucket.total / normalizedPeak) * plotHeight;
        const y = baselineY - height;
        const bucketRangeLabel = buildWorkloadBucketTitleRange(bucket.startMs, bucket.endMs, granularity);
        const projectSlices = Array.from(bucket.projects.values())
          .sort((left, right) => (
            left.count === right.count
              ? (
                  left.label === right.label
                    ? left.key.localeCompare(right.key)
                    : left.label.localeCompare(right.label, 'zh-CN')
                )
              : right.count - left.count
          ));
        let currentY = baselineY;
        const slices = projectSlices.map((project, sliceIndex) => {
          const sliceHeight = sliceIndex === projectSlices.length - 1
            ? Math.max(currentY - y, 0)
            : (project.count / normalizedPeak) * plotHeight;
          const sliceY = currentY - sliceHeight;
          currentY = sliceY;
          const projectValueText = `${formatWorkloadMetricValue(project.count, metric)} ${resolveWorkloadMetricUnit(metric)}`;
          return {
            key: `${bucket.startMs}-${project.key}`,
            y: sliceY,
            height: sliceHeight,
            fill: project.fill,
            title: `${project.label}：${projectValueText}\n${bucketRangeLabel}`,
          };
        });
        const totalValueText = `${formatWorkloadMetricValue(bucket.total, metric)} ${resolveWorkloadMetricUnit(metric)}`;
        const breakdown = projectSlices
          .map(project => `${project.label} ${formatWorkloadMetricValue(project.count, metric)}`)
          .join('，');
        return {
          key: `${granularity}-${bucket.startMs}-${index}`,
          clipId: `codex-workload-clip-${granularity}-${index}`,
          x,
          y,
          width,
          height,
          title: `${bucketRangeLabel}：${totalValueText}${breakdown ? `（${breakdown}）` : ''}`,
          slices,
        };
      });

    return {
      viewBox: `0 0 ${chartWidth} ${chartHeight}`,
      chartWidth,
      chartHeight,
      baselineY,
      bars,
      guides: buildWorkloadGuides(peakValue, plotHeight, baselineY, metric),
      ticks: buildAlignedWorkloadTicks(bucketRangeStartMs, bucketRangeEndExclusiveMs - 1, plotWidth, totalRangeMs, granularity),
      hasActivity: bars.length > 0,
      peakValue,
      unitLabel: resolveWorkloadMetricUnit(metric),
    };
  }

  const rangeStartMs = toTimestamp(rangeStart);
  const rangeEndMs = toTimestamp(rangeEnd);
  const totalRangeMs = Math.max(rangeEndMs - rangeStartMs, 1_000);
  const peakValue = metric === 'duration'
    ? Math.max(0, ...data.segments.map(resolveSegmentWorkHours), 0)
    : Math.max(data.max_concurrency, 1);
  const normalizedPeak = peakValue > 0 ? peakValue : 1;
  const bars = data.segments.map((segment, index) => {
    const startMs = toTimestamp(segment.start_at);
    const endMs = toTimestamp(segment.end_at);
    const x = WORKLOAD_CHART_PADDING.left + ((startMs - rangeStartMs) / totalRangeMs) * plotWidth;
    const rawWidth = ((endMs - startMs) / totalRangeMs) * plotWidth;
    const width = Math.max(rawWidth, 2);
    const segmentValue = metric === 'duration'
      ? resolveSegmentWorkHours(segment)
      : segment.concurrency;
    const height = (segmentValue / normalizedPeak) * plotHeight;
    const y = baselineY - height;
    const activeProjects = new Map<string, {
      key: string;
      label: string;
      count: number;
      fill: string;
    }>();
    normalizedTurns
      .filter(turn => turn.startMs < endMs && turn.endMs > startMs)
      .forEach((turn) => {
        const existing = activeProjects.get(turn.projectKey);
        const projectContribution = metric === 'duration' ? segment.duration_seconds / 3600 : 1;
        if (existing) {
          existing.count += projectContribution;
          return;
        }
        activeProjects.set(turn.projectKey, {
          key: turn.projectKey,
          label: turn.projectLabel,
          count: projectContribution,
          fill: projectColor(turn.projectKey, turn.projectPrimaryLabel, turn.projectSecondaryLabel),
        });
      });
    const projectSlices = Array.from(activeProjects.values())
      .sort((left, right) => (
        left.count === right.count
          ? (
              left.label === right.label
                ? left.key.localeCompare(right.key)
                : left.label.localeCompare(right.label, 'zh-CN')
            )
          : right.count - left.count
      ));
    let currentY = baselineY;
    const slices = projectSlices.length
      ? projectSlices.map((project, sliceIndex) => {
          const sliceHeight = sliceIndex === projectSlices.length - 1
            ? Math.max(currentY - y, 0)
            : (project.count / normalizedPeak) * plotHeight;
          const sliceY = currentY - sliceHeight;
          currentY = sliceY;
          const projectValueText = `${formatWorkloadMetricValue(project.count, metric)} ${resolveWorkloadMetricUnit(metric)}`;
          return {
            key: `${segment.start_at}-${segment.end_at}-${project.key}`,
            y: sliceY,
            height: sliceHeight,
            fill: project.fill,
            title: `${project.label}：${projectValueText}\n${formatDateTime(segment.start_at)} - ${formatDateTime(segment.end_at)}`,
          };
        })
      : [{
          key: `${segment.start_at}-${segment.end_at}-fallback`,
          y,
          height,
          fill: projectColor(),
          title: `${formatDateTime(segment.start_at)} - ${formatDateTime(segment.end_at)}：${formatWorkloadMetricValue(segmentValue, metric)} ${resolveWorkloadMetricUnit(metric)}`,
        }];
    const breakdown = projectSlices
      .map(project => `${project.label} ${formatWorkloadMetricValue(project.count, metric)}`)
      .join('，');
    return {
      key: `${segment.start_at}-${segment.end_at}-${index}`,
      clipId: `codex-workload-clip-${index}`,
      x,
      y,
      width,
      height,
      title: `${formatDateTime(segment.start_at)} - ${formatDateTime(segment.end_at)}：${formatWorkloadMetricValue(segmentValue, metric)} ${resolveWorkloadMetricUnit(metric)}${breakdown ? `（${breakdown}）` : ''}`,
      slices,
    };
  });

  return {
    viewBox: `0 0 ${chartWidth} ${chartHeight}`,
    chartWidth,
    chartHeight,
    baselineY,
    bars,
    guides: buildWorkloadGuides(peakValue, plotHeight, baselineY, metric),
    ticks: buildAlignedWorkloadTicks(rangeStartMs, rangeEndMs, plotWidth, totalRangeMs),
    hasActivity: bars.length > 0,
    peakValue,
    unitLabel: resolveWorkloadMetricUnit(metric),
  };
};

export function projectWorkload(workload: CodexWorkloadResponse | null, bounds: WorkloadBounds | null, dates: WorkloadDateRange,
  workloadGranularity: CodexWorkloadGranularity, workloadMetric: CodexWorkloadMetric, projectColor: HistoryColors['project'],
) {
  const selectedWorkloadRange = selectWorkloadRange(bounds, dates);
  const scopedWorkload = filterWorkloadData(workload, selectedWorkloadRange, workloadGranularity, workloadMetric);
  const workloadChartModel = buildWorkloadChartModel(scopedWorkload, workloadGranularity, workloadMetric, projectColor);

  const workloadModeDescription = (() => {
    if (!isAggregatedWorkloadGranularity(workloadGranularity)) {
      return workloadMetric === 'duration'
        ? '按实时区间统计累计工时'
        : '按单轮“用户消息 -> 助手最后一条消息”统计并发工作数';
    }
    const metricLabel = workloadMetric === 'duration'
      ? '累计工时'
      : workloadMetric === 'turn_count'
        ? '轮次'
        : '峰值并发';
    return `按${getWorkloadGranularityLabel(workloadGranularity)}统计${metricLabel}`;
  })();
  const workloadAveragePrefix = (() => {
    if (workloadGranularity === 'day') return '日均';
    if (workloadGranularity === 'week') return '周均';
    if (workloadGranularity === 'month') return '月均';
    return '平均';
  })();
  const workloadPeakLabel = getWorkloadPeakLabel(workloadGranularity);
  const workloadAggregatedBucketCount = (() => {
    if (!isAggregatedWorkloadGranularity(workloadGranularity) || !selectedWorkloadRange) {
      return 0;
    }
    return countWorkloadBuckets(
      selectedWorkloadRange.startMs,
      selectedWorkloadRange.endExclusiveMs,
      workloadGranularity,
    );
  })();
  const workloadAggregatedTotalValue = (() => {
    if (!isAggregatedWorkloadGranularity(workloadGranularity)) return 0;
    return calculateAggregatedWorkloadTotalValue(
      scopedWorkload,
      workloadGranularity,
      workloadMetric,
    );
  })();
  const workloadPrimaryStatLabel = (() => {
    if (isAggregatedWorkloadGranularity(workloadGranularity)) {
      if (workloadMetric === 'duration') {
        return '累计工时';
      }
      if (workloadMetric === 'turn_count') {
        return '累计轮次';
      }
      return '峰值并发和';
    }
    if (workloadMetric === 'duration') {
      return '累计工时';
    }
    return '轮次';
  })();
  const workloadPrimaryStatValue = (() => {
    if (!scopedWorkload) return '0';
    if (isAggregatedWorkloadGranularity(workloadGranularity)) {
      return `${formatWorkloadMetricValue(workloadAggregatedTotalValue, workloadMetric)} ${resolveWorkloadMetricUnit(workloadMetric)}`;
    }
    if (workloadMetric === 'duration') {
      const totalHours = scopedWorkload.turns.reduce((sum, turn) => sum + (turn.duration_seconds || 0) / 3600, 0);
      return `${formatDurationHours(totalHours)} 小时`;
    }
    return formatCount(scopedWorkload.total_turns);
  })();
  const workloadSecondaryStatLabel = (() => {
    if (!isAggregatedWorkloadGranularity(workloadGranularity)) {
      return workloadPeakLabel;
    }
    if (workloadMetric === 'duration') {
      return `${workloadAveragePrefix}工时`;
    }
    if (workloadMetric === 'turn_count') {
      return `${workloadAveragePrefix}轮次`;
    }
    return `${workloadAveragePrefix}峰值并发`;
  })();
  const workloadSecondaryStatValue = (() => {
    if (!isAggregatedWorkloadGranularity(workloadGranularity)) {
      return `${formatWorkloadMetricValue(workloadChartModel?.peakValue ?? 0, workloadMetric)} ${workloadChartModel?.unitLabel ?? resolveWorkloadMetricUnit(workloadMetric)}`;
    }
    const bucketCount = workloadAggregatedBucketCount;
    const averageValue = bucketCount > 0 ? workloadAggregatedTotalValue / bucketCount : 0;
    return `${formatAverageWorkloadMetricValue(averageValue, workloadMetric)} ${resolveWorkloadMetricUnit(workloadMetric)}`;
  })();

  return {
    chart: workloadChartModel, description: workloadModeDescription, threads: formatCount(scopedWorkload?.total_threads),
    primary: { label: workloadPrimaryStatLabel, value: workloadPrimaryStatValue },
    secondary: { label: workloadSecondaryStatLabel, value: workloadSecondaryStatValue },
  };
}
