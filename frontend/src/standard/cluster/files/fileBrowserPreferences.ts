import type { DeviceDirectorySortField, DeviceDirectorySortProgram } from '@/api/deviceFiles'
import { createDefaultGallerySortProgram, normalizeGallerySortProgram, type GallerySortProgram } from '@/features/media/imageGalleryModel'
import {
  formatPathInput as formatSharedPathInput,
  isDeviceRootPath as isSharedDeviceRootPath,
  normalizePathInput as normalizeSharedPathInput,
} from '@/features/files/pathConstraints'

interface SortFieldOption {
  value: string
  label: string
}

export const DEVICE_ROOT_SENTINEL = '__device_root__';
export const DEVICE_ROOT_LABEL = '设备根目录';
export const DEVICE_PATH_STORAGE_PREFIX = 'codeyun_device_media_browser_path';
export const DEVICE_SORT_PROGRAM_STORAGE_SUFFIX = '_backend_sort_program';
export const DEVICE_DIRECTORY_SORT_PROGRAM_STORAGE_SUFFIX = '_directory_sort_program';
export const DEVICE_SCAN_LIMIT_STORAGE_SUFFIX = '_media_scan_limit';
export const DEVICE_RECURSIVE_STORAGE_SUFFIX = '_recursive_display';
export const DEFAULT_DEVICE_MEDIA_PAGE_SIZE = 50;
export const DEFAULT_DIRECTORY_PAGE_SIZE = 20;
export const DEFAULT_DEVICE_MEDIA_SCAN_LIMIT = 2000;
export const MIN_DEVICE_MEDIA_SCAN_LIMIT = 100;
export const MAX_DEVICE_MEDIA_SCAN_LIMIT = 50000;

export const DIRECTORY_SORT_FIELD_OPTIONS: SortFieldOption[] = [
  { value: 'name', label: '目录名' },
  { value: 'recursive_total_bytes', label: '递归总大小' },
  { value: 'recursive_file_count', label: '递归文件数' },
  { value: 'latest_descendant_modified_at', label: '最新文件修改时间' },
  { value: 'max_weight', label: '最大权重' },
  { value: 'weighted_file_count', label: '加权文件数' },
  { value: 'modified_at', label: '目录修改时间' },
];

export const DEFAULT_DIRECTORY_SORT_PROGRAM: DeviceDirectorySortProgram = {
  rules: [{ field: 'recursive_total_bytes', direction: 'desc', nulls: 'last' }],
};

const isDirectorySortField = (value: unknown): value is DeviceDirectorySortField =>
  value === 'name'
  || value === 'modified_at'
  || value === 'recursive_total_bytes'
  || value === 'recursive_file_count'
  || value === 'latest_descendant_modified_at'
  || value === 'max_weight'
  || value === 'weighted_file_count';

const normalizeDirectorySortProgram = (value?: Partial<DeviceDirectorySortProgram> | null): DeviceDirectorySortProgram => ({
  rules: Array.isArray(value?.rules) && value.rules.length
    ? value.rules.map((rule) => ({
        field: isDirectorySortField(rule?.field) ? rule.field : 'name',
        direction: rule?.direction === 'asc' ? 'asc' : 'desc',
        nulls: rule?.nulls === 'first' ? 'first' : 'last',
      }))
    : DEFAULT_DIRECTORY_SORT_PROGRAM.rules.map((rule) => ({ ...rule })),
});

export const cloneDirectorySortProgram = (value?: Partial<DeviceDirectorySortProgram> | null): DeviceDirectorySortProgram =>
  JSON.parse(JSON.stringify(normalizeDirectorySortProgram(value)));

export const isSameDirectorySortProgram = (
  left?: Partial<DeviceDirectorySortProgram> | null,
  right?: Partial<DeviceDirectorySortProgram> | null
) => JSON.stringify(normalizeDirectorySortProgram(left)) === JSON.stringify(normalizeDirectorySortProgram(right));
export const isSameGallerySortProgram = (
  left?: Partial<GallerySortProgram> | null,
  right?: Partial<GallerySortProgram> | null
) => JSON.stringify(normalizeGallerySortProgram(left)) === JSON.stringify(normalizeGallerySortProgram(right));
export const formatDirectorySortProgramSummary = (value?: Partial<DeviceDirectorySortProgram> | null) => {
  const normalizedProgram = normalizeDirectorySortProgram(value);
  if (!normalizedProgram.rules.length) {
    return '默认稳定顺序';
  }
  return normalizedProgram.rules
    .map((rule) => {
      const label = DIRECTORY_SORT_FIELD_OPTIONS.find((option) => option.value === rule.field)?.label || String(rule.field);
      return `${label}${rule.direction === 'desc' ? '降序' : '升序'}`;
    })
    .join(' -> ');
};

export const isDeviceRootPath = (value: string) => isSharedDeviceRootPath(value, DEVICE_ROOT_SENTINEL);

const getPathStorageKey = (entryId: string) => `${DEVICE_PATH_STORAGE_PREFIX}:${entryId || 'default'}`;
const getScanLimitStorageKey = (storageKey: string) => `${storageKey}${DEVICE_SCAN_LIMIT_STORAGE_SUFFIX}`;
const getRecursiveStorageKey = (storageKey: string) => `${storageKey}${DEVICE_RECURSIVE_STORAGE_SUFFIX}`;
const getDirectorySortStorageKey = (storageKey: string) => `${storageKey}${DEVICE_DIRECTORY_SORT_PROGRAM_STORAGE_SUFFIX}`;

export const normalizeMediaScanLimit = (value: unknown) => {
  const parsed = Number.parseInt(String(value ?? ''), 10);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return DEFAULT_DEVICE_MEDIA_SCAN_LIMIT;
  }
  return Math.min(MAX_DEVICE_MEDIA_SCAN_LIMIT, Math.max(MIN_DEVICE_MEDIA_SCAN_LIMIT, Math.floor(parsed)));
};

export const loadPersistedBackendSortProgram = (storageKey: string): GallerySortProgram => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return createDefaultGallerySortProgram();
  }

  try {
    const savedValue = window.localStorage.getItem(`${storageKey}${DEVICE_SORT_PROGRAM_STORAGE_SUFFIX}`) || '';
    return savedValue
      ? normalizeGallerySortProgram(JSON.parse(savedValue))
      : createDefaultGallerySortProgram();
  } catch (error) {
    console.warn('Failed to load persisted backend media sort program', error);
    return createDefaultGallerySortProgram();
  }
};

export const loadPersistedDirectorySortProgram = (storageKey: string): DeviceDirectorySortProgram => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return cloneDirectorySortProgram(DEFAULT_DIRECTORY_SORT_PROGRAM);
  }

  try {
    const savedValue = window.localStorage.getItem(getDirectorySortStorageKey(storageKey)) || '';
    if (!savedValue) {
      return cloneDirectorySortProgram(DEFAULT_DIRECTORY_SORT_PROGRAM);
    }

    return normalizeDirectorySortProgram(JSON.parse(savedValue));
  } catch (error) {
    console.warn('Failed to load persisted directory sort program', error);
    return cloneDirectorySortProgram(DEFAULT_DIRECTORY_SORT_PROGRAM);
  }
};

export const persistBackendSortProgram = (storageKey: string, value: GallerySortProgram) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(
      `${storageKey}${DEVICE_SORT_PROGRAM_STORAGE_SUFFIX}`,
      JSON.stringify(normalizeGallerySortProgram(value))
    );
  } catch (error) {
    console.warn('Failed to persist backend media sort program', error);
  }
};

export const persistDirectorySortProgram = (storageKey: string, value: DeviceDirectorySortProgram) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(
      getDirectorySortStorageKey(storageKey),
      JSON.stringify(normalizeDirectorySortProgram(value))
    );
  } catch (error) {
    console.warn('Failed to persist directory sort program', error);
  }
};

export const loadPersistedMediaScanLimit = (storageKey: string) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return DEFAULT_DEVICE_MEDIA_SCAN_LIMIT;
  }

  try {
    const savedValue = window.localStorage.getItem(getScanLimitStorageKey(storageKey)) || '';
    return normalizeMediaScanLimit(savedValue);
  } catch (error) {
    console.warn('Failed to load persisted device browser media scan limit', error);
    return DEFAULT_DEVICE_MEDIA_SCAN_LIMIT;
  }
};

export const persistMediaScanLimit = (storageKey: string, value: number) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(getScanLimitStorageKey(storageKey), String(normalizeMediaScanLimit(value)));
  } catch (error) {
    console.warn('Failed to persist device browser media scan limit', error);
  }
};

export const loadPersistedRecursiveDisplay = (storageKey: string) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return false;
  }

  try {
    const savedValue = (window.localStorage.getItem(getRecursiveStorageKey(storageKey)) || '').trim().toLowerCase();
    return savedValue === '1' || savedValue === 'true';
  } catch (error) {
    console.warn('Failed to load persisted device browser recursive display state', error);
    return false;
  }
};

export const persistRecursiveDisplay = (storageKey: string, value: boolean) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(getRecursiveStorageKey(storageKey), value ? '1' : '0');
  } catch (error) {
    console.warn('Failed to persist device browser recursive display state', error);
  }
};

export const formatPathInput = (value: string) => formatSharedPathInput(value, DEVICE_ROOT_SENTINEL, DEVICE_ROOT_LABEL);

export const normalizePathInput = (value: string) => normalizeSharedPathInput(value, DEVICE_ROOT_SENTINEL, DEVICE_ROOT_LABEL);

export const loadPersistedPath = (entryId: string) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return DEVICE_ROOT_SENTINEL;
  }

  try {
    const savedValue = window.localStorage.getItem(getPathStorageKey(entryId)) || '';
    return normalizePathInput(savedValue) || DEVICE_ROOT_SENTINEL;
  } catch (error) {
    console.warn('Failed to load persisted device browser path', error);
    return DEVICE_ROOT_SENTINEL;
  }
};

export const persistSelectedPath = (entryId: string, value: string) => {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') {
    return;
  }

  try {
    window.localStorage.setItem(getPathStorageKey(entryId), value || DEVICE_ROOT_SENTINEL);
  } catch (error) {
    console.warn('Failed to persist device browser path', error);
  }
};

export const getAbsoluteParentPath = (value: string) => {
  let current = (value || '').trim();
  if (!current) {
    return '';
  }
  if (/^[a-zA-Z]:[\\/]?$/.test(current)) {
    return '';
  }
  if (/^\\\\[^\\/]+[\\/][^\\/]+[\\/]?$/.test(current)) {
    return '';
  }
  current = current.replace(/[\\/]+$/, '');
  const parent = current.replace(/[\\/][^\\/]+$/, '');
  if (!parent || parent === current) {
    return '';
  }
  if (/^[a-zA-Z]:$/.test(parent)) {
    return `${parent}\\`;
  }
  if (/^\\\\[^\\/]+[\\/][^\\/]+$/.test(parent)) {
    return `${parent}\\`;
  }
  return parent;
};

export const getQueryString = (value: unknown) => {
  if (Array.isArray(value)) {
    return typeof value[0] === 'string' ? value[0] : '';
  }
  return typeof value === 'string' ? value : '';
};

export const getQueryBoolean = (value: unknown): boolean | null => {
  const normalizedValue = getQueryString(value).trim().toLowerCase();
  if (!normalizedValue) {
    return null;
  }
  if (['1', 'true', 'yes', 'on'].includes(normalizedValue)) {
    return true;
  }
  if (['0', 'false', 'no', 'off'].includes(normalizedValue)) {
    return false;
  }
  return null;
};

