import React, { useCallback, useLayoutEffect, useRef, useState } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import styles from './runtimeSystemMetrics.module.css'
import { LineChart, type LineSeriesOption } from 'echarts/charts';
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
  type GridComponentOption,
  type LegendComponentOption,
  type TooltipComponentOption,
} from 'echarts/components';
import * as echarts from 'echarts/core';
import type { ComposeOption, ECharts } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import {
  fetchRuntimeSystemMetrics,
  type RuntimeSystemMetricsResponse,
} from '@/api/runtime';

echarts.use([LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer]);

type ChartOption = ComposeOption<
  GridComponentOption | LegendComponentOption | TooltipComponentOption | LineSeriesOption
>;

const pad2 = (value: number) => String(value).padStart(2, '0');

const formatPercent = (value: number | null | undefined) => (
  typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)}%` : '-'
);

const formatBytes = (value: number | null | undefined) => {
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return '-';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = value;
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }
  const digits = unitIndex <= 1 ? 0 : 1;
  return `${size.toFixed(digits)} ${units[unitIndex]}`;
};

const formatTime = (timestampSeconds: number | null | undefined) => {
  if (typeof timestampSeconds !== 'number' || !Number.isFinite(timestampSeconds)) return '';
  const date = new Date(timestampSeconds * 1000);
  if (!Number.isFinite(date.getTime())) return '';
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
};

const buildChartOption = (samples: RuntimeSystemMetricsResponse['samples']): ChartOption => {
  const cpuData = samples.map(sample => [sample.sampled_at * 1000, sample.cpu_percent]);
  const memoryData = samples.map(sample => [sample.sampled_at * 1000, sample.memory_percent]);
  const sampleByTime = new Map(samples.map(sample => [sample.sampled_at * 1000, sample]));

  return {
    animation: false,
    color: ['#2563eb', '#16a34a'],
    grid: {
      left: 38,
      right: 16,
      top: 30,
      bottom: 28,
    },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 16,
      itemHeight: 8,
      textStyle: {
        color: '#606266',
        fontSize: 12,
      },
      data: ['CPU', '内存'],
    },
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter(params: unknown) {
        const rows = Array.isArray(params) ? params : [params];
        const first = rows[0] as { value?: unknown } | undefined;
        const firstValue = Array.isArray(first?.value) ? first.value[0] : null;
        const timestamp = typeof firstValue === 'number' ? firstValue : Number(firstValue);
        const sample = sampleByTime.get(timestamp);
        const date = Number.isFinite(timestamp) ? new Date(timestamp) : null;
        const title = date && Number.isFinite(date.getTime())
          ? `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`
          : '';
        const valueRows = rows.map(row => {
          const item = row as { marker?: string; seriesName?: string; value?: unknown };
          const value = Array.isArray(item.value) ? Number(item.value[1]) : Number(item.value);
          return `${item.marker || ''}${item.seriesName || ''}: ${formatPercent(value)}`;
        });
        if (sample) {
          valueRows.push(`内存用量: ${formatBytes(sample.memory_used)} / ${formatBytes(sample.memory_total)}`);
        }
        return [title, ...valueRows].filter(Boolean).join('<br/>');
      },
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: '#dcdfe6' } },
      axisLabel: {
        color: '#909399',
        fontSize: 11,
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: {
        color: '#909399',
        fontSize: 11,
        formatter: '{value}%',
      },
      splitLine: {
        lineStyle: { color: '#eef2f7' },
      },
    },
    series: [
      {
        name: 'CPU',
        type: 'line',
        showSymbol: cpuData.length <= 1,
        symbolSize: 5,
        smooth: true,
        lineStyle: { width: 2 },
        data: cpuData,
      },
      {
        name: '内存',
        type: 'line',
        showSymbol: memoryData.length <= 1,
        symbolSize: 5,
        smooth: true,
        lineStyle: { width: 2 },
        data: memoryData,
      },
    ],
  };
};

export default function RuntimeSystemMetricsChart({ entryId, account }: { entryId: string; account: AccountSession }) {
  const target = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  const [metrics, setMetrics] = useState<RuntimeSystemMetricsResponse>()
  const [error, setError] = useState('')
  const read = useCallback(async (signal: AbortSignal) => {
    const generation = account.getGeneration()
    const request = new AbortController()
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) request.abort() })
    const scope = AbortSignal.any([signal, request.signal])
    try {
      const next = await fetchRuntimeSystemMetrics(entryId, { hours: 24, limit: 1600 }, scope)
      if (!scope.aborted) { setMetrics(next); setError('') }
    } catch (reason) {
      if (scope.aborted) return
      const status = (reason as { response?: { status?: number } } | null)?.response?.status
      if (status === 401 || status === 403) setMetrics(undefined)
      setError('资源监控读取失败')
    } finally { unsubscribe() }
  }, [entryId, account])
  const { loading } = useCatalogPolling(read, 60_000)
  const samples = metrics?.samples ?? []
  const latest = metrics?.latest ?? samples[samples.length - 1]

  useLayoutEffect(() => {
    if (!target.current) return
    const instance = echarts.init(target.current)
    chart.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(target.current)
    return () => { observer.disconnect(); instance.dispose(); chart.current = null }
  }, [])
  useLayoutEffect(() => { chart.current?.setOption(buildChartOption(metrics?.samples ?? []), true) }, [metrics])

  return <div className={styles['system-monitor']}>
    <div className={styles['system-monitor-header']}>
      <h2 className={styles['runtime-section-title']}>资源监控</h2>
      <div className={styles['system-monitor-current']}>
        <span>CPU <strong>{formatPercent(latest?.cpu_percent)}</strong></span>
        <span>内存 <strong>{formatPercent(latest?.memory_percent)}</strong></span>
        {latest && <span className={styles['system-monitor-memory']}>{formatBytes(latest.memory_used)} / {formatBytes(latest.memory_total)}</span>}
        {latest && <span className={styles['system-monitor-time']}>采样 {formatTime(latest.sampled_at)}</span>}
      </div>
    </div>
    <div className={styles['system-monitor-body']} aria-busy={loading && !metrics}>
      <div ref={target} className={styles['system-monitor-chart']} />
      {!error && !samples.length && <div className={styles['system-monitor-empty']}>{loading ? '正在读取资源监控…' : '暂无采样'}</div>}
      {error && <div className={styles['system-monitor-error']} role="status">{samples.length ? '资源监控暂时失联，保留最近采样' : error}</div>}
    </div>
  </div>
}

