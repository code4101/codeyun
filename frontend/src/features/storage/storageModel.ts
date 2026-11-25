import type { DeviceDeleteTask, DeviceDirectoryItem, DeviceDirectoryListing, DeviceDirectorySortProgram, DeviceFileSelector } from '@/api/deviceFiles';
import type { WeChatStorageDirectoryItem, WeChatStorageDirectoryListing } from '@/api/wechatArchive';

export const DEVICE_ROOT_SENTINEL = '__device_root__';
export const SYSTEM_ROOT_KEY = '__system_root__';
export const SIZE_BAR_MODE_STORAGE_KEY = 'codeyun.storage.sizeBarMode';
export const SIZE_BAR_COLOR_MODE_STORAGE_KEY = 'codeyun.storage.sizeBarColorMode';
export const SIZE_VALUE_MODE_STORAGE_KEY = 'codeyun.storage.sizeValueMode';
export const STORAGE_VIEW_STORAGE_KEY = 'codeyun.storage.activeView';
export const WORKSPACE_STATE_STORAGE_KEY = 'codeyun.storage.workspaceState.v1';
export const WECHAT_WORKSPACE_STATE_STORAGE_KEY = 'codeyun.storage.wechat.workspaceState.v1';
export const NODE_PAGE_SIZE = 100;
const MAX_VISIBLE_LIMIT = 100000;
export type SizeValueMode = 'total' | 'direct';
export type SizeBarMode = 'siblingMax' | 'siblingTotal' | 'globalMax';
export type SizeBarColorMode = 'depth' | 'uniform';
export type StorageView = 'tree' | 'duplicates';

interface SizeValueModeOption {
  value: SizeValueMode;
  label: string;
}

interface SizeBarModeOption {
  value: SizeBarMode;
  label: string;
  columnTitle: string;
}

interface SizeBarColorModeOption {
  value: SizeBarColorMode;
  label: string;
}

export interface RootOption {
  key: string;
  label: string;
  path: string;
  rootKey: string | null;
  absolutePath: string | null;
  system: boolean;
}

export interface StorageNode {
  id: string;
  name: string;
  path: string;
  isDir: boolean;
  totalSizeBytes: number | null;
  directSizeBytes: number | null;
  diskTotalBytes: number | null;
  diskFreeBytes: number | null;
  recursiveFileCount: number | null;
  modifiedAt: number | null;
  totalSiblingTotalBytes: number;
  totalSiblingMaxBytes: number;
  totalSiblingUnknownCount: number;
  directSiblingTotalBytes: number;
  directSiblingMaxBytes: number;
  directSiblingUnknownCount: number;
  depth: number;
  request: DeviceFileSelector;
  children: StorageNode[];
  childrenLoaded: boolean;
  expanded: boolean;
  loading: boolean;
  loadError: string;
  visibleChildLimit: number;
}

interface StorageNodeRow {
  kind: 'node';
  id: string;
  node: StorageNode;
}

export interface StorageMoreRow {
  kind: 'more';
  id: string;
  depth: number;
  visibleCount: number;
  totalCount: number;
  remainingCount: number;
  parent: StorageNode | null;
}

export type StorageVisibleRow = StorageNodeRow | StorageMoreRow;

export interface ActiveDeleteTask {
  id: string;
  status: DeviceDeleteTask['status'];
  name: string;
  path: string;
  pid: number | null;
  updatedAt: number | null;
  errorMessage: string | null;
}

export interface StorageWorkspaceState {
  version: 1;
  selectedEntryId: string;
  selectedRootKey: string;
  currentRequest: DeviceFileSelector | null;
  expandedKeys: string[];
  visibleLimitByKey: Record<string, number>;
  rootVisibleLimit: number;
  scrollTop: number;
  scrollLeft: number;
  updatedAt: number;
}

export const DIRECTORY_SORT_PROGRAM: DeviceDirectorySortProgram = {
  rules: [
    {
      field: 'recursive_total_bytes',
      direction: 'desc',
      nulls: 'last',
    },
  ],
};

export const sizeValueModeOptions: SizeValueModeOption[] = [
  { value: 'total', label: '包含总量' },
  { value: 'direct', label: '直接文件' },
];
export const sizeBarModeOptions: SizeBarModeOption[] = [
  { value: 'siblingMax', label: '同层最大', columnTitle: '同层参照' },
  { value: 'siblingTotal', label: '同层总量', columnTitle: '同层占比' },
  { value: 'globalMax', label: '全局最大', columnTitle: '全局参照' },
];
export const sizeBarColorModeOptions: SizeBarColorModeOption[] = [
  { value: 'depth', label: '层级色' },
  { value: 'uniform', label: '统一色' },
];
function normalizeMaybeNumber(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return null;
  }
  return value;
}

export function normalizeVisibleLimit(value: unknown): number {
  const numericValue = Number(value);
  if (!Number.isFinite(numericValue) || numericValue <= NODE_PAGE_SIZE) {
    return NODE_PAGE_SIZE;
  }
  return Math.min(MAX_VISIBLE_LIMIT, Math.max(NODE_PAGE_SIZE, Math.floor(numericValue)));
}

function normalizeDeviceFileSelector(value: unknown): DeviceFileSelector | null {
  if (!value || typeof value !== 'object') {
    return null;
  }
  const raw = value as Record<string, unknown>;
  const absolutePath = typeof raw.absolute_path === 'string' ? raw.absolute_path : '';
  if (absolutePath) {
    return { absolute_path: absolutePath };
  }

  const root = typeof raw.root === 'string' ? raw.root : '';
  const path = typeof raw.path === 'string' ? raw.path : '';
  if (root) {
    return { root, path };
  }
  return null;
}

export function normalizeStorageView(value: string | null): StorageView | null {
  return value === 'tree' || value === 'duplicates' ? value : null;
}

export function getRequestStateKey(request: DeviceFileSelector | null | undefined): string {
  if (!request) {
    return '';
  }
  if (request.absolute_path) {
    return `abs:${request.absolute_path}`;
  }
  return `root:${request.root ?? ''}|path:${request.path ?? ''}`;
}

export function getNodeStateKey(node: StorageNode): string {
  return getRequestStateKey(node.request);
}

export function readWorkspaceState(storageKey: string): StorageWorkspaceState | null {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<StorageWorkspaceState>;
    if (parsed.version !== 1) {
      return null;
    }
    const selectedEntryId = typeof parsed.selectedEntryId === 'string' ? parsed.selectedEntryId : '';
    const selectedRootKey = typeof parsed.selectedRootKey === 'string' ? parsed.selectedRootKey : SYSTEM_ROOT_KEY;
    const currentRequest = normalizeDeviceFileSelector(parsed.currentRequest);
    const expandedKeys = Array.isArray(parsed.expandedKeys)
      ? parsed.expandedKeys.filter((key): key is string => typeof key === 'string' && Boolean(key))
      : [];
    const visibleLimitByKey: Record<string, number> = {};
    if (parsed.visibleLimitByKey && typeof parsed.visibleLimitByKey === 'object') {
      for (const [key, value] of Object.entries(parsed.visibleLimitByKey)) {
        if (typeof key === 'string' && key) {
          visibleLimitByKey[key] = normalizeVisibleLimit(value);
        }
      }
    }
    return {
      version: 1,
      selectedEntryId,
      selectedRootKey,
      currentRequest,
      expandedKeys,
      visibleLimitByKey,
      rootVisibleLimit: normalizeVisibleLimit(parsed.rootVisibleLimit),
      scrollTop: Math.max(0, Number(parsed.scrollTop) || 0),
      scrollLeft: Math.max(0, Number(parsed.scrollLeft) || 0),
      updatedAt: Number(parsed.updatedAt) || 0,
    };
  } catch {
    return null;
  }
}

export function collectWorkspaceTreeState(
  nodes: StorageNode[],
  expandedKeys: Set<string>,
  visibleLimitByKey: Record<string, number>,
) {
  for (const node of nodes) {
    const key = getNodeStateKey(node);
    if (node.expanded && key) {
      expandedKeys.add(key);
    }
    if (node.visibleChildLimit > NODE_PAGE_SIZE && key) {
      visibleLimitByKey[key] = normalizeVisibleLimit(node.visibleChildLimit);
    }
    if (node.children.length) {
      collectWorkspaceTreeState(node.children, expandedKeys, visibleLimitByKey);
    }
  }
}

function isAbsolutePathInput(path: string): boolean {
  const normalized = path.trim();
  return /^[a-zA-Z]:[\\/]/.test(normalized)
    || normalized.startsWith('\\\\')
    || normalized.startsWith('/')
    || normalized.startsWith('\\');
}

function normalizePathForScopeCompare(path: string): string {
  const normalized = path.trim().replace(/\\/g, '/');
  return (normalized === '/' ? normalized : normalized.replace(/\/+$/g, '')).toLowerCase();
}

export function isPathWithinScope(path: string, scopePath: string): boolean {
  const normalizedPath = normalizePathForScopeCompare(path);
  const normalizedScope = normalizePathForScopeCompare(scopePath);
  if (!normalizedPath || !normalizedScope) {
    return false;
  }
  if (normalizedScope === '/') {
    return normalizedPath.startsWith('/');
  }
  if (normalizedPath === normalizedScope) {
    return true;
  }
  return normalizedPath.startsWith(`${normalizedScope}/`);
}

function normalizePathForCompare(path: string): string {
  const trimmed = path.trim();
  if (trimmed === '/' || trimmed === '\\') {
    return trimmed;
  }
  const normalized = trimmed.replace(/\//g, '\\').replace(/[\\]+$/g, '');
  return normalized.toLowerCase();
}

function isDiskRootPath(path: string): boolean {
  const normalized = path.trim();
  return /^[a-zA-Z]:[\\/]?$/.test(normalized) || normalized === '/' || normalized === '\\';
}

function buildDiskRootKey(path: string): string {
  return `disk:${normalizePathForCompare(path) || path.trim()}`;
}

export function joinRootPath(rootPath: string, rawPath: string): string {
  const normalizedRoot = rootPath.trim();
  const normalizedPath = rawPath.trim();
  if (!normalizedPath) {
    return normalizedRoot;
  }
  if (isAbsolutePathInput(normalizedPath)) {
    return normalizedPath;
  }
  const separator = normalizedRoot.includes('\\') ? '\\' : '/';
  const relativePath = normalizedPath.replace(/^[\\/]+/, '');
  if (normalizedRoot === '/' || normalizedRoot === '\\') {
    return `${separator}${relativePath}`;
  }
  return `${normalizedRoot.replace(/[\\/]+$/, '')}${separator}${relativePath}`;
}

export function getPathRelativeToRoot(rootPath: string, absolutePath: string): string | null {
  const normalizedRoot = normalizePathForCompare(rootPath);
  const normalizedAbsolute = normalizePathForCompare(absolutePath);
  if (!normalizedRoot || !normalizedAbsolute) {
    return null;
  }
  if (normalizedRoot === '/' || normalizedRoot === '\\') {
    if (normalizedRoot === normalizedAbsolute) {
      return '';
    }
    return absolutePath.replace(/^[\\/]/, '');
  }
  if (normalizedRoot === normalizedAbsolute) {
    return '';
  }
  const separator = rootPath.includes('/') && !rootPath.includes('\\') ? '/' : '\\';
  const prefix = `${normalizedRoot}\\`;
  if (!normalizedAbsolute.startsWith(prefix)) {
    return null;
  }
  return absolutePath.slice(rootPath.replace(/[\\/]+$/, '').length).replace(/^[\\/]+/, '').replace(/[\\/]/g, separator);
}

function displayNodePath(path: string, rootPath: string): string {
  const relative = getPathRelativeToRoot(rootPath, path);
  if (relative == null) {
    return path;
  }
  if (!relative) {
    return '/';
  }
  return relative.replace(/[\\/]/g, '/');
}

function getWechatNodeRelativePath(node: StorageNode, rootPath: string): string {
  const relative = displayNodePath(node.path, rootPath);
  return relative === '/' ? '' : relative.replace(/\\/g, '/');
}

export function getWechatStorageNodeDescription(node: StorageNode, rootPath: string): { brief: string; detail: string } {
  const name = node.name.toLowerCase();
  const relativePath = getWechatNodeRelativePath(node, rootPath).toLowerCase();
  const segments = relativePath.split('/').filter(Boolean);
  const accountIndex = segments.findIndex((segment) => segment.startsWith('wxid_'));
  const accountSubdir = accountIndex >= 0 ? segments[accountIndex + 1] || '' : '';

  if (name.startsWith('wxid_')) return { brief: '账号数据', detail: '微信账号数据目录，包含该账号的消息、缓存、资源和本地配置。' };
  if (name === 'all_users' || name === 'all users') return { brief: '全局共享', detail: '全局用户共享数据，通常是登录状态、公共配置和跨账号缓存。' };
  if (name === 'backup') return { brief: '聊天备份', detail: '微信备份目录，用于聊天记录迁移或备份恢复产生的数据。' };
  if (name === 'msg') return { brief: '聊天消息', detail: '聊天消息主体数据，通常包含会话消息库、索引和消息相关资源，是最核心的占用来源。' };
  if (name === 'cache') return { brief: '运行缓存', detail: '运行缓存和临时下载内容，可用于加速加载，通常不是原始聊天数据库主体。' };
  if (name === 'db_storage') return { brief: '数据库', detail: '微信 4.x 本地数据库存储区，包含加密/分片后的底层数据库文件。' };
  if (name === 'temp' || name === 'tmp') return { brief: '临时文件', detail: '临时文件目录，常见于下载、预览、发送或转码过程中的中间文件。' };
  if (name === 'business') return { brief: '业务插件', detail: '微信业务插件和功能模块数据，例如小程序、公众号或业务场景缓存。' };
  if (name === 'resource' || name === 'resources') return { brief: '资源素材', detail: '资源文件目录，常见图片、表情、预览素材或界面资源缓存。' };
  if (name === 'config') return { brief: '本地配置', detail: '本地配置目录，保存账号、客户端或功能模块的配置项。' };
  if (name === 'apm_record') return { brief: '诊断记录', detail: '性能与诊断记录目录，通常用于客户端监控、崩溃或性能分析。' };
  if (name === 'decrypted') return { brief: '解密结果', detail: '逆向流程生成的解密数据目录，通常包含已解密数据库和导出资源。' };
  if (name === 'raw_snapshot') return { brief: '原始快照', detail: '逆向前保存的原始快照，用于保留官方微信目录或数据库的现场副本。' };
  if (name === 'reports') return { brief: '分析报告', detail: '逆向分析报告和中间结论目录。' };
  if (name === 'scripts' || name === 'work') return { brief: '工程文件', detail: '逆向工程脚本或临时工作目录。' };
  if (name === 'secrets') return { brief: '敏感信息', detail: '密钥、参数或敏感中间信息目录，应谨慎查看和同步。' };
  if (name === 'wechat-ilink') return { brief: '接入桥接', detail: 'CodeYun 微信接入数据，通常保存接入账号、桥接配置和运行状态。' };
  if (name.endsWith('.db') || name.endsWith('.sqlite') || name.endsWith('.sqlite3')) return { brief: '数据库文件', detail: 'SQLite 数据库文件，可进一步解析表结构和业务字段。' };
  if (name.endsWith('.db-wal') || name.endsWith('.db-shm')) return { brief: '数据库日志', detail: 'SQLite 运行辅助文件，和对应数据库一起表示最近写入状态。' };
  if (accountSubdir === 'msg') return { brief: '消息子项', detail: '某个账号下的消息相关子目录，包含聊天记录数据库、索引或消息资源。' };
  if (accountSubdir === 'db_storage') return { brief: '库文件子项', detail: '某个账号下的数据库存储子目录，可重点关注数据库分片和消息表。' };
  if (node.isDir) return { brief: '微信目录', detail: '微信相关子目录，建议展开后结合文件类型和体积继续判断用途。' };
  return { brief: '微信文件', detail: '微信相关文件，可结合扩展名、大小和所在目录进一步判断。' };
}

export function buildDiskRootOptions(listing: DeviceDirectoryListing): RootOption[] {
  const seen = new Set<string>();
  const options: RootOption[] = [];
  for (const item of listing.items) {
    const path = item.path.trim();
    if (!item.is_dir || !path || !isDiskRootPath(path)) {
      continue;
    }
    const key = buildDiskRootKey(path);
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    options.push({
      key,
      label: item.name || path.replace(/[\\/]$/, ''),
      path,
      rootKey: null,
      absolutePath: path,
      system: false,
    });
  }
  return options.sort((left, right) => left.label.localeCompare(right.label, 'zh-CN'));
}

function getItemTotalSize(item: DeviceDirectoryItem): number | null {
  if (item.disk_used_bytes != null) {
    return normalizeMaybeNumber(item.disk_used_bytes);
  }
  if (item.is_dir) {
    return normalizeMaybeNumber(item.recursive_total_bytes);
  }
  return normalizeMaybeNumber(item.size);
}

function getItemDirectSize(item: DeviceDirectoryItem): number | null {
  if (!item.is_dir) {
    return normalizeMaybeNumber(item.size);
  }
  return normalizeMaybeNumber(item.direct_file_bytes);
}

function getItemDiskTotalBytes(item: DeviceDirectoryItem): number | null {
  return normalizeMaybeNumber(item.disk_total_bytes);
}

function getItemDiskFreeBytes(item: DeviceDirectoryItem): number | null {
  return normalizeMaybeNumber(item.disk_free_bytes);
}

function getItemModifiedAt(item: DeviceDirectoryItem): number | null {
  if (item.is_dir) {
    return normalizeMaybeNumber(item.latest_descendant_modified_at ?? item.modified_at);
  }
  return normalizeMaybeNumber(item.modified_at);
}

function compareItems(left: DeviceDirectoryItem, right: DeviceDirectoryItem): number {
  const leftSize = getItemTotalSize(left);
  const rightSize = getItemTotalSize(right);
  if (leftSize != null || rightSize != null) {
    if (leftSize == null) return 1;
    if (rightSize == null) return -1;
    if (leftSize !== rightSize) return rightSize - leftSize;
  }
  if (left.is_dir !== right.is_dir) {
    return left.is_dir ? -1 : 1;
  }
  return left.name.localeCompare(right.name, 'zh-CN');
}

function normalizeWechatDirectoryItem(_item: WeChatStorageDirectoryItem): DeviceDirectoryItem {
  return {
    name: _item.name,
    path: _item.path,
    is_dir: _item.is_dir,
    size: _item.size,
    modified_at: _item.modified_at,
    direct_file_bytes: _item.direct_file_bytes,
    direct_file_count: _item.direct_file_count,
    recursive_total_bytes: _item.recursive_total_bytes,
    recursive_file_count: _item.recursive_file_count,
    latest_descendant_modified_at: _item.latest_descendant_modified_at,
    max_weight: _item.max_weight,
    weighted_file_count: _item.weighted_file_count,
    disk_total_bytes: _item.disk_total_bytes,
    disk_free_bytes: _item.disk_free_bytes,
    disk_used_bytes: _item.disk_used_bytes,
  };
}

export function normalizeWechatDirectoryListing(listing: WeChatStorageDirectoryListing): DeviceDirectoryListing {
  return {
    root: null,
    current_path: listing.current_path,
    absolute_path: listing.absolute_path,
    items: listing.items.map((item) => normalizeWechatDirectoryItem(item)),
  };
}

function createRequestForItem(listing: DeviceDirectoryListing, item: DeviceDirectoryItem): DeviceFileSelector {
  if (listing.root) {
    return {
      root: listing.root,
      path: item.path,
    };
  }
  return {
    absolute_path: item.path,
  };
}

export function createNodes(
  listing: DeviceDirectoryListing,
  depth: number,
  getId: () => string,
  workspaceState?: StorageWorkspaceState | null,
): StorageNode[] {
  const sortedItems = [...listing.items].sort(compareItems);
  const totalSiblingTotalBytes = sortedItems.reduce((total, item) => total + (getItemTotalSize(item) ?? 0), 0);
  const totalSiblingMaxBytes = sortedItems.reduce((max, item) => Math.max(max, getItemTotalSize(item) ?? 0), 0);
  const totalSiblingUnknownCount = sortedItems.filter((item) => getItemTotalSize(item) == null).length;
  const directSiblingTotalBytes = sortedItems.reduce((total, item) => total + (getItemDirectSize(item) ?? 0), 0);
  const directSiblingMaxBytes = sortedItems.reduce((max, item) => Math.max(max, getItemDirectSize(item) ?? 0), 0);
  const directSiblingUnknownCount = sortedItems.filter((item) => getItemDirectSize(item) == null).length;
  return sortedItems.map((item) => {
    const request = createRequestForItem(listing, item);
    return {
      id: getId(),
      name: item.name,
      path: item.path,
      isDir: item.is_dir,
      totalSizeBytes: getItemTotalSize(item),
      directSizeBytes: getItemDirectSize(item),
      diskTotalBytes: getItemDiskTotalBytes(item),
      diskFreeBytes: getItemDiskFreeBytes(item),
      recursiveFileCount: normalizeMaybeNumber(item.recursive_file_count),
      modifiedAt: getItemModifiedAt(item),
      totalSiblingTotalBytes,
      totalSiblingMaxBytes,
      totalSiblingUnknownCount,
      directSiblingTotalBytes,
      directSiblingMaxBytes,
      directSiblingUnknownCount,
      depth,
      request,
      children: [],
      childrenLoaded: false,
      expanded: false,
      loading: false,
      loadError: '',
      visibleChildLimit: getSavedVisibleLimit(workspaceState, getRequestStateKey(request)),
    };
  });
}

export function appendVisibleGroup(
  rows: StorageVisibleRow[],
  nodes: StorageNode[],
  parent: StorageNode | null,
  rootLimit: number,
  sizeMode: SizeValueMode,
) {
  const limit = parent ? parent.visibleChildLimit : rootLimit;
  const sortedNodes = [...nodes].sort((left, right) => compareStorageNodes(left, right, sizeMode));
  const visibleCount = Math.min(limit, sortedNodes.length);
  const visibleNodes = sortedNodes.slice(0, visibleCount);

  for (const node of visibleNodes) {
    rows.push({
      kind: 'node',
      id: `node-${node.id}`,
      node,
    });
    if (node.expanded && node.children.length) {
      appendVisibleGroup(rows, node.children, node, rootLimit, sizeMode);
    }
  }

  if (visibleCount < sortedNodes.length) {
    rows.push({
      kind: 'more',
      id: `more-${parent?.id ?? 'root'}-${visibleCount}-${sortedNodes.length}`,
      depth: parent ? parent.depth + 1 : 0,
      visibleCount,
      totalCount: sortedNodes.length,
      remainingCount: sortedNodes.length - visibleCount,
      parent,
    });
  }
}

function compareStorageNodes(left: StorageNode, right: StorageNode, sizeMode: SizeValueMode): number {
  const leftSize = getNodeSize(left, sizeMode);
  const rightSize = getNodeSize(right, sizeMode);
  if (leftSize != null || rightSize != null) {
    if (leftSize == null) return 1;
    if (rightSize == null) return -1;
    if (leftSize !== rightSize) return rightSize - leftSize;
  }
  if (left.isDir !== right.isDir) {
    return left.isDir ? -1 : 1;
  }
  return left.name.localeCompare(right.name, 'zh-CN');
}

function getSavedVisibleLimit(
  state: StorageWorkspaceState | null | undefined,
  key: string,
): number {
  if (!state || !key) {
    return NODE_PAGE_SIZE;
  }
  return normalizeVisibleLimit(state.visibleLimitByKey[key]);
}

function isFilesystemRootNode(node: StorageNode): boolean {
  const normalizedPath = node.path.trim();
  if (!normalizedPath || normalizedPath === DEVICE_ROOT_SENTINEL) {
    return true;
  }
  if (node.depth === 0 && node.diskTotalBytes != null) {
    return true;
  }
  return /^[a-zA-Z]:[\\/]?$/.test(normalizedPath) || normalizedPath === '/' || normalizedPath === '\\';
}

export function canDeleteNode(node: StorageNode): boolean {
  return !isFilesystemRootNode(node);
}

export function isActiveDeleteStatus(status: DeviceDeleteTask['status']): boolean {
  return status === 'pending' || status === 'running';
}

export function toActiveDeleteTask(task: DeviceDeleteTask): ActiveDeleteTask {
  return {
    id: task.task_id || task.id,
    status: task.status,
    name: task.entry_name || String(task.metadata?.entry_name ?? '') || '目标',
    path: task.target_path || String(task.metadata?.target_path ?? ''),
    pid: task.pid,
    updatedAt: task.updated_at,
    errorMessage: task.error_message,
  };
}

export function formatDeleteTask(task: ActiveDeleteTask): string {
  const statusLabel: Record<DeviceDeleteTask['status'], string> = {
    pending: '排队',
    running: '删除中',
    completed: '已完成',
    partial_failed: '部分失败',
    failed: '失败',
    unknown: '未知',
  };
  const pidText = task.pid ? ` · PID ${task.pid}` : '';
  return `${statusLabel[task.status] ?? '未知'} ${task.name}${pidText}`;
}

export function getNodeSize(node: StorageNode, sizeMode: SizeValueMode): number | null {
  return sizeMode === 'direct'
    ? node.directSizeBytes
    : node.totalSizeBytes;
}

export function getNodeSiblingTotalBytes(node: StorageNode, sizeMode: SizeValueMode): number {
  return sizeMode === 'direct'
    ? node.directSiblingTotalBytes
    : node.totalSiblingTotalBytes;
}

export function getNodeSiblingMaxBytes(node: StorageNode, sizeMode: SizeValueMode): number {
  return sizeMode === 'direct'
    ? node.directSiblingMaxBytes
    : node.totalSiblingMaxBytes;
}

function hashStringToHue(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return Math.abs(hash) % 360;
}

export function getUsageLevelStyle(node: StorageNode, colorMode: SizeBarColorMode): Record<string, string> {
  const hue = colorMode === 'uniform'
    ? 204
    : hashStringToHue(`storage-depth-${node.depth}`);
  const endHue = (hue + 28) % 360;
  return {
    '--usage-track-color': `hsl(${hue} 48% 98%)`,
    '--usage-border-color': `hsl(${hue} 38% 88%)`,
    '--usage-fill-start': `hsl(${hue} 76% 88%)`,
    '--usage-fill-end': `hsl(${endHue} 78% 86%)`,
  };
}

export function formatSizePercent(percent: number): string {
  if (!Number.isFinite(percent) || percent <= 0) {
    return '0%';
  }
  return `${Math.min(100, percent).toPrecision(4)}%`;
}

export function formatBytes(value: number | null): string {
  if (value == null) {
    return '未统计';
  }
  if (value < 1024) {
    return `${value} B`;
  }
  const units = ['KB', 'MB', 'GB', 'TB', 'PB'];
  let current = value / 1024;
  let unitIndex = 0;
  while (current >= 1024 && unitIndex < units.length - 1) {
    current /= 1024;
    unitIndex += 1;
  }
  return `${current >= 100 ? current.toFixed(0) : current >= 10 ? current.toFixed(1) : current.toFixed(2)} ${units[unitIndex]}`;
}

export function formatFileCount(node: StorageNode): string {
  if (node.diskFreeBytes != null) {
    return `剩余 ${formatBytes(node.diskFreeBytes)}`;
  }
  if (!node.isDir) {
    return '1';
  }
  return node.recursiveFileCount == null ? '--' : String(node.recursiveFileCount);
}

export function formatTime(value: number | null): string {
  if (value == null) {
    return '--';
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '--';
  }
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function normalizeSizeBarMode(value: string | null): SizeBarMode | null {
  if (value === 'max') {
    return 'siblingMax';
  }
  if (value === 'total') {
    return 'siblingTotal';
  }
  if (value === 'siblingMax' || value === 'siblingTotal' || value === 'globalMax') {
    return value;
  }
  return null;
}

export function normalizeSizeValueMode(value: string | null): SizeValueMode | null {
  if (value === 'total' || value === 'direct') {
    return value;
  }
  return null;
}

export function normalizeSizeBarColorMode(value: string | null): SizeBarColorMode | null {
  if (value === 'depth' || value === 'uniform') {
    return value;
  }
  return null;
}

