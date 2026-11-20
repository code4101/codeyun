import { configureSharedKeyboardHints } from './sharedKeyboardHints';
import { configure as configureZip } from '@zip.js/zip.js';
import { supportsNativeZipStreams } from './zipCompatibility';
import { browserMenuModel, executeBrowserCommand, installBrowserCommands, configureReadOnly } from './browserMenu';
import { downloadBlob } from './browserFiles';
import { lazyExport } from './lazyModules';
// Import/export (and its SVG renderer) load on first use.
const importCanvasFiles = lazyExport(() => import('./browserFileCommands'), 'importCanvasFiles');
const exportCanvasFile = lazyExport(() => import('./browserFileCommands'), 'exportCanvasFile');
import { AssetsRepository } from '@/core/service/AssetsRepository';
import { openBrowserPanel } from './browserPanels';
import { Dialog } from '@/components/ui/dialog';
import { Color } from '@graphif/data-structures';
import { installKeyboardLifecycle } from './keyboardLifecycle';
import { installTouchInteraction } from './touchInteraction';
import { GraphClipboardController } from './graphClipboard';
import { PersistentCamera } from './persistentCamera';
import { createRoot } from 'react-dom/client';
import { createRef } from 'react';
import { Provider } from 'jotai';
import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';
import { URI } from 'vscode-uri';
import { toast } from 'sonner';
import { Toaster } from '@/components/ui/sonner';
import DockedArea from '@/components/docked-area';
import FloatingTabs from '@/components/floating-tabs';
import RenderOverlays from '@/components/overlay-host';
import MyContextMenuContent from '@/components/context-menu-content';
import { ContextMenu, ContextMenuTrigger } from '@/components/ui/context-menu';
import { Project, ProjectState } from '@/core/Project';
import { TabWorkspace } from '@/core/TabWorkspace';
import { loadAllServicesBeforeInit, loadAllServicesAfterInit } from '@/core/loadAllServices';
import { Settings } from '@/core/service/Settings';
import { Themes } from '@/core/service/Themes';
import { ColorManager } from '@/core/service/feedbackService/ColorManager';
import { StageStyle } from '@/core/service/feedbackService/stageStyle/stageStyle';
import { QuickSettingsManager } from '@/core/service/QuickSettingsManager';
import { MouseLocation } from '@/core/service/controlService/MouseLocation';
import { KeyBindsUI } from '@/core/service/controlService/shortcutKeysEngine/KeyBindsUI';
import { EdgeCollisionBoxGetter } from '@/core/stage/stageObject/association/EdgeCollisionBoxGetter';
import { store, tabsAtom, activeTabAtom } from '@/state';
import { setSubWindowOpenMode } from '@/core/subWindowOpen';
import { openBrowserSettings } from './browserSettings';
import { FollowingControllerUtils, SelectionDetailsService, configureDetails, detailsEnabled, configureDetailsAccess, retainDetailsTarget, setNodeReference, updateNodeDetails } from './selectionDetails';
import { ObjectCollaboration } from './collaboration';
import { LAZY_SNAPSHOT_MS, lazyOpen } from '../../../frontend/src/features/collaboration/lazyOpen';
import { BodyPreviewRenderer } from './bodyPreviewRenderer';
import { loadDetailsMarkdown } from './lazyDetails';
import { subscribeBodyPreview } from './bodyPreviewSettings';
import { readGallery, writeGallery, galleryGeneration, galleryObjects, archivedStage, adoptArchiveExtras } from './galleryArchive';
import { captureNodes, initializeNodeTimeline, projectNodeEdit } from './nodeTimeline';
import { writeNodeExtras } from './nodeExtrasArchive';
import { GalleryHistory } from './galleryHistory';
import { installGalleryCanvasDrag } from './galleryCanvasDrag';
import { installGalleryCanvasDrop } from './galleryCanvasDrop';
import { capture, captureStage, applyObjects } from './graphDocument';
import { readSaveObjects } from './saveArchive';
import { createHostRequests } from './hostRequests';
import { createRemoteSync, mergeRemote } from './remoteSync';
import { changeGallery, gallerySnapshot, type GalleryCommand } from '../../../frontend/src/plugins/modules/project-graph/gallery.ts';
import '@/css/index.css';
import './embed.css';

const channel = 'codeyun.project-graph';
// The fallback runs in this realm; older worker implementations must not
// reselect their unsupported native codec after the capability probe.
if (!supportsNativeZipStreams()) configureZip({ useCompressionStream: false, useWebWorkers: false });
const session = new URLSearchParams(location.search).get('session');
function send(type: string, payload: unknown = {}, id?: string) {
  parent.postMessage({ channel, version: 1, session, type, payload, id }, location.origin);
}
// Cover the host's whole bounded read budget (4 attempts x 30s + backoff, see
// project-graph/storage.ts); other host requests are quick and keep 15s.
const READY_TIMEOUT_MS = 135000;
const hostRequests = createHostRequests((type, payload, id) => send(type, payload, id));
const request = hostRequests.request;
window.addEventListener('pagehide', () => hostRequests.dispose(), { once: true });
let project: Project;
// Refresh even an idle frame when another graph or its configuration changes.
subscribeBodyPreview(() => { project?.renderer.tick(); });
let graphClipboard: GraphClipboardController | undefined;
let touchInteraction: ReturnType<typeof installTouchInteraction> | undefined;
let galleryDrop: ReturnType<typeof installGalleryCanvasDrop> | undefined;
let readOnly = false;
let galleryVisible = false, galleryBusy = false, lastGallery = '';
// A kept-alive editor the host is not showing: no rendering, polling or tool updates.
let hostHidden = false;
// Host-visible republishing and on-demand remote checks, wired once booted.
let republish: (() => Promise<void>) | undefined;
let pullNow: (() => void) | undefined;
function publishGallery(force = false) {
  if (!project || hostHidden || (!galleryVisible && !force)) return;
  const selected = project.stage.filter(item => item.isSelected);
  // Tool updates carry only a directory/selection summary. Never serialize all
  // stage geometry, bodies or attachment bytes just to refresh the sidebar.
  const values = { ...galleryObjects(project), ...Object.fromEntries(selected.map(item => [item.uuid, { text: 'text' in item ? item.text : '' }])) };
  const snapshot = gallerySnapshot(values, selected.map(item => item.uuid), readOnly);
  const key = JSON.stringify(snapshot);
  if (force || key !== lastGallery) { lastGallery = key; send('gallery-state', snapshot); }
}
async function galleryCommand(command: GalleryCommand) {
  if (!project || readOnly) throw new Error('当前画布为只读');
  if (galleryBusy) throw new Error('图库正在保存，请稍候');
  galleryBusy = true;
  try {
    const restoredIds: string[] = command.action === 'take'
      ? galleryObjects(project)['@gallery:item:' + command.itemId]?.objects?.['@order']?.value ?? [] : [];
    if (collaboration) await collaboration.editGallery(command);
    else {
      project.historyManager.recordStep();
      const before = captureStage(project), next = projectNodeEdit(project, before, changeGallery(before, command));
      applyObjects(project, before, next);
      project.historyManager.recordStep();
      do { await save(); } while (fingerprint() !== lastSaved);
    }
    if (command.action === 'take') {
      const ids = new Set(restoredIds);
      for (const item of project.stage) item.isSelected = ids.has(item.uuid);
      // Taking a subgraph changes document contents, not the user's viewport.
      // Keep its zoom and location; explicit camera commands still fit selection.
      project.renderer.tick();
    }
    publishGallery(true);
  } finally { galleryBusy = false; }
}
function sendCanvasMode() {
  send('canvas-mode', { mode: Settings.mouseLeftMode, readOnly, color: Settings.autoFillPenStrokeColor });
}

let collaboration: ObjectCollaboration | undefined;
type HostTheme = { background: string; panel: string; text: string; border: string; accent: string; dark: boolean };
let hostTheme: HostTheme = { background: '#fff', panel: '#f5f7fa', text: '#303133', border: '#e4e7ed', accent: '#409eff', dark: false };
let themeReady = false;
let themeQueue = Promise.resolve();
function applyHostTheme() {
  themeQueue = themeQueue.then(async () => {
    const theme = hostTheme;
    const id = theme.dark ? 'dark' : 'light';
    await Themes.applyThemeById(id);
    const root = document.documentElement;
    for (const [key, value] of Object.entries({ background: theme.background, foreground: theme.text,
      card: theme.panel, 'card-foreground': theme.text, popover: theme.panel, 'popover-foreground': theme.text,
      muted: theme.panel, accent: theme.panel, 'accent-foreground': theme.text,
      border: theme.border, input: theme.border, ring: theme.accent, brand: theme.accent })) root.style.setProperty(`--${key}`, value);
    root.classList.toggle('dark', theme.dark);
    if (themeReady) {
      const style = await StageStyle.styleFromTheme(id);
      style.Background = Color.fromCss(theme.background);
      style.StageObjectBorder = Color.fromCss(theme.text);
      style.NodeDetailsText = Color.fromCss(theme.text);
      style.GridNormal = Color.fromCss(theme.border);
      style.GridHeavy = Color.fromCss(theme.border);
      style.DetailsDebugText = Color.fromCss(theme.text);
      style.CollideBoxSelected = Color.fromCss(theme.accent);
      project.stageStyleManager.currentStyle = style;
    }
  }).catch(report);
  return themeQueue;
}
// Adapt file and workspace commands at the boundary, keeping database ownership in Vue.
const hostCommand = (command: string) => send('host-command', { command });
const menuActions = {
  copy: () => graphClipboard?.copy(),
  cut: () => graphClipboard?.copy(true),
  paste: () => graphClipboard?.paste(),
  pasteWithOriginLocation: () => graphClipboard?.paste(true),
  resetAllKeyBinds: resetBrowserKeybinds,
  openAttachmentsWindow: () => openBrowserPanel(project, 'attachments'),
  openAITools: () => openBrowserPanel(project, 'ai-tools'),
  newDraft: () => hostCommand('new'),
  recentFilesEntries: () => hostCommand('files'),
  clickAppMenuRecentFileButton: () => hostCommand('files'),
  importImages: () => importCanvasFiles(project, 'image'),
  importSvg: () => importCanvasFiles(project, 'svg'),
  importTextFile: () => importCanvasFiles(project, 'text'),
  exportSvgAll: () => exportCanvasFile(project, false, 'svg'),
  exportSvgSelected: () => exportCanvasFile(project, true, 'svg'),
  exportPngLegacy: () => exportCanvasFile(project, false, 'png'),
  exportPngSelected: () => exportCanvasFile(project, true, 'png'),
  exportCurrentFilePrgDeepLink: async () => { await navigator.clipboard.writeText(parent.location.href); toast.success('已复制当前文件链接'); },
  downloadTutorialMain: () => downloadTutorial('tutorial-main-3.2.prg'),
  downloadTutorialShortcutKeys: () => downloadTutorial('tutorial-shortcut-keys-3.2.prg'),
  downloadTutorialLogicNodes: () => downloadTutorial('tutorial-logic-nodes-2.9.prg'),
  newPrgAtCurrentDir: () => hostCommand('new'),
  openFile: () => hostCommand('import'),
  openCurrentProjectFileFolder: () => hostCommand('files'),
  saveFile: () => hostCommand('save'),
  saveAs: () => hostCommand('copy'),
  manualBackup: () => hostCommand('download'),
  clickAppMenuSettingsButton: () => openBrowserSettings(project),
  openAppearanceSettings: () => hostCommand('settings'),
  nodeDetails: () => hostCommand('details'),
  toggleFullscreen: () => hostCommand('fullscreen'),
  openAboutWindow: () => { window.open('/plugins/project-graph/LICENSE.txt', '_blank', 'noopener,noreferrer'); },
  sourceCode: () => { window.open('/plugins/project-graph/source.zip', '_blank', 'noopener,noreferrer'); },
  downloadCanvas: async () => {
    const canvas = [...document.querySelectorAll('canvas')].sort((a, b) => b.width * b.height - a.width * a.height)[0];
    if (!canvas) return;
    project.renderer.tick();
    const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(value => value ? resolve(value) : reject(new Error('画布导出失败')), 'image/png'));
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `${project.title.replace(/\.prg$/i, '')}.png`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  },
};
async function resetBrowserKeybinds(): Promise<void> {
  if (!await Dialog.confirm('重置快捷键', '将所有快捷键恢复为默认值？', { destructive: true })) return;
  await KeyBindsUI.resetAllKeyBinds();
  // Upstream resets command implementations too; retain browser file handlers.
  installBrowserCommands(menuActions);
  configureReadOnly(readOnly);
  toast.success('快捷键已重置');
}
async function downloadTutorial(name: string) {
  const response = await fetch(AssetsRepository.getGuideFileUrl(`tutorials/${name}`));
  if (!response.ok) throw new Error(`教程下载失败：${response.status}`);
  downloadBlob(await response.blob(), name);
}
let initialBytes: Uint8Array | null = null;
let lastSaved = '';
let saving: Promise<void> | null = null;
let failure = false;
let reconciliationError: Error | undefined;
let remoteSync: ReturnType<typeof createRemoteSync> | undefined;
function fingerprint() {
  return JSON.stringify(captureNodes(project)) + JSON.stringify([galleryGeneration(project), project.tags, project.references, project.readme, [...project.attachments].map(([id, blob]) => [id, blob.size])]);
}
/** Native node/body editors hold uncommitted text in the DOM until they commit. */
function textEditing() {
  const active = document.activeElement as HTMLElement | null;
  return !!active && (active.isContentEditable || ['INPUT', 'TEXTAREA'].includes(active.tagName));
}
function report(error: unknown) { const message = String(error); toast.error(message); send('error', { message }); }

/** Public FileSystemProvider contract only; the host owns storage and conflict detection. */
class HostFiles {
  async exists() { return initialBytes !== null; }
  async read() { if (!initialBytes) throw new Error('文档不存在'); return initialBytes; }
  async write(_uri: URI, bytes: Uint8Array) {
    // The host storage deliberately has no write timeout: the server may still
    // commit, so a local deadline would turn an unknown/late success into a
    // failure and let a retry overlap it. Wait for the host's answer.
    const result = await request('write', { bytes }, null);
    if (result?.mergedBytes) {
      try {
        const [submitted, saved] = await Promise.all([readSaveObjects(bytes), readSaveObjects(new Uint8Array(result.mergedBytes))]);
        await adoptArchiveExtras(project, new Uint8Array(result.mergedBytes));
        const current = await capture(project);
        // Graph-aware: a node added while this save was in flight and a remote
        // node merged by the server are both appended to @order; keep both.
        const next = mergeRemote(submitted, current, saved);
        applyObjects(project, current, next);
        // Whole-snapshot undo must not erase imported changes from another tab.
        project.historyManager.clearHistory();
        send('merge-adopted');
      } catch (error) {
        reconciliationError = error instanceof Error ? error : new Error(String(error));
        throw reconciliationError;
      }
    }
  }
  async readDir() { return []; }
  async remove() { throw new Error('请在宿主中删除文档'); }
  async mkdir() { throw new Error('嵌入文档不支持目录操作'); }
  async rename() { throw new Error('请在宿主中重命名文档'); }
}

async function save() {
  if (collaboration) return collaboration.flush();
  if (!project || readOnly) return;
  if (reconciliationError) throw reconciliationError;
  if (saving) return saving;
  saving = (async () => {
    // A save never overlaps a remote pull: both use the host's revision/base.
    await remoteSync?.running;
    const before = fingerprint();
    if (before === lastSaved) return;
    send('status', { state: 'saving' });
    const bytes = await project.getFileContent({ includeThumbnail: false });
    await project.fs.write(project.uri, bytes);
    // Edits during compression/persistence must never be marked as saved by an older response.
    lastSaved = before;
    failure = false;
    const unchanged = fingerprint() === before;
    project.projectState = unchanged ? ProjectState.Saved : ProjectState.Unsaved;
    send('status', { state: unchanged ? 'saved' : 'unsaved' });
  })().then(() => { saveRetries = 0; }, error => {
    // A backend restart answers 502/503/504 for a few seconds: retry with backoff (about two
    // minutes in all) without alarming anyone; only a final or persistent failure is reported.
    const delay = TRANSIENT_SAVE_ERROR.test(String(error)) && saveRetries < 8 ? Math.min(1000 * 2 ** saveRetries, 30000) : undefined;
    failure = true;
    if (delay === undefined) { saveRetries = 0; report(error); }
    else {
      saveRetries++; send('status', { state: 'retrying' });
      clearTimeout(saveRetryTimer);
      saveRetryTimer = setTimeout(() => { if (failure) void save().catch(() => {}); }, delay);
    }
    throw error;
  }).finally(() => { saving = null; });
  return saving;
}
const TRANSIENT_SAVE_ERROR = /暂时不可用（50[234]）|网络连接中断|网络连接失败/;
let saveRetries = 0, saveRetryTimer: ReturnType<typeof setTimeout> | undefined;

window.addEventListener('message', async event => {
  const message = event.data;
  if (event.source !== parent || event.origin !== location.origin || message?.channel !== channel || message.version !== 1 || message.session !== session) return;
  if (message.type === 'response') {
    hostRequests.settle(message.id, message.payload, message.error);
    return;
  }
  try {
    if (message.type === 'gallery-item-drag') galleryDrop?.announce(message.payload);
    if (message.type === 'gallery-visible') { galleryVisible = !!message.payload.active; publishGallery(true); }
    if (message.type === 'gallery-command') {
      try { await galleryCommand(message.payload); send('gallery-result', {}, message.id); }
      catch (error) { send('gallery-result', { error: String(error) }, message.id); publishGallery(true); }
    }
    if (message.type === 'theme') { hostTheme = message.payload; await applyHostTheme(); }
    if (message.type === 'flush') {
      (project.camera as PersistentCamera).saveView();
      try {
        if (!project) throw new Error('编辑器尚未就绪');
        if (collaboration) await collaboration.flush();
        // Same dirty predicate as beforeunload: a clean canvas acknowledges at
        // once, never waiting on a background remote pull; an in-flight save is awaited.
        else if (!readOnly && (saving || fingerprint() !== lastSaved)) do { await save(); } while (fingerprint() !== lastSaved);
        send('flushed', { id: message.id });
      } catch (error) { send('flushed', { id: message.id, error: String(error) }); }
    }
    if (message.type === 'aux-focus' && project) TabWorkspace.focus(message.payload.id || project.id);
    if (message.type === 'aux-close' && project && message.payload.id !== project.id) await TabWorkspace.close(message.payload.id);
    if (message.type === 'menu-request' && project) send('menu-model', await browserMenuModel(project, menuActions));
    if (message.type === 'menu-execute' && project) await executeBrowserCommand(message.payload.id, project, menuActions);
    if (message.type === 'shared-toolbar') { document.documentElement.classList.toggle('codeyun-shared-toolbar', !!message.payload.active); configureSharedKeyboardHints(!!message.payload.active); project?.controller.resetCountdownTimer(); project?.renderer.tick(); }
    if (message.type === 'view-reset' && project) (project.camera as PersistentCamera).resetView();
    if (message.type === 'canvas-mode-request') sendCanvasMode();
    if (message.type === 'canvas-mode-set' && !readOnly) {
      if (['selectAndMove', 'draw', 'connectAndCut'].includes(message.payload.mode)) Settings.mouseLeftMode = message.payload.mode;
      touchInteraction?.setMode(message.payload.mode);
      if (Array.isArray(message.payload.color) && message.payload.color.length === 4 && message.payload.color.every((v: unknown) => typeof v === 'number' && Number.isFinite(v))) Settings.autoFillPenStrokeColor = message.payload.color;
      sendCanvasMode();
    }
    if (message.type === 'save') await save();
    if (message.type === 'remote-check') pullNow?.();
    if (message.type === 'host-visible' && project) {
      const visible = !!message.payload?.active;
      if (visible === !hostHidden) return;
      hostHidden = !visible;
      if (hostHidden) { (project.camera as PersistentCamera).saveView(); project.pause(); return; }
      project.loop(); project.controller.resetCountdownTimer(); project.renderer.tick();
      await republish?.(); pullNow?.();
    }
    if (message.type === 'details-visible') configureDetails(Boolean(message.payload.active));
    if (message.type === 'details-change' && project && !readOnly) {
      const edit = () => updateNodeDetails(project, message.payload.id, message.payload.value);
      if (collaboration) await collaboration.editDetails(message.payload.id, edit); else edit();
    }
    if (message.type === 'details-reference' && project && !readOnly && !collaboration) setNodeReference(project, message.payload.id, message.payload.value);
    // Todo panel: select a node and bring it to the centre of the view.
    if (message.type === 'focus-node' && project) {
      const target: any = project.stage.find(item => item.uuid === message.payload?.id);
      const shape = target?.collisionBox?.shapes?.[0]?.getRectangle?.();
      if (target && shape) {
        for (const item of project.stage) item.isSelected = false;
        target.isSelected = true;
        (project.camera as PersistentCamera).focus(shape.center);
      }
    }
    if (message.type === 'export' && project) send('exported', { bytes: await project.getFileContent({ includeThumbnail: false }) });
  } catch (error) { if (message.type !== 'save') report(error); }
});

async function boot() {
  if (parent === window || !session) throw new Error('请从 CodeYun 绘图体验页打开编辑器');
  performance.mark('codeyun:boot');
  const result = await request('ready', { capabilities: ['prg', 'node-details', 'export'], upstream: '991be19' }, READY_TIMEOUT_MS);
  performance.mark('codeyun:ready-answered');
  readOnly = result.readOnly === true;
  document.documentElement.classList.toggle('codeyun-shared-toolbar', !!result.sharedToolbar);
  configureSharedKeyboardHints(!!result.sharedToolbar, value => send('keyboard-hints', value));
  Settings.watch('mouseLeftMode', sendCanvasMode);
  Settings.watch('autoFillPenStrokeColor', sendCanvasMode);
  sendCanvasMode();
  document.documentElement.classList.toggle('codeyun-readonly', readOnly);
  if (result.theme) hostTheme = result.theme;
  configureDetails(Boolean(result.detailsActive), payload => send('selection-details', payload));
  retainDetailsTarget(typeof result.detailsTarget === 'string' ? result.detailsTarget : null);
  initialBytes = result.bytes ? new Uint8Array(result.bytes) : null;
  await i18next.use(initReactI18next).init({ lng: 'zh_CN', defaultNS: '', resources: { zh_CN: (await import('@/locales/zh_CN.yml')).default } });
  Settings.autoSave = false;
  Settings.autoBackup = false;
  Settings.telemetry = false;
  // Idle canvases stop redrawing (PG's own setting): a 5000-node graph otherwise burns most of a
  // core repainting an unchanged frame. Input wakes it synchronously before PG handles the event
  // (see the capture listeners below). Enabled once (also for pages a brief v2 switched off);
  // afterwards the user's choice wins.
  if (!localStorage.getItem('codeyun.pg.idle-render-pause.v3')) {
    Settings.isPauseRenderWhenManipulateOvertime = true;
    localStorage.setItem('codeyun.pg.idle-render-pause.v3', '1');
  }
  // Move the canvas switches into the menu once; later toolbar choices persist.
  if (!localStorage.getItem('codeyun.pg.menu-quick-settings.v1')) {
    Settings.showQuickSettingsToolbar = false;
    localStorage.setItem('codeyun.pg.menu-quick-settings.v1', '1');
  }
  await Promise.all([ColorManager.init(), QuickSettingsManager.init()]);
  await applyHostTheme();
  EdgeCollisionBoxGetter.init();
  MouseLocation.init();
  await KeyBindsUI.registerAllUIKeyBinds();
  installBrowserCommands(menuActions);
  configureReadOnly(readOnly);
  KeyBindsUI.uiStartListen();
  for (const id of ['FindWindow', 'TagWindow', 'OutlineWindow', 'LogicNodePanel', 'ColorManagerPanel', 'GenerateNodeTree', 'GenerateNodeTreeByMarkdown', 'GenerateNodeGraph', 'GenerateNodeMermaid'] as const) setSubWindowOpenMode(id, 'docked');
  const contextMenuTrigger = createRef<HTMLDivElement>();
  const editorRoot = createRoot(document.getElementById('root')!);
  const renderEditor = () => editorRoot.render(
    <Provider store={store}>
      <Toaster richColors />
      <div className="fixed inset-0 bg-background text-foreground" onContextMenu={event => event.preventDefault()}>

          <div className="codeyun-docked absolute inset-0">
            <DockedArea onTabClick={tab => TabWorkspace.focus(tab.id)} onTabClose={tab => { if (tab !== project) void TabWorkspace.close(tab.id); }} isClassroomMode={false} />
          </div>

        <FloatingTabs onTabClose={tab => TabWorkspace.close(tab.id)} />
      </div>
      <ContextMenu><ContextMenuTrigger><div ref={contextMenuTrigger} /></ContextMenuTrigger>
        {!readOnly && <MyContextMenuContent />}
      </ContextMenu>
      <RenderOverlays />
    </Provider>,
  );
  renderEditor();
  class EmbeddedProject extends Project {
    get title() { return result.title || '绘图文档'; }
    async save() { await save(); }
    override async getFileContent(options: { includeThumbnail?: boolean } = {}) {
      const captured = captureNodes(this);
      const extension = galleryObjects(this);
      // Node extras (todo) are not upstream fields: inject them into stage.msgpack.
      return writeGallery(this, await writeNodeExtras(await super.getFileContent(options), captured), extension);
    }
  }
  project = new EmbeddedProject(URI.parse('codeyun:/document.prg'));
  // As in upstream App, the controller owns right click versus drag-to-cut.
  // A DOM trigger around the canvas opens on right-down and steals the drag.
  project.on('contextmenu', ({ x, y }) => {
    contextMenuTrigger.current?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: x, clientY: y }));
    // Upstream App refreshes tabs here to recompute selection-sensitive items.
    // Keep the same menu instance and configuration, refreshing only its render.
    renderEditor();
  });
  await readGallery(project, initialBytes);
  project.closable = false;
  loadAllServicesBeforeInit(project);
  project.disposeService('entityRenderer');
  project.loadService(BodyPreviewRenderer);
  project.disposeService('camera');
  project.loadService(PersistentCamera);
  if (typeof result.viewStateKey === 'string') (project.camera as PersistentCamera).configure(result.viewStateKey);
  const lazy = result.lazy === true && !initialBytes && !!result.collaboration;
  if (lazy) (project.camera as PersistentCamera).defer();
  project.disposeService('controllerUtils');
  project.loadService(FollowingControllerUtils);
  project.stageStyleManager.currentStyle = await StageStyle.styleFromTheme(hostTheme.dark ? 'dark' : 'light');
  project.disposeService('autoSaveBackup');
  project.registerFileSystemProvider('codeyun', HostFiles);
  performance.mark('codeyun:project-init');
  await project.init();
  performance.mark('codeyun:project-ready');
  const completedNodeTimes = initializeNodeTimeline(project, archivedStage(project), result.createdAt);
  if (initialBytes && project.projectState !== ProjectState.Saved) throw new Error('文档打开未完成，原文档保持不变');
  loadAllServicesAfterInit(project);
  project.disposeService('historyManager'); project.loadService(GalleryHistory);
  if (result.collaboration) {
    let initialCredentials = result.collaboration;
    collaboration = new ObjectCollaboration(project, readOnly, async () => {
      if (initialCredentials) { const value = initialCredentials; initialCredentials = null; return value; }
      return request('collaboration-credentials');
    }, `${result.viewStateKey ?? 'codeyun.pg'}:draft`, send);
    configureDetailsAccess(id => collaboration!.detailsAccess(id));
    window.addEventListener('pagehide', () => collaboration?.dispose(), { once: true });
    // Lazy open: stay on the loading surface until content exists (status/presented and ?node=
    // focus come after this). No snapshot in time: apply the full PRG; the session keeps reconnecting.
    if (lazy) {
      await lazyOpen(collaboration.firstSnapshot, LAZY_SNAPSHOT_MS, async () => {
        const full = await request('full-content', undefined, READY_TIMEOUT_MS);
        if (!full?.bytes) throw new Error('文档读取失败，请重新打开');
        const bytes = new Uint8Array(full.bytes);
        applyObjects(project, await capture(project), await readSaveObjects(bytes));
        await adoptArchiveExtras(project, bytes);
      });
      (project.camera as PersistentCamera).release();
    }
  }
  graphClipboard = new GraphClipboardController(project, request, {
    active: () => store.get(activeTabAtom) === project,
    readOnly: () => readOnly,
    edit: async change => {
      if (collaboration) await collaboration.editProjection(change);
      else {
        const before = captureStage(project), next = projectNodeEdit(project, before, change(before));
        project.historyManager.recordStep(); applyObjects(project, before, next); project.historyManager.recordStep();
        do { await save(); } while (fingerprint() !== lastSaved);
      }
    },
  });
  graphClipboard.install();
  window.addEventListener('pagehide', () => graphClipboard?.dispose(), { once: true });
  themeReady = true;
  await applyHostTheme();
  project.loadService(SelectionDetailsService);
  const galleryDrag = installGalleryCanvasDrag(project, {
    enabled: () => !readOnly && !galleryBusy && store.get(activeTabAtom) === project,
    begin: () => publishGallery(true),
    publish: value => send('gallery-drag', value) });
  const galleryTick = setInterval(() => publishGallery(), 200);
  window.addEventListener('pagehide', () => { clearInterval(galleryTick); galleryDrag.dispose(); galleryDrop?.dispose(); }, { once: true });
  galleryDrop = installGalleryCanvasDrop(project, {
    enabled: () => !readOnly && !galleryBusy && store.get(activeTabAtom) === project,
    publish: value => send('gallery-drop', value),
  });
  const blockGalleryGesture = (event: Event) => { if (galleryBusy) { event.preventDefault(); event.stopImmediatePropagation(); } };
  document.addEventListener('pointerdown', blockGalleryGesture, true);
  document.addEventListener('keydown', blockGalleryGesture, true);
  TabWorkspace.open(project);
  const publishTabs = () => {
    const tabs = store.get(tabsAtom).filter(tab => tab !== project && !tab.closing && tab.layout === 'docked');
    const active = store.get(activeTabAtom);
    send('aux-tabs', { tabs: tabs.map(tab => ({ id: tab.id, title: tab.title })), active: active && tabs.includes(active) ? active.id : '' });
  };
  const stopTabs = store.sub(tabsAtom, publishTabs), stopActive = store.sub(activeTabAtom, publishTabs);
  window.addEventListener('pagehide', () => { stopTabs(); stopActive(); }, { once: true });
  // Parent-window blur does not reliably identify switches between sibling iframes.
  const publishFocus = () => send('canvas-focus');
  window.addEventListener('focus', publishFocus);
  document.addEventListener('pointerdown', publishFocus, true);
  document.addEventListener('keydown', publishFocus, true);
  window.addEventListener('pagehide', () => {
    window.removeEventListener('focus', publishFocus);
    document.removeEventListener('pointerdown', publishFocus, true);
    document.removeEventListener('keydown', publishFocus, true);
  }, { once: true });
  const disposeKeyboard = installKeyboardLifecycle(project);
  window.addEventListener('pagehide', disposeKeyboard, { once: true });
  touchInteraction = installTouchInteraction(project, {
    readOnly: () => readOnly,
    changed: () => { publishGallery(true); },
    edit: async (ids, edit) => { if (collaboration) await collaboration.editObjects(ids, edit); else edit(); },
    remove: async ids => {
      const edit = () => {
        if (readOnly || Settings.viewerMode) return;
        // Native deletion retains locked sections/background protection. Pin the
        // tapped selection across lease waits and clear its auto-selected parent.
        const selected = new Set(ids);
        for (const item of project.stage) item.isSelected = selected.has(item.uuid);
        project.stageManager.deleteSelectedStageObjects();
        project.stageManager.clearSelectAll();
      };
      if (collaboration) await collaboration.editObjects(ids, edit);
      else (project.historyManager as GalleryHistory).edit(edit);
    },
    undo: async () => { if (collaboration) await collaboration.undo(); else project.historyManager.undo(); },
    error: report,
  });
  window.addEventListener('pagehide', () => touchInteraction?.dispose(), { once: true });
  project.loop();
  window.addEventListener('pagehide', () => (project.camera as PersistentCamera).saveView());
  window.addEventListener('beforeunload', () => (project.camera as PersistentCamera).saveView());
  // A new empty file is still a file: persist it before the host changes folders.
  lastSaved = readOnly || (initialBytes && !project.wasUpgraded && !completedNodeTimes) ? fingerprint() : '';
  project.projectState = ProjectState.Saved;
  project.on('state-change', () => { if (project.projectState === ProjectState.Unsaved) send('status', { state: 'unsaved' }); });
  const markDirty = () => {
    if (collaboration) { collaboration.markDirty(); return; }
    if (readOnly) return;
    if (fingerprint() !== lastSaved) { project.projectState = ProjectState.Unsaved; send('status', { state: 'unsaved' }); }
  };
  project.on('stage-commit', markDirty);
  // Resting on a node for 300ms lets the host prefetch its linked document before a click.
  let hoverTimer: ReturnType<typeof setTimeout> | undefined, hovered: unknown;
  project.canvas.element.addEventListener('pointermove', event => {
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => {
      const point = project.renderer.transformView2World(project.canvas.clientToView(event.clientX, event.clientY));
      const target: any = project.controllerUtils.getClickedStageObject(point);
      if (!target || target === hovered || !Array.isArray(target.details)) return;
      hovered = target; send('details-hover', { details: target.details });
    }, 300);
  });
  document.addEventListener('input', () => queueMicrotask(markDirty));
  document.addEventListener('pointerup', () => queueMicrotask(markDirty));
  // Keyboard commands (delete, nudge, undo-free shortcuts), clipboard and drops may not pass
  // through recordStep; they still report an edit so autosave never needs to poll.
  for (const type of ['keyup', 'paste', 'cut', 'drop']) document.addEventListener(type, () => queueMicrotask(markDirty));
  // A browser integration boundary: observe the public document fingerprint, including details.
  // This also catches upstream undo/redo and edits which don't emit a distinct dirty event.
  // The fingerprint serializes every node, so it is skipped while nothing touched the canvas
  // (input and applied edits reset PG's manipulation timer); a 10 s sweep catches anything else.
  // Hover and hit-testing state is refreshed by rendering: wake the paused renderer on any pointer,
  // wheel or key input before PG handles it, or the first press after an idle pause misses its node.
  for (const type of ['pointermove', 'pointerdown', 'wheel', 'keydown', 'touchstart', 'touchmove'])
    window.addEventListener(type, () => {
      if (!project.controller.isManipulateOverTime()) return;
      project.controller.resetCountdownTimer(); project.renderer.tick();
    }, { capture: true, passive: true });
  // Idle-paused canvases still repaint one frame every 2 s, so anything that changes without
  // canvas input (late image decode, a missed wake-up) shows up; one frame costs far less than 60 fps.
  setInterval(() => {
    if (!hostHidden && document.visibilityState === 'visible' && Settings.isPauseRenderWhenManipulateOvertime && project.controller.isManipulateOverTime())
      (project.renderer as unknown as { tick_(): void }).tick_();
  }, 2000);
  let checkedTouch = -1, sweep = 0;
  setInterval(() => {
    if (collaboration || readOnly || failure) return;
    const touched = (project.controller as unknown as { lastManipulateTime: number }).lastManipulateTime;
    if (touched === checkedTouch && !textEditing() && ++sweep < 10) return;
    checkedTouch = touched; sweep = 0;
    if (fingerprint() !== lastSaved) void save().catch(() => {});
  }, 1000);
  // Ordinary mode: pull other devices' saves while visible (hosts without `sync` keep save-time merge only).
  if (!collaboration && result.sync === true) {
    remoteSync = createRemoteSync({
      request: (type, payload) => request(type, payload, READY_TIMEOUT_MS),
      read: readSaveObjects,
      local: () => capture(project),
      version: fingerprint,
      dirty: () => !readOnly && fingerprint() !== lastSaved,
      busy: textEditing,
      apply: (current, next, clean) => {
        applyObjects(project, current, next);
        // Tradeoff: whole-snapshot undo would otherwise revert the remote edit,
        // so local undo history ends at an applied remote change.
        if (JSON.stringify(current) !== JSON.stringify(next)) project.historyManager.clearHistory();
        if (clean || readOnly) { lastSaved = fingerprint(); project.projectState = ProjectState.Saved; send('status', { state: 'saved' }); }
        publishGallery(true);
      },
      afterApply: bytes => adoptArchiveExtras(project, bytes),
      report,
      reopen: message => { toast.error(message); send('error', { message }); },
    });
    const pull = () => { if (!hostHidden && document.visibilityState === 'visible' && !saving && !galleryBusy && !reconciliationError && !textEditing()) void remoteSync!.pull(); };
    const pullTick = setInterval(pull, 4000);
    pullNow = pull;
    window.addEventListener('focus', pull);
    window.addEventListener('online', pull);
    document.addEventListener('visibilitychange', pull);
    window.addEventListener('pagehide', () => {
      remoteSync?.stop(); clearInterval(pullTick);
      window.removeEventListener('focus', pull); window.removeEventListener('online', pull); document.removeEventListener('visibilitychange', pull);
    }, { once: true });
  }
  window.addEventListener('beforeunload', event => { if (collaboration ? collaboration.hasUnsaved : !readOnly && (fingerprint() !== lastSaved || saving)) { event.preventDefault(); event.returnValue = ''; } });
  window.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); event.stopImmediatePropagation(); void save().catch(() => {}); }
    if ((event.ctrlKey || event.metaKey) && ['n', 'o'].includes(event.key.toLowerCase())) {
      event.preventDefault(); event.stopImmediatePropagation(); hostCommand(event.key.toLowerCase() === 'n' ? 'new' : 'import');
    }
  }, true);
  send('status', { state: initialBytes ? 'saved' : 'unsaved' });
  // The bridge being ready does not mean the new iframe has a themed canvas yet.
  // Keep the host's themed surface visible until layout and a rendered frame exist.
  while (!project.renderer.w || !project.renderer.h) await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
  // A slow boot may already count as idle (render pause): the first frames and the opening
  // camera restore (upstream ticks 3-10) must draw, or the canvas shows a stale view.
  await applyHostTheme();
  project.controller.resetCountdownTimer();
  project.renderer.tick();
  await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
  performance.mark('codeyun:presented');
  send('presented');
  // Node details' markdown stack (search, copy, export, on-canvas body text) follows the first frame.
  const loadDetails = () => void loadDetailsMarkdown().catch(() => {});
  'requestIdleCallback' in window ? requestIdleCallback(loadDetails, { timeout: 3000 }) : setTimeout(loadDetails, 1000);
  publishGallery(true);
  // Menus are not needed for the first frame; build them after the canvas shows.
  send('menu-model', await browserMenuModel(project, menuActions));
  // A cached open is verified by the host; adopt a newer server copy as soon as one is known.
  pullNow?.();
  republish = async () => {
    sendCanvasMode(); publishTabs(); publishGallery(true);
    configureDetails(detailsEnabled());
    send('menu-model', await browserMenuModel(project, menuActions));
  };

}
boot().catch(error => {
  document.getElementById('root')!.textContent = `编辑器启动失败：${String(error)}`;
  send('error', { message: String(error) });
});
