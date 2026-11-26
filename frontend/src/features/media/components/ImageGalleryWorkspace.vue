<template>
  <div ref="workspaceViewsHost" class="workspace-views-host" />
  <Teleport v-if="galleryTopHost && showGalleryTop && $slots['gallery-top']" :to="galleryTopHost">
    <slot name="gallery-top" />
  </Teleport>
  <Teleport v-if="galleryControlsHost && $slots['gallery-controls-after']" :to="galleryControlsHost">
    <slot name="gallery-controls-after" />
  </Teleport>
</template>

<script setup lang="ts">
import { createElement, type ReactNode } from 'react';
import { computed, nextTick, onBeforeUnmount, onMounted, onUnmounted, ref, shallowRef, toRef, useSlots, watch, watchEffect } from 'vue';
import { showGalleryMessage } from '@/features/media/galleryMessage';

import type { GalleryCardActions, GalleryCardLayout, GalleryMediaCard } from './GalleryMediaCards';
import type { GalleryPreviewActions, GalleryPreviewModel } from './GalleryPreview';
import { mountGalleryWorkspaceViews, type GalleryControls } from './galleryWorkspaceViews';
import {
  ALL_FOLDERS,
  cloneGallerySortProgram,
  formatDuration,
  isPdfGalleryItem,
  isVideoGalleryItem,
  type GalleryImage,
  type GallerySortProgram,
  useImageGalleryState,
} from '@/features/media/imageGallery';
import {
  createEmptyMasonryColumnHeights,
  createEmptyMasonryColumnIds,
  estimateMasonryColumnCount,
  estimateMasonryColumnWidth,
  estimateMasonryItemHeight as estimateMasonryItemHeightBase,
  estimateMasonryReferenceWidth,
  getKnownMasonryAspectRatio,
  getMasonryBatchSize as getMasonryBatchSizeBase,
  getUnresolvedMasonryImages,
  isMasonryRenderable,
} from '@/features/media/imageGalleryMasonry';

const props = withDefaults(
  defineProps<{
    images: GalleryImage[];
    sidebarExtra?: ReactNode;
    renderControls?: (controls: GalleryControls, after?: ReactNode) => ReactNode;
    footer?: ReactNode;
    sourceLabel?: string;
    sourceTag?: string;
    sourceTagType?: '' | 'primary' | 'success' | 'warning' | 'info' | 'danger';
    emptyBadge: string;
    emptyTitle: string;
    emptyDescription: string;
    emptyInlineText?: string;
    emptySteps?: string[];
    storageKeyPrefix?: string;
    showSidebar: boolean;
    showSidebarWhenEmpty?: boolean;
    showFolderFilter?: boolean;
    showSortProgram?: boolean;
    showThumbnailScaleControl?: boolean;
    showViewModeControl?: boolean;
    showResultLabel?: boolean;
    showGallerySummary?: boolean;
    showGalleryTop?: boolean;
    layoutMode?: 'default' | 'top-panels';
    showVisibleCountStat?: boolean;
    summaryTotalBytes?: number | null;
    preserveOrder?: boolean;
    ensureImageReady?: (image: GalleryImage, options?: { full?: boolean }) => Promise<void>;
    setVideoCover?: (imageId: string, cover: Blob) => Promise<boolean>;
    updateImageWeight?: (imageId: string, nextWeight: number) => Promise<boolean>;
    deleteImage?: (imageId: string) => Promise<boolean>;
    canDeleteImage?: (image: GalleryImage) => boolean;
    revealImageInFolder?: (image: GalleryImage) => Promise<boolean | void>;
    openFileInLocalBrowser?: (image: GalleryImage) => Promise<boolean | void>;
    openPdfDocument?: (image: GalleryImage) => Promise<boolean | void>;
    deleteButtonText?: string;
    setCoverButtonText?: string;
    revealButtonText?: string;
    openLocalBrowserButtonText?: string;
    openPdfButtonText?: string;
    deleteTip?: string;
    itemLabel?: string;
    itemCountLabel?: string;
    showQuickDeleteForNonPositiveWeight?: boolean;
  }>(),
  {
    sourceLabel: '',
    sourceTag: '',
    sourceTagType: 'primary',
    emptySteps: () => [],
    storageKeyPrefix: 'image_gallery',
    showSidebarWhenEmpty: false,
    showFolderFilter: true,
    showSortProgram: true,
    showThumbnailScaleControl: true,
    showViewModeControl: true,
    showResultLabel: true,
    showGallerySummary: true,
    showGalleryTop: true,
    layoutMode: 'default',
    showVisibleCountStat: true,
    summaryTotalBytes: null,
    preserveOrder: false,
    deleteButtonText: '删除图片',
    setCoverButtonText: '设为封面',
    revealButtonText: '打开所在目录',
    openLocalBrowserButtonText: '浏览器打开原文件',
    openPdfButtonText: '打开阅读器',
    deleteTip: '',
    itemLabel: '图片',
    itemCountLabel: '张图片',
    showQuickDeleteForNonPositiveWeight: false,
  }
);

const emit = defineEmits<{
  (event: 'update:showSidebar', value: boolean): void;
  (event: 'update:sortProgram', value: GallerySortProgram): void;
}>();

interface PreviewClipRange {
  start: number;
  end: number;
  isAutoPauseArmed: boolean;
}

type PreviewClipStatus = 'idle' | 'loading' | 'seeking' | 'waiting' | 'ready' | 'error';

const showSidebarModel = computed({
  get: () => props.showSidebar,
  set: (value: boolean) => emit('update:showSidebar', value),
});

const allItemsLabel = computed(() => `全部${props.itemLabel}`);
const emptyInlineText = computed(() =>
  props.emptyInlineText || `当前筛选条件下没有可显示的${props.itemLabel}`
);
const summaryTotalBytes = computed(() =>
  typeof props.summaryTotalBytes === 'number' && Number.isFinite(props.summaryTotalBytes) && props.summaryTotalBytes >= 0
    ? props.summaryTotalBytes
    : totalBytes.value
);
const previewVideoRef = ref<HTMLVideoElement | null>(null);

const {
  galleryScrollRef,
  keyword,
  folderFilter,
  sortProgram,
  sortSummaryLabel,
  galleryWidth,
  thumbnailScale,
  thumbnailWidth,
  viewMode,
  previewVisible,
  previewImageId,
  previewIndex,
  previewImage,
  previewPositionText,
  hasPreviousImage,
  hasNextImage,
  folderOptions,
  currentFolderLabel,
  visibleImages,
  totalBytes,
  setPreviewImage,
  handleImageLoad,
  handleVideoMetadata,
} = useImageGalleryState(toRef(props, 'images'), {
  storageKeyPrefix: props.storageKeyPrefix,
  showSidebar: showSidebarModel,
  allItemsLabel: allItemsLabel.value,
  enableFolderFilter: toRef(props, 'showFolderFilter'),
  preserveOrder: toRef(props, 'preserveOrder'),
  onPreviewArrowKey: handlePreviewArrowKey,
  onPreviewVerticalArrowKey: handlePreviewWeightArrowKey,
});

watch(
  sortProgram,
  (value) => {
    emit('update:sortProgram', cloneGallerySortProgram(value));
  },
  { deep: true, immediate: true }
);

const deletingImageId = ref<string | null>(null);
const revealingImageId = ref<string | null>(null);
const settingCoverImageId = ref<string | null>(null);
const openingLocalBrowserImageId = ref<string | null>(null);
const openingPdfImageId = ref<string | null>(null);
const updatingWeightById = ref<Record<string, boolean>>({});
const mediaCardElements = new Map<string, Element>();
const galleryScrollTop = ref(0);
const pendingFocusRestoreImageId = ref<string | null>(null);
let mediaVisibilityObserver: IntersectionObserver | null = null;
let masonryLoadMoreObserver: IntersectionObserver | null = null;
const lastPreviewedVideoId = ref<string | null>(null);
const previewClip = ref<PreviewClipRange | null>(null);
const previewClipStatus = ref<PreviewClipStatus>('idle');

function handlePreviewArrowKey(direction: -1 | 1) {
  if (!previewImage.value || !isVideo(previewImage.value)) {
    return false;
  }
  const video = previewVideoRef.value;
  if (!video) {
    return true;
  }
  const nextTime = video.currentTime + direction * 10;
  const maximumTime = Number.isFinite(video.duration) ? video.duration : nextTime;
  video.currentTime = Math.max(0, Math.min(nextTime, maximumTime));
  if (direction > 0 && video.paused) {
    void video.play().catch(() => undefined);
  }
  previewClip.value = null;
  previewClipStatus.value = 'idle';
  return true;
}

function handlePreviewWeightArrowKey(direction: -1 | 1) {
  const image = previewImage.value;
  if (!image || !props.updateImageWeight) {
    return false;
  }
  if (!isWeightUpdating(image.id)) {
    void handleAdjustImageWeight(image.id, direction);
  }
  return true;
}

function handlePreviewVideoWeightKey(direction: -1 | 1, event: KeyboardEvent) {
  if (event.defaultPrevented) {
    return;
  }
  const image = previewImage.value;
  if (!image || !props.updateImageWeight) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  if (isWeightUpdating(image.id)) {
    return;
  }
  void handleAdjustImageWeight(image.id, direction);
}

const handleThumbnailScaleChange = (value: number) => {
  thumbnailScale.value = value;
};

const handleViewModeChange = (value: 'grid' | 'masonry') => {
  viewMode.value = value;
};
const masonryLoadMoreSentinelRef = ref<HTMLElement | null>(null);
let preserveNextMasonryReset = false;
const THUMBNAIL_WARM_CONCURRENCY = 3;
const MASONRY_THUMBNAIL_WARM_CONCURRENCY = 6;
const MAX_PREWARM_VISIBLE_MEDIA = 18;
const MASONRY_INITIAL_ROW_COUNT = 4;
const MASONRY_LOAD_MORE_ROW_COUNT = 2;
const MASONRY_LOAD_MORE_THRESHOLD = 64;
const MAX_MASONRY_AUTOFILL_BATCHES = 2;
const queuedThumbnailIds = new Set<string>();
const thumbnailWarmQueue: string[] = [];
const masonryRenderedColumnIds = ref<string[][]>([]);
const masonryRenderedColumnHeights = ref<number[]>([]);
const masonryAspectRatioHint = ref(1);
const masonryTargetCount = ref(0);
const masonryLoadedSourceCount = ref(0);
const isMasonryBatchLoading = ref(false);
const masonryAutoFillBatchCount = ref(0);
let masonryBatchSession = 0;
let masonryBatchPromise: Promise<void> | null = null;
let activeThumbnailWarmCount = 0;

const getPreviewFolderPath = (image: GalleryImage) => image.folderDisplayPath || image.folderPath || '根目录';
const isVideo = (image: GalleryImage) => isVideoGalleryItem(image);
const isPdf = (image: GalleryImage) => isPdfGalleryItem(image);
const hasDuration = (image: GalleryImage) =>
  typeof image.duration === 'number' && Number.isFinite(image.duration) && image.duration >= 0;
const getImageWeight = (image: GalleryImage) =>
  typeof image.weight === 'number' && Number.isFinite(image.weight) ? Math.trunc(image.weight) : 0;
const shouldShowWeightPanel = (image: GalleryImage) =>
  typeof image.weight === 'number' || Boolean(props.updateImageWeight);
const shouldShowQuickDeleteButton = (image: GalleryImage) =>
  Boolean(props.deleteImage)
  && (props.canDeleteImage?.(image) ?? true)
  && Boolean(props.showQuickDeleteForNonPositiveWeight)
  && getImageWeight(image) <= 0;
const isWeightUpdating = (imageId: string) => Boolean(updatingWeightById.value[imageId]);
const getMediaFormatLabel = (image: GalleryImage) => {
  const source = image.name || image.relativePath || '';
  const lastDotIndex = source.lastIndexOf('.');
  if (lastDotIndex >= 0 && lastDotIndex < source.length - 1) {
    return source.slice(lastDotIndex + 1).toLowerCase();
  }

  const mimeSubtype = image.mimeType?.split('/')[1];
  if (mimeSubtype) {
    return mimeSubtype.toLowerCase();
  }

  if (isPdf(image)) return 'pdf';
  return isVideo(image) ? 'video' : 'image';
};
const getLoadingText = (image: GalleryImage | null) => {
  if (image && isPdf(image)) return 'PDF 加载中';
  if (image?.thumbnailFailed) {
    return image && isVideo(image) ? '暂无视频首帧，点击预览播放' : '缩略图生成失败';
  }
  return image && isVideo(image) ? '视频首帧加载中' : '缩略图加载中';
};
const previewClipLabel = computed(() => (
  previewClip.value
    ? `${formatDuration(previewClip.value.start)} - ${formatDuration(previewClip.value.end)}`
    : ''
));
const previewVideoSource = computed(() => {
  const url = previewImage.value?.url || '';
  return url.split('#')[0];
});
const previewClipStatusText = computed(() => {
  const clip = previewClip.value;
  if (!clip) {
    return '';
  }
  if (previewClipStatus.value === 'loading') {
    return '正在加载视频';
  }
  if (previewClipStatus.value === 'seeking') {
    return `正在定位到 ${formatDuration(clip.start)}`;
  }
  if (previewClipStatus.value === 'waiting') {
    return `正在缓冲 ${formatDuration(clip.start)} 附近的数据`;
  }
  if (previewClipStatus.value === 'error') {
    return '片段加载失败，可能是视频编码或浏览器不支持直接跳播';
  }
  return '';
});

const ensureImage = async (imageId: string, options?: { full?: boolean }) => {
  if (!props.ensureImageReady) return true;
  const image = props.images.find((item) => item.id === imageId);
  if (!image) return false;
  const desiredVariant = options?.full ? 'full' : 'thumbnail';
  if (image.url && image.urlVariant === desiredVariant) return true;
  await props.ensureImageReady(image, options);
  return true;
};

const handleAdjustImageWeight = async (imageId: string, delta: number) => {
  if (!props.updateImageWeight || isWeightUpdating(imageId)) {
    return;
  }

  const image = props.images.find((item) => item.id === imageId);
  if (!image) {
    return;
  }

  const currentWeight = getImageWeight(image);
  updatingWeightById.value = {
    ...updatingWeightById.value,
    [imageId]: true,
  };
  try {
    await props.updateImageWeight(imageId, currentWeight + delta);
  } finally {
    const nextState = { ...updatingWeightById.value };
    delete nextState[imageId];
    updatingWeightById.value = nextState;
  }
};

const estimateMasonryAspectRatio = () => {
  const samples = visibleImages.value
    .slice(0, 60)
    .map((image) => getKnownMasonryAspectRatio(image))
    .filter((ratio): ratio is number => ratio !== null)
    .sort((left, right) => left - right);

  if (!samples.length) {
    return 1;
  }

  return samples[Math.floor(samples.length / 2)] ?? 1;
};

const masonryReferenceWidth = computed(() =>
  estimateMasonryReferenceWidth(thumbnailWidth.value, masonryAspectRatioHint.value)
);

const masonryColumnCount = computed(() => {
  const width = galleryWidth.value || galleryScrollRef.value?.clientWidth || 0;
  return estimateMasonryColumnCount(width, masonryReferenceWidth.value);
});

const masonryColumnWidth = computed(() => {
  const width = galleryWidth.value || galleryScrollRef.value?.clientWidth || 0;
  return estimateMasonryColumnWidth(width, masonryColumnCount.value, thumbnailWidth.value);
});

const getMasonryBatchSize = (rowCount: number) =>
  getMasonryBatchSizeBase(masonryColumnCount.value, rowCount);

const estimateMasonryItemHeight = (image: GalleryImage) =>
  estimateMasonryItemHeightBase(image, masonryColumnWidth.value, masonryAspectRatioHint.value);

const createCurrentEmptyMasonryColumnIds = (columnCount = masonryColumnCount.value) =>
  createEmptyMasonryColumnIds(columnCount);

const createCurrentEmptyMasonryColumnHeights = (columnCount = masonryColumnCount.value) =>
  createEmptyMasonryColumnHeights(columnCount);

const ensureMasonryColumnState = (columnCount = masonryColumnCount.value) => {
  const normalizedColumnCount = Math.max(1, columnCount);
  if (masonryRenderedColumnIds.value.length !== normalizedColumnCount) {
    masonryRenderedColumnIds.value = createCurrentEmptyMasonryColumnIds(normalizedColumnCount);
  }
  if (masonryRenderedColumnHeights.value.length !== normalizedColumnCount) {
    masonryRenderedColumnHeights.value = createCurrentEmptyMasonryColumnHeights(normalizedColumnCount);
  }
};

const rebuildMasonryColumnHeights = () => {
  ensureMasonryColumnState();
  const imageById = new Map(props.images.map((image) => [image.id, image]));
  masonryRenderedColumnHeights.value = masonryRenderedColumnIds.value.map((columnIds) =>
    columnIds.reduce((sum, imageId) => {
      const image = imageById.get(imageId);
      if (!image) {
        return sum;
      }
      return sum + estimateMasonryItemHeight(image);
    }, 0)
  );
};

const renderedMasonryColumns = computed(() => {
  const candidateById = new Map(visibleImages.value.map((image) => [image.id, image]));
  return masonryRenderedColumnIds.value.map((columnIds) =>
    columnIds
      .map((imageId) => candidateById.get(imageId) ?? null)
      .filter((image): image is GalleryImage => Boolean(image))
  );
});

const describeCard = (image: GalleryImage): GalleryMediaCard => ({
  id: image.id,
  name: image.name,
  relativePath: image.relativePath,
  size: image.size,
  modifiedAt: image.modifiedAt,
  kind: isPdf(image) ? 'pdf' : isVideo(image) ? 'video' : 'image',
  url: image.url,
  isThumbnail: image.urlVariant === 'thumbnail',
  format: getMediaFormatLabel(image),
  duration: isVideo(image) && hasDuration(image) ? formatDuration(image.duration) : undefined,
  placeholder: getLoadingText(image),
  weight: shouldShowWeightPanel(image) ? getImageWeight(image) : undefined,
  updatingWeight: isWeightUpdating(image.id),
  showDelete: shouldShowQuickDeleteButton(image),
  deleting: deletingImageId.value === image.id,
  showReader: Boolean(props.openPdfDocument) && isPdf(image),
  openingReader: openingPdfImageId.value === image.id,
});

const cardLayout = computed<GalleryCardLayout>(() => viewMode.value === 'grid'
  ? { mode: 'grid', width: thumbnailWidth.value, cards: visibleImages.value.map(describeCard) }
  : { mode: 'masonry', columnCount: masonryColumnCount.value,
      columns: renderedMasonryColumns.value.map(column => column.map(describeCard)) });

const syncRenderedMasonryColumns = () => {
  ensureMasonryColumnState();
  const candidateIdSet = new Set(visibleImages.value.map((image) => image.id));
  masonryRenderedColumnIds.value = masonryRenderedColumnIds.value.map((columnIds) =>
    columnIds.filter((imageId) => candidateIdSet.has(imageId))
  );
  rebuildMasonryColumnHeights();
};

const resetMasonryState = () => {
  masonryBatchSession += 1;
  masonryRenderedColumnIds.value = createCurrentEmptyMasonryColumnIds();
  masonryRenderedColumnHeights.value = createCurrentEmptyMasonryColumnHeights();
  masonryAspectRatioHint.value = estimateMasonryAspectRatio();
  masonryTargetCount.value = Math.min(visibleImages.value.length, getMasonryBatchSize(MASONRY_INITIAL_ROW_COUNT));
  masonryLoadedSourceCount.value = 0;
  isMasonryBatchLoading.value = false;
  masonryAutoFillBatchCount.value = 0;
  masonryBatchPromise = null;
};

const reconcileMasonryAfterRemoval = () => {
  masonryBatchSession += 1;
  masonryBatchPromise = null;
  isMasonryBatchLoading.value = false;
  syncRenderedMasonryColumns();
  masonryAspectRatioHint.value = estimateMasonryAspectRatio();
  const renderedCount = masonryRenderedColumnIds.value.reduce((sum, columnIds) => sum + columnIds.length, 0);
  masonryTargetCount.value = Math.min(Math.max(renderedCount, masonryTargetCount.value), visibleImages.value.length);
  masonryLoadedSourceCount.value = Math.min(Math.max(renderedCount, masonryLoadedSourceCount.value), masonryTargetCount.value);
  masonryAutoFillBatchCount.value = 0;
};

const appendRenderedMasonryBatch = (
  images: GalleryImage[],
  options?: { allowPending?: boolean },
) => {
  ensureMasonryColumnState();
  const renderedIdSet = new Set(masonryRenderedColumnIds.value.flat());
  for (const image of images) {
    const currentImage = props.images.find((item) => item.id === image.id);
    if (
      !currentImage
      || renderedIdSet.has(currentImage.id)
      || (!options?.allowPending && !isMasonryRenderable(currentImage))
    ) {
      continue;
    }
    let targetColumnIndex = 0;
    for (let columnIndex = 1; columnIndex < masonryRenderedColumnHeights.value.length; columnIndex += 1) {
      if (masonryRenderedColumnHeights.value[columnIndex] < masonryRenderedColumnHeights.value[targetColumnIndex]) {
        targetColumnIndex = columnIndex;
      }
    }

    masonryRenderedColumnIds.value[targetColumnIndex]?.push(currentImage.id);
    masonryRenderedColumnHeights.value[targetColumnIndex] += estimateMasonryItemHeight(currentImage);
    renderedIdSet.add(currentImage.id);
  }
};

const warmMasonryBatch = async (images: GalleryImage[], session: number) => {
  const queue = [...images];
  const workerCount = Math.min(MASONRY_THUMBNAIL_WARM_CONCURRENCY, queue.length);

  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (queue.length) {
        if (session !== masonryBatchSession) {
          return;
        }

        const image = queue.shift();
        if (!image) {
          return;
        }

        const currentImage = props.images.find((item) => item.id === image.id);
        if (!currentImage || isMasonryRenderable(currentImage)) {
          continue;
        }

        try {
          await ensureImage(image.id);
        } catch (error) {
          console.warn('Failed to warm masonry media thumbnail', image.id, error);
        }
      }
    })
  );
};

const ensureMasonryBatches = () => {
  if (viewMode.value !== 'masonry') {
    return;
  }
  if (masonryBatchPromise) {
    return;
  }

  const session = masonryBatchSession;
  masonryBatchPromise = (async () => {
    const unresolvedRenderedImages = getUnresolvedMasonryImages(
      masonryRenderedColumnIds.value,
      visibleImages.value,
    );
    if (unresolvedRenderedImages.length) {
      isMasonryBatchLoading.value = true;
      await warmMasonryBatch(unresolvedRenderedImages, session);
      if (session !== masonryBatchSession) {
        return;
      }
    }

    while (session === masonryBatchSession) {
      const targetCount = Math.min(masonryTargetCount.value, visibleImages.value.length);
      if (masonryLoadedSourceCount.value >= targetCount) {
        break;
      }

      const nextBatch = visibleImages.value.slice(masonryLoadedSourceCount.value, targetCount);
      masonryLoadedSourceCount.value = targetCount;
      if (!nextBatch.length) {
        break;
      }

      isMasonryBatchLoading.value = true;
      // Render masonry placeholders first so the first screen does not wait for every
      // thumbnail in the batch to finish warming before showing the layout.
      appendRenderedMasonryBatch(nextBatch, { allowPending: true });
      await warmMasonryBatch(nextBatch, session);
      if (session !== masonryBatchSession) {
        return;
      }
    }
  })()
    .finally(() => {
      if (session === masonryBatchSession) {
        isMasonryBatchLoading.value = false;
      }
      masonryBatchPromise = null;
      if (session === masonryBatchSession) {
        syncRenderedMasonryColumns();
        if (masonryLoadedSourceCount.value < Math.min(masonryTargetCount.value, visibleImages.value.length)) {
          ensureMasonryBatches();
        }
      }
    });
};

const resetThumbnailWarmQueue = () => {
  thumbnailWarmQueue.length = 0;
  queuedThumbnailIds.clear();
};

const flushThumbnailWarmQueue = () => {
  if (!props.ensureImageReady) {
    resetThumbnailWarmQueue();
    return;
  }

  while (activeThumbnailWarmCount < THUMBNAIL_WARM_CONCURRENCY && thumbnailWarmQueue.length) {
    const imageId = thumbnailWarmQueue.shift();
    if (!imageId) {
      continue;
    }

    queuedThumbnailIds.delete(imageId);
    const image = props.images.find((item) => item.id === imageId);
    if (
      !image
      || isPdf(image)
      || image.urlVariant === 'thumbnail'
      || image.urlVariant === 'full'
      || image.thumbnailFailed
    ) {
      continue;
    }

    activeThumbnailWarmCount += 1;
    void ensureImage(imageId)
      .catch((error) => {
        console.warn('Failed to warm gallery media thumbnail', imageId, error);
      })
      .finally(() => {
        activeThumbnailWarmCount = Math.max(0, activeThumbnailWarmCount - 1);
        flushThumbnailWarmQueue();
      });
  }
};

const scheduleThumbnailWarm = (imageId: string) => {
  if (!props.ensureImageReady || queuedThumbnailIds.has(imageId)) {
    return;
  }

  const image = props.images.find((item) => item.id === imageId);
  if (
    !image
    || isPdf(image)
    || image.urlVariant === 'thumbnail'
    || image.urlVariant === 'full'
    || image.thumbnailFailed
  ) {
    return;
  }

  queuedThumbnailIds.add(imageId);
  thumbnailWarmQueue.push(imageId);
  flushThumbnailWarmQueue();
};

const prewarmVisibleMedia = () => {
  if (viewMode.value === 'masonry') {
    ensureMasonryBatches();
    return;
  }

  for (const image of visibleImages.value.slice(0, MAX_PREWARM_VISIBLE_MEDIA)) {
    scheduleThumbnailWarm(image.id);
  }
};

const maybeLoadMoreMasonry = () => {
  if (viewMode.value !== 'masonry' || masonryTargetCount.value >= visibleImages.value.length) {
    return;
  }

  const galleryElement = galleryScrollRef.value;
  if (!galleryElement) {
    return;
  }

  const hasScrollableOverflow = galleryElement.scrollHeight > galleryElement.clientHeight + 1;
  if (!hasScrollableOverflow) {
    const galleryRect = galleryElement.getBoundingClientRect();
    const isVisibleInViewport = galleryRect.bottom >= 0 && galleryRect.top <= window.innerHeight;
    if (!isVisibleInViewport) {
      return;
    }
    if (masonryAutoFillBatchCount.value >= MAX_MASONRY_AUTOFILL_BATCHES) {
      return;
    }
    const nextCount = Math.min(
      visibleImages.value.length,
      masonryTargetCount.value + getMasonryBatchSize(MASONRY_LOAD_MORE_ROW_COUNT)
    );
    if (nextCount === masonryTargetCount.value) {
      return;
    }
    masonryAutoFillBatchCount.value += 1;
    masonryTargetCount.value = nextCount;
    ensureMasonryBatches();
    return;
  }

  const distanceToBottom = galleryElement.scrollHeight - galleryElement.scrollTop - galleryElement.clientHeight;
  if (distanceToBottom > MASONRY_LOAD_MORE_THRESHOLD) {
    return;
  }

  const nextCount = Math.min(visibleImages.value.length, masonryTargetCount.value + getMasonryBatchSize(MASONRY_LOAD_MORE_ROW_COUNT));
  if (nextCount === masonryTargetCount.value) {
    return;
  }

  masonryTargetCount.value = nextCount;
  ensureMasonryBatches();
};

resetMasonryState();

const handleGalleryScroll = () => {
  galleryScrollTop.value = galleryScrollRef.value?.scrollTop ?? 0;
  maybeLoadMoreMasonry();
};

const disconnectMediaVisibilityObserver = () => {
  mediaVisibilityObserver?.disconnect();
  mediaVisibilityObserver = null;
};

const disconnectMasonryLoadMoreObserver = () => {
  masonryLoadMoreObserver?.disconnect();
  masonryLoadMoreObserver = null;
};

const registerMediaCard: GalleryCardActions['register'] = (imageId, element, previous) => {
  const previousElement = mediaCardElements.get(imageId);
  // A React ref can detach after a newer card with the same identity mounts.
  if (!element && previousElement !== previous) return;
  if (previousElement && mediaVisibilityObserver) {
    mediaVisibilityObserver.unobserve(previousElement);
  }

  if (!element) {
    mediaCardElements.delete(imageId);
    return;
  }

  mediaCardElements.set(imageId, element);
  if (mediaVisibilityObserver) {
    mediaVisibilityObserver.observe(element);
  }
};

const rebuildMediaVisibilityObserver = async () => {
  disconnectMediaVisibilityObserver();
  if (
    viewMode.value !== 'grid' ||
    !props.ensureImageReady ||
    !galleryScrollRef.value ||
    typeof IntersectionObserver === 'undefined'
  ) {
    return;
  }

  await nextTick();
  mediaVisibilityObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const imageId = (entry.target as HTMLElement).dataset.imageId;
        if (!imageId) continue;
        const image = props.images.find((item) => item.id === imageId);
        if (!image || isPdf(image) || image.urlVariant === 'thumbnail' || image.urlVariant === 'full') {
          continue;
        }
        scheduleThumbnailWarm(imageId);
      }
    },
    {
      root: null,
      rootMargin: '240px 0px 240px 0px',
      threshold: 0.01,
    }
  );

  for (const element of mediaCardElements.values()) {
    mediaVisibilityObserver.observe(element);
  }
};

const rebuildMasonryLoadMoreObserver = () => {
  disconnectMasonryLoadMoreObserver();
  if (
    viewMode.value !== 'masonry' ||
    !galleryScrollRef.value ||
    !masonryLoadMoreSentinelRef.value ||
    typeof IntersectionObserver === 'undefined'
  ) {
    return;
  }

  masonryLoadMoreObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) {
          continue;
        }
        maybeLoadMoreMasonry();
      }
    },
    {
      root: null,
      rootMargin: '0px 0px 480px 0px',
      threshold: 0.01,
    }
  );

  masonryLoadMoreObserver.observe(masonryLoadMoreSentinelRef.value);
};

const handleOpenPreview = async (imageId: string) => {
  if (!previewVisible.value) pendingFocusRestoreImageId.value = getFocusedImageId() ?? imageId;
  previewClip.value = null;
  previewClipStatus.value = 'idle';
  await ensureImage(imageId, { full: true });
  setPreviewImage(imageId);
};

const normalizePreviewClip = (startSeconds: number, endSeconds: number): PreviewClipRange => {
  const start = Math.max(0, Number(startSeconds) || 0);
  const end = Math.max(start, Number(endSeconds) || start);
  return { start, end, isAutoPauseArmed: true };
};

const seekPreviewClipStart = async () => {
  const clip = previewClip.value;
  if (!clip) {
    return;
  }
  previewClipStatus.value = 'seeking';
  await nextTick();
  const video = previewVideoRef.value;
  if (!video) {
    return;
  }

  const applySeek = () => {
    const duration = Number.isFinite(video.duration) ? video.duration : clip.start;
    const boundedStart = Math.max(0, Math.min(clip.start, Math.max(0, duration - 0.2)));
    try {
      video.currentTime = boundedStart;
    } catch (error) {
      console.warn('Failed to seek preview clip start', error);
      previewClipStatus.value = 'error';
      return;
    }
    void video.play().catch(() => undefined);
  };

  if (video.readyState >= 1) {
    applySeek();
  } else {
    video.addEventListener('loadedmetadata', applySeek, { once: true });
  }
};

const openMediaClip = async (imageId: string, startSeconds: number, endSeconds: number) => {
  if (!previewVisible.value) pendingFocusRestoreImageId.value = getFocusedImageId() ?? imageId;
  previewClip.value = normalizePreviewClip(startSeconds, endSeconds);
  previewClipStatus.value = 'loading';
  await ensureImage(imageId, { full: true });
  setPreviewImage(imageId);
  await seekPreviewClipStart();
};

const playPreviewClip = async () => {
  const clip = previewClip.value;
  const video = previewVideoRef.value;
  if (!clip || !video) {
    return;
  }
  const duration = Number.isFinite(video.duration) ? video.duration : clip.start;
  video.currentTime = Math.max(0, Math.min(clip.start, Math.max(0, duration - 0.2)));
  await video.play().catch(() => undefined);
};

const handlePreviewVideoLoadedMetadata = (imageId: string, event: Event) => {
  handleVideoMetadata(imageId, event);
  if (previewClip.value) {
    void seekPreviewClipStart();
  }
};

const handlePreviewVideoSeeking = () => {
  if (previewClip.value) {
    previewClipStatus.value = 'seeking';
  }
};

const handlePreviewVideoWaiting = () => {
  if (previewClip.value) {
    previewClipStatus.value = 'waiting';
  }
};

const handlePreviewVideoCanPlay = () => {
  if (previewClip.value) {
    previewClipStatus.value = 'ready';
  }
};

const handlePreviewVideoPlaying = () => {
  if (previewClip.value) {
    previewClipStatus.value = 'ready';
  }
};

const handlePreviewVideoError = () => {
  if (previewClip.value) {
    previewClipStatus.value = 'error';
  }
};

const handlePreviewVideoTimeUpdate = () => {
  const clip = previewClip.value;
  const video = previewVideoRef.value;
  if (!clip || !video) {
    return;
  }
  if (video.currentTime < clip.end) {
    clip.isAutoPauseArmed = true;
    return;
  }
  if (clip.isAutoPauseArmed) {
    clip.isAutoPauseArmed = false;
    video.pause();
  }
};

const handleShowPrevious = async () => {
  if (!hasPreviousImage.value) return;
  const nextImage = visibleImages.value[previewIndex.value - 1];
  if (!nextImage) return;
  await handleOpenPreview(nextImage.id);
};

const handleShowNext = async () => {
  if (!hasNextImage.value) return;
  const nextImage = visibleImages.value[previewIndex.value + 1];
  if (!nextImage) return;
  await handleOpenPreview(nextImage.id);
};

const getFocusedImageId = () => {
  if (typeof document === 'undefined') {
    return null;
  }
  const activeElement = document.activeElement;
  if (!(activeElement instanceof HTMLElement)) {
    return null;
  }
  const mediaElement = activeElement.closest('[data-image-id]');
  if (!(mediaElement instanceof HTMLElement)) {
    return null;
  }
  return mediaElement.dataset.imageId ?? null;
};

const restoreGalleryFocus = (preferredImageId: string | null) => {
  const targetElement = preferredImageId ? mediaCardElements.get(preferredImageId) : null;
  if (targetElement instanceof HTMLElement) {
    targetElement.focus({ preventScroll: true });
    return true;
  }
  if (galleryScrollRef.value) {
    galleryScrollRef.value.focus({ preventScroll: true });
    return true;
  }
  return false;
};

const restoreGalleryScrollPosition = async (scrollTop: number) => {
  await nextTick();
  const galleryElement = galleryScrollRef.value;
  if (!galleryElement) {
    galleryScrollTop.value = scrollTop;
    return;
  }
  const applyScroll = () => {
    const maxScrollTop = Math.max(0, galleryElement.scrollHeight - galleryElement.clientHeight);
    const nextScrollTop = Math.max(0, Math.min(scrollTop, maxScrollTop));
    galleryElement.scrollTop = nextScrollTop;
    galleryScrollTop.value = nextScrollTop;
  };
  applyScroll();
  window.requestAnimationFrame(applyScroll);
};

const handleDeleteImage = async (imageId: string) => {
  if (!props.deleteImage) return;

  const targetImage = props.images.find((item) => item.id === imageId);
  if (!targetImage || !(props.canDeleteImage?.(targetImage) ?? true)) return;

  const visibleIndex = visibleImages.value.findIndex((item) => item.id === imageId);
  const nextImageId =
    visibleImages.value[visibleIndex + 1]?.id ??
    visibleImages.value[visibleIndex - 1]?.id ??
    null;
  const focusedImageId = getFocusedImageId();
  const shouldRestoreCardFocus = focusedImageId === imageId;
  const previousScrollTop = galleryScrollRef.value?.scrollTop ?? galleryScrollTop.value;

  deletingImageId.value = imageId;
  preserveNextMasonryReset = viewMode.value === 'masonry';
  try {
    const deleted = await props.deleteImage(imageId);
    if (!deleted) {
      preserveNextMasonryReset = false;
      return;
    }
    if (previewImageId.value === imageId) {
      if (nextImageId) {
        await handleOpenPreview(nextImageId);
      } else {
        pendingFocusRestoreImageId.value = nextImageId;
        setPreviewImage(null);
      }
    }
    await restoreGalleryScrollPosition(previousScrollTop);
    if (shouldRestoreCardFocus && !previewVisible.value) {
      window.requestAnimationFrame(() => {
        restoreGalleryFocus(nextImageId);
      });
    }
  } finally {
    deletingImageId.value = null;
  }
};

const handlePreviewCloseAutoFocus = () => {
  const targetImageId = pendingFocusRestoreImageId.value;
  pendingFocusRestoreImageId.value = null;
  window.requestAnimationFrame(() => {
    restoreGalleryFocus(targetImageId);
  });
};

const handleRevealImageInFolder = async () => {
  if (!props.revealImageInFolder || !previewImage.value) {
    return;
  }

  const targetImageId = previewImage.value.id;
  revealingImageId.value = targetImageId;
  try {
    await props.revealImageInFolder(previewImage.value);
  } finally {
    if (revealingImageId.value === targetImageId) {
      revealingImageId.value = null;
    }
  }
};

const handleOpenPdfDocument = async (image: GalleryImage) => {
  if (!props.openPdfDocument) {
    return;
  }

  openingPdfImageId.value = image.id;
  try {
    await props.openPdfDocument(image);
  } finally {
    if (openingPdfImageId.value === image.id) {
      openingPdfImageId.value = null;
    }
  }
};

const cardActions: GalleryCardActions = {
  open: handleOpenPreview,
  remove: handleDeleteImage,
  read: (id) => {
    const image = props.images.find(item => item.id === id);
    if (image) void handleOpenPdfDocument(image);
  },
  adjustWeight: handleAdjustImageWeight,
  imageLoaded: handleImageLoad,
  videoLoaded: handleVideoMetadata,
  register: registerMediaCard,
};

const handleOpenFileInLocalBrowser = async (image: GalleryImage) => {
  if (!props.openFileInLocalBrowser) {
    return;
  }

  openingLocalBrowserImageId.value = image.id;
  try {
    await props.openFileInLocalBrowser(image);
  } finally {
    if (openingLocalBrowserImageId.value === image.id) {
      openingLocalBrowserImageId.value = null;
    }
  }
};

const capturePreviewFrameBlob = async () => {
  const video = previewVideoRef.value;
  if (!video || video.readyState < 2 || !video.videoWidth || !video.videoHeight) {
    return null;
  }

  const maxEdge = 960;
  const scale = Math.min(1, maxEdge / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(video.videoHeight * scale));

  const context = canvas.getContext('2d');
  if (!context) {
    return null;
  }

  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  return await new Promise<Blob | null>((resolve) => {
    canvas.toBlob((blob) => resolve(blob), 'image/jpeg', 0.9);
  });
};

const handleSetVideoCover = async () => {
  if (!props.setVideoCover || !previewImage.value || !isVideo(previewImage.value)) {
    return;
  }

  settingCoverImageId.value = previewImage.value.id;
  try {
    const blob = await capturePreviewFrameBlob();
    if (!blob) {
      showGalleryMessage('error', '当前视频帧还不能截图，请等待视频画面加载后再试');
      return;
    }

    const saved = await props.setVideoCover(previewImage.value.id, blob);
    if (!saved) {
      return;
    }
  } finally {
    settingCoverImageId.value = null;
  }
};

const isAppendOnlyVisibleSequence = (nextIds: string[], previousIds: string[]) => {
  if (!previousIds.length || nextIds.length < previousIds.length) {
    return false;
  }
  return previousIds.every((imageId, index) => nextIds[index] === imageId);
};

watch(
  () => visibleImages.value.map((image) => image.id),
  (nextIds, previousIds = []) => {
    const isAppendOnly = viewMode.value === 'masonry' && isAppendOnlyVisibleSequence(nextIds, previousIds);
    if (viewMode.value === 'masonry' && preserveNextMasonryReset) {
      preserveNextMasonryReset = false;
      reconcileMasonryAfterRemoval();
    } else if (isAppendOnly) {
      preserveNextMasonryReset = false;
      syncRenderedMasonryColumns();
    } else {
      preserveNextMasonryReset = false;
      resetMasonryState();
      syncRenderedMasonryColumns();
    }
    resetThumbnailWarmQueue();
    void rebuildMediaVisibilityObserver();
    rebuildMasonryLoadMoreObserver();
    prewarmVisibleMedia();
    void nextTick().then(() => maybeLoadMoreMasonry());
  }
);

watch(galleryScrollRef, () => {
  syncRenderedMasonryColumns();
  void rebuildMediaVisibilityObserver();
  rebuildMasonryLoadMoreObserver();
  prewarmVisibleMedia();
  void nextTick().then(() => maybeLoadMoreMasonry());
});

watch(masonryLoadMoreSentinelRef, rebuildMasonryLoadMoreObserver);

watch(
  () => props.ensureImageReady,
  () => {
    resetMasonryState();
    syncRenderedMasonryColumns();
    resetThumbnailWarmQueue();
    void rebuildMediaVisibilityObserver();
    rebuildMasonryLoadMoreObserver();
    prewarmVisibleMedia();
    void nextTick().then(() => maybeLoadMoreMasonry());
  }
);

watch(
  () => visibleImages.value.map((image) => `${image.id}:${isMasonryRenderable(image) ? 1 : 0}`).join('|'),
  () => {
    if (viewMode.value !== 'masonry') {
      syncRenderedMasonryColumns();
      return;
    }
    syncRenderedMasonryColumns();
    ensureMasonryBatches();
    rebuildMasonryLoadMoreObserver();
  }
);

watch(masonryColumnCount, () => {
  if (viewMode.value !== 'masonry') {
    return;
  }
  resetMasonryState();
  syncRenderedMasonryColumns();
  prewarmVisibleMedia();
  void nextTick().then(() => maybeLoadMoreMasonry());
});

watch(thumbnailWidth, (nextWidth, previousWidth) => {
  if (viewMode.value !== 'masonry' || nextWidth === previousWidth) {
    return;
  }
  resetMasonryState();
  syncRenderedMasonryColumns();
  prewarmVisibleMedia();
  void nextTick().then(() => maybeLoadMoreMasonry());
});

watch(
  () => visibleImages.value.map((image) => `${image.id}:${image.width ?? ''}x${image.height ?? ''}`).join('|'),
  () => {
    if (viewMode.value !== 'masonry') {
      return;
    }
    rebuildMasonryColumnHeights();
  }
);

watch(viewMode, () => {
  resetMasonryState();
  syncRenderedMasonryColumns();
  resetThumbnailWarmQueue();
  void rebuildMediaVisibilityObserver();
  rebuildMasonryLoadMoreObserver();
  prewarmVisibleMedia();
  void nextTick().then(() => maybeLoadMoreMasonry());
});

watch(previewImage, (image) => {
  if (image && isVideo(image)) {
    lastPreviewedVideoId.value = image.id;
  }
});

watch(previewVisible, (visible) => {
  if (visible) {
    return;
  }

  handlePreviewCloseAutoFocus();
  previewClip.value = null;
  previewClipStatus.value = 'idle';
  if (!lastPreviewedVideoId.value) {
    return;
  }

  const imageId = lastPreviewedVideoId.value;
  lastPreviewedVideoId.value = null;
  void ensureImage(imageId).catch((error) => {
    console.warn('Failed to restore video thumbnail', imageId, error);
  });
});

const previewModel = computed<GalleryPreviewModel | null>(() => {
  const image = previewImage.value;
  if (!image) return null;
  const video = isVideo(image);
  const pdf = isPdf(image);
  const command = (label: string, pending: string | null) => ({ label, busy: pending === image.id });
  return {
    image: { ...image }, kind: video ? 'video' : pdf ? 'pdf' : 'image', videoSource: previewVideoSource.value,
    canPlayClip: video && Boolean(previewClip.value), clipLabel: video ? previewClipLabel.value : '',
    clipStatus: previewClipStatusText.value, clipError: previewClipStatus.value === 'error',
    previous: hasPreviousImage.value, next: hasNextImage.value, position: previewPositionText.value,
    folder: getPreviewFolderPath(image), format: getMediaFormatLabel(image),
    duration: video && hasDuration(image) ? formatDuration(image.duration) : '', placeholder: getLoadingText(image),
    weight: shouldShowWeightPanel(image) ? getImageWeight(image) : undefined, weightBusy: isWeightUpdating(image.id),
    cover: video && props.setVideoCover ? command(props.setCoverButtonText, settingCoverImageId.value) : undefined,
    local: video && props.openFileInLocalBrowser ? command(props.openLocalBrowserButtonText, openingLocalBrowserImageId.value) : undefined,
    reader: pdf && props.openPdfDocument ? command(props.openPdfButtonText, openingPdfImageId.value) : undefined,
    delete: props.deleteImage && (props.canDeleteImage?.(image) ?? true)
      ? command(props.deleteButtonText, deletingImageId.value) : undefined,
    reveal: props.revealImageInFolder ? command(props.revealButtonText, revealingImageId.value) : undefined,
  };
});

const previewActions: GalleryPreviewActions = {
  playClip: playPreviewClip, previous: handleShowPrevious, next: handleShowNext,
  setCover: handleSetVideoCover, openLocal: handleOpenFileInLocalBrowser, read: handleOpenPdfDocument,
  remove: handleDeleteImage, reveal: handleRevealImageInFolder, adjustWeight: handleAdjustImageWeight,
  close: () => { previewVisible.value = false; },
  imageLoaded: handleImageLoad,
  attachVideo: (element, previous) => {
    if (element || previewVideoRef.value === previous) previewVideoRef.value = element;
  },
  videoWeightKey: handlePreviewVideoWeightKey, videoMetadata: handlePreviewVideoLoadedMetadata,
  videoTime: handlePreviewVideoTimeUpdate, videoSeeking: handlePreviewVideoSeeking, videoWaiting: handlePreviewVideoWaiting,
  videoCanPlay: handlePreviewVideoCanPlay, videoPlaying: handlePreviewVideoPlaying, videoError: handlePreviewVideoError,
};

const workspaceViewsHost = shallowRef<HTMLDivElement | null>(null);
const galleryTopHost = shallowRef<HTMLElement | null>(null);
const galleryControlsHost = shallowRef<HTMLDivElement | null>(null);
const slots = useSlots();
let workspaceViews: ReturnType<typeof mountGalleryWorkspaceViews> | undefined;

const bindGalleryTop = (element: HTMLElement | null) => { galleryTopHost.value = element; };
const bindGalleryControls = (element: HTMLDivElement | null) => { galleryControlsHost.value = element; };
const bindGalleryScroll = (element: HTMLDivElement | null) => { galleryScrollRef.value = element; };
const bindMasonryLoadMore = (element: HTMLDivElement | null) => { masonryLoadMoreSentinelRef.value = element; };

const sidebarActions = {
  onKeyword: (value: string) => { keyword.value = value; },
  onSortProgram: (value: GallerySortProgram) => { sortProgram.value = value; },
  onThumbnailScale: handleThumbnailScaleChange,
  onViewMode: handleViewModeChange,
  onFolderFilter: (value: string) => { folderFilter.value = value; },
};

watchEffect(() => {
  if (!workspaceViewsHost.value) return;
  workspaceViews ??= mountGalleryWorkspaceViews(workspaceViewsHost.value);
  const count = visibleImages.value.length;
  workspaceViews.render({
    topPanels: props.layoutMode === 'top-panels',
    empty: props.images.length || props.showSidebarWhenEmpty ? null : {
      badge: props.emptyBadge,
      title: props.emptyTitle,
      description: props.emptyDescription,
      steps: props.emptySteps,
    },
    emptyText: emptyInlineText.value,
    summary: props.showGallerySummary ? { label: props.showResultLabel, count, unit: props.itemCountLabel } : null,
    folder: props.showFolderFilter ? currentFolderLabel.value : null,
    keyword: keyword.value,
    sidebar: showSidebarModel.value ? {
      ...sidebarActions,
      extra: props.sidebarExtra,
      sourceLabel: props.sourceLabel,
      sourceTag: props.sourceTag,
      sourceTagType: props.sourceTagType,
      showVisibleCountStat: props.showVisibleCountStat,
      visibleCount: count,
      loadedCount: props.images.length,
      itemCountLabel: props.itemCountLabel,
      totalBytes: totalBytes.value,
      summaryTotalBytes: summaryTotalBytes.value,
      keyword: keyword.value,
      showSortProgram: props.showSortProgram,
      sortProgram: sortProgram.value,
      sortSummaryLabel: sortSummaryLabel.value,
      showThumbnailScaleControl: props.showThumbnailScaleControl,
      thumbnailScale: thumbnailScale.value,
      showViewModeControl: props.showViewModeControl,
      viewMode: viewMode.value,
      showFolderFilter: props.showFolderFilter,
      currentFolderLabel: currentFolderLabel.value,
      allItemsLabel: allItemsLabel.value,
      imagesLength: props.images.length,
      folderFilter: folderFilter.value,
      allFoldersKey: ALL_FOLDERS,
      folderOptions: folderOptions.value,
    } : null,
    cards: count ? { layout: cardLayout.value, actions: cardActions } : null,
    bindTop: props.showGalleryTop && slots['gallery-top'] ? bindGalleryTop : undefined,
    controls: props.renderControls?.({
      thumbnailScale: thumbnailScale.value,
      viewMode: viewMode.value,
      setThumbnailScale: handleThumbnailScaleChange,
      setViewMode: handleViewModeChange,
    }, slots['gallery-controls-after']
      ? createElement('div', { ref: bindGalleryControls, style: { display: 'contents' } })
      : undefined),
    footer: props.footer,
    bindScroll: bindGalleryScroll,
    onScroll: handleGalleryScroll,
    bindLoadMore: viewMode.value === 'masonry' && masonryTargetCount.value < count ? bindMasonryLoadMore : undefined,
    preview: previewVisible.value && previewModel.value
      ? { model: previewModel.value, actions: previewActions }
      : null,
  });
}, { flush: 'post' });

onMounted(() => {
  void rebuildMediaVisibilityObserver();
  rebuildMasonryLoadMoreObserver();
  prewarmVisibleMedia();
});

onBeforeUnmount(() => {
  disconnectMediaVisibilityObserver();
  disconnectMasonryLoadMoreObserver();
  resetThumbnailWarmQueue();
});

onUnmounted(() => workspaceViews?.unmount());

defineExpose({
  openMediaClip,
});
</script>

<style scoped>
.workspace-views-host {
  display: contents;
}
</style>
