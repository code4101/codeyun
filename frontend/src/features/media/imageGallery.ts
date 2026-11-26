import type { createWorkspaceState } from '@/utils/workspaceState';
import {
  ALL_FOLDERS, ROOT_FOLDER, DEFAULT_THUMBNAIL_REFERENCE_WIDTH, buildGalleryFolderOptions,
  createDefaultGallerySortProgram, formatGallerySortSummary, isImageInFolder,
  migrateLegacySortMode, normalizeGallerySortProgram, sortGalleryImages,
  type GalleryImage, type GallerySortProgram, type GalleryViewMode,
} from './imageGalleryModel';

export type GalleryMediaMetadata = { width: number | null; height: number | null; duration: number | null };

type Value<T> = { value: T };

export function createImageGalleryState(
  workspace: ReturnType<typeof createWorkspaceState>,
  images: Readonly<Value<GalleryImage[]>>,
  options: {
    storageKeyPrefix?: string;
    showSidebar: Value<boolean>;
    allItemsLabel?: string;
    enableFolderFilter?: Readonly<Value<boolean>>;
    preserveOrder?: Readonly<Value<boolean>>;
    updateMediaMetadata: (imageId: string, metadata: GalleryMediaMetadata) => void;
    onPreviewArrowKey?: (direction: -1 | 1) => boolean;
    onPreviewVerticalArrowKey?: (direction: -1 | 1) => boolean;
  }
) {
  const { cell: ref, computed, watch, afterUpdate } = workspace;
  const storageKeyPrefix = options.storageKeyPrefix ?? 'image_gallery';
  const allItemsLabel = options.allItemsLabel ?? '全部图片';
  const enableFolderFilter = options.enableFolderFilter;
  const preserveOrder = options.preserveOrder;
  const galleryScrollRef = ref<HTMLElement | null>(null);
  const keyword = ref('');
  const folderFilter = ref(ALL_FOLDERS);
  const sortProgram = ref<GallerySortProgram>(createDefaultGallerySortProgram());
  const thumbnailScale = ref(30);
  const viewMode = ref<GalleryViewMode>('masonry');
  const previewVisible = ref(false);
  const previewImageId = ref<string | null>(null);
  const galleryWidth = ref(0);
  let galleryResizeObserver: ResizeObserver | null = null;
  let disposed = false;

  const normalizedKeyword = computed(() => keyword.value.trim().toLowerCase());

  const totalBytes = computed(() => images.value.reduce((sum, image) => sum + image.size, 0));
  const sortSummaryLabel = computed(() => formatGallerySortSummary(sortProgram.value));

  const thumbnailWidth = computed(() => {
    const scaledWidth = Math.max(
      48,
      Math.round((DEFAULT_THUMBNAIL_REFERENCE_WIDTH * thumbnailScale.value) / 100)
    );
    if (!galleryWidth.value) return scaledWidth;
    return Math.min(scaledWidth, galleryWidth.value);
  });

  const currentFolderLabel = computed(() => {
    if (enableFolderFilter && !enableFolderFilter.value) return allItemsLabel;
    if (folderFilter.value === ALL_FOLDERS) return allItemsLabel;
    if (folderFilter.value === ROOT_FOLDER) return '根目录';
    return folderFilter.value;
  });

  const folderOptions = computed(() =>
    enableFolderFilter && !enableFolderFilter.value ? [] : buildGalleryFolderOptions(images.value)
  );

  const visibleImages = computed(() => {
    const result = images.value.filter((image) => {
      const matchesFolder =
        (enableFolderFilter && !enableFolderFilter.value)
        || folderFilter.value === ALL_FOLDERS
        || isImageInFolder(image.folderPath, folderFilter.value);
      const matchesKeyword =
        !normalizedKeyword.value ||
        `${image.name} ${image.relativePath}`.toLowerCase().includes(normalizedKeyword.value);
      return matchesFolder && matchesKeyword;
    });

    if (preserveOrder?.value) {
      return result;
    }

    return sortGalleryImages(result, sortProgram.value);
  });

  const previewIndex = computed(() => {
    if (!previewImageId.value) return -1;
    return visibleImages.value.findIndex((image) => image.id === previewImageId.value);
  });

  const previewImage = computed(() => {
    if (previewIndex.value < 0) return null;
    return visibleImages.value[previewIndex.value] ?? null;
  });

  const hasPreviousImage = computed(() => previewIndex.value > 0);
  const hasNextImage = computed(
    () => previewIndex.value >= 0 && previewIndex.value < visibleImages.value.length - 1
  );

  const previewPositionText = computed(() => {
    if (previewIndex.value < 0) return '-- / --';
    return `${previewIndex.value + 1} / ${visibleImages.value.length}`;
  });

  const setPreviewImage = (imageId: string | null) => {
    previewImageId.value = imageId;
    previewVisible.value = imageId !== null;
  };

  const updateMediaMetadata = (
    image: GalleryImage,
    width: number | null,
    height: number | null,
    duration: number | null = image.duration ?? null
  ) => {
    if (image.width === width && image.height === height && image.duration === duration) {
      return;
    }

    options.updateMediaMetadata(image.id, { width, height, duration });
  };

  const handleImageLoad = (imageId: string, event: Event) => {
    const target = event.target;
    if (!(target instanceof HTMLImageElement)) return;

    const image = images.value.find((item) => item.id === imageId);
    if (!image) return;

    const width = target.naturalWidth || null;
    const height = target.naturalHeight || null;
    updateMediaMetadata(image, width, height, image.duration ?? null);
  };

  const handleVideoMetadata = (imageId: string, event: Event) => {
    const target = event.target;
    if (!(target instanceof HTMLVideoElement)) return;

    const image = images.value.find((item) => item.id === imageId);
    if (!image) return;

    const width = target.videoWidth || null;
    const height = target.videoHeight || null;
    const duration = Number.isFinite(target.duration) && target.duration >= 0 ? target.duration : null;
    updateMediaMetadata(image, width, height, duration);
  };

  const attachGalleryObserver = () => {
    galleryResizeObserver?.disconnect();
    galleryResizeObserver = null;

    if (disposed || !galleryScrollRef.value) return;

    if (typeof ResizeObserver !== 'undefined') {
      galleryResizeObserver = new ResizeObserver((entries) => {
        const width = entries[0]?.contentRect.width;
        if (width) {
          galleryWidth.value = Math.floor(width);
        }
      });
      galleryResizeObserver.observe(galleryScrollRef.value);
    }

    galleryWidth.value = Math.floor(galleryScrollRef.value.clientWidth);
  };

  const isInteractiveTarget = (target: EventTarget | null) => {
    if (
      target instanceof HTMLInputElement ||
      target instanceof HTMLTextAreaElement ||
      target instanceof HTMLSelectElement
    ) {
      return true;
    }

    return target instanceof HTMLElement && target.isContentEditable;
  };

  const handleKeydown = (event: KeyboardEvent) => {
    if (!previewVisible.value) return;
    // The topmost native dialog handles Escape. Original-image tools own their arrow keys.
    if (event.target instanceof Element && event.target.closest('[data-gallery-original-dialog]')) return;

    const isArrowKey = event.key === 'ArrowLeft' || event.key === 'ArrowRight';
    const isVerticalArrowKey = event.key === 'ArrowUp' || event.key === 'ArrowDown';
    if (isInteractiveTarget(event.target)) return;

    if (
      isVerticalArrowKey
      && options.onPreviewVerticalArrowKey?.(event.key === 'ArrowUp' ? 1 : -1)
    ) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }

    if (isArrowKey && options.onPreviewArrowKey?.(event.key === 'ArrowLeft' ? -1 : 1)) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }

    if (event.key === 'ArrowLeft' && hasPreviousImage.value) {
      event.preventDefault();
      previewImageId.value = visibleImages.value[previewIndex.value - 1].id;
    }

    if (event.key === 'ArrowRight' && hasNextImage.value) {
      event.preventDefault();
      previewImageId.value = visibleImages.value[previewIndex.value + 1].id;
    }
  };

  watch(visibleImages, (nextImages) => {
    if (!previewVisible.value || !previewImageId.value) return;
    if (!nextImages.some((image) => image.id === previewImageId.value)) {
      previewVisible.value = false;
      previewImageId.value = null;
    }
  });

  watch(previewVisible, (visible) => {
    if (!visible) {
      previewImageId.value = null;
    }
  });

  watch(thumbnailScale, (value) => {
    localStorage.setItem(`${storageKeyPrefix}_thumbnail_scale`, String(value));
  });

  watch(options.showSidebar, (value) => {
    localStorage.setItem(`${storageKeyPrefix}_show_sidebar`, value ? '1' : '0');
  });

  watch(
    sortProgram,
    (value) => {
      localStorage.setItem(`${storageKeyPrefix}_sort_program`, JSON.stringify(normalizeGallerySortProgram(value)));
    }
  );

  watch(viewMode, (value) => {
    localStorage.setItem(`${storageKeyPrefix}_view_mode`, value);
  });

  watch(
    () => images.value.length,
    async (count) => {
      if (!count) {
        galleryResizeObserver?.disconnect();
        galleryResizeObserver = null;
        galleryWidth.value = 0;
        return;
      }

      await afterUpdate();
      attachGalleryObserver();
    }
  );

  watch(galleryScrollRef, () => {
    attachGalleryObserver();
  });

  if (enableFolderFilter) {
    watch(
      enableFolderFilter,
      (enabled) => {
        if (!enabled && folderFilter.value !== ALL_FOLDERS) {
          folderFilter.value = ALL_FOLDERS;
        }
      },
      { immediate: true }
    );
  }

  function start() {
    try {
      const savedShowSidebar = localStorage.getItem(`${storageKeyPrefix}_show_sidebar`);
      const savedThumbnailScale = localStorage.getItem(`${storageKeyPrefix}_thumbnail_scale`);
      const savedSortProgram = localStorage.getItem(`${storageKeyPrefix}_sort_program`);
      const savedLegacySortMode = localStorage.getItem(`${storageKeyPrefix}_sort_mode`);
      const savedViewMode = localStorage.getItem(`${storageKeyPrefix}_view_mode`);

      if (savedShowSidebar !== null) {
        options.showSidebar.value = savedShowSidebar === '1';
      }

      if (savedThumbnailScale !== null) {
        const parsedScale = Number(savedThumbnailScale);
        if (!Number.isNaN(parsedScale) && parsedScale >= 10 && parsedScale <= 100) {
          thumbnailScale.value = parsedScale;
        }
      }

      if (savedSortProgram) {
        sortProgram.value = normalizeGallerySortProgram(JSON.parse(savedSortProgram));
      } else {
        sortProgram.value = migrateLegacySortMode(savedLegacySortMode);
      }

      if (savedViewMode === 'masonry' || savedViewMode === 'grid') {
        viewMode.value = savedViewMode;
      }
    } catch (error) {
      console.warn('Failed to restore image gallery preferences', error);
    }

    window.addEventListener('keydown', handleKeydown, { capture: true });
  }

  function dispose() {
    disposed = true;
    window.removeEventListener('keydown', handleKeydown, { capture: true });
    galleryResizeObserver?.disconnect();
  }

  return {
    start,
    dispose,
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
  };
}
