import { createElement, type ReactNode } from 'react';
import { getAbsoluteParentPath } from '@/features/files/pathConstraints'
import { isProtectedMediaRoot } from '@/features/media/mediaRootProtection';
import { showGalleryMessage } from '@/features/media/galleryMessage';
import { DeviceGallerySortTools } from './DeviceGallerySortTools';
import { DeviceGalleryPagination, DeviceGalleryToolbar, type MediaIndexHint } from './DeviceGalleryToolbar';
import type { GalleryControls } from '@/features/media/components/galleryWorkspaceViews';
import type { DeviceDirectoryModel } from './DeviceDirectoryBrowser';
import type { FileMediaBinding, FileMediaState } from './fileMediaContract';
import {
  DEVICE_ROOT_SENTINEL,
  DEFAULT_DEVICE_MEDIA_PAGE_SIZE,
  DEFAULT_DIRECTORY_PAGE_SIZE,
  DEFAULT_DEVICE_MEDIA_SCAN_LIMIT,
  MIN_DEVICE_MEDIA_SCAN_LIMIT,
  MAX_DEVICE_MEDIA_SCAN_LIMIT,
  DIRECTORY_SORT_FIELD_OPTIONS,
  DEFAULT_DIRECTORY_SORT_PROGRAM,
  cloneDirectorySortProgram,
  isSameDirectorySortProgram,
  isSameGallerySortProgram,
  formatDirectorySortProgramSummary,
  isDeviceRootPath,
  normalizeMediaScanLimit,
  loadPersistedBackendSortProgram,
  loadPersistedDirectorySortProgram,
  persistBackendSortProgram,
  persistDirectorySortProgram,
  loadPersistedMediaScanLimit,
  persistMediaScanLimit,
  loadPersistedRecursiveDisplay,
  persistRecursiveDisplay,
  formatPathInput,
  normalizePathInput,
  loadPersistedPath,
  persistSelectedPath,
  getQueryString,
  getQueryBoolean,
} from './fileBrowserPreferences';

import {
  fetchDeviceDirectoryItems,
  fetchDeviceFileStreamUrl,
  fetchDeviceMedia,
  fetchDeviceMediaBlob,
  fetchDeviceThumbnailBlob,
  openDeviceEntryInLocalBrowser,
  revealDeviceEntryInFolder,
  setDeviceFileCover,
  setDeviceFileWeight,
  startDeviceEntryDelete,
  fetchDeviceEntryDeleteTask,
  type DeviceDirectoryItem,
  type DeviceDirectorySortProgram,
  type DeviceDirectoryListing,
  type DeviceDeleteTask,
  type DeviceFileSelector,
  type DeviceImageRecord,
  type DeviceMediaListRequest,
  type DeviceMediaListing,
  type DeviceMediaVisualHashStatus,
} from '@/api/deviceFiles';
import { createPdfDocumentFromDeviceFile } from '@/api/pdfDocuments';
import {
  cloneGallerySortProgram,
  createDefaultGallerySortProgram,
  formatGallerySortSummary,
  formatResolution,
  type GalleryImage,
  type GallerySortProgram,
  type GalleryUrlVariant,
} from '@/features/media/imageGalleryModel';
import { monitorPolledTask } from '@/utils/longTask';
import { resolveCodeyunPreviewKind } from '@/features/files/filePreviewRegistry';
import {
  isAbsolutePath,
  isSameOrSubPath,
  normalizeComparablePath,
} from '@/features/files/pathConstraints';

import { createWorkspaceState } from '@/utils/workspaceState';
import { fetchDevices, type Device } from '@/api/deviceEntries';
import { errorMessage } from '@/api/httpErrors';
import { compatibilityHref } from '@/router/resolveCompatibility';
import type { ReactRouteLocation, RouteNavigation } from '@/router/reactRoute';
import type { ImageGalleryHandle } from '@/features/media/components/ImageGalleryWorkspace';
import type { GalleryMediaMetadata } from '@/features/media/imageGallery';

import { galleryWorkspaceDefaults } from '@/features/media/components/galleryWorkspaceConfig';

interface DeviceBrowserImage extends GalleryImage {
  filePath: string;
  absolutePath: string;
  createdAt?: number | null;
  isFetchingUrl?: boolean;
}

const THUMBNAIL_MAX_EDGE = 360;
const MAX_CACHED_FULL_MEDIA = 8;
const MEDIA_PAGE_SIZE_OPTIONS = [20, 50, 100, 200];
const STREAMABLE_VIDEO_MIME_TYPES = new Set(['video/mp4', 'video/webm']);
const STREAMABLE_VIDEO_EXTENSIONS = ['.mp4', '.webm'];
const DEFAULT_BACKEND_SORT_PROGRAM = createDefaultGallerySortProgram();

interface DeviceBrowserOptions {
  route?: ReactRouteLocation;
  navigation: RouteNavigation;
  external?: FileMediaBinding;
  fixedDeviceId?: string;
  fixedRootPath?: string;
  hiddenDirectoryNames?: string[];
}

export function createDeviceBrowser(options: DeviceBrowserOptions) {
  const props = {
    ...options,
    fixedDeviceId: options.fixedDeviceId ?? '',
    fixedRootPath: options.fixedRootPath ?? '',
    hiddenDirectoryNames: options.hiddenDirectoryNames ?? [],
  };
  const { navigation } = options;
  const workspace = createWorkspaceState();
  const { cell: ref, computed, watch, afterUpdate } = workspace;
  const lifetime = new AbortController();
  const signal = props.external?.signal ? AbortSignal.any([lifetime.signal, props.external.signal]) : lifetime.signal;
  const externalState = ref<FileMediaState | undefined>(undefined);
  const route = ref(options.route ?? {path: '/cluster/files', fullPath: '/cluster/files', params: {}, query: {}, hash: ''});

  const devices = ref<Device[]>([]);
  const deviceFetchError = ref('');
  async function refreshDevices() {
    try {
      devices.value = await fetchDevices(signal);
      deviceFetchError.value = '';
    } catch (error) {
      if (!signal.aborted) deviceFetchError.value = errorMessage(error) || '读取设备列表失败';
    }
  }
  const normalizedFixedDeviceId = computed(() => (props.fixedDeviceId || '').trim().toLowerCase());
  const selectedEntryId = ref(getQueryString(route.value.query.entry_id));
  const selectedPath = ref(DEVICE_ROOT_SENTINEL);
  const pathInputValue = ref('');
  const listing = ref<DeviceDirectoryListing | null>(null);
  const mediaItems = ref<DeviceBrowserImage[]>([]);
  const galleryWorkspaceRef = ref<ImageGalleryHandle | null>(null);
  const recursiveDisplay = ref(false);
  const showSidebar = ref(true);
  const updateSidebar = (visible: boolean) => {
    showSidebar.value = visible;
    props.external?.setSidebar(visible);
  };
  const showDirectorySortEditor = ref(false);
  const showMediaSortEditor = ref(false);
  const isLoadingDevices = ref(false);
  const isLoadingListing = ref(false);
  const isLoadingMediaPage = ref(false);
  const genericPreviewFile = ref<DeviceDirectoryItem | null>(null);
  const revealingPath = ref('');
  const openingPdfPath = ref('');
  const directorySortProgram = ref<DeviceDirectorySortProgram>(cloneDirectorySortProgram(DEFAULT_DIRECTORY_SORT_PROGRAM));
  const backendSortProgram = ref<GallerySortProgram>(cloneGallerySortProgram(DEFAULT_BACKEND_SORT_PROGRAM));
  const mediaTotalCount = ref(0);
  const mediaTotalBytes = ref(0);
  const mediaTotalDurationMs = ref(0);
  const mediaPageSize = ref(DEFAULT_DEVICE_MEDIA_PAGE_SIZE);
  const currentMediaPage = ref(1);
  const currentDirectoryPage = ref(1);
  const mediaSnapshotId = ref<string | null>(null);
  const mediaListingDirty = ref(false);
  const mediaVisualHashStatus = ref<DeviceMediaVisualHashStatus | null>(null);
  const mediaScanLimit = ref(DEFAULT_DEVICE_MEDIA_SCAN_LIMIT);
  const mediaScanLimitInput = ref(DEFAULT_DEVICE_MEDIA_SCAN_LIMIT);
  const matchesFixedDevice = (device: { device_id?: string; name?: string }, target: string) => {
    const normalizedDeviceId = (device.device_id || '').trim().toLowerCase();
    const normalizedDeviceName = (device.name || '').trim().toLowerCase();
    return normalizedDeviceId === target || normalizedDeviceName === target;
  };
  const lockedDevice = computed(() => {
    const targetDeviceId = normalizedFixedDeviceId.value;
    if (!targetDeviceId) {
      return null;
    }
    return devices.value.find((device) => matchesFixedDevice(device, targetDeviceId)) ?? null;
  });
  const isDeviceLocked = computed(() => Boolean(normalizedFixedDeviceId.value));
  const lockedEntryId = computed(() => lockedDevice.value?.id ?? '');
  let directoryLoadVersion = 0;
  let mediaLoadVersion = 0;
  const pendingMediaRequests = new Map<string, Promise<void>>();

  const normalizedFixedRootPath = computed(() => {
    const normalized = normalizePathInput(props.fixedRootPath);
    return normalized && !isDeviceRootPath(normalized) ? normalized : '';
  });
  const hasFixedRootBoundary = computed(() => Boolean(normalizedFixedRootPath.value));
  const emptyBadgeText = '设备文件';
  const pathInputPlaceholder = computed(() =>
    hasFixedRootBoundary.value
      ? `当前页面限制在 ${normalizedFixedRootPath.value} 及其子目录`
      : '输入绝对路径，例如 D:\\home\\chenkunze\\data'
  );

  const isPathWithinFixedRoot = (pathValue: string) => {
    if (!hasFixedRootBoundary.value) {
      return true;
    }
    if (isDeviceRootPath(pathValue) || pathValue.split(/[\\/]+/).includes('..')) {
      return false;
    }
    return isSameOrSubPath(pathValue, normalizedFixedRootPath.value);
  };

  const applyPathConstraints = (value: string, options?: { fallbackToRoot?: boolean }) => {
    const normalized = normalizePathInput(value);
    if (!normalized) {
      return '';
    }
    if (!hasFixedRootBoundary.value) {
      return normalized;
    }
    if (isDeviceRootPath(normalized)) {
      return options?.fallbackToRoot === false ? '' : normalizedFixedRootPath.value;
    }
    if (isPathWithinFixedRoot(normalized)) {
      return normalized;
    }
    return options?.fallbackToRoot === false ? '' : normalizedFixedRootPath.value;
  };

  const resolvePathForEntry = (entryId: string, routePathValue: string) => {
    const routePath = routePathValue
      ? applyPathConstraints(routePathValue, { fallbackToRoot: true })
      : '';
    if (routePath) {
      return routePath;
    }
    const persistedPath = applyPathConstraints(loadPersistedPath(entryId), { fallbackToRoot: true });
    if (persistedPath) {
      return persistedPath;
    }
    return hasFixedRootBoundary.value ? normalizedFixedRootPath.value : DEVICE_ROOT_SENTINEL;
  };


  const canBrowseFor = (entryId: string, pathValue: string) =>
    Boolean(entryId && (isDeviceRootPath(pathValue) || isAbsolutePath(pathValue)));

  selectedPath.value = resolvePathForEntry(selectedEntryId.value, getQueryString(route.value.query.path));
  pathInputValue.value = formatPathInput(selectedPath.value);
  recursiveDisplay.value = false;

  const isPermanentMediaLibraryPath = (value: string) => (
    normalizeComparablePath(value)
      .split('\\')
      .some(isProtectedMediaRoot)
  );
  const normalizedPathInput = computed(() => normalizePathInput(selectedPath.value));
  const isPermanentMediaLibraryDirectory = computed(() => (
    isPermanentMediaLibraryPath(normalizedPathInput.value)
  ));
  const canDeleteMediaItem = (image: GalleryImage) => {
    const path = 'absolutePath' in image ? image.absolutePath : null;
    return typeof path === 'string' && Boolean(path) && !isPermanentMediaLibraryPath(path);
  };
  const canBrowse = computed(() => canBrowseFor(selectedEntryId.value, selectedPath.value));
  const shouldShowBrowserWorkspace = computed(() =>
    isLoadingListing.value
    || hasFixedRootBoundary.value
    || canBrowse.value
    || directoryEntries.value.length > 0
    || mediaItems.value.length > 0
    || !isDeviceRootPath(normalizedPathInput.value)
  );
  const isLockedDeviceMissing = computed(() =>
    isDeviceLocked.value && !lockedEntryId.value && devices.value.length > 0
  );
  const showEmptyPanel = computed(() => !devices.value.length || isLockedDeviceMissing.value);
  const emptyStateTitle = computed(() => {
    if (!devices.value.length && deviceFetchError.value) {
      return '设备列表加载失败';
    }
    return isLockedDeviceMissing.value ? `未找到设备 ${props.fixedDeviceId}` : '还没有可用设备';
  });
  const emptyStateDescription = computed(() => {
    if (!devices.value.length && deviceFetchError.value) {
      return `CodeYun 后端暂时不可用：${deviceFetchError.value}`;
    }
    if (isLockedDeviceMissing.value) {
      const targetPath = normalizedFixedRootPath.value || '固定目录';
      return `当前页面固定使用设备 ${props.fixedDeviceId}，但当前账号下没有找到对应入口。先到运行管理里添加或授权该设备，再回来浏览 ${targetPath}。`;
    }
    return '先到运行管理里添加本地或远程设备入口，再从设备上下文里浏览真实目录。';
  });
  const emptyActionLabel = computed(() =>
    !devices.value.length && deviceFetchError.value ? '重新加载' : '去运行管理'
  );
  const handleEmptyAction = async () => {
    if (!devices.value.length && deviceFetchError.value) {
      isLoadingDevices.value = true;
      try {
        await refreshDevices();
      } finally {
        isLoadingDevices.value = false;
      }
      return;
    }
    navigation.push('/cluster/runtime');
  };
  const listingItems = computed(() => listing.value?.items ?? []);
  const hiddenDirectoryNameSet = computed(() => new Set(
    props.hiddenDirectoryNames.map((name) => String(name || '').trim().toLowerCase()).filter(Boolean)
  ));
  const visibleListingItems = computed(() => listingItems.value.filter((entry) => (
    isPathWithinFixedRoot(entry.path)
    && (!entry.is_dir || !hiddenDirectoryNameSet.value.has(String(entry.name || '').trim().toLowerCase()))
  )));
  const fallbackFileEntries = computed(() => visibleListingItems.value.filter((entry) => {
    if (entry.is_dir) {
      return false;
    }
    const previewKind = resolveCodeyunPreviewKind(entry.name || entry.path);
    return previewKind === 'generic' || previewKind === 'unsupported';
  }));
  const galleryStorageKey = computed(() => `device_media_gallery_${selectedEntryId.value || 'default'}`);
  const mediaTotalDurationDaysText = computed(() => `${(mediaTotalDurationMs.value / 86_400_000).toFixed(2)}天`);
  const isPreviewableMediaPath = (nameOrPath: string) => {
    const previewKind = resolveCodeyunPreviewKind(nameOrPath);
    return previewKind === 'image' || previewKind === 'media' || previewKind === 'pdf';
  };
  const displayMediaItems = computed(() =>
    mediaItems.value.filter((item) => isPreviewableMediaPath(item.name || item.filePath))
  );
  const displayMediaTotalBytes = computed(() =>
    displayMediaItems.value.reduce((total, item) => total + (typeof item.size === 'number' ? item.size : 0), 0)
  );
  const getParentPathWithinConstraints = (value: string) => {
    const parent = getAbsoluteParentPath(value);
    if (!parent) {
      return '';
    }
    if (!hasFixedRootBoundary.value) {
      return parent;
    }
    return isPathWithinFixedRoot(parent) ? parent : normalizedFixedRootPath.value;
  };
  const canGoUp = computed(() => {
    if (!canBrowse.value || isDeviceRootPath(normalizedPathInput.value)) {
      return false;
    }
    const parent = getAbsoluteParentPath(normalizedPathInput.value);
    if (!parent) {
      return false;
    }
    if (!hasFixedRootBoundary.value) {
      return true;
    }
    return normalizeComparablePath(normalizedPathInput.value) !== normalizeComparablePath(normalizedFixedRootPath.value)
      && isPathWithinFixedRoot(parent);
  });
  const directoryEntries = computed(() => visibleListingItems.value.filter((entry) => entry.is_dir));
  const directoryPageCount = computed(() =>
    Math.max(1, Math.ceil(directoryEntries.value.length / DEFAULT_DIRECTORY_PAGE_SIZE))
  );
  const duplicateClusterRuleActive = computed(() =>
    backendSortProgram.value.rules.some((rule) => rule.field === 'duplicate_cluster')
  );
  const mediaVisualHashHint = computed<MediaIndexHint | null>(() => {
    const status = mediaVisualHashStatus.value;
    if (!duplicateClusterRuleActive.value || !status || status.total_image_count <= 0) {
      return null;
    }
    const scopeLabel = '当前页';
    return {
      label: status.complete
        ? `${scopeLabel}索引已就绪 ${status.indexed_count}/${status.total_image_count}`
        : `${scopeLabel}索引补齐中 ${status.indexed_count}/${status.total_image_count}`,
      tone: status.complete ? 'ready' : 'active',
      loading: !status.complete,
      detail: [
        '当前排序包含“重复聚簇”，后端只会对当前页条目复用或补齐视觉哈希，并做页内聚簇。',
        `${scopeLabel}图片：${status.total_image_count} 张`,
        `已就绪：${status.indexed_count} 张`,
        status.missing_count > 0 ? `待补齐：${status.missing_count} 张` : '待补齐：0 张',
        status.computed_count > 0 ? `本次现算：${status.computed_count} 张` : '',
        status.reused_content_hash_count > 0 ? `同内容复用：${status.reused_content_hash_count} 张` : '',
        status.prewarm_scheduled_count > 0 ? `后台已排队预热：${status.prewarm_scheduled_count} 张` : '',
      ].filter(Boolean).join('\n'),
    };
  });
  const showMediaToolbar = computed(() => displayMediaItems.value.length > 0);
  const galleryPagination = computed(() => showMediaToolbar.value ? {
    page: currentMediaPage.value,
    pageSize: mediaPageSize.value,
    total: mediaTotalCount.value,
    disabled: isLoadingListing.value || isLoadingMediaPage.value,
    pageSizeOptions: MEDIA_PAGE_SIZE_OPTIONS,
    onPageChange: handleMediaPageChange,
    onPageSizeChange: handleMediaPageSizeChange,
  } : null);
  const galleryFooter = computed(() => galleryPagination.value
    ? createElement(DeviceGalleryPagination, { pagination: galleryPagination.value, footer: true })
    : null);
  const renderGalleryControls = computed(() => {
    const pagination = galleryPagination.value;
    const duration = mediaTotalDurationDaysText.value;
    const index = mediaVisualHashHint.value;
    return (controls: GalleryControls, after?: ReactNode) => pagination || after
      ? createElement(DeviceGalleryToolbar, { controls, duration, index, pagination, after })
      : null;
  });
  const isBrowsingDeviceRoot = computed(() => isDeviceRootPath(normalizedPathInput.value));
  const isEmptyDirectoryWorkspace = computed(() => (
    canBrowse.value
    && !isBrowsingDeviceRoot.value
    && !isLoadingListing.value
    && !isLoadingMediaPage.value
    && directoryEntries.value.length === 0
    && fallbackFileEntries.value.length === 0
    && mediaTotalCount.value === 0
  ));
  const showDirectorySortTools = computed(() =>
    !isBrowsingDeviceRoot.value && (directoryEntries.value.length > 1 || showDirectorySortEditor.value)
  );
  const shouldUseGalleryWorkspace = computed(() =>
    displayMediaItems.value.length > 0
    || showDirectorySortTools.value
    || (canBrowse.value && !isBrowsingDeviceRoot.value)
  );
  const showWorkspaceChrome = computed(() => shouldUseGalleryWorkspace.value);
  const showSidebarPanel = computed(() => showWorkspaceChrome.value && showSidebar.value);
  const showDirectoryPanel = computed(() => showWorkspaceChrome.value ? showSidebar.value : true);
  const directorySortSummary = computed(() => formatDirectorySortProgramSummary(directorySortProgram.value));
  const mediaSortSummary = computed(() => formatGallerySortSummary(backendSortProgram.value));
  const gallerySortTools = computed(() => showWorkspaceChrome.value ? createElement(DeviceGallerySortTools, {
    directory: showDirectorySortTools.value ? {
      title: '目录排序',
      summary: directorySortSummary.value,
      open: showDirectorySortEditor.value,
      toggle: () => { showDirectorySortEditor.value = !showDirectorySortEditor.value; },
      editor: {
        modelValue: directorySortProgram.value,
        onChange: value => { directorySortProgram.value = value as DeviceDirectorySortProgram; },
        caption: '基于 devicefile 索引聚合递归大小、文件数、最新修改时间和权重。',
        helpText: '只影响当前层子目录顺序，不重新递归扫描设备目录。',
        fieldOptions: DIRECTORY_SORT_FIELD_OPTIONS,
        defaultProgram: DEFAULT_DIRECTORY_SORT_PROGRAM,
        collapseMetaToTooltip: true,
      },
    } : undefined,
    media: showMediaToolbar.value ? {
      title: '媒体排序',
      summary: mediaSortSummary.value,
      open: showMediaSortEditor.value,
      toggle: () => { showMediaSortEditor.value = !showMediaSortEditor.value; },
      editor: {
        modelValue: backendSortProgram.value,
        onChange: value => { backendSortProgram.value = value as GallerySortProgram; },
        emptyText: '',
        showCaption: false,
        showHelpText: false,
        showHint: false,
      },
    } : undefined,
  }) : null);
  const mediaEmptyInlineText = computed(() =>
    isLoadingMediaPage.value
      ? '图片加载中...'
      : fallbackFileEntries.value.length
        ? '上方列出普通文件。'
        : '当前筛选条件下没有可显示的媒体'
  );

  const syncPathInputFromSelection = () => {
    pathInputValue.value = formatPathInput(selectedPath.value);
  };

  let suppressNextBackendSortProgramReload = false;
  let suppressNextDirectorySortProgramReload = false;
  let suppressNextRecursiveDisplayReload = false;

  const restoreBackendSortProgram = (storageKey: string) => {
    suppressNextBackendSortProgramReload = true;
    backendSortProgram.value = loadPersistedBackendSortProgram(storageKey);
    showMediaSortEditor.value = !isSameGallerySortProgram(backendSortProgram.value, DEFAULT_BACKEND_SORT_PROGRAM);
  };

  const restoreDirectorySortProgram = (storageKey: string) => {
    suppressNextDirectorySortProgramReload = true;
    directorySortProgram.value = loadPersistedDirectorySortProgram(storageKey);
    showDirectorySortEditor.value = !isSameDirectorySortProgram(directorySortProgram.value, DEFAULT_DIRECTORY_SORT_PROGRAM);
  };

  const restoreMediaScanLimit = (storageKey: string) => {
    const restoredLimit = loadPersistedMediaScanLimit(storageKey);
    mediaScanLimit.value = restoredLimit;
    mediaScanLimitInput.value = restoredLimit;
  };

  const resolveRecursiveDisplayForRoute = (storageKey: string) => {
    const queryValue = getQueryBoolean(route.value.query.recursive);
    if (queryValue !== null) {
      return queryValue;
    }
    const persistedValue = loadPersistedRecursiveDisplay(storageKey);
    return persistedValue || Boolean(getQueryString(route.value.query.path));
  };

  const restoreRecursiveDisplay = (storageKey: string) => {
    suppressNextRecursiveDisplayReload = true;
    recursiveDisplay.value = resolveRecursiveDisplayForRoute(storageKey);
  };

  restoreBackendSortProgram(galleryStorageKey.value);
  restoreDirectorySortProgram(galleryStorageKey.value);
  restoreMediaScanLimit(galleryStorageKey.value);
  restoreRecursiveDisplay(galleryStorageKey.value);
  // 初始恢复发生在 watch 注册之前，不会触发监听器；不要让抑制标记吞掉
  // 用户加载页面后的第一次真实修改。设备切换时仍由 restore* 设置并消费标记。
  suppressNextBackendSortProgramReload = false;
  suppressNextDirectorySortProgramReload = false;
  suppressNextRecursiveDisplayReload = false;

  const commitPathInput = async (options?: { load?: boolean }) => {
    const rawNormalizedPath = normalizePathInput(pathInputValue.value);
    if (!rawNormalizedPath) {
      syncPathInputFromSelection();
      if (options?.load) {
        showGalleryMessage('warning', '请输入绝对路径');
      }
      return false;
    }

    const normalizedPath = applyPathConstraints(rawNormalizedPath, { fallbackToRoot: false });
    if (!normalizedPath) {
      syncPathInputFromSelection();
      if (options?.load && hasFixedRootBoundary.value) {
        showGalleryMessage('warning', `当前页面只允许浏览 ${normalizedFixedRootPath.value} 及其子目录`);
      }
      return false;
    }

    selectedPath.value = normalizedPath;
    syncPathInputFromSelection();
    if (options?.load) {
      await syncRouteQuery('push');
      await loadDirectory();
    }
    return true;
  };

  const buildDirectoryListPayload = () => ({
    absolute_path: normalizedPathInput.value,
    sort_program: cloneDirectorySortProgram(directorySortProgram.value),
  });

  const buildImagePayload = (image: DeviceBrowserImage): DeviceFileSelector => {
    return { absolute_path: image.absolutePath };
  };

  const isBrowserIncompatibleImage = (image: DeviceBrowserImage) =>
    /\.(?:heic|heif)$/i.test(image.name || image.absolutePath || '');

  const getMediaPageOffset = (page = currentMediaPage.value) =>
    Math.max(0, (Math.max(1, page) - 1) * Math.max(1, mediaPageSize.value));

  const getMediaPageScanLimit = (offset: number) => {
    const preloadLimit = Math.max(1, mediaScanLimit.value);
    const requestedEnd = Math.max(0, offset) + Math.max(1, mediaPageSize.value);
    return Math.max(preloadLimit, Math.ceil(requestedEnd / preloadLimit) * preloadLimit);
  };

  const buildMediaListPayload = (
    offset = getMediaPageOffset(),
    options?: { includeSnapshot?: boolean }
  ): DeviceMediaListRequest => ({
    absolute_path: normalizedPathInput.value,
    recursive: recursiveDisplay.value,
    // “预加载上限”只控制每批预计算规模。翻到批次之外时按整批扩展扫描范围，
    // 避免把首屏保护值误用成整个目录的结果上限。
    scan_limit: getMediaPageScanLimit(offset),
    sort_program: cloneGallerySortProgram(backendSortProgram.value),
    snapshot_id: options?.includeSnapshot === false ? undefined : (mediaSnapshotId.value ?? undefined),
    offset,
    limit: mediaPageSize.value,
    excluded_directory_names: props.hiddenDirectoryNames,
  });

  const resetMediaPagination = () => {
    mediaTotalCount.value = 0;
    mediaTotalBytes.value = 0;
    mediaTotalDurationMs.value = 0;
    currentMediaPage.value = 1;
    mediaSnapshotId.value = null;
    mediaListingDirty.value = false;
    mediaVisualHashStatus.value = null;
  };

  const mapDeviceMediaRecord = (record: DeviceImageRecord): DeviceBrowserImage => {
    const absolutePath = record.absolute_path || record.path;
    return workspace.record({
      id: String(record.id),
      name: record.name,
      relativePath: record.relative_path,
      folderPath: record.folder_path || '',
      folderDisplayPath: getParentPath(absolutePath) || normalizedPathInput.value,
      size: record.size,
      createdAt: typeof record.created_at === 'number' ? record.created_at : null,
      modifiedAt: record.modified_at,
      url: null,
      urlVariant: null,
      thumbnailFailed: false,
      thumbnailVersion: null,
      lastAccessedAt: null,
      urlNeedsRevoke: false,
      width: typeof record.width === 'number' ? record.width : null,
      height: typeof record.height === 'number' ? record.height : null,
      kind: record.kind ?? 'image',
      mimeType: record.mime_type ?? null,
      duration: typeof record.duration_ms === 'number' ? record.duration_ms / 1000 : null,
      weight: typeof record.weight === 'number' ? record.weight : 0,
      duplicateClusterOrder: typeof record.duplicate_cluster_order === 'number' ? record.duplicate_cluster_order : null,
      duplicateClusterDistance: typeof record.duplicate_cluster_distance === 'number' ? record.duplicate_cluster_distance : null,
      duplicateClusterMemberOrder: typeof record.duplicate_cluster_member_order === 'number' ? record.duplicate_cluster_member_order : null,
      duplicateClusterSize: typeof record.duplicate_cluster_size === 'number' ? record.duplicate_cluster_size : null,
      filePath: absolutePath,
      absolutePath,
      isFetchingUrl: false,
    });
  };

  const applyMediaListing = (mediaListing: DeviceMediaListing, options?: { append?: boolean }) => {
    mediaTotalCount.value = mediaListing.total_count ?? 0;
    mediaTotalBytes.value = mediaListing.total_bytes ?? 0;
    mediaTotalDurationMs.value = mediaListing.total_duration_ms ?? 0;
    mediaSnapshotId.value = mediaListing.snapshot_id ?? mediaSnapshotId.value;
    mediaListingDirty.value = false;
    mediaVisualHashStatus.value = mediaListing.visual_hash_status ?? null;

    const nextItems = mediaListing.media.map(mapDeviceMediaRecord);
    if (options?.append) {
      const existingIds = new Set(mediaItems.value.map((item) => item.id));
      mediaItems.value = mediaItems.value.concat(nextItems.filter((item) => !existingIds.has(item.id)));
      return;
    }

    replaceMediaItems(nextItems);
  };

  const upsertMediaRecordForPreview = (record: DeviceImageRecord) => {
    const nextItem = mapDeviceMediaRecord(record);
    const existingIndex = mediaItems.value.findIndex((item) => item.id === nextItem.id);
    if (existingIndex >= 0) {
      const previous = mediaItems.value[existingIndex];
      const merged = workspace.record({
        ...nextItem,
        url: previous.url,
        urlVariant: previous.urlVariant,
        urlNeedsRevoke: previous.urlNeedsRevoke,
        thumbnailFailed: previous.thumbnailFailed,
        thumbnailVersion: previous.thumbnailVersion,
        lastAccessedAt: previous.lastAccessedAt,
      });
      mediaItems.value = mediaItems.value.map((item, index) => index === existingIndex ? merged : item);
      return nextItem.id;
    }
    mediaItems.value = [...mediaItems.value, nextItem];
    return nextItem.id;
  };

  const loadMediaPage = async (
    page = currentMediaPage.value,
    options?: { resetSnapshot?: boolean }
  ) => {
    if (!selectedEntryId.value || !canBrowse.value) {
      resetMediaPagination();
      replaceMediaItems([]);
      return false;
    }

    const entryId = selectedEntryId.value;
    const pathValue = normalizedPathInput.value;
    const targetPage = Math.max(1, Math.floor(page || 1));
    const requestVersion = ++mediaLoadVersion;
    const shouldResetSnapshot = Boolean(options?.resetSnapshot || mediaListingDirty.value);
    if (shouldResetSnapshot) {
      mediaSnapshotId.value = null;
    }
    isLoadingMediaPage.value = true;
    try {
      const mediaResult = await fetchDeviceMedia(
        entryId,
        buildMediaListPayload(getMediaPageOffset(targetPage), {
          includeSnapshot: !shouldResetSnapshot,
        }),
        signal,
      );
      if (
        mediaLoadVersion !== requestVersion
        || selectedEntryId.value !== entryId
        || normalizedPathInput.value !== pathValue
      ) {
        return false;
      }

      applyMediaListing(mediaResult);
      currentMediaPage.value = targetPage;
      return true;
    } catch (error) {
      if (
        mediaLoadVersion === requestVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        console.error('Failed to load device media page', error);
        showGalleryMessage('error', '读取媒体分页失败');
      }
      return false;
    } finally {
      if (
        mediaLoadVersion === requestVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        isLoadingMediaPage.value = false;
      }
    }
  };

  const getParentPath = (filePath: string) => {
    const normalized = (filePath || '').trim();
    const lastSeparatorIndex = Math.max(normalized.lastIndexOf('/'), normalized.lastIndexOf('\\'));

    if (lastSeparatorIndex < 0) {
      return '';
    }
    if (lastSeparatorIndex === 0) {
      return normalized[0];
    }

    const parentPath = normalized.slice(0, lastSeparatorIndex);
    if (/^[a-zA-Z]:$/.test(parentPath)) {
      return `${parentPath}\\`;
    }
    return parentPath;
  };

  const hasDuration = (image: DeviceBrowserImage) =>
    typeof image.duration === 'number' && Number.isFinite(image.duration) && image.duration >= 0;

  const isVideoMedia = (image: DeviceBrowserImage) => image.kind === 'video';

  const isNativeStreamableVideo = (image: DeviceBrowserImage) => {
    if (image.kind !== 'video') {
      return false;
    }

    const normalizedMimeType = (image.mimeType || '').toLowerCase();
    if (normalizedMimeType && STREAMABLE_VIDEO_MIME_TYPES.has(normalizedMimeType)) {
      return true;
    }

    const normalizedName = image.name.toLowerCase();
    return STREAMABLE_VIDEO_EXTENSIONS.some((extension) => normalizedName.endsWith(extension));
  };

  const revokeMediaUrls = (items: DeviceBrowserImage[]) => {
    for (const item of items) {
      if (item.url && item.urlNeedsRevoke) {
        URL.revokeObjectURL(item.url);
      }
    }
  };

  const clearMediaUrl = (item: DeviceBrowserImage) => {
    if (item.url && item.urlNeedsRevoke) {
      URL.revokeObjectURL(item.url);
    }
    item.url = null;
    item.urlVariant = null;
    item.lastAccessedAt = null;
    item.urlNeedsRevoke = false;
  };

  const invalidateThumbnailCache = (item: DeviceBrowserImage) => {
    item.thumbnailFailed = false;
    item.thumbnailVersion = Date.now();
    if (item.urlVariant === 'thumbnail') {
      clearMediaUrl(item);
    }
  };

  const trimLoadedMediaCache = (protectedImageId?: string) => {
    const trimByVariant = (variant: GalleryUrlVariant, limit: number) => {
      const loadedItems = mediaItems.value
        .filter((item) => item.url && item.urlVariant === variant && !item.isFetchingUrl && item.id !== protectedImageId)
        .sort((left, right) => (left.lastAccessedAt ?? 0) - (right.lastAccessedAt ?? 0));

      const overflow = loadedItems.length - limit;
      if (overflow <= 0) {
        return;
      }

      for (const item of loadedItems.slice(0, overflow)) {
        clearMediaUrl(item);
      }
    };

    trimByVariant('full', MAX_CACHED_FULL_MEDIA);
  };

  const replaceMediaUrlFromBlob = (item: DeviceBrowserImage, blob: Blob, variant: GalleryUrlVariant) => {
    clearMediaUrl(item);
    item.url = URL.createObjectURL(blob);
    item.urlNeedsRevoke = true;
    item.urlVariant = variant;
    item.thumbnailFailed = false;
    item.lastAccessedAt = Date.now();
    trimLoadedMediaCache(item.id);
  };

  const replaceMediaUrlFromRemote = (item: DeviceBrowserImage, url: string, variant: GalleryUrlVariant) => {
    clearMediaUrl(item);
    item.url = url;
    item.urlNeedsRevoke = false;
    item.urlVariant = variant;
    item.thumbnailFailed = false;
    item.lastAccessedAt = Date.now();
    trimLoadedMediaCache(item.id);
  };

  const replaceMediaItems = (nextItems: DeviceBrowserImage[]) => {
    revokeMediaUrls(mediaItems.value);
    pendingMediaRequests.clear();
    mediaItems.value = nextItems;
  };

  const removeMediaItemLocally = (imageId: string) => {
    const target = mediaItems.value.find((item) => item.id === imageId);
    if (!target) {
      return;
    }

    clearMediaUrl(target);
    pendingMediaRequests.delete(imageId);
    mediaItems.value = mediaItems.value.filter((item) => item.id !== imageId);
    mediaTotalCount.value = Math.max(0, mediaTotalCount.value - 1);
    mediaTotalBytes.value = Math.max(0, mediaTotalBytes.value - (target.size || 0));
    mediaTotalDurationMs.value = Math.max(0, mediaTotalDurationMs.value - Math.round((target.duration || 0) * 1000));
  };

  const markMediaListingDirty = () => {
    mediaListingDirty.value = true;
    mediaSnapshotId.value = null;
  };

  const buildRouteQuery = (
    entryId = selectedEntryId.value,
    pathValue = normalizedPathInput.value,
    recursive = recursiveDisplay.value
  ) => {
    const nextQuery: Record<string, string> = {};
    if (entryId) {
      nextQuery.entry_id = entryId;
    }
    if (!isDeviceRootPath(pathValue)) {
      nextQuery.path = pathValue;
    }
    if (recursive) {
      nextQuery.recursive = '1';
    }
    return nextQuery;
  };

  const syncRouteQuery = async (mode: 'replace' | 'push' = 'replace') => {
    if (signal.aborted) return false;
    const currentRoutePath = normalizePathInput(getQueryString(route.value.query.path)) || DEVICE_ROOT_SENTINEL;
    const currentQuery = buildRouteQuery(
      getQueryString(route.value.query.entry_id),
      currentRoutePath,
      getQueryBoolean(route.value.query.recursive) === true
    );
    const nextQuery = buildRouteQuery();

    if (
      currentQuery.entry_id === nextQuery.entry_id
      && currentQuery.path === nextQuery.path
      && currentQuery.recursive === nextQuery.recursive
    ) {
      return false;
    }

    navigation[mode](compatibilityHref({ path: route.value.path, query: nextQuery, hash: '' }));
    return true;
  };

  const loadDirectory = async () => {
    if (props.external) {
      props.external.reloadDirectory();
      return;
    }
    if (!canBrowse.value) {
      listing.value = null;
      currentDirectoryPage.value = 1;
      resetMediaPagination();
      replaceMediaItems([]);
      return;
    }

    const listingRequestVersion = ++directoryLoadVersion;
    const mediaRequestVersion = ++mediaLoadVersion;
    const entryId = selectedEntryId.value;
    const pathValue = normalizedPathInput.value;
    const shouldClearMediaBeforeReload = listing.value?.absolute_path !== pathValue;
    isLoadingListing.value = true;
    isLoadingMediaPage.value = true;
    currentDirectoryPage.value = 1;
    currentMediaPage.value = 1;
    mediaSnapshotId.value = null;
    if (shouldClearMediaBeforeReload) {
      resetMediaPagination();
      replaceMediaItems([]);
    }
    const mediaResultPromise = fetchDeviceMedia(entryId, buildMediaListPayload(0, { includeSnapshot: false }), signal)
      .then((value) => ({ status: 'fulfilled' as const, value }))
      .catch((reason) => ({ status: 'rejected' as const, reason }));
    try {
      const directoryResult = await fetchDeviceDirectoryItems(entryId, buildDirectoryListPayload(), signal);
      if (
        listingRequestVersion !== directoryLoadVersion
        || selectedEntryId.value !== entryId
        || normalizedPathInput.value !== pathValue
      ) {
        return;
      }

      listing.value = directoryResult;
      isLoadingListing.value = false;
      await syncRouteQuery();

      const mediaResult = await mediaResultPromise;

      if (
        mediaRequestVersion === mediaLoadVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
        && mediaResult.status === 'fulfilled'
      ) {
        applyMediaListing(mediaResult.value);
      } else if (
        mediaRequestVersion === mediaLoadVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        resetMediaPagination();
        replaceMediaItems([]);
        showGalleryMessage('warning', '目录已加载，但媒体预览信息读取失败');
      }
    } catch (error) {
      if (signal.aborted || listingRequestVersion !== directoryLoadVersion) return;
      console.error('Failed to list device directory', error);
      listing.value = null;
      resetMediaPagination();
      replaceMediaItems([]);
      showGalleryMessage('error', 
        normalizedPathInput.value
          ? `目录读取失败：${normalizedPathInput.value}`
          : '读取设备文件失败'
      );
    } finally {
      if (
        listingRequestVersion === directoryLoadVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        isLoadingListing.value = false;
      }
      if (
        mediaRequestVersion === mediaLoadVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        isLoadingMediaPage.value = false;
      }
    }
  };

  const handleMediaPageChange = (page: number) => {
    if (page === currentMediaPage.value || isLoadingListing.value || isLoadingMediaPage.value) {
      return;
    }
    void loadMediaPage(page);
  };

  const handleDirectoryPageChange = (page: number) => {
    currentDirectoryPage.value = Math.min(directoryPageCount.value, Math.max(1, Math.floor(page || 1)));
  };

  const handleMediaPageSizeChange = (pageSize: number) => {
    const normalizedPageSize = Math.max(1, Math.floor(pageSize || DEFAULT_DEVICE_MEDIA_PAGE_SIZE));
    if (normalizedPageSize === mediaPageSize.value) {
      return;
    }
    mediaPageSize.value = normalizedPageSize;
    currentMediaPage.value = 1;
    void loadMediaPage(1, { resetSnapshot: true });
  };

  const handleMediaScanLimitChange = (nextLimit?: number) => {
    const normalizedLimit = normalizeMediaScanLimit(nextLimit);
    mediaScanLimitInput.value = normalizedLimit;
    if (normalizedLimit === mediaScanLimit.value) {
      return;
    }
    mediaScanLimit.value = normalizedLimit;
    persistMediaScanLimit(galleryStorageKey.value, normalizedLimit);
    currentMediaPage.value = 1;
    if (canBrowse.value) {
      void loadMediaPage(1, { resetSnapshot: true });
    }
  };

  const openDirectory = async (path: string) => {
    if (!isPathWithinFixedRoot(path)) return;
    selectedPath.value = path;
    syncPathInputFromSelection();
    await syncRouteQuery('push');
    await loadDirectory();
  };

  const goToParentDirectory = async () => {
    if (!canGoUp.value) {
      return;
    }
    const parentPath = getParentPathWithinConstraints(normalizedPathInput.value);
    selectedPath.value = parentPath;
    syncPathInputFromSelection();
    await syncRouteQuery('push');
    await loadDirectory();
  };

  const openFallbackFilePreview = (item: DeviceDirectoryItem) => {
    if (canBrowse.value && !item.is_dir) genericPreviewFile.value = item;
  };

  const directoryBrowser = computed<DeviceDirectoryModel>(() => ({
    devices: devices.value,
    entryId: selectedEntryId.value,
    deviceLocked: isDeviceLocked.value,
    loadingDevices: isLoadingDevices.value,
    path: pathInputValue.value,
    pathPlaceholder: pathInputPlaceholder.value,
    fixedRoot: normalizedFixedRootPath.value,
    canBrowse: canBrowse.value,
    canGoUp: canGoUp.value,
    loading: isLoadingListing.value,
    recursive: recursiveDisplay.value,
    scanLimit: mediaScanLimitInput.value,
    minScanLimit: MIN_DEVICE_MEDIA_SCAN_LIMIT,
    maxScanLimit: MAX_DEVICE_MEDIA_SCAN_LIMIT,
    directories: directoryEntries.value,
    files: fallbackFileEntries.value,
    previewingPath: genericPreviewFile.value?.path ?? null,
    page: currentDirectoryPage.value,
    pageSize: DEFAULT_DIRECTORY_PAGE_SIZE,
    chooseDevice: (id) => { selectedEntryId.value = id; },
    commitPath: (path, load) => {
      pathInputValue.value = path;
      void commitPathInput({ load });
    },
    goUp: goToParentDirectory,
    changeRecursive: (value) => { recursiveDisplay.value = value; },
    changeScanLimit: handleMediaScanLimitChange,
    openDirectory,
    previewFile: openFallbackFilePreview,
    changePage: handleDirectoryPageChange,
  }));

  const revealDeviceMediaInFolder = async (image: GalleryImage) => {
    if (!selectedEntryId.value) {
      return false;
    }

    const targetImage = image as DeviceBrowserImage;
    const targetPath = targetImage.absolutePath;
    if (!targetPath) {
      return false;
    }

    revealingPath.value = targetPath;
    try {
      const result = await revealDeviceEntryInFolder(selectedEntryId.value, buildImagePayload(targetImage));
      if (!result.launched) {
        showGalleryMessage('info', result.detail || '当前设备不支持直接打开所在目录');
      }
      return result.launched;
    } catch (error) {
      console.error('Failed to reveal device media file in folder', error);
      showGalleryMessage('error', '打开所在目录失败');
      return false;
    } finally {
      if (revealingPath.value === targetPath) {
        revealingPath.value = '';
      }
    }
  };

  const openPdfDocument = async (image: GalleryImage) => {
    if (!selectedEntryId.value) {
      return false;
    }
    const target = image as DeviceBrowserImage;
    if (target.kind !== 'pdf' || !target.absolutePath) {
      return false;
    }

    openingPdfPath.value = target.absolutePath;
    try {
      const document = await createPdfDocumentFromDeviceFile({
        entry_id: selectedEntryId.value,
        absolute_path: target.absolutePath,
      });
      if (!signal.aborted) navigation.push(`/reader?id=${document.id}`);
      return true;
    } catch (error) {
      console.error('Failed to open PDF document reader', error);
      showGalleryMessage('error', '打开 PDF 阅读器失败');
      return false;
    } finally {
      if (openingPdfPath.value === target.absolutePath) {
        openingPdfPath.value = '';
      }
    }
  };

  const openDeviceMediaInLocalBrowser = async (image: GalleryImage) => {
    if (!selectedEntryId.value) {
      return false;
    }

    const targetImage = image as DeviceBrowserImage;
    if (!targetImage.absolutePath) {
      return false;
    }

    try {
      const result = await openDeviceEntryInLocalBrowser(selectedEntryId.value, buildImagePayload(targetImage));
      if (!result.launched) {
        showGalleryMessage('info', result.detail || '当前设备不支持直接用本地浏览器打开');
      } else {
        showGalleryMessage('success', '已请求本地浏览器打开原文件');
      }
      return result.launched;
    } catch (error) {
      console.error('Failed to open device media file in local browser', error);
      showGalleryMessage('error', '本地浏览器打开失败');
      return false;
    }
  };

  const setVideoCover = async (imageId: string, cover: Blob) => {
    const target = mediaItems.value.find((item) => item.id === imageId);
    if (!target || !selectedEntryId.value) return false;

    try {
      await setDeviceFileCover(selectedEntryId.value, buildImagePayload(target), cover);
      invalidateThumbnailCache(target);
      if (target.urlVariant !== 'full') {
        await ensureMediaReady(target);
      }
      showGalleryMessage('success', '封面已更新');
      return true;
    } catch (error) {
      console.error('Failed to set device media cover', error);
      showGalleryMessage('error', '设置封面失败');
      return false;
    }
  };

  const updateImageWeight = async (imageId: string, nextWeight: number) => {
    const target = mediaItems.value.find((item) => item.id === imageId);
    if (!target || !selectedEntryId.value) return false;

    try {
      await setDeviceFileWeight(selectedEntryId.value, buildImagePayload(target), nextWeight);
      target.weight = nextWeight;
      return true;
    } catch (error) {
      console.error('Failed to update device media weight', error);
      showGalleryMessage('error', '更新权重失败');
      return false;
    }
  };

  const deleteImage = async (imageId: string) => {
    const target = mediaItems.value.find((item) => item.id === imageId);
    if (!target || !selectedEntryId.value) return false;
    if (isPermanentMediaLibraryPath(target.absolutePath)) {
      showGalleryMessage('info', '第1组是永久收藏区');
      return false;
    }
    const entryId = selectedEntryId.value;

    try {
      const started = await startDeviceEntryDelete(entryId, { absolute_path: target.absolutePath });
      await monitorPolledTask<DeviceDeleteTask>({
        initial: started.task,
        poll: (task) => fetchDeviceEntryDeleteTask(entryId, task.task_id || task.id),
        isRunning: (task) => task.status === 'pending' || task.status === 'running',
        getUpdatedAt: (task) => task.updated_at,
        getError: (task) => task.status === 'failed' ? (task.error_message || '删除文件失败') : '',
        pollIntervalMs: 1000,
        idleTimeoutMs: 30_000,
      });
      if (listing.value) {
        listing.value = {
          ...listing.value,
          items: listing.value.items.filter((item) => item.path !== target.absolutePath),
        };
      }
      removeMediaItemLocally(imageId);
      markMediaListingDirty();
      props.external?.reloadDirectory();
      showGalleryMessage('success', '文件已删除');
      return true;
    } catch (error) {
      console.error('Failed to delete device media file', error);
      showGalleryMessage('error', '删除文件失败');
      return false;
    }
  };

  const ensureMediaReady = async (image: GalleryImage, options?: { full?: boolean }) => {
    const target = mediaItems.value.find((item) => item.id === image.id);
    if (!target || !selectedEntryId.value) {
      return;
    }

    const desiredVariant: GalleryUrlVariant = options?.full ? 'full' : 'thumbnail';
    if (target.url && target.urlVariant === desiredVariant) {
      target.lastAccessedAt = Date.now();
      return;
    }
    if (target.kind === 'pdf' && desiredVariant === 'thumbnail') {
      target.urlVariant = 'thumbnail';
      target.thumbnailFailed = false;
      target.lastAccessedAt = Date.now();
      return;
    }
    if (desiredVariant === 'thumbnail' && target.thumbnailFailed) {
      return;
    }

    const pendingRequest = pendingMediaRequests.get(target.id);
    if (pendingRequest) {
      await pendingRequest;
      const updatedTarget = mediaItems.value.find((item) => item.id === image.id);
      if (updatedTarget?.url && updatedTarget.urlVariant === desiredVariant) {
        return;
      }
    }

    const requestVersion = mediaLoadVersion;
    const entryId = selectedEntryId.value;
    const pathValue = normalizedPathInput.value;
    const payload = buildImagePayload(target);
    const requestPromise = (async () => {
      target.isFetchingUrl = true;
      try {
        const latestTarget = mediaItems.value.find((item) => item.id === image.id);
        if (
          !latestTarget
          || mediaLoadVersion !== requestVersion
          || selectedEntryId.value !== entryId
          || normalizedPathInput.value !== pathValue
        ) {
          return;
        }

        if (desiredVariant === 'full' && isNativeStreamableVideo(target)) {
          const streamUrl = await fetchDeviceFileStreamUrl(entryId, payload);
          if (!streamUrl) {
            throw new Error('Empty stream url');
          }
          const currentTarget = mediaItems.value.find((item) => item.id === image.id);
          if (
            !currentTarget
            || mediaLoadVersion !== requestVersion
            || selectedEntryId.value !== entryId
            || normalizedPathInput.value !== pathValue
          ) {
            return;
          }
          replaceMediaUrlFromRemote(currentTarget, streamUrl, desiredVariant);
          return;
        }

        const useGeneratedImage = desiredVariant === 'thumbnail' || isBrowserIncompatibleImage(target);
        const blob = useGeneratedImage
          ? await fetchDeviceThumbnailBlob(entryId, payload, {
            max_edge: desiredVariant === 'full' ? 2048 : THUMBNAIL_MAX_EDGE,
            cache_key: target.thumbnailVersion ?? undefined,
          })
          : await fetchDeviceMediaBlob(entryId, payload, signal);
        const currentTarget = mediaItems.value.find((item) => item.id === image.id);
        if (
          !currentTarget
          || mediaLoadVersion !== requestVersion
          || selectedEntryId.value !== entryId
          || normalizedPathInput.value !== pathValue
        ) {
          return;
        }
        replaceMediaUrlFromBlob(currentTarget, blob, desiredVariant);
      } finally {
        const latestTarget = mediaItems.value.find((item) => item.id === image.id);
        if (latestTarget) {
          latestTarget.isFetchingUrl = false;
        }
        pendingMediaRequests.delete(image.id);
      }
    })();

    pendingMediaRequests.set(target.id, requestPromise);
    try {
      await requestPromise;
    } catch (error) {
      const latestTarget = mediaItems.value.find((item) => item.id === image.id);
      if (latestTarget && desiredVariant === 'thumbnail') {
        latestTarget.thumbnailFailed = true;
      }
      if (
        mediaLoadVersion === requestVersion
        && selectedEntryId.value === entryId
        && normalizedPathInput.value === pathValue
      ) {
        console.warn('Failed to fetch device media asset', target.filePath, error);
      }
    }
  };

  const openMediaClip = async (imageId: string, startSeconds: number, endSeconds: number) => {
    const normalizedStart = Math.max(0, Number(startSeconds) || 0);
    const normalizedEnd = Math.max(normalizedStart, Number(endSeconds) || normalizedStart);
    await galleryWorkspaceRef.value?.openMediaClip(imageId, normalizedStart, normalizedEnd);
  };

  const ensureMediaPlayableUrl = async (imageId: string) => {
    const target = mediaItems.value.find((item) => item.id === imageId);
    if (!target) {
      return '';
    }
    await ensureMediaReady(target, { full: true });
    const updatedTarget = mediaItems.value.find((item) => item.id === imageId);
    if (!updatedTarget?.url || updatedTarget.urlVariant !== 'full') {
      return '';
    }
    return updatedTarget.url;
  };

  const openMediaRecordClip = async (record: DeviceImageRecord, startSeconds: number, endSeconds: number) => {
    const imageId = upsertMediaRecordForPreview(record);
    await afterUpdate();
    await openMediaClip(imageId, startSeconds, endSeconds);
  };

  const ensureMediaRecordPlayableUrl = async (record: DeviceImageRecord) => {
    const imageId = upsertMediaRecordForPreview(record);
    await afterUpdate();
    return ensureMediaPlayableUrl(imageId);
  };

  watch(
    [() => route.value.query.entry_id, () => route.value.query.path, () => route.value.query.recursive],
    ([nextEntryId, nextPath]) => {
      if (props.external) return;
      const previousEntryId = selectedEntryId.value;
      const previousPath = normalizePathInput(selectedPath.value) || DEVICE_ROOT_SENTINEL;
      const normalizedEntryId = isDeviceLocked.value
        ? lockedEntryId.value
        : getQueryString(nextEntryId);
      const nextPathString = getQueryString(nextPath);
      const normalizedPath = resolvePathForEntry(normalizedEntryId, nextPathString);

      if (normalizedEntryId !== selectedEntryId.value) {
        selectedEntryId.value = normalizedEntryId;
      }
      if (normalizedPath !== selectedPath.value) {
        selectedPath.value = normalizedPath;
      }

      const nextRecursive = resolveRecursiveDisplayForRoute(`device_media_gallery_${normalizedEntryId || 'default'}`);
      if (nextRecursive !== recursiveDisplay.value) {
        recursiveDisplay.value = nextRecursive;
      }

      if (normalizedEntryId === previousEntryId && normalizedPath !== previousPath) {
        if (canBrowseFor(normalizedEntryId, normalizedPath)) {
          void loadDirectory();
        } else {
          listing.value = null;
          resetMediaPagination();
          replaceMediaItems([]);
        }
      }
    }
  );

  watch(lockedEntryId, (nextEntryId) => {
    if (!isDeviceLocked.value) {
      return;
    }
    if (!nextEntryId) {
      if (selectedEntryId.value) {
        selectedEntryId.value = '';
      }
      return;
    }
    if (selectedEntryId.value !== nextEntryId) {
      selectedEntryId.value = nextEntryId;
    }
  });

  watch(selectedEntryId, async (nextEntryId) => {
    if (props.external) return;
    if (isDeviceLocked.value && lockedEntryId.value && nextEntryId !== lockedEntryId.value) {
      selectedEntryId.value = lockedEntryId.value;
      return;
    }
    listing.value = null;
    resetMediaPagination();
    replaceMediaItems([]);
    restoreDirectorySortProgram(`device_media_gallery_${nextEntryId || 'default'}`);
    restoreBackendSortProgram(`device_media_gallery_${nextEntryId || 'default'}`);
    restoreMediaScanLimit(`device_media_gallery_${nextEntryId || 'default'}`);
    restoreRecursiveDisplay(`device_media_gallery_${nextEntryId || 'default'}`);
    const routeEntryId = getQueryString(route.value.query.entry_id);
    const restoredPath = resolvePathForEntry(
      nextEntryId,
      routeEntryId === nextEntryId ? getQueryString(route.value.query.path) : ''
    );
    if (restoredPath !== selectedPath.value) {
      selectedPath.value = restoredPath;
    }
    syncPathInputFromSelection();
    await syncRouteQuery(routeEntryId && routeEntryId !== nextEntryId ? 'push' : 'replace');
    if (canBrowse.value) {
      await loadDirectory();
    }
  });

  watch(selectedPath, (nextPath) => {
    if (props.external) return;
    persistSelectedPath(selectedEntryId.value, nextPath || DEVICE_ROOT_SENTINEL);
    syncPathInputFromSelection();
  });

  watch(directoryPageCount, (nextPageCount) => {
    if (currentDirectoryPage.value > nextPageCount) {
      currentDirectoryPage.value = nextPageCount;
    }
  });

  watch(recursiveDisplay, (nextRecursive) => {
    if (props.external) return;
    persistRecursiveDisplay(galleryStorageKey.value, nextRecursive);
    if (suppressNextRecursiveDisplayReload) {
      suppressNextRecursiveDisplayReload = false;
      return;
    }
    if (canBrowse.value) {
      currentMediaPage.value = 1;
      void syncRouteQuery('replace');
      void loadMediaPage(1, { resetSnapshot: true });
    }
  });

  watch(
    directorySortProgram,
    (nextProgram) => {
      persistDirectorySortProgram(galleryStorageKey.value, nextProgram);
      if (suppressNextDirectorySortProgramReload) {
        suppressNextDirectorySortProgramReload = false;
        return;
      }
      currentDirectoryPage.value = 1;
      if (canBrowse.value) {
        void loadDirectory();
      }
    },
    {}
  );

  watch(
    backendSortProgram,
    (nextProgram) => {
      persistBackendSortProgram(galleryStorageKey.value, nextProgram);
      if (suppressNextBackendSortProgramReload) {
        suppressNextBackendSortProgramReload = false;
        return;
      }
      if (canBrowse.value) {
        currentMediaPage.value = 1;
        void loadMediaPage(1, { resetSnapshot: true });
      }
    },
    {}
  );

  watch(externalState, (state, previous) => {
    if (!state) return;
    listing.value = state.listing;
    isLoadingListing.value = state.loading;
    if (!previous || previous.showSidebar !== state.showSidebar) showSidebar.value = state.showSidebar;
    if (previous && previous.entryId === state.entryId && previous.path === state.path
        && previous.recursive === state.recursive && previous.scanLimit === state.scanLimit) return;

    ++mediaLoadVersion;
    genericPreviewFile.value = null;
    const entryChanged = selectedEntryId.value !== state.entryId;
    selectedEntryId.value = state.entryId;
    selectedPath.value = state.path;
    recursiveDisplay.value = state.recursive;
    mediaScanLimit.value = state.scanLimit;
    if (entryChanged) {
      restoreDirectorySortProgram(galleryStorageKey.value);
      restoreBackendSortProgram(galleryStorageKey.value);
    }
    resetMediaPagination();
    replaceMediaItems([]);
    if (!isDeviceRootPath(state.path)) void loadMediaPage(1, { resetSnapshot: true });
  }, { immediate: true });


  async function start() {
    if (props.external) return;
    isLoadingDevices.value = true;
    try {
      await refreshDevices();
    } finally {
      isLoadingDevices.value = false;
    }

    if (signal.aborted) return;
    if (!devices.value.length) {
      selectedEntryId.value = '';
      return;
    }

    if (isDeviceLocked.value) {
      if (!lockedEntryId.value) {
        selectedEntryId.value = '';
        return;
      }
      if (selectedEntryId.value !== lockedEntryId.value) {
        selectedEntryId.value = lockedEntryId.value;
        return;
      }
    } else if (!selectedEntryId.value || !devices.value.some((device) => device.id === selectedEntryId.value)) {
      selectedEntryId.value = devices.value[0].id;
      return;
    }

    await syncRouteQuery();
    if (canBrowse.value) {
      await loadDirectory();
    }
  }

  const galleryImages = computed(() => displayMediaItems.value.map(image => ({ ...image })));
  const gallery = computed(() => ({
    ...galleryWorkspaceDefaults,
    emptySteps: [],
    images: galleryImages.value,
    showSidebar: showSidebarPanel.value,
    sidebarExtra: gallerySortTools.value,
    renderControls: renderGalleryControls.value,
    footer: galleryFooter.value,
    showSidebarWhenEmpty: true,
    showSortProgram: false,
    showThumbnailScaleControl: false,
    showViewModeControl: false,
    showResultLabel: false,
    showGallerySummary: false,
    showGalleryTop: showDirectoryPanel.value,
    layoutMode: 'top-panels' as const,
    showVisibleCountStat: false,
    summaryTotalBytes: displayMediaTotalBytes.value,
    preserveOrder: true,
    storageKeyPrefix: galleryStorageKey.value,
    itemLabel: '媒体',
    itemCountLabel: '项媒体',
    emptyBadge: '设备文件',
    emptyTitle: '当前目录没有媒体',
    emptyDescription: '可以从上方目录进入子目录，或打开递归检索查看子目录媒体。',
    emptyInlineText: mediaEmptyInlineText.value,
    showFolderFilter: false,
    ensureImageReady: ensureMediaReady,
    setVideoCover,
    updateImageWeight,
    deleteImage: isPermanentMediaLibraryDirectory.value ? undefined : deleteImage,
    canDeleteImage: canDeleteMediaItem,
    revealImageInFolder: revealDeviceMediaInFolder,
    openFileInLocalBrowser: openDeviceMediaInLocalBrowser,
    openPdfDocument,
    deleteButtonText: '删除文件',
    setCoverButtonText: '设为封面',
    openLocalBrowserButtonText: '本地浏览器打开',
    openPdfButtonText: '打开阅读器',
    showQuickDeleteForNonPositiveWeight: !isPermanentMediaLibraryDirectory.value,
  }));

  const scope = computed(() => ({
    selectedEntryId: selectedEntryId.value,
    selectedPath: normalizedPathInput.value,
    mediaItems: galleryImages.value,
    canBrowse: canBrowse.value,
    recursiveDisplay: recursiveDisplay.value,
    mediaScanLimit: mediaScanLimit.value,
    directoryEntries: directoryEntries.value,
    reloadDirectory: loadDirectory,
  }));

  const view = computed(() => ({
    empty: !props.external && showEmptyPanel.value ? {
      badge: emptyBadgeText,
      title: emptyStateTitle.value,
      description: emptyStateDescription.value,
      action: emptyActionLabel.value,
      loading: isLoadingDevices.value,
    } : null,
    loading: isLoadingListing.value,
    emptyDirectory: isEmptyDirectoryWorkspace.value,
    browser: shouldShowBrowserWorkspace.value,
    directory: props.external ? null : directoryBrowser.value,
    gallery: shouldUseGalleryWorkspace.value ? gallery.value : null,
    sidebar: showSidebar.value,
    emptyText: mediaEmptyInlineText.value,
    preview: genericPreviewFile.value ? { item: genericPreviewFile.value, entryId: selectedEntryId.value } : null,
    scope: scope.value,
  }));
  const listeners = new Set<() => void>();
  let snapshot = view.value;
  watch(view, (next) => {
    snapshot = next;
    for (const listener of listeners) listener();
  }, { phase: 'afterRender' });
  externalState.value = props.external?.state;

  return {
    start,
    setRoute: (next: ReactRouteLocation) => { route.value = next; },
    update: (next: FileMediaState) => { externalState.value = next; },
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    handleEmptyAction,
    updateSidebar,
    attachGallery: (handle: ImageGalleryHandle | null) => { galleryWorkspaceRef.value = handle; },
    updateMediaMetadata: (id: string, metadata: GalleryMediaMetadata) => {
      const image = mediaItems.value.find(item => item.id === id);
      if (image) Object.assign(image, metadata);
    },
    closePreview: () => { genericPreviewFile.value = null; },
    openMediaClip, openMediaRecordClip, ensureMediaPlayableUrl, ensureMediaRecordPlayableUrl,
    dispose() {
      lifetime.abort();
      ++directoryLoadVersion;
      ++mediaLoadVersion;
      listeners.clear();
      workspace.dispose();
      revokeMediaUrls(mediaItems.value);
    },
  };
}
