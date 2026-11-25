<template>
  <BookReaderSurface class="pdf-resource-page library-reader-theme-dialog" :class="libraryReaderThemeClass" v-loading="loading">
    <template #header>
    <header class="pdf-toolbar reader-window-heading" v-context-menu="openContextMenu">
      <div class="pdf-toolbar-left">
        <div class="pdf-title" :title="documentDetail?.title || ''">
          {{ documentDetail?.title || errorText || 'PDF' }}
        </div>
      </div>


    </header>
    </template>

    <ReaderLayout @context-menu="openContextMenu" :dock="dock">
      <template #toc>
        <section v-if="documentDetail" class="reader-navigation-panel">
          <PdfOutlinePanel
            :entries="outlineEntries"
            :outline-level="outlineLevel"
            :split-level="chapterOutline.level"
            @update:outline-level="setOutlineLevel"
            :current-page="currentPage"
            :page-count="pageCount || documentDetail?.metadata.page_count || 1"
            :can-edit="canEditOutline && !outlineErrorText"
            :busy="outlineLoading || outlineSaving"
            :error="outlineErrorText"
            :save="changeOutline"
            @select-section="navigatePdfOutline"
            @reload="loadPdfOutline"
            @search-section="openSectionSearch"
          />
        </section>
      </template>
      <template #search>
        <PdfBookSearch v-if="documentDetail" :key="documentDetail.id" :pdf-id="documentDetail.id" :scope="bookSearchScope"
          :outline="readingView === 'structured' ? outlineEntries : undefined"
          @clear-scope="bookSearchScope = null" @navigate="navigateSearchResult"
          @select-entry="navigateSearchEntry" />
      </template>
      <template #ocr="{ active }">
        <PdfBookOcrControl v-if="documentDetail" :pdf-id="documentDetail.id" :revision="documentDetail.content_hash || ''"
          :active="active && (workspaceTab?.active.value ?? true)" :can-control="canManageAccess" />
      </template>
      <template #info>
          <div v-if="documentDetail" class="info-panel">
            <div class="meta-row">
              <span class="meta-label">权限</span>
              <span class="meta-value">{{ accessRoleLabel }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-label">页数</span>
              <span class="meta-value">{{ pageCount || '--' }}</span>
            </div>
            <div class="meta-row" title="按 OCR 汉字、字母、数字统计，含页眉及注释，不含空白和标点">
              <span class="meta-label">估算字数</span>
              <span class="meta-value">{{ textStats ? `${formatCharacterCount(textStats.characters)} 字${textStats.recognized_pages < pageCount ? '（已识别部分）' : ''}` : textStatsError || '统计中…' }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-label">当前页</span>
              <span class="meta-value">{{ renderedPage || currentPage }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-label">缩放</span>
              <span class="meta-value">{{ zoomLabel }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-label">格式</span>
              <span class="meta-value">{{ documentDetail.mime_type || 'application/pdf' }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-label">大小</span>
              <span class="meta-value">{{ formatBytes(documentDetail.size_bytes) }}</span>
            </div>
          </div>
      </template>
      <template #default>
      <section
        class="pdf-stage"
        tabindex="0"
        @wheel="handleStageWheel"
        v-context-menu="openContextMenu"
      >
        <PdfReaderToolbarHost :state="toolbarState" :actions="toolbarActions" />
        <PdfPageFind :surface="searchSurface" :enabled="readingView !== 'ocr'" :active="workspaceTab?.active.value ?? true"
          :continuous="readingView === 'structured'" :request="pageFindRequest" />
        <PdfSectionReader v-if="documentDetail && readingView !== 'pdf' && knownPageCount" ref="textReader"
          :key="`${readingView}:${textReload}`" :continuous="readingView === 'structured'" :entries="outlineEntries"
          :outline-ids="chapterOutline.items.map(item => item.id)" :scope-id="chapterOutline.scopeId"
          :total="knownPageCount" :pdf-id="documentDetail.id" :page="currentPage" :active="workspaceTab?.active.value ?? true"
          :revision="documentDetail.content_hash || ''" @source="openOriginalPage" @location="handleTextLocation"
          @text-ready="searchSurface = $event ? {root: $event} : null" />
        <div v-if="readingView === 'pdf' && (errorText || (readerErrorText && !previewAvailable))" class="reader-empty">
          <el-empty :description="readerErrorText || errorText" />
          <el-button
            v-if="readerErrorText && documentDetail"
            type="primary"
            plain
            :loading="contentLoading"
            @click="reloadContentUrl"
          >重新加载</el-button>
        </div>
        <PdfContinuousReader v-else-if="readingView === 'pdf' && !immersive && documentDetail && (pdfDocument || previewAvailable)" ref="continuousReader"
          :document="pdfDocument" :pdf-id="documentDetail.id" :revision="documentDetail.content_hash || ''"
          :page-size="pdfPageSize"
          :start="1" :end="knownPageCount" :page="currentPage" :zoom="zoom" :crop-enabled="cropEnabled"
          @page="handleContinuousPage" @text-ready="searchSurface = $event ? { root: $event } : null" @scale="renderedZoomPercent = $event" @load-error="handlePdfPageError" />
        <PdfFacingPages v-else-if="readingView === 'pdf' && immersive && pageColumns === 2 && (pdfDocument || previewAvailable) && documentDetail"
          :document="pdfDocument" :pdf-id="documentDetail.id" :revision="documentDetail.content_hash || ''"
          :page="currentPage" :total="knownPageCount" :crop-enabled="cropEnabled" :can-preview="previewAvailable"
          @text-ready="searchSurface = $event ? { root: $event } : null" @scale="renderedZoomPercent = $event" @load-error="handlePdfPageError" />
        <PdfSinglePage v-else-if="readingView === 'pdf' && (pdfDocument || previewAvailable) && documentDetail"
          :document="pdfDocument" :pdf-id="documentDetail.id" :revision="documentDetail.content_hash || ''"
          :page="currentPage" :crop-enabled="cropEnabled" :can-preview="previewAvailable" :prefer-ocr="!!pageFindRequest"
          @text-ready="searchSurface = $event ? { root: $event } : null" @scale="renderedZoomPercent = $event"
          @rendering="handleSingleRendering" @rendered="handleSingleRendered" @load-error="handleSinglePageError" />
        <div v-else-if="readingView === 'pdf' && contentLoading" class="reader-loading" role="status">PDF 加载中</div>
        <div v-if="readerErrorText && previewAvailable && readingView === 'pdf'" class="pdf-preview-warning" role="status">
          原文件加载失败，当前以页面预览阅读。<button :disabled="contentLoading" @click="reloadContentUrl">重新加载原文件</button>
        </div>
      </section>
      </template>
      <template #qa><ReaderQaPanel v-if="documentDetail" resource-type="pdf" :resource-id="String(documentDetail.id)" :book-title="documentDetail.title" :page="currentPage" @navigate="source => source.page && goToPage(source.page)" /></template>
      <template #notes="{ active }"><ReaderNotesPanel v-if="documentDetail" resource-type="pdf" :resource-id="String(documentDetail.id)" :book-title="documentDetail.title" :chapter-id="notesChapterId" :items="notesTree" :active="active" /></template>
      <template #outline>
        <section class="reader-navigation-panel">
          <ReaderTocTree v-if="chapterOutline.items.length" :items="chapterOutline.items" :active-id="readingView === 'ocr' ? ocrActiveId : chapterOutline.activeId" :storage-key="`codeyun.pdf.chapter-outline.${documentDetail?.id}`" @select="navigateChapterOutline" />
          <p v-else class="outline-empty">当前页暂无章节大纲</p>
        </section>
      </template>
    </ReaderLayout>

    <PdfShareDialogHost v-if="canManageAccess && documentDetail && sharingDocumentId === documentDetail.id"
      :key="documentDetail.id" :document-id="documentDetail.id" @close="sharingDocumentId = null" />
  </BookReaderSurface>
</template>

<script setup lang="ts">
import BookReaderSurface from '../library/BookReaderSurface.vue'
import { PdfReaderToolbarHost, PdfShareDialogHost } from './PdfReaderControlsHosts'
import { PDF_ZOOM_STEPS, type PdfReadingView, type PdfToolbarActions, type PdfToolbarState } from './PdfReaderToolbar'
import { useReaderDock as useDockLayout, readerTabContext } from '../library/readerWorkspaceContext'
import { inject } from 'vue'
const workspaceTab = inject(readerTabContext, null)
import { pdfDockTools } from '../library/readerDockTools'
import { useReaderContextMenu } from '../library/useReaderContextMenu'
import { ReaderTocTreeHost as ReaderTocTree } from '../library/vueReaderNavigationHosts'
import { libraryReaderThemeClass } from '@/features/reader/readerTheme'
import { useReaderTreeSplit } from '../library/useReaderTreeSplit'
import { pdfChapterOutline } from './pdfChapterOutline'
import { PdfContinuousReaderHost as PdfContinuousReader, PdfFacingPagesHost as PdfFacingPages,
  PdfSinglePageHost as PdfSinglePage } from './PdfViewportHosts'
import { createPdfContentRecovery } from './pdfContentRecovery'
import { useReaderPresentation } from '../library/readerPresentation'
import { spreadStart, turnSpread } from '../library/readerSpread'
import { pdfOutlineTarget } from './pdfOutlineTarget'
import ReaderLayout from '../library/ReaderDockLayoutHost.ts'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import {
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentLoadingTask,
} from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.mjs?url';

import PdfOutlinePanel from './PdfOutlinePanelHost';
import {formatCharacterCount} from './formatCharacterCount';
import PdfSectionReader from './PdfSectionReaderHost';
import type { PdfSectionReaderHandle } from './pdfSectionReaderController';
import PdfPageFind from './PdfPageFindHost';
import type { PageFindRequest } from './PdfPageFind';
import PdfBookSearch from './PdfBookSearchHost';
import type { SearchScope, SearchTarget } from './usePdfBookSearch';
import PdfBookOcrControl from './PdfBookOcrControlHost';
import { useUserStore } from '@/store/userStore';
import { readPdfBinary, writePdfBinary, deletePdfBinary } from './pdfBinaryCache';
import { cacheDownloadedPdf } from './pdfDownloadCache';
import { createPdfSegmentDocument, type PdfReaderDocument } from './pdfSegmentDocument';
import {
  getPdfOcrTextStats,
  fetchPdfOutline,
  renewPdfReaderLease,
  savePdfOutline,

  type PdfOutlineEntry,
  clearMyPdfPageNotes,
  fetchPdfContentUrl,
  fetchPdfReadingManifest,
  fetchPdfReadingSegments,
  fetchPdfDocument,
  fetchPdfPageNote,
  updatePdfPageNote,
  updatePdfUserState,
  type PdfDocumentDetail,
  type PdfPageNote,
  type PdfResourceRole,
  type PdfUserState,
} from '@/api/pdfDocuments';

// The public server previously served `.mjs` as `application/octet-stream` and
// cached that response as immutable. Keep a version on the module URL so
// browsers that saw the bad MIME response fetch the corrected worker again.
GlobalWorkerOptions.workerSrc = `${pdfWorkerUrl}?module-mime=1`;

const route = useRoute();
const router = useRouter();
const presentation = useReaderPresentation()
const immersive = computed(() => presentation?.active.value ?? false)
const pageColumns = computed(() => presentation?.columns.value ?? 1)

const props = defineProps<{ documentId?: number }>();
const PDFJS_WASM_URL = '/pdfjs/wasm/';
const VALID_SIDEBAR_TABS = ['outline', 'info', 'search', 'ocr'] as const;

type PdfSidebarTab = typeof VALID_SIDEBAR_TABS[number];

const documentDetail = ref<PdfDocumentDetail | null>(null);
const contentUrl = ref('');
const lastPdfLoadError = ref('');
const loading = ref(false);
const contentLoading = ref(false);
const pageRendering = ref(false);
const errorText = ref('');
const readerErrorText = ref('');
const currentPage = ref(1);
const renderedPage = ref(0);
const pageCount = ref(0);
const zoom = ref('page-width');
const renderedZoomPercent = ref(100);
const dock = useDockLayout('codeyun.reader.dock.pdf.v1', pdfDockTools);
const openContextMenu = useReaderContextMenu(() => ({
  crop: readingView.value === 'pdf' ? { enabled: cropEnabled.value, toggle: togglePageCrop } : undefined,
}));
const textStats = ref<{characters:number; recognized_pages:number} | null>(null);
const textStatsError = ref('');
let textStatsVersion = 0;
function initialReadingView(): PdfReadingView {
  if (Number(route.query.id) === props.documentId && route.query.reading === 'structured') return 'structured';
  try { const saved = localStorage.getItem(`codeyun.pdf.reading-view.${props.documentId}`); if (saved === 'structured' || saved === 'ocr') return saved; } catch { /* Session defaults. */ }
  return 'pdf';
}
const readingView = ref(initialReadingView());
const textReader = ref<PdfSectionReaderHandle>();
const textReload = ref(0);
watch(readingView, view => {
  searchSurface.value = null;
  pageFindRequest.value = null;
  try { localStorage.setItem(`codeyun.pdf.reading-view.${props.documentId}`, view); } catch { /* Session only. */ }
  if (Number(route.query.id) === props.documentId) void router.replace({ query: {
    ...route.query, reading: view === 'structured' ? 'structured' : undefined,
    entry: view === 'structured' ? route.query.entry : undefined,
  } });
  if (view === 'pdf' && documentDetail.value && !pdfDocument.value) void reloadContentUrl();
});
watch(() => [route.query.reading, route.query.id], ([view]) => { if (view === 'structured' && Number(route.query.id) === props.documentId) readingView.value = 'structured'; });
const ocrContextPage = ref(1);
const ocrActiveId = ref('');
watch(readingView, view => { if (view === 'ocr') { ocrContextPage.value = currentPage.value; ocrActiveId.value = ''; } }, {flush: 'sync'});
function handleTextLocation(id: string, page: number) {
  if (readingView.value === 'structured') {
    handleStructuredPage(page);
    return;
  }
  ocrActiveId.value = id;
  currentPage.value = page;
  scheduleReaderStateSave();
}
const searchSurface = shallowRef<{root: HTMLElement} | null>(null);
const bookSearchScope = ref<SearchScope | null>(null);
const pageFindRequest = ref<PageFindRequest | null>(null);
function openSectionSearch(id:string) {
  const entries = outlineEntries.value;
  const index = entries.findIndex(entry => entry.id === id);
  if (index < 0) return;
  const entry = entries[index];
  let boundary = index + 1;
  while (boundary < entries.length && entries[boundary].level > entry.level) boundary++;
  const start = entry.page || entries.slice(index + 1,boundary).find(item => item.page)?.page;
  if (!start) { ElMessage.info('该目录没有页码，暂不能确定搜索范围'); return; }
  const next = entries.slice(boundary).find(item => item.page != null && item.page >= start)?.page;
  bookSearchScope.value = {title:entry.title,start,end:next ? Math.max(start,next - 1) : pageInputMax.value};
  dock.open('search');
}
let searchNavigationVersion = 0;
async function navigateSearchResult(hit: SearchTarget) {
  const version = ++searchNavigationVersion;
  if (readingView.value === 'structured') {
    closeCompactTool('search');
    await goToPage(hit.page);
    if (version === searchNavigationVersion && readingView.value === 'structured') {
      pageFindRequest.value = { query: hit.query, occurrence: hit.occurrence, page: hit.page };
    }
    return;
  }
  readingView.value = 'pdf';
  await goToPage(hit.page);
  if (version === searchNavigationVersion) pageFindRequest.value = {query:hit.query,occurrence:hit.occurrence};
}
const { outlineLevel, setOutlineLevel } = useReaderTreeSplit(() => `pdf:${props.documentId}`);
const outlineEntries = ref<PdfOutlineEntry[]>([]);
const notesTree = computed(() => {
  const parents: PdfOutlineEntry[] = [];
  return outlineEntries.value.map(entry => {
    while(parents.length && parents[parents.length-1]!.level >= entry.level) parents.pop();
    const item={id:entry.id,title:entry.title,parentId:parents[parents.length-1]?.id};
    parents.push(entry); return item;
  });
});
function closeCompactTool(id: string) {
  // The compact overlay consumes this request without changing desktop docking.
  dock.toolRequest.value = { id, action: 'close' };
}
function navigateSearchEntry(id: string) {
  closeCompactTool('search');
  navigatePdfOutline(id);
}
const notesChapterId = computed(() => {
  const page=readingView.value === 'ocr' ? ocrContextPage.value : currentPage.value;
  const preceding=outlineEntries.value.filter(entry=>entry.page!=null && entry.page<=page);
  return preceding[preceding.length-1]?.id || '';
});
const continuousReader = ref<{ scrollToPage: (page: number) => void }>();
function navigatePdfOutline(id: string) {
  if (readingView.value === 'structured') closeCompactTool('toc');
  // A bookmark supplies a location, never a boundary for the original PDF.
  // Groups without their own page jump to their first located descendant.
  const page = pdfOutlineTarget(outlineEntries.value, id, knownPageCount.value);
  if (page !== null) void goToPage(page, outlineEntries.value.find(entry => entry.id === id)?.title);
}
function handleContinuousPage(page: number) {
  if (readingView.value !== 'pdf') return;
  if (page === currentPage.value) return;
  currentPage.value = page;
  renderedPage.value = page;
  scheduleReaderStateSave();
}
function handleStructuredPage(page: number) {
  if (readingView.value !== 'structured' || page === currentPage.value) return;
  currentPage.value = page;
  renderedPage.value = page;
  clearLegacyEntry(page);
  scheduleReaderStateSave();
}
const chapterOutline = computed(() => pdfChapterOutline(outlineEntries.value, readingView.value === 'ocr' ? ocrContextPage.value : currentPage.value, outlineLevel.value));
function navigateChapterOutline(id: string) {
  if (readingView.value === 'structured') closeCompactTool('outline');
  if (readingView.value === 'ocr') { void textReader.value?.scrollToSection(id); return; }
  const entry = outlineEntries.value.find(item => item.id === id);
  if (entry?.page) void goToPage(entry.page, entry.title);
}
const outlineRevision = ref('');
const outlineSaving = ref(false);
const canEditOutline = computed(() => ['editor', 'manager'].includes(documentDetail.value?.access.role || ''));
let documentLoadVersion = 0;
const outlineLoading = ref(false);
const outlineErrorText = ref('');
const pageNote = ref<PdfPageNote | null>(null);
const pageNoteContent = ref('');
const pageNoteLoading = ref(false);
const pageNoteSaving = ref(false);
const pageNoteErrorText = ref('');
const pageNoteLoadedPage = ref(0);
const sharingDocumentId = ref<number | null>(null);
const pdfDocument = shallowRef<PdfReaderDocument | null>(null);

let loadingTask: PDFDocumentLoadingTask | null = null;
let outlineLoadVersion = 0;
let pageNoteLoadVersion = 0;
let stateSaveTimer: number | null = null;
let pageNoteSaveTimer: number | null = null;
let pageNoteApplying = false;
let pendingPageNoteSave: { pdfId: number; pageNumber: number; contentHtml: string } | null = null;
let pendingWheelZoom: 'in' | 'out' | null = null;

const pdfId = computed(() => normalizePositiveInt(props.documentId));
const cropEnabled = ref(false);
watch(pdfId, id => {
  try { cropEnabled.value = localStorage.getItem(`codeyun.pdf.crop.${id}`) === 'true'; } catch { cropEnabled.value = false; }
}, { immediate: true });
function togglePageCrop() {
  cropEnabled.value = !cropEnabled.value;
  try { localStorage.setItem(`codeyun.pdf.crop.${pdfId.value}`, String(cropEnabled.value)); } catch { /* Session-only preference. */ }
}

const canManageAccess = computed(() => Boolean(documentDetail.value?.access.capabilities.can_manage_access));
const canUsePageNotes = computed(() => Boolean(documentDetail.value?.access.capabilities.can_update_page_notes));
const canEditPageNote = computed(() => canUsePageNotes.value && (pageNote.value?.can_edit ?? true));
const readerUser = useUserStore();
const contentRecovery = createPdfContentRecovery();
let contentRenewTimer: ReturnType<typeof setTimeout> | undefined;
let contentReload: { generation: number; promise: Promise<void> } | undefined;
const knownPageCount = computed(() => pageCount.value || documentDetail.value?.metadata.page_count || 0);
const pdfPageSize = computed(() => ({
  width: documentDetail.value?.metadata.page_width_points || 612,
  height: documentDetail.value?.metadata.page_height_points || 792,
}));
const legacyStructuredPage = computed(() => {
  const { entry, id } = route.query;
  if (readingView.value !== 'structured' || Number(id) !== props.documentId
    || typeof entry !== 'string' || !knownPageCount.value) return null;
  return pdfOutlineTarget(outlineEntries.value, entry, knownPageCount.value);
});
watch(legacyStructuredPage, page => {
  if (page !== null) void goToPage(page, outlineEntries.value.find(entry => entry.id === route.query.entry)?.title);
});
function clearLegacyEntry(page: number) {
  if (legacyStructuredPage.value !== null && legacyStructuredPage.value !== page) {
    void router.replace({ query: { ...route.query, entry: undefined } });
  }
}
const previewAvailable = computed(() => Boolean(readerUser.user?.id && documentDetail.value?.metadata.status === 'ready' && knownPageCount.value));
const canNavigate = computed(() => Boolean(pdfDocument.value || previewAvailable.value));
const navigationColumns = pageColumns;
const pageInputMax = computed(() => Math.max(knownPageCount.value || currentPage.value || 1, 1));
const canGoPrevious = computed(() => Boolean(canNavigate.value && spreadStart(currentPage.value - 1, navigationColumns.value) > 0 && !pageRendering.value));
const canGoNext = computed(() => Boolean(
  canNavigate.value
  && knownPageCount.value > 0
  && spreadStart(currentPage.value - 1, navigationColumns.value) + navigationColumns.value < knownPageCount.value
  && !pageRendering.value,
));
const canGoRandomPage = computed(() => Boolean(
  canNavigate.value
  && knownPageCount.value > 1
  && !pageRendering.value,
));
const canZoomOut = computed(() => Boolean(
  pdfDocument.value
  && renderedZoomPercent.value > PDF_ZOOM_STEPS[0]
  && !pageRendering.value,
));
const canZoomIn = computed(() => Boolean(
  pdfDocument.value
  && renderedZoomPercent.value < PDF_ZOOM_STEPS[PDF_ZOOM_STEPS.length - 1]
  && !pageRendering.value,
));
const toolbarState = computed<PdfToolbarState>(() => ({
  view: readingView.value,
  page: currentPage.value,
  pageCount: knownPageCount.value,
  pageMax: pageInputMax.value,
  zoom: zoom.value,
  canNavigate: canNavigate.value,
  canGoPrevious: canGoPrevious.value,
  canGoNext: canGoNext.value,
  canGoRandom: canGoRandomPage.value,
  canZoom: Boolean(pdfDocument.value),
  canZoomOut: canZoomOut.value,
  canZoomIn: canZoomIn.value,
  canRefresh: Boolean(documentDetail.value),
  refreshing: contentLoading.value,
  canShare: canManageAccess.value,
}));
const toolbarActions: PdfToolbarActions = {
  setView: view => { readingView.value = view; },
  goToPage: page => { void goToPage(page); },
  previous: goPreviousPage,
  next: goNextPage,
  random: goRandomPage,
  setZoom: setZoomValue,
  zoomOut: zoomOutPage,
  zoomIn: zoomInPage,
  refresh: refreshContent,
  share: () => {
    if (canManageAccess.value) sharingDocumentId.value = documentDetail.value?.id ?? null;
  },
};
const accessRoleLabel = computed(() => getRoleLabel(documentDetail.value?.access.role ?? 'none'));
const zoomLabel = computed(() => {
  const option = [
    ['page-width', '适合宽度'],
    ['page-fit', '适合页面'],
  ].find(([value]) => value === zoom.value);
  return option?.[1] ?? `${zoom.value}%`;
});
const pageNoteEditorKey = computed(() => `${documentDetail.value?.id ?? 'pdf'}:${pageNoteLoadedPage.value || currentPage.value}`);

function normalizePositiveInt(value: unknown): number | null {
  const raw = Array.isArray(value) ? value[0] : value;
  const numeric = Number(raw);
  return Number.isInteger(numeric) && numeric > 0 ? numeric : null;
}

function getRoleLabel(role: PdfResourceRole) {
  switch (role) {
    case 'manager':
      return '管理者';
    case 'editor':
      return '可编辑';
    case 'viewer':
      return '可查看';
    case 'deny':
      return '已拒绝';
    default:
      return '无权限';
  }
}

function formatBytes(value?: number | null) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '--';
  if (value < 1024) return `${value} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let size = value / 1024;
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }
  return `${size.toFixed(size >= 10 ? 1 : 2)} ${units[unitIndex]}`;
}

function clampPage(value: number) {
  const upper = Math.max(knownPageCount.value || value || 1, 1);
  return Math.min(Math.max(Math.floor(value || 1), 1), upper);
}

function isPdfSidebarTab(value: unknown): value is PdfSidebarTab {
  return VALID_SIDEBAR_TABS.includes(value as PdfSidebarTab);
}

function applyUserState(state?: PdfUserState | null) {
  currentPage.value = Math.max(1, Math.floor(state?.current_page || 1));
  zoom.value = state?.zoom && state.zoom !== 'auto' ? state.zoom : 'page-width';
  const savedSidebarTab = state?.state_json?.sidebar_tab;
  const legacyTool = isPdfSidebarTab(savedSidebarTab) && savedSidebarTab !== 'outline' ? savedSidebarTab : 'toc';
  dock.importLegacy(legacyTool, state?.sidebar_open ?? true);
}

async function destroyPdfRuntime() {
  const oldTask = loadingTask;
  const oldDocument = pdfDocument.value;
  loadingTask = null;
  pdfDocument.value = null;
  pageCount.value = 0;
  renderedPage.value = 0;
  pageRendering.value = false;
  pendingWheelZoom = null;
  searchSurface.value = null;
  if (oldTask) await oldTask.destroy().catch(() => undefined);
  else if (oldDocument) await oldDocument.destroy().catch(() => undefined);
}

function getCurrentZoomPercent() {
  if (/^\d+$/.test(zoom.value)) {
    return Number(zoom.value);
  }
  return renderedZoomPercent.value;
}

function getNearestZoomPercent(direction: 'in' | 'out') {
  const currentPercent = getCurrentZoomPercent();
  if (direction === 'in') {
    return PDF_ZOOM_STEPS.find((value) => value > currentPercent + 0.1)
      ?? PDF_ZOOM_STEPS[PDF_ZOOM_STEPS.length - 1];
  }
  return [...PDF_ZOOM_STEPS].reverse().find((value) => value < currentPercent - 0.1)
    ?? PDF_ZOOM_STEPS[0];
}

function setZoomValue(nextZoom: string) {
  if (!pdfDocument.value) return;
  zoom.value = nextZoom;
  scheduleReaderStateSave();
}

function handleSingleRendering(busy: boolean) {
  pageRendering.value = busy;
  if (busy || !pendingWheelZoom) return;
  const direction = pendingWheelZoom;
  pendingWheelZoom = null;
  if (immersive.value && pageColumns.value === 1 && readingView.value === 'pdf') applyDirectionalZoom(direction);
}

function handleSingleRendered(page: number) {
  renderedPage.value = page;
  readerErrorText.value = '';
}

function handleSinglePageError(error: unknown) {
  if (!handlePdfPageError(error)) readerErrorText.value = 'PDF 页面渲染失败';
}

async function loadPdfOutline() {
  const id = documentDetail.value?.id;
  if (!id) return;
  const version = ++outlineLoadVersion;
  outlineLoading.value = true;
  outlineErrorText.value = '';
  try {
    const result = await fetchPdfOutline(id);
    if (version !== outlineLoadVersion || documentDetail.value?.id !== id) return;
    outlineEntries.value = result.entries;
    outlineRevision.value = result.revision;
  } catch {
    if (version === outlineLoadVersion) outlineErrorText.value = '目录加载失败，请重试';
  } finally {
    if (version === outlineLoadVersion) outlineLoading.value = false;
  }
}

async function changeOutline(entries: PdfOutlineEntry[]) {
  const id = documentDetail.value?.id;
  if (!id || outlineSaving.value) return;
  outlineSaving.value = true;
  try {
    const result = await savePdfOutline(id, outlineRevision.value, entries);
    if (documentDetail.value?.id !== id) return;
    outlineEntries.value = result.entries;
    outlineRevision.value = result.revision;
  } catch (error: any) {
    if (documentDetail.value?.id === id) {
      outlineErrorText.value = error.response?.data?.detail || '目录保存失败，请重新加载后重试';
    }
  } finally {
    outlineSaving.value = false;
  }
}


function pdfCacheKey() {
  const userId = useUserStore().user?.id;
  const detail = documentDetail.value;
  return userId && detail?.content_hash ? `${userId}:${detail.id}:${detail.content_hash}` : '';
}

async function loadPdfContent(url: string): Promise<boolean> {
  const generation = documentLoadVersion;
  // 先同步摘除旧运行时，再独立建立新连接。PDF.js 销毁会等待旧 worker/请求收尾，
  // 断流时不能让旧 worker 阻塞重连。React 画布随文档连接切换。
  void destroyPdfRuntime();
  if (generation !== documentLoadVersion) return false;
  const cacheKey = pdfCacheKey();
  if (!url) return false;

  contentLoading.value = true;
  readerErrorText.value = '';
  lastPdfLoadError.value = '';
  try {
    const cached = cacheKey ? await readPdfBinary(cacheKey) : null;
    if (generation !== documentLoadVersion) return false;
    loadingTask = getDocument({
      ...(cached ? { data: cached } : { url }),
      // The content URL is signed and supports byte ranges.  Keep streaming
      // disabled so large PDFs do not have to cross the public tunnel in full
      // before PDF.js can resolve the cross-reference table and first page.
      disableStream: true,
      disableAutoFetch: true,
      rangeChunkSize: 256 * 1024,
      useSystemFonts: true,
      wasmUrl: PDFJS_WASM_URL,
    });
    const documentProxy = await loadingTask.promise;
    if (generation !== documentLoadVersion) { await documentProxy.destroy(); return false; }
    pdfDocument.value = documentProxy;
    pageCount.value = documentProxy.numPages;
    currentPage.value = clampPage(currentPage.value);
    await nextTick();
    if (generation !== documentLoadVersion) return false;
    if (!cached && cacheKey && (documentDetail.value?.size_bytes ?? Infinity) <= 100 * 1024 * 1024) {
      void cacheDownloadedPdf(documentProxy, () => pdfDocument.value === documentProxy,
        data => writePdfBinary(cacheKey, data))
        .catch(() => { /* Closing a reader cancels passive download observation. */ });
    }
    return true;
  } catch (error) {
    if (generation !== documentLoadVersion) return false;
    if (cacheKey) await deletePdfBinary(cacheKey);
    console.warn('Failed to load PDF content:', error);
    lastPdfLoadError.value = error instanceof Error
      ? error.message.slice(0, 160)
      : String(error || '未知错误').slice(0, 160);
    return false;
  } finally {
    if (generation === documentLoadVersion) contentLoading.value = false;
  }
}

async function loadPdfDocument() {
  clearTimeout(contentRenewTimer);
  contentRecovery.reset();
  bookSearchScope.value = null;
  pageFindRequest.value = null;
  searchNavigationVersion++;
  const generation = ++documentLoadVersion;
  outlineLoadVersion += 1;
  outlineEntries.value = [];
  outlineLoading.value = true;
  outlineErrorText.value = '';
  flushPendingPageNoteSave();
  resetPageNoteState();
  if (pdfId.value == null) {
    errorText.value = 'PDF 地址无效';
    documentDetail.value = null;
    contentUrl.value = '';
    await destroyPdfRuntime();
    return;
  }

  loading.value = true;
  errorText.value = '';
  try {
    const detail = await fetchPdfDocument(pdfId.value);
    if (generation !== documentLoadVersion) return;
    if (!detail) {
      errorText.value = 'PDF 不存在或不可访问';
      documentDetail.value = null;
      contentUrl.value = '';
      await destroyPdfRuntime();
      return;
    }
    documentDetail.value = detail;
    workspaceTab?.title(detail.display_title || detail.title);
    if (!workspaceTab) document.title = `${detail.title || 'PDF'} - CodeYun`;
    applyUserState(detail.my_state);
    void loadPdfOutline();
    loading.value = false;
    if (readingView.value === 'pdf') await reloadContentUrl();
  } catch (error) {
    if (generation !== documentLoadVersion) return;
    console.warn('Failed to load PDF document:', error);
    outlineLoading.value = false;
    outlineErrorText.value = '图书加载失败，请重试';
    errorText.value = '没有权限访问该 PDF';
    documentDetail.value = null;
    contentUrl.value = '';
    await destroyPdfRuntime();
  } finally {
    if (generation === documentLoadVersion) loading.value = false;
  }
}

function reloadContentUrl(): Promise<void> {
  const generation = documentLoadVersion;
  if (contentReload?.generation === generation) return contentReload.promise;
  const promise = loadFreshContent().finally(() => {
    if (contentReload?.promise === promise) contentReload = undefined;
  });
  contentReload = { generation, promise };
  return promise;
}

function refreshExpiringContent() {
  if (document.visibilityState === 'hidden' || (workspaceTab && !workspaceTab.active.value)) return;
  if (contentRecovery.due()) void reloadContentUrl();
}

function handlePdfPageError(error: unknown): boolean {
  if (contentReload || (workspaceTab && !workspaceTab.active.value) || !contentRecovery.recover(error)) return false;
  // 重启导致的断流、签名过期都要取得新 URL 和新 PDF.js 运行时；重试旧 page 无法修复。
  void reloadContentUrl();
  return true;
}

async function loadFreshContent() {
  clearTimeout(contentRenewTimer);
  if (!documentDetail.value) return;
  const id = documentDetail.value.id;
  const generation = documentLoadVersion;
  contentLoading.value = true;
  readerErrorText.value = '';
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      if (generation !== documentLoadVersion) return;
      const manifest = await fetchPdfReadingManifest(id);
      if (generation !== documentLoadVersion) return;
      if (manifest.mode === 'segments') {
        void destroyPdfRuntime();
        contentRecovery.reset();
        contentUrl.value = '';
        pdfDocument.value = createPdfSegmentDocument(manifest.page_count, manifest.block_pages,
          page => fetchPdfReadingSegments(id, page),
          segment => getDocument({ url: segment.url,
            httpHeaders: { Authorization: `Bearer ${localStorage.getItem('token') || ''}` },
            disableStream: true, disableAutoFetch: true, rangeChunkSize: 256 * 1024,
            useSystemFonts: true, wasmUrl: PDFJS_WASM_URL,
          }));
        pageCount.value = manifest.page_count;
        currentPage.value = clampPage(currentPage.value);
        contentLoading.value = false;
        return;
      }
      const result = await fetchPdfContentUrl(id);
      if (generation !== documentLoadVersion) return;
      contentUrl.value = result.url;
      contentRecovery.renewed(result.expires_in);
      if (await loadPdfContent(result.url)) {
        contentLoading.value = false;
        contentRenewTimer = setTimeout(refreshExpiringContent, contentRecovery.delay());
        return;
      }
    } catch (error) {
      console.warn('Failed to load PDF content URL:', error);
    }
    if (generation !== documentLoadVersion) return;
    if (attempt < 2) {
      await new Promise((resolve) => window.setTimeout(resolve, 400 * (attempt + 1)));
    }
  }
  contentLoading.value = false;
  readerErrorText.value = lastPdfLoadError.value
    ? `PDF 内容加载失败：${lastPdfLoadError.value}`
    : 'PDF 内容加载失败，请刷新后重试';
  ElMessage.error('PDF 内容加载失败');
}

function scheduleReaderStateSave() {
  if (!documentDetail.value?.access.capabilities.can_update_state) return;
  if (stateSaveTimer != null) {
    window.clearTimeout(stateSaveTimer);
  }
  stateSaveTimer = window.setTimeout(() => {
    stateSaveTimer = null;
    void persistReaderState();
  }, 300);
}

async function persistReaderState() {
  if (workspaceTab && !workspaceTab.canPersist()) return
  if (!documentDetail.value?.access.capabilities.can_update_state) return;
  try {
    const stateJson = { ...(documentDetail.value.my_state?.state_json || {}) };
    delete stateJson.section_id; // Retire the old per-section PDF reading restriction.
    const state = await updatePdfUserState(documentDetail.value.id, {
      current_page: clampPage(currentPage.value),
      zoom: zoom.value || 'page-width',
      // 兼容旧客户端的进度协议，新工具布局由独立偏好保存。
      sidebar_open: dock.regionOpen('left'),
      state_json: stateJson,
    });
    documentDetail.value.my_state = state;
  } catch (error) {
    console.warn('Failed to save PDF reader state:', error);
  }
}

function applyPageNote(nextNote: PdfPageNote | null, pageNumber: number) {
  pageNoteApplying = true;
  pageNote.value = nextNote;
  pageNoteLoadedPage.value = pageNumber;
  pageNoteContent.value = nextNote?.content_html || '';
  nextTick(() => {
    pageNoteApplying = false;
  });
}

function resetPageNoteState() {
  pageNoteLoadVersion += 1;
  pageNote.value = null;
  pageNoteContent.value = '';
  pageNoteLoadedPage.value = 0;
  pageNoteLoading.value = false;
  pageNoteSaving.value = false;
  pageNoteErrorText.value = '';
  pendingPageNoteSave = null;
  if (pageNoteSaveTimer != null) {
    window.clearTimeout(pageNoteSaveTimer);
    pageNoteSaveTimer = null;
  }
}

function flushPendingPageNoteSave() {
  if (pageNoteSaveTimer != null) {
    window.clearTimeout(pageNoteSaveTimer);
    pageNoteSaveTimer = null;
  }
  if (pendingPageNoteSave) {
    void persistPendingPageNote();
  }
}

async function loadCurrentPageNote() {
  const detail = documentDetail.value;
  if (!detail || !canUsePageNotes.value) {
    resetPageNoteState();
    return;
  }

  const targetPage = clampPage(currentPage.value);
  if (pageNoteLoadedPage.value === targetPage && pageNote.value != null) return;

  const version = ++pageNoteLoadVersion;
  pageNoteLoading.value = true;
  pageNoteErrorText.value = '';
  try {
    const note = await fetchPdfPageNote(detail.id, targetPage);
    if (version !== pageNoteLoadVersion) return;
    applyPageNote(note, targetPage);
  } catch (error) {
    console.warn('Failed to load PDF page note:', error);
    if (version === pageNoteLoadVersion) {
      applyPageNote(null, targetPage);
      pageNoteErrorText.value = '未能读取页面笔记，请重试';
    }
  } finally {
    if (version === pageNoteLoadVersion) {
      pageNoteLoading.value = false;
    }
  }
}

function schedulePageNoteSave(pageNumber: number, contentHtml: string) {
  const detail = documentDetail.value;
  if (!detail || !canEditPageNote.value) return;
  if (
    pendingPageNoteSave
    && (pendingPageNoteSave.pdfId !== detail.id || pendingPageNoteSave.pageNumber !== pageNumber)
  ) {
    flushPendingPageNoteSave();
  }
  pendingPageNoteSave = {
    pdfId: detail.id,
    pageNumber,
    contentHtml,
  };
  if (pageNoteSaveTimer != null) {
    window.clearTimeout(pageNoteSaveTimer);
  }
  pageNoteSaveTimer = window.setTimeout(() => {
    pageNoteSaveTimer = null;
    void persistPendingPageNote();
  }, 600);
}

async function persistPendingPageNote() {
  if (workspaceTab && !workspaceTab.canPersist()) return;
  const pending = pendingPageNoteSave;
  if (!pending) return;
  pendingPageNoteSave = null;
  pageNoteSaving.value = true;
  try {
    const saved = await updatePdfPageNote(pending.pdfId, pending.pageNumber, {
      content_html: pending.contentHtml,
    });
    if (documentDetail.value?.id === pending.pdfId && pageNoteLoadedPage.value === pending.pageNumber) {
      pageNote.value = saved;
      // Keep the editor's local value: server-normalized empty HTML can trigger
      // another editor change, and an older response must not erase new typing.
    }
  } catch (error) {
    console.warn('Failed to save PDF page note:', error);
    pageNoteErrorText.value = '页面笔记保存失败';
  } finally {
    pageNoteSaving.value = false;
  }
}

function handlePageNoteContentUpdate(value: string) {
  const previous = pageNoteContent.value;
  pageNoteContent.value = value;
  if (pageNoteApplying || pageNoteLoading.value || !canEditPageNote.value) return;
  if (normalizePageNoteContent(value) === normalizePageNoteContent(previous)) return;
  const targetPage = pageNoteLoadedPage.value || currentPage.value;
  schedulePageNoteSave(targetPage, value);
}

function normalizePageNoteContent(html: string): string {
  // Rich-text editors represent an empty value as <p><br></p>; the API returns
  // ''. Treat both as empty while preserving media-only notes and formatting.
  const container = document.createElement('template');
  container.innerHTML = html;
  if (!container.content.querySelector('img,video,audio,iframe')
      && !(container.content.textContent || '').replace(/[\u200b\u00a0]/g, ' ').trim()) return '';
  return html;
}

async function clearAllMyNotes() {
  const detail = documentDetail.value;
  if (!detail || !canEditPageNote.value) return;
  try {
    await ElMessageBox.confirm(
      '这只会清空你在本书中的全部页面笔记，不影响原书或其他读者。此操作不可撤销。',
      '清空全部笔记',
      { type: 'warning', confirmButtonText: '清空', cancelButtonText: '取消' },
    );
    resetPageNoteState();
    const result = await clearMyPdfPageNotes(detail.id);
    await loadCurrentPageNote();
    ElMessage.success(`已清空 ${result.deleted_count} 条笔记`);
  } catch (error) {
    if (error === 'cancel' || error === 'close') return;
    ElMessage.error('清空笔记失败');
  }
}

async function openOriginalPage(page: number) {
  currentPage.value = clampPage(page);
  readingView.value = 'pdf';
  if (canNavigate.value) await goToPage(page);
}

async function goToPage(page: number, title?: string) {
  if (readingView.value === 'structured') {
    const nextPage = clampPage(page);
    currentPage.value = nextPage;
    renderedPage.value = nextPage;
    await nextTick();
    await textReader.value?.scrollToPage(nextPage, title);
    clearLegacyEntry(nextPage);
    scheduleReaderStateSave();
    return;
  }
  if (readingView.value === 'ocr') {
    currentPage.value = page; ocrContextPage.value = page;
    await nextTick(); await textReader.value?.scrollToPage(page); return;
  }
  if (!canNavigate.value) return;
  const nextPage = clampPage(page);
  currentPage.value = nextPage;
  if (pdfDocument.value && contentRecovery.due()) {
    await reloadContentUrl();
    return;
  }
  if (!immersive.value) {
    await nextTick();
    continuousReader.value?.scrollToPage(nextPage);
  }
  scheduleReaderStateSave();
}

function goPreviousPage() {
  if (!canGoPrevious.value) return;
  void goToPage(turnSpread(currentPage.value, knownPageCount.value, -1, navigationColumns.value));
}

function goNextPage() {
  if (!canGoNext.value) return;
  void goToPage(turnSpread(currentPage.value, knownPageCount.value, 1, navigationColumns.value));
}

watch([() => workspaceTab?.active.value ?? true, readingView], ([active, view]) => {
  if (active && presentation) presentation.turn.value = view === 'structured' ? null : direction => direction < 0 ? goPreviousPage() : goNextPage()
}, { immediate: true });
watch(() => [currentPage.value, knownPageCount.value, pageColumns.value, workspaceTab?.active.value, contentLoading.value, readerErrorText.value], () => {
  if (!presentation || (workspaceTab && !workspaceTab.active.value)) return;
  const first = spreadStart(currentPage.value - 1, pageColumns.value) + 1;
  const last = Math.min(knownPageCount.value, first + pageColumns.value - 1);
  presentation.status.value = knownPageCount.value ? `${first === last ? first : `${first}–${last}`} / ${knownPageCount.value}` : readerErrorText.value ? '加载失败' : '正在加载…';
}, { immediate: true });
function isTextInputTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false;
  return Boolean(target.closest('input, textarea, select, dialog[open], [contenteditable="true"], [role="textbox"]'));
}

function handleReaderKeydown(event: KeyboardEvent) {
  if (workspaceTab && !workspaceTab.active.value) return
  if (
    event.defaultPrevented
    || event.isComposing
    || event.ctrlKey
    || event.metaKey
    || event.altKey
    || isTextInputTarget(event.target)
  ) return;

  if (readingView.value === 'structured') {
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault();
      textReader.value?.scrollByLine(event.key === 'ArrowDown' ? 1 : -1);
    }
    return;
  }

  if ((event.key === 'ArrowLeft' || event.key === 'ArrowUp') && canGoPrevious.value) {
    event.preventDefault();
    goPreviousPage();
  } else if ((event.key === 'ArrowRight' || event.key === 'ArrowDown') && canGoNext.value) {
    event.preventDefault();
    goNextPage();
  }
}

function goRandomPage() {
  if (!canGoRandomPage.value) return;
  const count = Math.max(knownPageCount.value || 1, 1);
  let targetPage = Math.floor(Math.random() * count) + 1;
  if (count > 1 && targetPage === currentPage.value) {
    targetPage = (targetPage % count) + 1;
  }
  void goToPage(targetPage);
}

function refreshContent() {
  if (readingView.value !== 'pdf') textReload.value++;
  else void reloadContentUrl();
}

function zoomOutPage() {
  if (!canZoomOut.value) return;
  setZoomValue(String(getNearestZoomPercent('out')));
}

function zoomInPage() {
  if (!canZoomIn.value) return;
  setZoomValue(String(getNearestZoomPercent('in')));
}

function applyDirectionalZoom(direction: 'in' | 'out') {
  if (direction === 'in' && !canZoomIn.value) return;
  if (direction === 'out' && !canZoomOut.value) return;
  setZoomValue(String(getNearestZoomPercent(direction)));
}

function handleStageWheel(event: WheelEvent) {
  if (readingView.value !== 'pdf') return;
  if (!event.ctrlKey || !pdfDocument.value) return;
  event.preventDefault();
  const direction = event.deltaY < 0 ? 'in' : 'out';
  if (pageRendering.value) {
    pendingWheelZoom = direction;
    return;
  }
  applyDirectionalZoom(direction);
}

watch(() => [documentDetail.value?.id, dock.visible('info')] as const, async ([id, open]) => {
  const version = ++textStatsVersion;
  if (!id || !open) return;
  textStats.value = null; textStatsError.value = '';
  try {
    const result = await getPdfOcrTextStats(id);
    if (version === textStatsVersion) textStats.value = result;
  } catch { if (version === textStatsVersion) textStatsError.value = '暂不可用'; }
});

watch(pdfId, () => {
  sharingDocumentId.value = null;
  void loadPdfDocument();
});

watch(() => workspaceTab?.active.value, active => {
  if (!workspaceTab) return;
  if (active) refreshExpiringContent();
  else { void persistReaderState(); flushPendingPageNoteSave(); }
});

let readerLeaseTimer: ReturnType<typeof setInterval> | undefined;
function renewReaderLease() {
  const id = documentDetail.value?.id;
  if (id) void renewPdfReaderLease(id).catch(() => undefined);
}
onMounted(() => {
  readerLeaseTimer = setInterval(renewReaderLease, 120000);
  window.addEventListener('keydown', handleReaderKeydown);
  document.addEventListener('visibilitychange', refreshExpiringContent);
  window.addEventListener('online', refreshExpiringContent);
  void loadPdfDocument();
});

onBeforeUnmount(() => {
  void persistReaderState();
  clearInterval(readerLeaseTimer);
  clearTimeout(contentRenewTimer);
  documentLoadVersion += 1;
  window.removeEventListener('keydown', handleReaderKeydown);
  document.removeEventListener('visibilitychange', refreshExpiringContent);
  window.removeEventListener('online', refreshExpiringContent);
  if (stateSaveTimer != null) {
    window.clearTimeout(stateSaveTimer);
    stateSaveTimer = null;
  }
  if (pageNoteSaveTimer != null) {
    window.clearTimeout(pageNoteSaveTimer);
    pageNoteSaveTimer = null;
  }
  flushPendingPageNoteSave();
  void destroyPdfRuntime();
});
const ReaderQaPanel = defineAsyncComponent(() => import('../library/ReaderQaPanelHost'))
const ReaderNotesPanel = defineAsyncComponent(() => import('../library/ReaderNotesPanelHost'))
</script>

<style scoped>
.pdf-resource-page {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--reader-content);
  color: var(--reader-text);
}

.pdf-toolbar {
  box-sizing: border-box;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  min-height: 28px;
  padding: 0;

}

.pdf-toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.outline-empty { font-size: 12px; color: var(--reader-muted); }
.pdf-preview-warning { flex: none; padding: 5px 10px; font-size: 12px; color: var(--reader-muted); }
.pdf-preview-warning button { font: inherit; cursor: pointer; }

.pdf-title {
  overflow: hidden;
  color: var(--reader-heading);
  font-size: 16px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pdf-stage {
  display: flex;
  flex-direction: column;
  position: relative;
  flex: 1;
  min-width: 0;
  min-height: 0;
  background: var(--preview-stage);
  outline: none;
}

.reader-loading {
  position: absolute;
  top: 12px;
  right: 12px;
  padding: 6px 10px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.78);
  color: #fff;
  font-size: 12px;
}

.reader-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 100%;
}

.info-panel {
  padding: 12px;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.inline-action {
  border: 0;
  background: transparent;
  color: var(--reader-link);
  cursor: pointer;
  font: inherit;
  font-size: 12px;
}

.inline-action:disabled {
  color: #cbd5e1;
  cursor: default;
}

.sidebar-empty {
  padding: 18px 8px;
  color: var(--reader-muted);
  font-size: 13px;
  text-align: center;
}

.meta-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 12px;
  padding: 9px 0;
  border-bottom: 1px solid #eef2f7;
  font-size: 13px;
}

.meta-label {
  color: var(--reader-muted);
}

.meta-value {
  min-width: 0;
  overflow: hidden;
  color: var(--reader-heading);
  text-overflow: ellipsis;
  white-space: nowrap;
}

</style>
