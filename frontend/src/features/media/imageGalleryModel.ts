export type GalleryItemKind = 'image' | 'video' | 'pdf';
export type GalleryUrlVariant = 'thumbnail' | 'full';

export interface GalleryItem {
  id: string;
  name: string;
  relativePath: string;
  folderPath: string;
  folderDisplayPath?: string;
  size: number;
  createdAt?: number | null;
  modifiedAt: number;
  url: string | null;
  width: number | null;
  height: number | null;
  kind?: GalleryItemKind;
  mimeType?: string | null;
  duration?: number | null;
  weight?: number | null;
  urlVariant?: GalleryUrlVariant | null;
  thumbnailFailed?: boolean;
  thumbnailVersion?: string | number | null;
  lastAccessedAt?: number | null;
  urlNeedsRevoke?: boolean;
  duplicateClusterOrder?: number | null;
  duplicateClusterDistance?: number | null;
  duplicateClusterMemberOrder?: number | null;
  duplicateClusterSize?: number | null;
}

export type GalleryImage = GalleryItem;

export interface FolderOption {
  key: string;
  label: string;
  fullPath: string;
  depth: number;
  count: number;
}

type LegacyGallerySortMode = 'path' | 'modified-desc' | 'size-desc';
export type GallerySortField =
  | 'random'
  | 'duplicate_cluster'
  | 'weight'
  | 'modified_at'
  | 'size'
  | 'duration'
  | 'relative_path'
  | 'name'
  | 'folder_path'
  | 'kind'
  | 'width'
  | 'height'
  | 'resolution_area';
export type GallerySortDirection = 'asc' | 'desc';
export type GallerySortNulls = 'first' | 'last';

export interface GallerySortRule {
  field: GallerySortField;
  direction: GallerySortDirection;
  nulls: GallerySortNulls;
}

export interface GallerySortProgram {
  rules: GallerySortRule[];
}

export type GalleryViewMode = 'masonry' | 'grid';

export const ALL_FOLDERS = '__ALL__';
export const ROOT_FOLDER = '__ROOT__';
export const DEFAULT_THUMBNAIL_REFERENCE_WIDTH = 360;
const GALLERY_SORT_FALLBACK_RULES: GallerySortRule[] = [
  { field: 'relative_path', direction: 'asc', nulls: 'last' },
  { field: 'name', direction: 'asc', nulls: 'last' },
];

const collator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' });
const dateFormatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });
const isFiniteNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);

export const createGallerySortRule = (
  field: GallerySortField = 'weight',
  direction: GallerySortDirection = 'desc',
  nulls: GallerySortNulls = 'last'
): GallerySortRule => ({
  field,
  direction,
  nulls,
});

export const normalizeGallerySortRule = (value?: Partial<GallerySortRule> | null): GallerySortRule => ({
  field: isGallerySortField(value?.field) ? value.field : 'weight',
  direction: value?.direction === 'asc' ? 'asc' : 'desc',
  nulls: 'last',
});

export const createDefaultGallerySortProgram = (): GallerySortProgram => ({
  rules: [
    createGallerySortRule('weight', 'desc', 'last'),
    createGallerySortRule('modified_at', 'desc', 'last'),
  ],
});

export const normalizeGallerySortProgram = (value?: Partial<GallerySortProgram> | null): GallerySortProgram => ({
  rules: Array.isArray(value?.rules)
    ? value.rules.map((rule) => normalizeGallerySortRule(rule))
    : createDefaultGallerySortProgram().rules,
});

export const cloneGallerySortProgram = (value?: Partial<GallerySortProgram> | null): GallerySortProgram =>
  JSON.parse(JSON.stringify(normalizeGallerySortProgram(value)));

export const getGallerySortFieldLabel = (field: GallerySortField) => {
  switch (field) {
    case 'random':
      return '随机';
    case 'duplicate_cluster':
      return '重复聚簇';
    case 'weight':
      return '权重';
    case 'modified_at':
      return '修改时间';
    case 'size':
      return '文件大小';
    case 'duration':
      return '时长';
    case 'relative_path':
      return '相对路径';
    case 'name':
      return '文件名';
    case 'folder_path':
      return '文件夹';
    case 'kind':
      return '媒体类型';
    case 'width':
      return '宽度';
    case 'height':
      return '高度';
    case 'resolution_area':
      return '分辨率面积';
    default:
      return '未知字段';
  }
};

export const formatGallerySortSummary = (program?: Partial<GallerySortProgram> | null) => {
  const normalizedProgram = normalizeGallerySortProgram(program);
  if (!normalizedProgram.rules.length) {
    return '默认稳定顺序';
  }
  return normalizedProgram.rules
    .map((rule) => `${getGallerySortFieldLabel(rule.field)}${rule.direction === 'desc' ? '降序' : '升序'}`)
    .join(' -> ');
};

const isGallerySortField = (value: unknown): value is GallerySortField =>
  value === 'random'
  || value === 'duplicate_cluster'
  || value === 'weight'
  || value === 'modified_at'
  || value === 'size'
  || value === 'duration'
  || value === 'relative_path'
  || value === 'name'
  || value === 'folder_path'
  || value === 'kind'
  || value === 'width'
  || value === 'height'
  || value === 'resolution_area';

const getStablePseudoRandomValue = (value: string) => {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
};

const getGallerySortValue = (image: GalleryImage, field: GallerySortField): string | number | null => {
  switch (field) {
    case 'random':
      return getStablePseudoRandomValue(`${image.id}|${image.relativePath}|${image.name}`);
    case 'duplicate_cluster':
      return isFiniteNumber(image.duplicateClusterOrder) ? image.duplicateClusterOrder : null;
    case 'weight':
      return isFiniteNumber(image.weight) ? image.weight : 0;
    case 'modified_at':
      return image.modifiedAt;
    case 'size':
      return image.size;
    case 'duration':
      return isFiniteNumber(image.duration) ? image.duration : null;
    case 'relative_path':
      return image.relativePath || '';
    case 'name':
      return image.name || '';
    case 'folder_path':
      return image.folderPath || '';
    case 'kind':
      return getGalleryItemKind(image);
    case 'width':
      return isFiniteNumber(image.width) ? image.width : null;
    case 'height':
      return isFiniteNumber(image.height) ? image.height : null;
    case 'resolution_area':
      return isFiniteNumber(image.width) && isFiniteNumber(image.height) ? image.width * image.height : null;
    default:
      return null;
  }
};

const compareDuplicateClusterRule = (left: GalleryImage, right: GalleryImage, rule: GallerySortRule) => {
  const compareScalar = (
    leftValue: number | null,
    rightValue: number | null,
    direction: GallerySortDirection,
    nulls: GallerySortNulls
  ) => {
    const leftMissing = leftValue === null || leftValue === undefined || !Number.isFinite(leftValue);
    const rightMissing = rightValue === null || rightValue === undefined || !Number.isFinite(rightValue);
    if (leftMissing || rightMissing) {
      if (leftMissing && rightMissing) return 0;
      return nulls === 'first'
        ? (leftMissing ? -1 : 1)
        : (leftMissing ? 1 : -1);
    }
    if (leftValue === rightValue) return 0;
    const result = leftValue < rightValue ? -1 : 1;
    return direction === 'desc' ? -result : result;
  };

  let result = compareScalar(
    isFiniteNumber(left.duplicateClusterOrder) ? left.duplicateClusterOrder : null,
    isFiniteNumber(right.duplicateClusterOrder) ? right.duplicateClusterOrder : null,
    rule.direction,
    rule.nulls
  );
  if (result !== 0) return result;

  result = compareScalar(
    isFiniteNumber(left.duplicateClusterDistance) ? left.duplicateClusterDistance : null,
    isFiniteNumber(right.duplicateClusterDistance) ? right.duplicateClusterDistance : null,
    'asc',
    'last'
  );
  if (result !== 0) return result;

  return compareScalar(
    isFiniteNumber(left.duplicateClusterMemberOrder) ? left.duplicateClusterMemberOrder : null,
    isFiniteNumber(right.duplicateClusterMemberOrder) ? right.duplicateClusterMemberOrder : null,
    'asc',
    'last'
  );
};

const compareGallerySortRule = (left: GalleryImage, right: GalleryImage, rule: GallerySortRule) => {
  if (rule.field === 'duplicate_cluster') {
    return compareDuplicateClusterRule(left, right, rule);
  }
  const leftValue = getGallerySortValue(left, rule.field);
  const rightValue = getGallerySortValue(right, rule.field);
  const leftMissing = leftValue === null || leftValue === undefined || (typeof leftValue === 'number' && !Number.isFinite(leftValue));
  const rightMissing = rightValue === null || rightValue === undefined || (typeof rightValue === 'number' && !Number.isFinite(rightValue));

  if (leftMissing || rightMissing) {
    if (leftMissing && rightMissing) {
      return 0;
    }
    return rule.nulls === 'first'
      ? (leftMissing ? -1 : 1)
      : (leftMissing ? 1 : -1);
  }

  let result = 0;
  if (typeof leftValue === 'number' && typeof rightValue === 'number') {
    result = leftValue - rightValue;
  } else {
    result = collator.compare(String(leftValue), String(rightValue));
  }

  if (result === 0) {
    return 0;
  }
  return rule.direction === 'desc' ? -result : result;
};

export const migrateLegacySortMode = (value: string | null): GallerySortProgram => {
  const normalizedValue = value as LegacyGallerySortMode | null;
  if (normalizedValue === 'modified-desc') {
    return { rules: [createGallerySortRule('modified_at', 'desc', 'last')] };
  }
  if (normalizedValue === 'size-desc') {
    return { rules: [createGallerySortRule('size', 'desc', 'last')] };
  }
  if (normalizedValue === 'path') {
    return { rules: [createGallerySortRule('relative_path', 'asc', 'last')] };
  }
  return createDefaultGallerySortProgram();
};

export const sortGalleryImages = <T extends GalleryImage>(images: T[], program?: Partial<GallerySortProgram> | null) => {
  const normalizedProgram = normalizeGallerySortProgram(program);
  const effectiveRules = [...normalizedProgram.rules, ...GALLERY_SORT_FALLBACK_RULES];
  return [...images].sort((left, right) => {
    for (const rule of effectiveRules) {
      const result = compareGallerySortRule(left, right, rule);
      if (result !== 0) {
        return result;
      }
    }
    return collator.compare(left.id, right.id);
  });
};

export function buildGalleryFolderOptions(images: GalleryImage[]): FolderOption[] {
  const subtreeCounts = new Map<string, number>();
  let rootCount = 0;

  for (const image of images) {
    if (!image.folderPath) {
      rootCount += 1;
      continue;
    }

    const parts = image.folderPath.split('/');
    for (let index = 1; index <= parts.length; index += 1) {
      const currentPath = parts.slice(0, index).join('/');
      subtreeCounts.set(currentPath, (subtreeCounts.get(currentPath) ?? 0) + 1);
    }
  }

  const folders = Array.from(subtreeCounts.entries())
    .sort(([left], [right]) => collator.compare(left, right))
    .map(([path, count]) => ({
      key: path,
      label: path.split('/').pop() ?? path,
      fullPath: path,
      depth: path.split('/').length - 1,
      count,
    }));

  if (rootCount > 0) {
    folders.unshift({
      key: ROOT_FOLDER,
      label: '根目录',
      fullPath: '根目录',
      depth: 0,
      count: rootCount,
    });
  }
  return folders;
}

export const isImageInFolder = (imageFolderPath: string, selectedFolderPath: string) => {
  if (selectedFolderPath === ROOT_FOLDER) return imageFolderPath === '';
  return imageFolderPath === selectedFolderPath || imageFolderPath.startsWith(`${selectedFolderPath}/`);
};

export const getGalleryItemKind = (image: GalleryImage): GalleryItemKind =>
  image.kind === 'video' || image.kind === 'pdf' ? image.kind : 'image';

export const isVideoGalleryItem = (image: GalleryImage) => getGalleryItemKind(image) === 'video';

export const isPdfGalleryItem = (image: GalleryImage) => getGalleryItemKind(image) === 'pdf';

export const getFolderPath = (relativePath: string) => {
  const lastSlashIndex = relativePath.lastIndexOf('/');
  if (lastSlashIndex < 0) return '';
  return relativePath.slice(0, lastSlashIndex);
};

export const formatFolderLabel = (folderPath: string) => (folderPath ? folderPath : '根目录');

export const formatResolution = (image: GalleryImage) => {
  if (isPdfGalleryItem(image)) return '--';
  if (!image.width || !image.height) return '读取中';
  return `${image.height} x ${image.width}`;
};

export const formatDuration = (duration: number | null | undefined) => {
  if (typeof duration !== 'number' || !Number.isFinite(duration) || duration < 0) {
    return '读取中';
  }

  const totalSeconds = Math.round(duration);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;

  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }

  return `${minutes}:${String(seconds).padStart(2, '0')}`;
};

export const formatFileSize = (bytes: number) => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
};

export const formatDate = (timestamp: number) => dateFormatter.format(new Date(timestamp));
