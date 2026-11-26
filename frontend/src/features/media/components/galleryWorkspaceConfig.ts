import type { ReactNode } from 'react';
import type { GalleryImage } from '../imageGalleryModel';
import type { GalleryControls } from './galleryWorkspaceViews';

export interface ImageGalleryWorkspaceProps {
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
}

export const galleryWorkspaceDefaults = {
  sourceLabel: '',
  sourceTag: '',
  sourceTagType: 'primary',
  emptySteps: (): string[] => [],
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
} as const;

export type ResolvedGalleryWorkspaceProps = ImageGalleryWorkspaceProps &
  Required<Pick<ImageGalleryWorkspaceProps, keyof typeof galleryWorkspaceDefaults>>;
