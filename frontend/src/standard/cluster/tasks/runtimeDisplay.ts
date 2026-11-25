import type { RuntimeItem } from '@/api/runtime'

export function getRuntimeNextRunAt(item: RuntimeItem): string {
  const value = item.schedule_status?.next_run_at || item.next_run_at || item.status?.next_run_at || item.raw?.next_run_at || '';
  return typeof value === 'string' ? value : '';
}

function getRuntimeNextRunTime(item: RuntimeItem): number {
  const nextRunAt = getRuntimeNextRunAt(item);
  if (!nextRunAt) return Number.POSITIVE_INFINITY;
  const time = new Date(nextRunAt).getTime();
  return Number.isFinite(time) ? time : Number.POSITIVE_INFINITY;
}

function isRuntimeJobEnabledForSort(item: RuntimeItem): boolean {
  if (item.source === 'builtin') return Boolean(item.enabled);
  return Boolean(item.schedule || item.schedule_label || getRuntimeNextRunAt(item) || item.active || item.status?.running);
}

export function compareRuntimeJobs(a: RuntimeItem, b: RuntimeItem): number {
  const activeDiff = Number(Boolean(b.active || b.status?.running)) - Number(Boolean(a.active || a.status?.running));
  if (activeDiff) return activeDiff;

  const enabledDiff = Number(isRuntimeJobEnabledForSort(b)) - Number(isRuntimeJobEnabledForSort(a));
  if (enabledDiff) return enabledDiff;

  const aNext = getRuntimeNextRunTime(a);
  const bNext = getRuntimeNextRunTime(b);
  const aHasNext = Number.isFinite(aNext);
  const bHasNext = Number.isFinite(bNext);
  if (aHasNext !== bHasNext) return aHasNext ? -1 : 1;
  if (aHasNext && aNext !== bNext) return aNext - bNext;

  return (a.order || 0) - (b.order || 0);
}

export const pad2 = (value: number) => String(value).padStart(2, '0');

export const formatRuntimeNextTrigger = (item: RuntimeItem) => {
  const nextRunAt = getRuntimeNextRunAt(item);
  if (!nextRunAt) return '';

  const date = new Date(nextRunAt);
  if (!Number.isFinite(date.getTime())) return '';

  const now = new Date();
  const time = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  const isSameDate = date.getFullYear() === now.getFullYear()
    && date.getMonth() === now.getMonth()
    && date.getDate() === now.getDate();
  const isWithinNext24Hours = date.getTime() >= now.getTime()
    && date.getTime() - now.getTime() < 24 * 60 * 60 * 1000;
  if (isSameDate || isWithinNext24Hours) return time;

  const monthDayTime = `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${time}`;
  if (date.getFullYear() === now.getFullYear()) return monthDayTime;
  return `${date.getFullYear()}-${monthDayTime}`;
};

export const getRuntimeNextTriggerTitle = (item: RuntimeItem) => {
  const nextRunAt = getRuntimeNextRunAt(item);
  if (!nextRunAt) return '';
  const date = new Date(nextRunAt);
  return Number.isFinite(date.getTime()) ? date.toLocaleString() : nextRunAt;
};

export const runtimeQueueRecordName = (item: Record<string, any>) => {
  const metadata = item?.metadata || {};
  return item?.display_name || metadata.title || metadata.task_title || item?.name || item?.id;
};

const formatQueueRecordTimestamp = (value: unknown) => {
  if (value === null || value === undefined || value === '') return '';
  const raw = typeof value === 'number' ? value * 1000 : value;
  const date = new Date(raw as any);
  if (!Number.isFinite(date.getTime())) return '';

  const now = new Date();
  const time = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  const sameDate = date.getFullYear() === now.getFullYear()
    && date.getMonth() === now.getMonth()
    && date.getDate() === now.getDate();
  if (sameDate) return time;

  const monthDayTime = `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${time}`;
  if (date.getFullYear() === now.getFullYear()) return monthDayTime;
  return `${date.getFullYear()}-${monthDayTime}`;
};

export const getQueueRecordFinishedLabel = (item: Record<string, any>) => (
  formatQueueRecordTimestamp(item?.finished_at) || item?.status || '完成'
);

export const getQueueRecordTimeTitle = (value: unknown) => {
  if (value === null || value === undefined || value === '') return '';
  const raw = typeof value === 'number' ? value * 1000 : value;
  const date = new Date(raw as any);
  return Number.isFinite(date.getTime()) ? date.toLocaleString() : '';
};
