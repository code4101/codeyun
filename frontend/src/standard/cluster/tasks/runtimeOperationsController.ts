import { createWorkspaceState } from '@/utils/workspaceState';
import api, { getDeviceEntryPath } from '@/api';
import type { Device } from '@/api/deviceEntries';
import type { RuntimeOperationsBinding, RuntimeOperationsState } from './runtimeOperationsContract';
import { compatibilityHref } from '@/router/resolveCompatibility';
import { compareRuntimeJobs, getRuntimeNextRunAt, pad2 } from './runtimeDisplay';
import {
  addRuntimeJob,
  configureRuntimeItemAutostart,
  configureRuntimeJobSchedule,
  deleteRuntimeJob,
  fetchRuntimeJobCatalog,
  runRuntimeItemAction,
  stopRuntimeItem,
  triggerRuntimeItem,
  triggerRuntimeJob,
  type SchedulePolicy,
  type RuntimeKind,
  type RuntimeItem,
  type RuntimeJobCatalogItem,
  type RuntimeStatusResponse,
} from '@/api/runtime';


interface Confirmation {
  message: string
  title: string
  confirmButtonText: string
  cancelButtonText: string
  type: 'warning' | 'info'
}

export function createRuntimeOperationsController(binding: RuntimeOperationsBinding) {
  const workspace = createWorkspaceState();
  const { cell: ref, computed, watch } = workspace;
  const state = ref(binding.state);
  const confirmation = ref<Confirmation | null>(null);
  const feedback = ref<{ type: 'success' | 'warning' | 'error'; text: string } | null>(null);
  const busyRows = ref(new Set<string>());
  const saving = ref(false);
  const reordering = ref(false);
  let feedbackTimer: number | undefined;
  let statusRefreshTimer: number | undefined;
  let settleConfirmation: ((accepted: boolean) => void) | undefined;

  function showFeedback(type: 'success' | 'warning' | 'error', text: unknown) {
    if (binding.signal.aborted) return;
    clearTimeout(feedbackTimer);
    feedback.value = { type, text: typeof text === 'string' ? text : '操作未成功' };
    feedbackTimer = window.setTimeout(() => { feedback.value = null; }, 3000);
  }
  const notice = {
    success: (text: string) => showFeedback('success', text),
    warning: (text: string) => showFeedback('warning', text),
    error: (text: unknown) => showFeedback('error', text),
  };

  function resolveConfirmation(accepted: boolean) {
    confirmation.value = null;
    const settle = settleConfirmation;
    settleConfirmation = undefined;
    settle?.(accepted);
  }

  async function confirm(message: string, title: string, options: Omit<Confirmation, 'message' | 'title'>) {
    if (binding.signal.aborted || confirmation.value) throw 'cancel';
    const accepted = await new Promise<boolean>(resolve => {
      settleConfirmation = resolve;
      confirmation.value = { message, title, ...options };
    });
    if (!accepted || binding.signal.aborted) throw 'cancel';
  }

  function beginAction(item: RuntimeItem) {
    if (binding.signal.aborted || busyRows.value.has(item.id)) return false;
    busyRows.value = new Set([...busyRows.value, item.id]);
    return true;
  }

  function finishAction(item: RuntimeItem) {
    const next = new Set(busyRows.value);
    next.delete(item.id);
    busyRows.value = next;
  }

  const CODEYUN_WATCHDOG_KEY = 'codeyun-watchdog';
  const signal = binding.signal;
  const devices = computed(() => state.value.devices);
  const currentDevice = computed(() => state.value.device);
  const currentDeviceId = computed(() => currentDevice.value?.id ?? '');
  const currentRuntimeStatus = ref<RuntimeStatusResponse | null>(null);
  watch(() => state.value.runtime, runtime => {
    currentRuntimeStatus.value = runtime ?? null;
  }, { immediate: true });
  const loading = computed(() => state.value.loading);
  const deviceError = computed(() => state.value.connectionError);
  const fetchTasks = async (deviceId?: string, _isPolling?: boolean) => {
    if (!signal.aborted && deviceId === currentDeviceId.value) await binding.refreshStatus();
  };
  const currentRuntimeItems = computed<RuntimeItem[]>(() => currentRuntimeStatus.value?.items || []);
  const serviceItems = computed(() => currentRuntimeItems.value.filter(item => item.kind === 'service'));
  const jobItems = computed(() => currentRuntimeItems.value.filter(item => item.kind === 'job'));
  const sortedJobItems = computed(() => [...jobItems.value].sort(compareRuntimeJobs));
  const viewportWidth = ref(typeof window === 'undefined' ? 1280 : window.innerWidth);
  const runtimeNameColumnWidth = computed(() => (viewportWidth.value < 960 ? 88 : 116));
  const runtimeCommandColumnMinWidth = computed(() => (viewportWidth.value < 960 ? 240 : 520));
  const runtimeNextColumnWidth = computed(() => (viewportWidth.value < 960 ? 96 : 130));
  const isLoopbackHost = (host: string) => {
    const normalized = host.trim().toLowerCase();
    return normalized === 'localhost' || normalized === '127.0.0.1' || normalized === '::1' || normalized === '[::1]';
  };
  const updateViewportWidth = () => {
    viewportWidth.value = typeof window === 'undefined' ? 1280 : window.innerWidth;
  };

  const dialogVisible = ref(false);
  const jobCatalogDialogVisible = ref(false);
  const jobCatalogLoading = ref(false);
  const jobCatalogItems = ref<RuntimeJobCatalogItem[]>([]);
  const addJobTypeLoadingKey = ref('');
  const scheduleDialogVisible = ref(false);
  const scheduleTarget = ref<RuntimeItem | null>(null);
  const deviceDialogVisible = ref(false);
  const isEditingDevice = ref(false);
  const isEditingTask = ref(false);
  const currentTaskId = ref<string>('');
  const addDeviceLoading = ref(false);
  const runtimeContextMenu = ref<{
    visible: boolean;
    x: number;
    y: number;
    target: RuntimeItem | null;
  }>({
    visible: false,
    x: 0,
    y: 0,
    target: null,
  });
  const form = ref({
    name: '',
    command: '',
    cwd: '',
    description: '',
    device_id: '',
    runtime_kind: 'service' as RuntimeKind,
    run_as_admin: false,
    schedule: '',
    schedule_mode: 'manual',
    schedule_once_at: '',
    schedule_interval_value: 60,
    schedule_interval_unit: 'minutes',
    schedule_time: '00:00',
    schedule_weekdays: [1] as number[],
    schedule_month_day: 1,
    schedule_cron: '',
    scheduled_action: 'default',
    next_run_at: '',
    retry_enabled: false,
    retry_minutes: 10,
    timeout: null as number | null
  });
  const initialNextRunAt = ref('');

  const nlpInput = ref('');

  const parseNlp = () => {
      const text = nlpInput.value.trim();
      if (!text) return;

      // Simple regex rules
      const minuteMatch = text.match(/每(\d+)分钟/);
      if (minuteMatch) {
          form.value = { ...form.value, schedule_mode: 'interval' };
          form.value = { ...form.value, schedule_interval_value: parseInt(minuteMatch[1]) };
          form.value = { ...form.value, schedule_interval_unit: 'minutes' };
          notice.success('已设置间隔触发');
          return;
      }

      if (text.includes('每小时')) {
          form.value = { ...form.value, schedule_mode: 'interval' };
          form.value = { ...form.value, schedule_interval_value: 1 };
          form.value = { ...form.value, schedule_interval_unit: 'hours' };
          notice.success('已设置每小时触发');
          return;
      }

      const dailyMatch = text.match(/每天(\d+)点/);
      if (dailyMatch) {
          form.value = { ...form.value, schedule_mode: 'daily' };
          form.value = { ...form.value, schedule_time: `${String(parseInt(dailyMatch[1])).padStart(2, '0')}:00` };
          notice.success('已设置每天触发');
          return;
      }

      // New: Timeout parsing (e.g., "超时1小时", "超时30分钟")
      const timeoutHour = text.match(/超时(\d+)小时/);
      if (timeoutHour) {
          form.value = { ...form.value, timeout: parseInt(timeoutHour[1]) * 3600 };
          notice.success(`已设置超时: ${timeoutHour[1]} 小时`);
          return;
      }
      const timeoutMin = text.match(/超时(\d+)分钟/);
      if (timeoutMin) {
          form.value = { ...form.value, timeout: parseInt(timeoutMin[1]) * 60 };
          notice.success(`已设置超时: ${timeoutMin[1]} 分钟`);
          return;
      }

      notice.warning('无法解析该自然语言描述，请直接设置定时规则');
  };

  const deviceForm = ref({
    mode: 'remote' as 'local' | 'remote',
    server_url: '',
    name: '',
    token: ''
  });

  const currentDeviceConfig = ref({
    new_name: '',
    server_url: '',
    token: '',
    token_dirty: false
  });

  const hiddenDeviceTokenDisplay = '••••••••••••••••';
  const tokenRevealLoading = ref(false);
  const isDeviceTokenVisible = ref(false);
  const deviceTokenDisplayValue = computed(() => (
    isDeviceTokenVisible.value ? currentDeviceConfig.value.token : hiddenDeviceTokenDisplay
  ));

  const resetDeviceTokenReveal = () => {
    tokenRevealLoading.value = false;
    isDeviceTokenVisible.value = false;
    currentDeviceConfig.value = { ...currentDeviceConfig.value, token: '' };
    currentDeviceConfig.value = { ...currentDeviceConfig.value, token_dirty: false };
  };

  const stopEditingDevice = () => {
    isEditingDevice.value = false;
    resetDeviceTokenReveal();
  };

  const handleDeviceTokenInput = (value: string) => {
    if (!isDeviceTokenVisible.value) return;
    currentDeviceConfig.value = { ...currentDeviceConfig.value, token: value };
    currentDeviceConfig.value = { ...currentDeviceConfig.value, token_dirty: true };
  };

  const revealDeviceToken = async () => {
    const device = devices.value.find(d => d.id === currentDeviceId.value);
    if (!device || tokenRevealLoading.value) return;

    tokenRevealLoading.value = true;
    try {
      const { data: { token } } = await api.get<{ token: string }>(`/devices/${encodeURIComponent(device.id)}/token`, { signal });
      if (signal.aborted || currentDeviceId.value !== device.id || !isEditingDevice.value) return;
      currentDeviceConfig.value = { ...currentDeviceConfig.value, token: token };
      currentDeviceConfig.value = { ...currentDeviceConfig.value, token_dirty: false };
      isDeviceTokenVisible.value = true;
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '读取 Token 失败');
    } finally {
      tokenRevealLoading.value = false;
    }
  };

  const toggleDeviceTokenVisibility = () => {
    if (isDeviceTokenVisible.value) {
      resetDeviceTokenReveal();
      return;
    }
    revealDeviceToken();
  };

  const updateDeviceConfig = async () => {
    const device = devices.value.find(d => d.id === currentDeviceId.value);
    if (!device) return;

    const updates: Partial<Device> = {
      name: currentDeviceConfig.value.new_name,
      server_url: device.mode === 'remote' ? currentDeviceConfig.value.server_url : undefined
    };

    if (currentDeviceConfig.value.token_dirty) {
      const token = currentDeviceConfig.value.token.trim();
      if (!token) {
        notice.warning('Token 不能为空');
        return;
      }
      updates.token = token;
    }

    try {
      await api.put(`/devices/${encodeURIComponent(device.id)}`, { ...updates, alias: updates.name }, { signal });
      await binding.refreshDevices();
      notice.success('设备配置已更新');
      stopEditingDevice();
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '更新失败');
    }
  };

  const syncDeviceConfig = () => {
    const device = devices.value.find(d => d.id === currentDeviceId.value);
    if (device) {
      currentDeviceConfig.value = {
        new_name: device.name || device.device_id,
        server_url: device.server_url || '',
        token: '',
        token_dirty: false
      };
      resetDeviceTokenReveal();
    }
  };

  const startEditingDevice = () => {
    syncDeviceConfig();
    isEditingDevice.value = true;
  };

  const tokenDialogVisible = ref(false);
  const tokenForm = ref({
      token: ''
  });

  const openTokenDialog = () => {
      tokenForm.value = { ...tokenForm.value, token: '' };
      tokenDialogVisible.value = true;
  };

  const handleUpdateToken = async () => {
      if (!tokenForm.value.token) {
          notice.warning('请输入新的 Token');
          return;
      }

      const device = devices.value.find(d => d.id === currentDeviceId.value);
      if (!device) return;

      try {
          await api.put(`/devices/${encodeURIComponent(device.id)}`, { token: tokenForm.value.token }, { signal });
          await binding.refreshDevices();
          notice.success('Token 已更新');
          tokenDialogVisible.value = false;
        tokenForm.value = { token: '' };
          fetchTasks(device.id, false); // Retry fetching tasks
      } catch (err: any) {
          notice.error(err.response?.data?.detail || '更新失败');
      }
  };

  const handleStatusClick = async (item: RuntimeItem) => {
      if (item.source !== 'command') return;
      const device = devices.value.find(d => d.id === currentDeviceId.value);
      if (!device) return;

      if (!beginAction(item)) return;
      try {
          const action = item.active || item.status?.running ? 'stop' : 'start';
          await api.post(getDeviceEntryPath(device.id, `/task/${item.key}/${action}`), undefined, { signal });

          // Optimistic update
        if (signal.aborted) return;
        const status = currentRuntimeStatus.value;
        if (status) {
            const running = action === 'start';
            currentRuntimeStatus.value = { ...status, items: status.items.map(row =>
              row.id === item.id ? { ...row, active: running, status: { ...row.status, running } } : row
            ) };
          }

          // Refresh after delay
          clearTimeout(statusRefreshTimer);
          statusRefreshTimer = window.setTimeout(() => { void fetchTasks(device.id, true); }, 1000);

      } catch (err: any) {
          notice.error(err.response?.data?.detail || '操作失败');
      } finally {
          finishAction(item);
      }
  };

  const handleServiceStatusClick = async (item: RuntimeItem) => {
    if (item.kind !== 'service') return;
    if (item.source === 'command') {
      await handleStatusClick(item);
      return;
    }

    if (!beginAction(item)) return;
    try {
      if (isRuntimeItemRunning(item)) {
        await stopRuntimeItem(currentDeviceId.value, item.source, item.key, signal);
      } else {
        await triggerRuntimeItem(currentDeviceId.value, item.source, item.key, signal);
      }
      await fetchTasks(currentDeviceId.value, true);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '操作失败');
    } finally {
      finishAction(item);
    }
  };

  const handleTriggerRuntimeJob = async (item: RuntimeItem) => {
    if (item.source !== 'builtin') return;
    if (!beginAction(item)) return;
    try {
      await triggerRuntimeJob(currentDeviceId.value, item.key, signal);
      notice.success('作业已提交');
      await fetchTasks(currentDeviceId.value, true);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '作业提交失败');
    } finally {
      finishAction(item);
    }
  };

  const handleTriggerRuntimeItem = async (item: RuntimeItem) => {
    if (!beginAction(item)) return;
    try {
      const result = await triggerRuntimeItem(currentDeviceId.value, item.source, item.key, signal);
      notice.success(result?.queued === false ? '作业已在队列中' : '作业已提交');
      await fetchTasks(currentDeviceId.value, true);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '作业提交失败');
    } finally {
      finishAction(item);
    }
  };

  const isRuntimeItemRunning = (item: RuntimeItem | null | undefined) => {
    return Boolean(item?.active || item?.status?.running);
  };

  const isRuntimeItemQueued = (item: RuntimeItem | null | undefined) => {
    return Boolean(item?.status?.queued && !isRuntimeItemRunning(item));
  };

  const handleJobStatusClick = async (item: RuntimeItem) => {
    if (item.kind !== 'job') return;
    if (item.source === 'command') {
      if (isRuntimeItemRunning(item)) {
        await handleStatusClick(item);
        return;
      }
      if (!isRuntimeItemQueued(item)) {
        await handleTriggerRuntimeItem(item);
      }
      return;
    }
    if (!isRuntimeItemRunning(item)) {
      await handleTriggerRuntimeJob(item);
    }
  };

  const closeRuntimeContextMenu = () => {
    if (runtimeContextMenu.value.visible) runtimeContextMenu.value = { ...runtimeContextMenu.value, visible: false, target: null };
  };

  const handleRuntimeRowContextMenu = (row: RuntimeItem, event: MouseEvent) => {
    event.preventDefault();
    runtimeContextMenu.value = {
      visible: true,
      x: event.clientX,
      y: event.clientY,
      target: row,
    };
  };

  const handleRuntimeContextDelete = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target) return;
    await handleDelete(target);
  };

  const handleRuntimeContextLogs = () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target) return;
    viewLogs(target);
  };

  const handleRuntimeContextExecute = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target || target.kind !== 'job') return;
    await handleStatusClick(target);
  };

  const handleRuntimeContextConfigure = () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target) return;
    if (target.source === 'command') {
      openEditDialog(target);
    } else if (target.source === 'builtin' && target.kind === 'job') {
      openBuiltinScheduleDialog(target);
    } else if (target.source === 'builtin' && target.kind === 'service') {
      if (target.key === CODEYUN_WATCHDOG_KEY) {
        void handleConfigureWatchdogAutostart(target);
      }
    }
  };

  const canConfigureRuntimeItem = (item: RuntimeItem | null | undefined) => {
    if (!item) return false;
    if (item.source === 'command') return true;
    if (item.source === 'builtin' && item.kind === 'job') return true;
    return item.source === 'builtin' && item.kind === 'service' && item.key === CODEYUN_WATCHDOG_KEY;
  };

  const runtimeConfigureLabel = (item: RuntimeItem | null | undefined) => {
    if (item?.source === 'builtin' && item.kind === 'service' && item.key === CODEYUN_WATCHDOG_KEY) {
      return '自启';
    }
    return '配置';
  };

  const runtimeItemSupportsAction = (item: RuntimeItem | null | undefined, actionKey: string) => {
    if (!item || item.source !== 'builtin' || item.kind !== 'service') return false;
    return Array.isArray(item.actions) && item.actions.includes(actionKey);
  };

  const runtimeActionLabel = (item: RuntimeItem | null | undefined, actionKey: string, fallback: string) => {
    const value = item?.action_labels?.[actionKey];
    return typeof value === 'string' && value.trim() ? value.trim() : fallback;
  };

  const runtimeActionDescription = (item: RuntimeItem | null | undefined, actionKey: string, fallback: string) => {
    const value = item?.action_descriptions?.[actionKey];
    return typeof value === 'string' && value.trim() ? value.trim() : fallback;
  };

  const runtimeActionSuccessMessage = (item: RuntimeItem | null | undefined, actionKey: string, fallback: string) => {
    const value = item?.action_success_messages?.[actionKey];
    return typeof value === 'string' && value.trim() ? value.trim() : fallback;
  };

  const runtimeActionErrorMessage = (item: RuntimeItem | null | undefined, actionKey: string, fallback: string) => {
    const value = item?.action_error_messages?.[actionKey];
    return typeof value === 'string' && value.trim() ? value.trim() : fallback;
  };

  const runtimeInspectLabel = (item: RuntimeItem | null | undefined) => {
    if (!item) return '查看诊断';
    if (item.key === 'attendance-behavior-tree') return runtimeActionLabel(item, 'inspect', '查看调度');
    if (item.key === 'fanxiu-kernel-scheduler') return runtimeActionLabel(item, 'inspect', '运行诊断');
    return runtimeActionLabel(item, 'inspect', '查看诊断');
  };

  const runtimeWakeLabel = (item: RuntimeItem | null | undefined) => {
    if (!item) return '唤醒服务';
    if (item.key === 'fanxiu-kernel-scheduler') return runtimeActionLabel(item, 'wake', '唤醒 Kernel');
    return runtimeActionLabel(item, 'wake', '唤醒服务');
  };

  const runtimeRestartLabel = (item: RuntimeItem | null | undefined) => {
    if (!item) return '重启服务';
    if (item.key === 'attendance-behavior-tree') return runtimeActionLabel(item, 'restart', '重启调度器');
    if (item.key === 'fanxiu-kernel-scheduler') return runtimeActionLabel(item, 'restart', '重启 Kernel');
    return runtimeActionLabel(item, 'restart', '重启服务');
  };

  const handleRuntimeContextInspect = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target || !runtimeItemSupportsAction(target, 'inspect')) return;
    if (!beginAction(target)) return;
    try {
      await runRuntimeItemAction(currentDeviceId.value, target.source, target.key, 'inspect', signal);
      notice.success(runtimeActionSuccessMessage(target, 'inspect', '已刷新运行诊断'));
      await fetchTasks(currentDeviceId.value, true);
      viewLogs(target);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || runtimeActionErrorMessage(target, 'inspect', '刷新运行诊断失败'));
    } finally {
      finishAction(target);
    }
  };

  const handleRuntimeContextWake = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target || !runtimeItemSupportsAction(target, 'wake')) return;
    if (!beginAction(target)) return;
    try {
      await runRuntimeItemAction(currentDeviceId.value, target.source, target.key, 'wake', signal);
      notice.success(runtimeActionSuccessMessage(target, 'wake', '已发送唤醒请求'));
      await fetchTasks(currentDeviceId.value, true);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || runtimeActionErrorMessage(target, 'wake', '唤醒服务失败'));
    } finally {
      finishAction(target);
    }
  };

  const handleRuntimeContextRestart = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target || !runtimeItemSupportsAction(target, 'restart')) return;
    if (!beginAction(target)) return;
    try {
      await runRuntimeItemAction(currentDeviceId.value, target.source, target.key, 'restart', signal);
      notice.success(runtimeActionSuccessMessage(target, 'restart', '已重启运行单元'));
      await fetchTasks(currentDeviceId.value, true);
      viewLogs(target);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || runtimeActionErrorMessage(target, 'restart', '重启运行单元失败'));
    } finally {
      finishAction(target);
    }
  };

  const handleRuntimeContextReset = async () => {
    const target = runtimeContextMenu.value.target;
    closeRuntimeContextMenu();
    if (!target || !runtimeItemSupportsAction(target, 'reset')) return;
    try {
      await confirm(
        '将清空该行为树的调度状态文件，后续任务会按下一锚点重新计算；不会补跑错过的任务。',
        '重置行为树状态',
        {
          confirmButtonText: '重置',
          cancelButtonText: '取消',
          type: 'warning',
        }
      );
    } catch {
      return;
    }

    if (!beginAction(target)) return;
    try {
      await runRuntimeItemAction(currentDeviceId.value, target.source, target.key, 'reset', signal);
      notice.success(runtimeActionSuccessMessage(target, 'reset', '已重置行为树状态'));
      await fetchTasks(currentDeviceId.value, true);
      viewLogs(target);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || runtimeActionErrorMessage(target, 'reset', '重置行为树状态失败'));
    } finally {
      finishAction(target);
    }
  };

  const handleConfigureWatchdogAutostart = async (item: RuntimeItem) => {
    const startup = item.status?.startup || {};
    const nextEnabled = !startup.enabled;
    try {
      await confirm(
        nextEnabled
          ? '将在 Windows 计划任务中创建或更新 CodeYun Watchdog 登录自启项。'
          : '将禁用 CodeYun Watchdog 登录自启项，不会停止当前正在运行的守护。',
        nextEnabled ? '开启开机自启' : '关闭开机自启',
        {
          confirmButtonText: nextEnabled ? '开启' : '关闭',
          cancelButtonText: '取消',
          type: nextEnabled ? 'info' : 'warning',
        }
      );
    } catch {
      return;
    }

    if (!beginAction(item)) return;
    try {
      await configureRuntimeItemAutostart(currentDeviceId.value, item.source, item.key, nextEnabled, signal);
      notice.success(nextEnabled ? '已开启开机自启' : '已关闭开机自启');
      await fetchTasks(currentDeviceId.value, true);
    } catch (err: any) {
      notice.error(err.response?.data?.detail || '配置失败');
    } finally {
      finishAction(item);
    }
  };

  const canDeleteRuntimeItem = (item: RuntimeItem | null | undefined) => {
    return Boolean(item && (item.source === 'command' || item.kind === 'job'));
  };

  const runtimeKindLabel = (kind: RuntimeKind | null | undefined) => kind === 'job' ? '作业' : '服务';

  const scheduleUnitSeconds = (unit: string) => {
    if (unit === 'hours') return 3600;
    if (unit === 'days') return 86400;
    return 60;
  };

  const defaultScheduledAction = (kind: RuntimeKind) => kind === 'job' ? 'enqueue' : 'restart';

  const toDateTimeInputValue = (value: string | null | undefined) => {
    if (!value) return '';
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return String(value).slice(0, 19);
    return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
  };

  const setFormNextRunAt = (value: string | null | undefined) => {
    const formatted = toDateTimeInputValue(value);
    form.value = { ...form.value, next_run_at: formatted };
    initialNextRunAt.value = formatted;
  };

  const buildNextRunAtPatch = () => {
    const current = form.value.next_run_at || '';
    if (current === initialNextRunAt.value) return {};
    return { next_run_at: current.trim() || null };
  };

  const resetScheduleFields = () => {
    form.value = { ...form.value, schedule: '' };
    form.value = { ...form.value, schedule_mode: 'manual' };
    form.value = { ...form.value, schedule_once_at: '' };
    form.value = { ...form.value, schedule_interval_value: 60 };
    form.value = { ...form.value, schedule_interval_unit: 'minutes' };
    form.value = { ...form.value, schedule_time: '00:00' };
    form.value = { ...form.value, schedule_weekdays: [1] };
    form.value = { ...form.value, schedule_month_day: 1 };
    form.value = { ...form.value, schedule_cron: '' };
    form.value = { ...form.value, scheduled_action: 'default' };
    form.value = { ...form.value, retry_enabled: false };
    form.value = { ...form.value, retry_minutes: 10 };
  };

  const scheduleTimeValue = (trigger: Record<string, any>, fallback = '00:00') => {
    const value = trigger.times ?? trigger.time;
    if (Array.isArray(value)) return String(value[0] || fallback);
    return String(value || fallback);
  };

  const applySchedulePolicyToForm = (policy: SchedulePolicy | null | undefined) => {
    resetScheduleFields();
    if (!policy?.enabled || !policy.trigger) return;

    const trigger = policy.trigger || {};
    const mode = String(trigger.type || 'manual');
    if (mode === 'once') {
      form.value = { ...form.value, schedule_mode: 'once' };
      form.value = { ...form.value, schedule_once_at: String(trigger.at || trigger.time || '') };
    } else if (mode === 'interval') {
      const seconds = Number(trigger.seconds || 0);
      form.value = { ...form.value, schedule_mode: 'interval' };
      if (seconds > 0 && seconds % 86400 === 0) {
        form.value = { ...form.value, schedule_interval_value: seconds / 86400 };
        form.value = { ...form.value, schedule_interval_unit: 'days' };
      } else if (seconds > 0 && seconds % 3600 === 0) {
        form.value = { ...form.value, schedule_interval_value: seconds / 3600 };
        form.value = { ...form.value, schedule_interval_unit: 'hours' };
      } else {
        form.value = { ...form.value, schedule_interval_value: Math.max(1, Math.round(seconds / 60)) };
        form.value = { ...form.value, schedule_interval_unit: 'minutes' };
      }
    } else if (mode === 'daily') {
      form.value = { ...form.value, schedule_mode: 'daily' };
      form.value = { ...form.value, schedule_time: scheduleTimeValue(trigger) };
    } else if (mode === 'weekly') {
      form.value = { ...form.value, schedule_mode: 'weekly' };
      const weekdays = trigger.weekdays || trigger.days || [1];
      form.value = { ...form.value, schedule_weekdays: Array.isArray(weekdays) ? weekdays.map(Number) : [Number(weekdays || 1)] };
      form.value = { ...form.value, schedule_time: scheduleTimeValue(trigger) };
    } else if (mode === 'monthly') {
      form.value = { ...form.value, schedule_mode: 'monthly' };
      const dayValue = Array.isArray(trigger.days) ? trigger.days[0] : (trigger.day ?? 1);
      form.value = { ...form.value, schedule_month_day: Math.min(31, Math.max(1, Number(dayValue === 'last' ? 31 : dayValue || 1))) };
      form.value = { ...form.value, schedule_time: scheduleTimeValue(trigger) };
    } else if (mode === 'cron') {
      form.value = { ...form.value, schedule_mode: 'cron' };
      form.value = { ...form.value, schedule_cron: String(trigger.expression || trigger.cron || '') };
    }

    const action = String(policy.action?.type || '');
    form.value = { ...form.value, scheduled_action: action && action !== defaultScheduledAction(form.value.runtime_kind)
      ? action
      : 'default' };

    const retry = policy.outcome?.on_failure || policy.outcome?.on_timeout;
    if (retry?.type === 'retry_after') {
      form.value = { ...form.value, retry_enabled: true };
      form.value = { ...form.value, retry_minutes: Number(retry.minutes || Math.max(1, Math.round(Number(retry.seconds || 600) / 60))) };
    }
  };

  const buildSchedulePolicyFromForm = (): SchedulePolicy | null => {
    const mode = form.value.schedule_mode;
    if (!mode || mode === 'manual') return null;

    let trigger: Record<string, any> | null = null;
    if (mode === 'once') {
      const at = form.value.schedule_once_at.trim();
      if (!at) return null;
      trigger = { type: 'once', at };
    } else if (mode === 'interval') {
      const value = Number(form.value.schedule_interval_value || 0);
      if (value <= 0) return null;
      trigger = {
        type: 'interval',
        seconds: value * scheduleUnitSeconds(form.value.schedule_interval_unit),
        anchor: form.value.runtime_kind === 'job' ? 'last_finish' : 'last_trigger',
      };
    } else if (mode === 'daily') {
      trigger = { type: 'daily', time: form.value.schedule_time || '00:00' };
    } else if (mode === 'weekly') {
      trigger = {
        type: 'weekly',
        weekdays: form.value.schedule_weekdays?.length ? form.value.schedule_weekdays : [1],
        time: form.value.schedule_time || '00:00',
      };
    } else if (mode === 'monthly') {
      trigger = {
        type: 'monthly',
        day: Number(form.value.schedule_month_day || 1),
        time: form.value.schedule_time || '00:00',
      };
    } else if (mode === 'cron') {
      const expression = form.value.schedule_cron.trim();
      if (!expression) return null;
      trigger = { type: 'cron', expression };
    }

    if (!trigger) return null;
    const actionType = form.value.scheduled_action === 'default'
      ? defaultScheduledAction(form.value.runtime_kind)
      : form.value.scheduled_action;
    const policy: SchedulePolicy = {
      enabled: true,
      trigger,
      action: { type: actionType },
      concurrency: form.value.runtime_kind === 'job'
        ? { scope: 'group', policy: 'queue' }
        : { scope: 'unit', policy: 'replace' },
    };
    if (form.value.retry_enabled) {
      policy.outcome = {
        on_failure: { type: 'retry_after', minutes: Number(form.value.retry_minutes || 10) },
        on_timeout: { type: 'retry_after', minutes: Number(form.value.retry_minutes || 10) },
      };
    }
    return policy;
  };

  const buildTaskPayloadFromForm = () => ({
    name: form.value.name,
    command: form.value.command,
    cwd: form.value.cwd,
    description: form.value.description,
    device_id: form.value.device_id,
    runtime_kind: form.value.runtime_kind,
    run_as_admin: form.value.run_as_admin,
    schedule: '',
    schedule_policy: buildSchedulePolicyFromForm(),
    timeout: form.value.timeout,
    ...buildNextRunAtPatch(),
  });

  const openCreateDialog = (kind: RuntimeKind) => {
      if (!currentDeviceId.value) {
          notice.warning('请先选择一个设备');
          return;
      }

      isEditingTask.value = false;
      currentTaskId.value = '';
      form.value = {
          name: '',
          command: '',
          cwd: '',
          description: '',
          device_id: currentDevice.value?.device_id || '',
          runtime_kind: kind,
          run_as_admin: false,
          schedule: '',
          schedule_mode: 'manual',
          schedule_once_at: '',
          schedule_interval_value: 60,
          schedule_interval_unit: 'minutes',
          schedule_time: '00:00',
          schedule_weekdays: [1],
          schedule_month_day: 1,
          schedule_cron: '',
          scheduled_action: 'default',
          next_run_at: '',
          retry_enabled: false,
          retry_minutes: 10,
          timeout: null
      };
      initialNextRunAt.value = '';
      dialogVisible.value = true;
  };

  const openJobCatalogDialog = async () => {
      if (!currentDeviceId.value) {
          notice.warning('请先选择一个设备');
          return;
      }
      jobCatalogDialogVisible.value = true;
      jobCatalogLoading.value = true;
      try {
          const payload = await fetchRuntimeJobCatalog(currentDeviceId.value, signal);
          jobCatalogItems.value = payload.items || [];
      } catch (err: any) {
          notice.error(err.response?.data?.detail || '读取作业类型失败');
      } finally {
          jobCatalogLoading.value = false;
      }
  };

  const handleAddBuiltinJobType = async (item: RuntimeJobCatalogItem) => {
      if (!currentDeviceId.value || item.added || addJobTypeLoadingKey.value) return;
      addJobTypeLoadingKey.value = item.key;
      try {
          await addRuntimeJob(currentDeviceId.value, item.key, signal);
          notice.success('已加入作业清单');
          await Promise.all([
            fetchTasks(currentDeviceId.value, false),
            fetchRuntimeJobCatalog(currentDeviceId.value, signal).then(payload => {
              jobCatalogItems.value = payload.items || [];
            }),
          ]);
      } catch (err: any) {
          notice.error(err.response?.data?.detail || '添加失败');
      } finally {
          addJobTypeLoadingKey.value = '';
      }
  };

  const openEditDialog = (item: RuntimeItem) => {
      if (item.source !== 'command') return;

      isEditingTask.value = true;
      currentTaskId.value = item.key;
      form.value = {
          name: String(item.raw?.name || item.title || ''),
          command: item.command || '',
          cwd: item.cwd || '',
          description: item.description || '',
          device_id: currentDevice.value?.device_id || '',
          runtime_kind: item.kind,
          run_as_admin: Boolean(item.raw?.run_as_admin),
          schedule: item.schedule || '',
          schedule_mode: 'manual',
          schedule_once_at: '',
          schedule_interval_value: 60,
          schedule_interval_unit: 'minutes',
          schedule_time: '00:00',
          schedule_weekdays: [1],
          schedule_month_day: 1,
          schedule_cron: '',
          scheduled_action: 'default',
          next_run_at: '',
          retry_enabled: false,
          retry_minutes: 10,
          timeout: item.timeout ?? null
      };
      setFormNextRunAt(getRuntimeNextRunAt(item));
      applySchedulePolicyToForm(item.schedule_policy);
      if (!item.schedule_policy && item.schedule) {
          form.value = { ...form.value, schedule_mode: 'cron' };
          form.value = { ...form.value, schedule_cron: item.schedule };
      }
      dialogVisible.value = true;
  };

  const openBuiltinScheduleDialog = (item: RuntimeItem) => {
      if (item.source !== 'builtin') return;

      scheduleTarget.value = item;
      form.value = { ...form.value, runtime_kind: 'job' };
      resetScheduleFields();
      setFormNextRunAt(getRuntimeNextRunAt(item));
      applySchedulePolicyToForm(item.schedule_policy);
      if (!item.schedule_policy && item.schedule) {
          form.value = { ...form.value, schedule_mode: 'cron' };
          form.value = { ...form.value, schedule_cron: item.schedule };
      }
      scheduleDialogVisible.value = true;
  };

  const handleSubmitTask = async () => {
      if (saving.value || signal.aborted) return;
      if (!form.value.name || !form.value.command) {
          notice.warning('名称和命令必填');
          return;
      }

      const entryId = currentDeviceId.value;
      const device = devices.value.find(d => d.id === entryId);
      if (!device) return;

      saving.value = true;
      try {
          const payload = buildTaskPayloadFromForm();
          if (isEditingTask.value) {
              await api.post(getDeviceEntryPath(entryId, `/task/${currentTaskId.value}/update`), payload, { signal });
              notice.success(`${runtimeKindLabel(form.value.runtime_kind)}已保存`);
          } else {
              await api.post(getDeviceEntryPath(entryId, '/task/create'), payload, { signal });
              notice.success(`${runtimeKindLabel(form.value.runtime_kind)}创建成功`);
          }

          dialogVisible.value = false;
          fetchTasks(entryId, false);

      } catch (err: any) {
          notice.error(err.response?.data?.detail || '创建失败');
      } finally { saving.value = false; }
  };

  const handleSubmitBuiltinSchedule = async () => {
      if (saving.value || signal.aborted) return;
      const target = scheduleTarget.value;
      if (!target) return;

      saving.value = true;
      try {
          const policy = buildSchedulePolicyFromForm();
          const nextRunPatch = buildNextRunAtPatch() as { next_run_at?: string | null };
          await configureRuntimeJobSchedule(currentDeviceId.value, target.key, policy, nextRunPatch.next_run_at, signal);
          notice.success('定时已保存');
          scheduleDialogVisible.value = false;
          scheduleTarget.value = null;
          await fetchTasks(currentDeviceId.value, false);
      } catch (err: any) {
          notice.error(err.response?.data?.detail || '保存失败');
      } finally { saving.value = false; }
  };

  const handleAddDevice = async () => {
    if (addDeviceLoading.value || signal.aborted) return;
    if (!deviceForm.value.token.trim()) {
      notice.warning('Token is required');
      return;
    }

    if (deviceForm.value.mode === 'remote') {
      let serverUrl = deviceForm.value.server_url.trim();
      if (!serverUrl) {
        notice.warning('远程模式必须填写后端地址');
        return;
      }

      if (!serverUrl.startsWith('http://') && !serverUrl.startsWith('https://')) {
        serverUrl = 'http://' + serverUrl;
        deviceForm.value = { ...deviceForm.value, server_url: serverUrl };
      }

      try {
        const urlObj = new URL(serverUrl);
        if (isLoopbackHost(urlObj.hostname)) {
          notice.warning('localhost、127.0.0.1、::1 不能作为远程设备后端地址，请改用本地设备模式');
          return;
        }
        if (!urlObj.port) {
          urlObj.port = '8000';
          serverUrl = urlObj.toString();
        }
        if (serverUrl.endsWith('/')) {
          serverUrl = serverUrl.slice(0, -1);
        }
        deviceForm.value = { ...deviceForm.value, server_url: serverUrl };
      } catch (e) {
        console.warn('Server URL parse failed, using raw value', e);
      }
    }

    addDeviceLoading.value = true;

    try {
      const { data: newDevice } = await api.post<{ id: string }>('/devices/add', {
          mode: deviceForm.value.mode,
          name: deviceForm.value.name,
          alias: deviceForm.value.name,
          server_url: deviceForm.value.mode === 'remote' ? deviceForm.value.server_url : undefined,
          token: deviceForm.value.token.trim()
      }, { signal });

      notice.success('Device added successfully');

      deviceForm.value = { mode: 'remote', server_url: '', name: '', token: '' };
      await binding.refreshDevices(newDevice.id);
      deviceDialogVisible.value = false;

    } catch (err: any) {
      console.error(err);
      const errorMsg = err.response?.data?.detail || err.message || 'Failed to add device';
      notice.error(errorMsg);
    } finally {
      addDeviceLoading.value = false;
    }
  };

  const handleDeleteDevice = async (device: Device) => {
    try {
      await confirm(`确定要移除设备 "${device.name}" 的关联吗? (不会影响设备本身运行)`, '警告', {
        type: 'warning',
        confirmButtonText: '移除',
        cancelButtonText: '取消'
      });

      await api.delete(`/devices/${encodeURIComponent(device.id)}`, { signal });
      await binding.refreshDevices();
      notice.success('设备关联已移除');
    } catch (err) {
      if (err !== 'cancel') {
          console.error(err);
          notice.error('删除失败');
      }
    }
  };

  const handleDelete = async (item: RuntimeItem) => {
    try {
      await confirm(`确定删除 "${item.title}" 吗？`, '删除确认', {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消'
      });

      const device = devices.value.find(d => d.id === currentDeviceId.value);
      if (!device) return;

      if (item.source === 'builtin') {
        await deleteRuntimeJob(device.id, item.key, signal);
      } else {
        await api.delete(getDeviceEntryPath(device.id, `/task/${item.key}`), { signal });
      }
      notice.success('已删除');
      await fetchTasks(currentDeviceId.value, false);
    } catch (err) {
      // Cancelled
    }
  };

  const viewLogs = (item: RuntimeItem) => {
    binding.navigate(compatibilityHref({
      path: `/cluster/logs/${encodeURIComponent(item.key)}`,
      query: { entry_id: currentDeviceId.value, source: item.source },
      hash: '',
    }));
  };

  const handleSwitchDevice = (device: Device) => {
    deviceDialogVisible.value = false;
    deviceForm.value = { ...deviceForm.value, token: '' };
    binding.selectDevice(device.id);
  };

  const jobRuntimeStatusType = (item: RuntimeItem): 'success' | 'info' | 'warning' => {
    if (isRuntimeItemQueued(item)) return 'warning';
    return isRuntimeItemRunning(item) ? 'success' : 'info';
  };

  const isJobStatusButtonDisabled = (item: RuntimeItem) => {
    return isRuntimeItemQueued(item) || (item.source === 'builtin' && isRuntimeItemRunning(item));
  };

  const getJobStatusButtonTitle = (item: RuntimeItem) => {
    if (isRuntimeItemQueued(item)) return '排队中';
    if (!isRuntimeItemRunning(item)) return '点击执行';
    return item.source === 'command' ? '点击停止' : '作业正在运行';
  };

  const getServiceStatusButtonTitle = (item: RuntimeItem) => {
    if (isRuntimeItemRunning(item)) {
      return runtimeActionDescription(item, 'stop', '点击停止');
    }
    return runtimeActionDescription(item, 'trigger', '点击启动');
  };


  const reorderServices = async (from: number, to: number) => {
    if (reordering.value || signal.aborted) return;
    const rows = serviceItems.value.filter(item => item.source === 'command');
    const [moved] = rows.splice(from, 1);
    const entryId = currentDeviceId.value;
    if (!moved || !entryId || to < 0 || to > rows.length || from === to) return;
    rows.splice(to, 0, moved);
    reordering.value = true;
    try {
      await api.post(getDeviceEntryPath(entryId, '/task/reorder'), rows.map(item => item.key), { signal });
      notice.success('顺序已更新');
    } catch {
      notice.error('排序保存失败');
    } finally {
      try { await fetchTasks(entryId, true); }
      finally { reordering.value = false; }
    }
  };

  function mount() {
    window.addEventListener('click', closeRuntimeContextMenu);
    window.addEventListener('resize', updateViewportWidth);
  }

  function dispose() {
    window.removeEventListener('click', closeRuntimeContextMenu);
    window.removeEventListener('resize', updateViewportWidth);
    clearTimeout(feedbackTimer);
    clearTimeout(statusRefreshTimer);
    workspace.dispose();
    resolveConfirmation(false);
    resetDeviceTokenReveal();
    deviceForm.value = { mode: 'remote', server_url: '', name: '', token: '' };
    tokenForm.value = { token: '' };
  }

  function getView() {
    return {
      devices: devices.value, device: currentDevice.value, connectionError: deviceError.value, loading: loading.value,
      services: serviceItems.value, jobs: sortedJobItems.value, busyRows: busyRows.value, reordering: reordering.value,
      queue: currentRuntimeStatus.value?.queue ?? null,
      columnWidths: { name: runtimeNameColumnWidth.value, command: runtimeCommandColumnMinWidth.value, next: runtimeNextColumnWidth.value },
      menu: runtimeContextMenu.value, confirmation: confirmation.value, feedback: feedback.value,
      editingDevice: isEditingDevice.value, deviceConfig: currentDeviceConfig.value,
      tokenDisplay: deviceTokenDisplayValue.value, tokenVisible: isDeviceTokenVisible.value,
      revealingToken: tokenRevealLoading.value, tokenDialog: tokenDialogVisible.value, tokenForm: tokenForm.value,
      deviceDialog: deviceDialogVisible.value, deviceForm: deviceForm.value, addingDevice: addDeviceLoading.value,
      taskDialog: dialogVisible.value, editingTask: isEditingTask.value, taskForm: form.value, saving: saving.value,
      scheduleDialog: scheduleDialogVisible.value, scheduleTarget: scheduleTarget.value, nlpInput: nlpInput.value,
      jobDialog: jobCatalogDialogVisible.value, jobCatalog: jobCatalogItems.value,
      loadingCatalog: jobCatalogLoading.value, addingJob: addJobTypeLoadingKey.value,
    };
  }

  return {
    mount, dispose, getView,
    watchView: (render: (view: ReturnType<typeof getView>) => void) => watch(getView, render),
    update: (next: RuntimeOperationsState) => { state.value = next; },
    patchTaskForm: (patch: Partial<typeof form.value>) => { form.value = { ...form.value, ...patch }; },
    patchDeviceForm: (patch: Partial<typeof deviceForm.value>) => { deviceForm.value = { ...deviceForm.value, ...patch }; },
    patchDeviceConfig: (patch: Partial<Pick<typeof currentDeviceConfig.value, 'new_name' | 'server_url'>>) => {
      currentDeviceConfig.value = { ...currentDeviceConfig.value, ...patch };
    },
    setNewToken: (token: string) => { tokenForm.value = { token }; },
    setNlpInput: (text: string) => { nlpInput.value = text; },
    openDeviceDialog: () => { deviceDialogVisible.value = true; },
    closeDeviceDialog: () => { deviceDialogVisible.value = false; deviceForm.value = { ...deviceForm.value, token: '' }; },
    closeTokenDialog: () => { tokenDialogVisible.value = false; tokenForm.value = { token: '' }; },
    closeTaskDialog: () => { dialogVisible.value = false; },
    closeScheduleDialog: () => { scheduleDialogVisible.value = false; scheduleTarget.value = null; },
    closeJobDialog: () => { jobCatalogDialogVisible.value = false; },
    startEditingDevice, stopEditingDevice, updateDeviceConfig, toggleDeviceTokenVisibility, handleDeviceTokenInput,
    openTokenDialog, handleUpdateToken, handleSwitchDevice, handleAddDevice, handleDeleteDevice, openCreateDialog,
    openJobCatalogDialog, handleAddBuiltinJobType, handleSubmitTask, handleSubmitBuiltinSchedule, parseNlp,
    isRuntimeItemRunning, isJobStatusButtonDisabled, jobRuntimeStatusType, getJobStatusButtonTitle, getServiceStatusButtonTitle,
    handleServiceStatusClick, handleJobStatusClick, reorderServices, handleRuntimeRowContextMenu, closeRuntimeContextMenu,
    canConfigureRuntimeItem, canDeleteRuntimeItem, runtimeConfigureLabel, runtimeItemSupportsAction,
    runtimeInspectLabel, runtimeWakeLabel, runtimeRestartLabel, handleRuntimeContextExecute, handleRuntimeContextConfigure,
    handleRuntimeContextInspect, handleRuntimeContextWake, handleRuntimeContextRestart, handleRuntimeContextReset,
    handleRuntimeContextLogs, handleRuntimeContextDelete, resolveConfirmation, runtimeKindLabel,
  };
}

export type RuntimeOperationsController = ReturnType<typeof createRuntimeOperationsController>
export type RuntimeOperationsView = ReturnType<RuntimeOperationsController['getView']>
