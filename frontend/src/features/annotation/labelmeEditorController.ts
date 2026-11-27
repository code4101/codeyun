import { createWorkspaceState } from '@/utils/workspaceState';
import { errorMessage } from '@/api/httpErrors';
import {
  fetchDeviceFileBlob,
  fetchDeviceFileOcrPreview,
  fetchDeviceFileText,
  renameDeviceLabelmeAnnotation,
  saveDeviceFileText,
  type DeviceOcrShapeType,
} from '@/api/deviceFiles';
import { isAbsolutePath, normalizeComparablePath } from '@/features/files/pathConstraints';
import { labelmeSearchContent, type LabelmeItem } from './labelmeBrowserModel';
import type { AnnotationSourceMode, LabelmeEditorBinding, LabelmeEditorState } from './labelmeEditorContract';


type LabelMode = 'json' | 'plain';
type SupportedShapeType = 'rectangle' | 'polygon' | 'circle' | 'line' | 'linestrip';
type ShapeLabelFieldType = 'string';
type ShapeLabelFieldStoredValue = string;
type ShapeLabelFieldEditorValue = string;
type ZoomMode = 'fit' | 'manual';
type ShapeCoordinateAxis = 'x' | 'y';
type OcrSessionStatus = 'idle' | 'loading' | 'ready' | 'error';

interface Point {
  x: number;
  y: number;
}

interface Rect {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

interface ShapeLabelFieldItem {
  localId: string;
  key: string;
  type: ShapeLabelFieldType;
  value: ShapeLabelFieldEditorValue;
}

interface ShapeLabelFieldValidationError {
  fieldLocalId: string;
  message: string;
}

interface DocumentLabelFieldValidationError extends ShapeLabelFieldValidationError {
  shapeId: string;
  shapeIndex: number;
}

interface DocumentShapeValidationError {
  shapeId: string;
  shapeIndex: number;
  message: string;
}

export interface EditableShape {
  id: string;
  shapeType: SupportedShapeType;
  labelText: string;
  labelMode: LabelMode;
  labelFields: ShapeLabelFieldItem[];
  points: Point[];
  flags: Record<string, unknown>;
  groupId: unknown;
  originalShape: Record<string, unknown> | null;
}

type ShapeOrderEntry = { kind: 'editable'; id: string } | { kind: 'passthrough'; shape: Record<string, unknown> };

interface LabelmeDocument {
  version: string;
  flags: Record<string, unknown>;
  imagePath: string;
  imageData: null;
  imageWidth: number;
  imageHeight: number;
  extras: Record<string, unknown>;
  editableShapes: EditableShape[];
  shapeOrder: ShapeOrderEntry[];
  defaultLabelMode: LabelMode;
  unsupportedShapeCount: number;
}

interface DragState {
  mode: 'draw' | 'move' | 'move-point';
  shapeId?: string;
  pointIndex?: number;
  anchor: Point;
  initialPoints: Point[];
}

interface PanState {
  startClientX: number;
  startClientY: number;
  startScrollLeft: number;
  startScrollTop: number;
}

interface StageViewportSize {
  width: number;
  height: number;
}

interface StageContextMenuState {
  visible: boolean;
  clientX: number;
  clientY: number;
  imagePoint: Point | null;
}

export const MIN_ZOOM_PERCENT = 5;
export const MAX_ZOOM_PERCENT = 400;
export const ZOOM_STEP = 10;
const MIN_STAGE_VISIBLE_RATIO = 0.2;
const DEFAULT_OCR_SHAPE_TYPE: DeviceOcrShapeType = 'polygon';
const DEFAULT_LABEL_TEXT = '新标注';
const MIN_RECT_EDGE = 6;
const SHAPE_TYPE_LABELS: Record<SupportedShapeType, string> = {
  rectangle: '矩形',
  polygon: '多边形',
  circle: '圆形',
  line: '线段',
  linestrip: '折线',
};
const formatShapeTypeDisplay = (shapeType: SupportedShapeType) => `${SHAPE_TYPE_LABELS[shapeType]} / ${shapeType}`;
const SHAPE_MIN_POINT_COUNTS: Record<SupportedShapeType, number> = {
  rectangle: 2,
  polygon: 3,
  circle: 2,
  line: 2,
  linestrip: 2,
};
const SHAPE_FIXED_POINT_COUNTS: Partial<Record<SupportedShapeType, number>> = {
  rectangle: 2,
  circle: 2,
  line: 2,
};


interface EditorDialog {
  title: string
  description: string
  confirm: string
  value?: string
}

export function createLabelmeEditorController(binding: LabelmeEditorBinding) {
  const workspace = createWorkspaceState();
  const { cell: ref, computed, watch, afterUpdate: nextTick } = workspace;
  const state = ref(binding.state);
  // Geometry and metadata edits mutate the current document in place. Publish
  // their revision even when the selection or document reference has not changed.
  const documentRevision = ref(0);
  const notice = ref<{ kind: 'error' | 'warning' | 'success'; message: string } | null>(null);
  const dialog = ref<EditorDialog | null>(null);
  let noticeTimer: ReturnType<typeof setTimeout> | undefined;
  let completeDialog: ((value: string | null) => void) | undefined;

  function showNotice(kind: 'error' | 'warning' | 'success', message: string) {
    clearTimeout(noticeTimer);
    notice.value = { kind, message };
    noticeTimer = setTimeout(() => { notice.value = null; }, 3000);
  }
  const notifications = {
    error: (message: string) => showNotice('error', message),
    warning: (message: string) => showNotice('warning', message),
    success: (message: string) => showNotice('success', message),
  };

  function requestDialog(next: EditorDialog) {
    resolveDialog(null);
    return new Promise<string | null>(resolve => {
      completeDialog = resolve;
      dialog.value = next;
    });
  }
  function resolveDialog(value: string | null) {
    dialog.value = null;
    const complete = completeDialog;
    completeDialog = undefined;
    complete?.(value);
  }

  let shapeSeed = 0;
  let shapeLabelFieldSeed = 0;
  const createShapeId = () => `device-labelme-shape-${++shapeSeed}`;
  const createShapeLabelFieldId = () => `device-labelme-field-${++shapeLabelFieldSeed}`;

  const isLoadingItem = ref(false);
  const isSaving = ref(false);
  const isRenamingLabelmeItem = ref(false);

  let editVersion = 0;
  let itemRequest = new AbortController();
  const currentItem = computed(() => state.value.item);
  const hasPreviousItem = computed(() => state.value.hasPreviousItem);
  const hasNextItem = computed(() => state.value.hasNextItem);

  const annotationSourceMode = ref<AnnotationSourceMode>(state.value.sourceMode);
  const currentLabelmeDoc = ref<LabelmeDocument | null>(null);
  const currentOcrDoc = ref<LabelmeDocument | null>(null);
  const currentImageUrl = ref('');
  const currentLabelmeDirty = ref(false);
  const currentOcrDirty = ref(false);
  const currentOcrStatus = ref<OcrSessionStatus>('idle');
  const currentOcrError = ref('');
  const isLoadingOcr = ref(false);
  const zoomPercent = ref(100);
  const zoomMode = ref<ZoomMode>('fit');
  const toolMode = ref<'select' | 'draw'>('select');
  const selectedShapeId = ref('');
  const draftRect = ref<Rect | null>(null);
  const stageScrollRef = ref<HTMLDivElement | null>(null);
  const stageRef = ref<HTMLDivElement | null>(null);
  const stageContextMenuRef = ref<HTMLElement | null>(null);
  const stageViewportSize = ref<StageViewportSize>({ width: 0, height: 0 });
  const stageContextMenu = ref<StageContextMenuState>({
    visible: false,
    clientX: 0,
    clientY: 0,
    imagePoint: null,
  });
  const activeDrag = ref<DragState | null>(null);
  const activePan = ref<PanState | null>(null);
  const isSpacePressed = ref(false);
  let ocrLoadVersion = 0;
  let stageResizeObserver: ResizeObserver | null = null;

  const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);

  const clampNumber = (value: number, min: number, max: number) =>
    Math.min(max, Math.max(min, value));

  const currentDoc = computed(() =>
    annotationSourceMode.value === 'ocr' ? currentOcrDoc.value : currentLabelmeDoc.value
  );
  const isDirty = computed(() =>
    annotationSourceMode.value === 'ocr' ? currentOcrDirty.value : currentLabelmeDirty.value
  );
  const isLabelmeMode = computed(() => annotationSourceMode.value === 'labelme');
  const isOcrMode = computed(() => annotationSourceMode.value === 'ocr');
  const selectedShape = computed(
    () => currentDoc.value?.editableShapes.find((shape) => shape.id === selectedShapeId.value) ?? null
  );
  const selectedShapeTypeLabel = computed(() =>
    selectedShape.value ? formatShapeTypeDisplay(selectedShape.value.shapeType) : ''
  );
  const selectedShapePointRows = computed(() => {
    void documentRevision.value;
    if (!selectedShape.value) return [];
    return selectedShape.value.points.map((point, index) => ({
      index,
      point,
    }));
  });
  const selectedShapeLabelFieldErrors = computed(() => {
    void documentRevision.value;
    return selectedShape.value ? validateShapeLabelFieldItems(selectedShape.value.labelFields) : [];
  });

  const stageStyle = computed(() => {
    if (!currentDoc.value) return {};
    return {
      width: `${Math.max(1, Math.round((currentDoc.value.imageWidth * zoomPercent.value) / 100))}px`,
      height: `${Math.max(1, Math.round((currentDoc.value.imageHeight * zoomPercent.value) / 100))}px`,
    };
  });

  const stageContextMenuStyle = computed(() => ({
    left: `${stageContextMenu.value.clientX}px`,
    top: `${stageContextMenu.value.clientY}px`,
  }));

  const stageWorkspaceStyle = computed(() => {
    if (!currentDoc.value) return {};
    const stageWidth = Math.max(1, Math.round((currentDoc.value.imageWidth * zoomPercent.value) / 100));
    const stageHeight = Math.max(1, Math.round((currentDoc.value.imageHeight * zoomPercent.value) / 100));
    const overscrollX = Math.max(0, Math.round(stageViewportSize.value.width * (1 - MIN_STAGE_VISIBLE_RATIO)));
    const overscrollY = Math.max(0, Math.round(stageViewportSize.value.height * (1 - MIN_STAGE_VISIBLE_RATIO)));
    return {
      width: `${stageWidth + overscrollX * 2}px`,
      height: `${stageHeight + overscrollY * 2}px`,
      minWidth: '100%',
      minHeight: '100%',
    };
  });

  const strokeWidth = computed(() => {
    if (!currentDoc.value) return 2;
    return Math.max(2, currentDoc.value.imageWidth / 250);
  });

  const hitStrokeWidth = computed(() => Math.max(14, strokeWidth.value * 4));

  const handleRadius = computed(() => {
    const baseRadius = !currentDoc.value ? 5 : Math.max(5, currentDoc.value.imageWidth / 85);
    return Math.round(baseRadius * 0.5 * 100) / 100;
  });

  const stageHintText = computed(() => {
    if (!currentDoc.value) {
      return '进入目录后开始标注。';
    }
    return '右键菜单可新建矩形；Ctrl + 滚轮 / +/- 缩放，Ctrl + 0 适应窗口；按住空格或中键拖动画面。';
  });

  const stageScrollClasses = computed(() => ({
    'is-pan-ready': Boolean(currentDoc.value) && isSpacePressed.value && !activePan.value,
    'is-panning': Boolean(activePan.value),
  }));

  const normalizeZoomPercent = (value: number, options?: { snap?: boolean }) => {
    if (!Number.isFinite(value)) {
      return 100;
    }
    const normalized = options?.snap === false
      ? Math.round(Number(value))
      : Math.round(Number(value) / ZOOM_STEP) * ZOOM_STEP;
    return clampNumber(normalized, MIN_ZOOM_PERCENT, MAX_ZOOM_PERCENT);
  };

  const readStageViewportSize = (): StageViewportSize => {
    const scrollContainer = stageScrollRef.value;
    if (!scrollContainer || typeof window === 'undefined') {
      return { width: 0, height: 0 };
    }

    const style = window.getComputedStyle(scrollContainer);
    const paddingX = (Number.parseFloat(style.paddingLeft) || 0) + (Number.parseFloat(style.paddingRight) || 0);
    const paddingY = (Number.parseFloat(style.paddingTop) || 0) + (Number.parseFloat(style.paddingBottom) || 0);
    return {
      width: Math.max(0, scrollContainer.clientWidth - paddingX),
      height: Math.max(0, scrollContainer.clientHeight - paddingY),
    };
  };

  const updateStageViewportSize = () => {
    const nextSize = readStageViewportSize();
    if (
      stageViewportSize.value.width === nextSize.width
      && stageViewportSize.value.height === nextSize.height
    ) {
      return;
    }
    stageViewportSize.value = nextSize;
  };

  const centerStageViewport = () => {
    const scrollContainer = stageScrollRef.value;
    if (!scrollContainer) return;
    scrollContainer.scrollLeft = Math.max(0, (scrollContainer.scrollWidth - scrollContainer.clientWidth) / 2);
    scrollContainer.scrollTop = Math.max(0, (scrollContainer.scrollHeight - scrollContainer.clientHeight) / 2);
  };

  const computeFitZoomPercent = () => {
    if (!currentDoc.value || stageViewportSize.value.width <= 0 || stageViewportSize.value.height <= 0) {
      return 100;
    }
    const scale = Math.min(
      stageViewportSize.value.width / currentDoc.value.imageWidth,
      stageViewportSize.value.height / currentDoc.value.imageHeight
    );
    return normalizeZoomPercent(scale * 100, { snap: false });
  };

  const fitStageToViewport = async () => {
    if (!currentDoc.value) return;
    updateStageViewportSize();
    zoomMode.value = 'fit';
    zoomPercent.value = computeFitZoomPercent();
    await nextTick();
    centerStageViewport();
  };

  const setZoomPercent = async (
    value: number,
    options?: {
      anchorClientX?: number;
      anchorClientY?: number;
      snap?: boolean;
      nextMode?: ZoomMode;
    }
  ) => {
    const nextZoom = normalizeZoomPercent(value, { snap: options?.snap });
    const currentZoom = normalizeZoomPercent(zoomPercent.value, { snap: false });
    if (nextZoom === currentZoom) {
      zoomPercent.value = currentZoom;
      if (options?.nextMode) {
        zoomMode.value = options.nextMode;
      }
      return;
    }

    const scrollContainer = stageScrollRef.value;
    const stageElement = stageRef.value;
    if (!scrollContainer || !stageElement || !currentDoc.value) {
      zoomPercent.value = nextZoom;
      if (options?.nextMode) {
        zoomMode.value = options.nextMode;
      }
      return;
    }

    const containerRect = scrollContainer.getBoundingClientRect();
    const currentStageRect = stageElement.getBoundingClientRect();
    const requestedAnchorClientX = options?.anchorClientX ?? (containerRect.left + containerRect.width / 2);
    const requestedAnchorClientY = options?.anchorClientY ?? (containerRect.top + containerRect.height / 2);
    const isAnchorInsideStage =
      requestedAnchorClientX >= currentStageRect.left
      && requestedAnchorClientX <= currentStageRect.right
      && requestedAnchorClientY >= currentStageRect.top
      && requestedAnchorClientY <= currentStageRect.bottom;
    const anchorClientX = isAnchorInsideStage
      ? requestedAnchorClientX
      : (currentStageRect.left + currentStageRect.width / 2);
    const anchorClientY = isAnchorInsideStage
      ? requestedAnchorClientY
      : (currentStageRect.top + currentStageRect.height / 2);
    const currentScale = currentZoom / 100;
    const nextScale = nextZoom / 100;
    const imageX = clampNumber((anchorClientX - currentStageRect.left) / currentScale, 0, currentDoc.value.imageWidth);
    const imageY = clampNumber((anchorClientY - currentStageRect.top) / currentScale, 0, currentDoc.value.imageHeight);
    const previousScrollLeft = scrollContainer.scrollLeft;
    const previousScrollTop = scrollContainer.scrollTop;

    if (options?.nextMode) {
      zoomMode.value = options.nextMode;
    }
    zoomPercent.value = nextZoom;
    await nextTick();

    const nextStageRect = stageElement.getBoundingClientRect();
    const nextAnchorClientX = nextStageRect.left + imageX * nextScale;
    const nextAnchorClientY = nextStageRect.top + imageY * nextScale;

    scrollContainer.scrollLeft = Math.max(0, previousScrollLeft + (nextAnchorClientX - anchorClientX));
    scrollContainer.scrollTop = Math.max(0, previousScrollTop + (nextAnchorClientY - anchorClientY));
  };

  const handleZoomSliderChange = (value: number | number[]) => {
    if (typeof value === 'number') void setZoomPercent(value, { nextMode: 'manual' });
  };

  const zoomIn = (options?: { anchorClientX?: number; anchorClientY?: number }) => {
    void setZoomPercent(zoomPercent.value + ZOOM_STEP, {
      ...options,
      nextMode: 'manual',
    });
  };

  const zoomOut = (options?: { anchorClientX?: number; anchorClientY?: number }) => {
    void setZoomPercent(zoomPercent.value - ZOOM_STEP, {
      ...options,
      nextMode: 'manual',
    });
  };

  const resetZoom = () => {
    void fitStageToViewport();
  };

  const handleStageWheel = (event: WheelEvent) => {
    closeStageContextMenu();
    if (!(event.ctrlKey || event.metaKey)) {
      return;
    }

    event.preventDefault();
    if (event.deltaY > 0) {
      zoomOut({ anchorClientX: event.clientX, anchorClientY: event.clientY });
      return;
    }
    zoomIn({ anchorClientX: event.clientX, anchorClientY: event.clientY });
  };

  const beginPan = (event: MouseEvent) => {
    const scrollContainer = stageScrollRef.value;
    if (!scrollContainer) return;

    activePan.value = {
      startClientX: event.clientX,
      startClientY: event.clientY,
      startScrollLeft: scrollContainer.scrollLeft,
      startScrollTop: scrollContainer.scrollTop,
    };
    if (scrollContainer.scrollWidth > scrollContainer.clientWidth || scrollContainer.scrollHeight > scrollContainer.clientHeight) {
      zoomMode.value = 'manual';
    }
    document.addEventListener('mousemove', handleWindowPanMove);
    document.addEventListener('mouseup', handleWindowPanUp);
  };

  function handleWindowPanMove(event: MouseEvent) {
    const scrollContainer = stageScrollRef.value;
    if (!activePan.value || !scrollContainer) return;

    const deltaX = event.clientX - activePan.value.startClientX;
    const deltaY = event.clientY - activePan.value.startClientY;
    scrollContainer.scrollLeft = Math.max(0, activePan.value.startScrollLeft - deltaX);
    scrollContainer.scrollTop = Math.max(0, activePan.value.startScrollTop - deltaY);
  }

  function handleWindowPanUp() {
    stopPan();
  }

  const stopPan = () => {
    activePan.value = null;
    document.removeEventListener('mousemove', handleWindowPanMove);
    document.removeEventListener('mouseup', handleWindowPanUp);
  };

  const handleStageViewportMouseDown = (event: MouseEvent) => {
    closeStageContextMenu();
    if (!currentDoc.value) return;
    const shouldPan = event.button === 1 || (event.button === 0 && isSpacePressed.value);
    if (!shouldPan) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    beginPan(event);
  };

  const closeStageContextMenu = () => {
    if (stageContextMenu.value.visible) stageContextMenu.value = { ...stageContextMenu.value, visible: false, imagePoint: null };
  };

  const openStageContextMenu = (event: MouseEvent) => {
    if (!currentDoc.value) return;
    const point = getPointerInImage(event);
    if (!point) {
      closeStageContextMenu();
      return;
    }

    const padding = 12;
    const menuWidth = 144;
    const menuHeight = 48;
    const maxLeft = typeof window === 'undefined'
      ? event.clientX
      : Math.max(padding, window.innerWidth - menuWidth - padding);
    const maxTop = typeof window === 'undefined'
      ? event.clientY
      : Math.max(padding, window.innerHeight - menuHeight - padding);

    stageContextMenu.value = {
      visible: true,
      clientX: clampNumber(event.clientX, padding, maxLeft),
      clientY: clampNumber(event.clientY, padding, maxTop),
      imagePoint: point,
    };
  };

  const handleStageContextMenu = (event: MouseEvent) => {
    if (!currentDoc.value) return;
    event.preventDefault();
    event.stopPropagation();
    openStageContextMenu(event);
  };

  const bindStageResizeObserver = () => {
    stageResizeObserver?.disconnect();
    stageResizeObserver = null;

    if (typeof ResizeObserver === 'undefined' || !stageScrollRef.value) {
      updateStageViewportSize();
      return;
    }

    updateStageViewportSize();
    stageResizeObserver = new ResizeObserver(() => {
      updateStageViewportSize();
    });
    stageResizeObserver.observe(stageScrollRef.value);
  };

  const roundCoordinate = (value: number) => Math.round(value);
  const clonePoint = (point: Point): Point => ({ x: roundCoordinate(point.x), y: roundCoordinate(point.y) });
  const clonePoints = (points: Point[]) => points.map(clonePoint);

  const normalizeRect = (rect: Rect): Rect => ({
    x1: roundCoordinate(Math.min(rect.x1, rect.x2)),
    y1: roundCoordinate(Math.min(rect.y1, rect.y2)),
    x2: roundCoordinate(Math.max(rect.x1, rect.x2)),
    y2: roundCoordinate(Math.max(rect.y1, rect.y2)),
  });

  const ensureRectWithinBounds = (rect: Rect, width: number, height: number): Rect => ({
    x1: roundCoordinate(clampNumber(rect.x1, 0, width)),
    y1: roundCoordinate(clampNumber(rect.y1, 0, height)),
    x2: roundCoordinate(clampNumber(rect.x2, 0, width)),
    y2: roundCoordinate(clampNumber(rect.y2, 0, height)),
  });

  const toPoint = (value: unknown): Point | null => {
    if (!Array.isArray(value) || value.length < 2) return null;
    const x = Number(value[0]);
    const y = Number(value[1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
    return { x: roundCoordinate(x), y: roundCoordinate(y) };
  };

  const normalizeShapeType = (value: unknown): SupportedShapeType | null => {
    if (value === 'rectangle' || value === 'polygon' || value === 'circle' || value === 'line' || value === 'linestrip') {
      return value;
    }
    return null;
  };

  const clampPointWithinBounds = (point: Point, width: number, height: number): Point => ({
    x: roundCoordinate(clampNumber(point.x, 0, width)),
    y: roundCoordinate(clampNumber(point.y, 0, height)),
  });

  const getRectangleRect = (shape: Pick<EditableShape, 'points'>): Rect => {
    const [firstPoint, secondPoint] = shape.points;
    if (!firstPoint || !secondPoint) {
      return { x1: 0, y1: 0, x2: 0, y2: 0 };
    }
    return normalizeRect({
      x1: firstPoint.x,
      y1: firstPoint.y,
      x2: secondPoint.x,
      y2: secondPoint.y,
    });
  };

  const getCircleGeometry = (shape: Pick<EditableShape, 'points'>) => {
    const [centerPoint, radiusPoint] = shape.points;
    if (!centerPoint || !radiusPoint) {
      return { cx: 0, cy: 0, r: 0 };
    }
    return {
      cx: centerPoint.x,
      cy: centerPoint.y,
      r: Math.hypot(radiusPoint.x - centerPoint.x, radiusPoint.y - centerPoint.y),
    };
  };

  const getShapeSvgPoints = (shape: Pick<EditableShape, 'points'>) =>
    shape.points.map((point) => `${point.x},${point.y}`).join(' ');

  const validateShapePoints = (
    shapeType: SupportedShapeType,
    points: Point[]
  ): { ok: true } | { ok: false; message: string } => {
    const fixedPointCount = SHAPE_FIXED_POINT_COUNTS[shapeType];
    if (fixedPointCount && points.length !== fixedPointCount) {
      return { ok: false, message: `${SHAPE_TYPE_LABELS[shapeType]}需要 ${fixedPointCount} 个点` };
    }

    const minPointCount = SHAPE_MIN_POINT_COUNTS[shapeType];
    if (points.length < minPointCount) {
      return { ok: false, message: `${SHAPE_TYPE_LABELS[shapeType]}至少需要 ${minPointCount} 个点` };
    }

    if (shapeType === 'rectangle') {
      const rect = getRectangleRect({ points });
      if ((rect.x2 - rect.x1) <= 0 || (rect.y2 - rect.y1) <= 0) {
        return { ok: false, message: '矩形需要两个不同的对角点' };
      }
    }

    if (shapeType === 'circle') {
      const { r } = getCircleGeometry({ points });
      if (r <= 0) {
        return { ok: false, message: '圆形需要圆心和有效的圆周点' };
      }
    }

    if (shapeType === 'line') {
      const [startPoint, endPoint] = points;
      if (!startPoint || !endPoint || (startPoint.x === endPoint.x && startPoint.y === endPoint.y)) {
        return { ok: false, message: '线段需要不同的起点和终点' };
      }
    }

    if (shapeType === 'linestrip') {
      const hasDistinctSegment = points.some((point, index) => {
        const nextPoint = points[index + 1];
        return nextPoint && (point.x !== nextPoint.x || point.y !== nextPoint.y);
      });
      if (!hasDistinctSegment) {
        return { ok: false, message: '折线至少需要一段有效线段' };
      }
    }

    if (shapeType === 'polygon') {
      const uniqueVertices = new Set(points.map((point) => `${roundCoordinate(point.x)},${roundCoordinate(point.y)}`));
      if (uniqueVertices.size < 3) {
        return { ok: false, message: '多边形至少需要 3 个不同顶点' };
      }
    }

    return { ok: true };
  };

  const normalizeShapeLabelFieldText = (value: unknown) => {
    if (typeof value === 'string') {
      return value;
    }
    if (value == null) {
      return '';
    }
    if (Array.isArray(value) || isRecord(value)) {
      try {
        return JSON.stringify(value);
      } catch {
        return String(value);
      }
    }
    return String(value);
  };

  const createShapeLabelFieldItem = (
    key: unknown = '',
    type: unknown = 'string',
    value: unknown = ''
  ): ShapeLabelFieldItem => {
    return {
      localId: createShapeLabelFieldId(),
      key: typeof key === 'string' ? key : '',
      type: 'string',
      value: normalizeShapeLabelFieldText(value),
    };
  };

  const shapeLabelExtrasToFieldItems = (extras: Record<string, unknown>) =>
    Object.entries(extras).map(([key, value]) =>
      createShapeLabelFieldItem(key, 'string', value)
    );

  const serializeShapeLabelFieldValue = (
    _type: ShapeLabelFieldType,
    value: unknown
  ): { ok: true; value: ShapeLabelFieldStoredValue } | { ok: false; message: string } => {
    return { ok: true, value: normalizeShapeLabelFieldText(value) };
  };

  const validateShapeLabelFieldItems = (items: ShapeLabelFieldItem[]): ShapeLabelFieldValidationError[] => {
    const errors: ShapeLabelFieldValidationError[] = [];
    const keyCounts = new Map<string, number>();

    for (const item of items) {
      const key = item.key.trim();
      if (key) {
        keyCounts.set(key, (keyCounts.get(key) ?? 0) + 1);
      }
    }

    for (const item of items) {
      const key = item.key.trim();
      if (!key) {
        errors.push({
          fieldLocalId: item.localId,
          message: '自定义属性名不能为空',
        });
        continue;
      }

      if ((keyCounts.get(key) ?? 0) > 1) {
        errors.push({
          fieldLocalId: item.localId,
          message: `属性名“${key}”重复`,
        });
      }

      const serialized = serializeShapeLabelFieldValue(item.type, item.value);
      if (!serialized.ok) {
        errors.push({
          fieldLocalId: item.localId,
          message: `${key}: ${serialized.message}`,
        });
      }
    }

    return errors;
  };

  const collectDocumentLabelFieldValidationErrors = (doc: LabelmeDocument): DocumentLabelFieldValidationError[] => {
    const errors: DocumentLabelFieldValidationError[] = [];
    doc.editableShapes.forEach((shape, shapeIndex) => {
      for (const error of validateShapeLabelFieldItems(shape.labelFields)) {
        errors.push({
          ...error,
          shapeId: shape.id,
          shapeIndex,
        });
      }
    });
    return errors;
  };

  const collectDocumentShapeValidationErrors = (doc: LabelmeDocument): DocumentShapeValidationError[] => {
    const errors: DocumentShapeValidationError[] = [];
    doc.editableShapes.forEach((shape, shapeIndex) => {
      const validation = validateShapePoints(shape.shapeType, shape.points);
      if (!validation.ok) {
        errors.push({
          shapeId: shape.id,
          shapeIndex,
          message: validation.message,
        });
      }
    });
    return errors;
  };

  const shapeLabelFieldItemsToObject = (items: ShapeLabelFieldItem[]) => {
    const extras: Record<string, unknown> = {};
    for (const item of items) {
      const key = item.key.trim();
      if (!key) continue;
      const serialized = serializeShapeLabelFieldValue(item.type, item.value);
      if (!serialized.ok) continue;
      extras[key] = serialized.value;
    }
    return extras;
  };

  const parseShapeLabel = (
    rawLabel: string
  ): { text: string; mode: LabelMode; extras: Record<string, unknown> } => {
    if (!rawLabel) {
      return {
        text: '',
        mode: 'json',
        extras: { score: -1 },
      };
    }

    try {
      const parsed = JSON.parse(rawLabel);
      if (isRecord(parsed)) {
        const { text, ...rest } = parsed;
        return {
          text: typeof text === 'string' ? text : normalizeShapeLabelFieldText(text),
          mode: 'json',
          extras: rest,
        };
      }
    } catch {
      // Keep plain label text.
    }

    return {
      text: rawLabel,
      mode: 'plain',
      extras: {},
    };
  };

  const encodeShapeLabel = (shape: EditableShape) => {
    const labelExtras = shapeLabelFieldItemsToObject(shape.labelFields);
    if (shape.labelMode === 'plain' && !Object.keys(labelExtras).length) {
      return shape.labelText;
    }

    return JSON.stringify({
      text: shape.labelText,
      ...labelExtras,
    });
  };

  const normalizeEditableShape = (value: unknown): EditableShape | null => {
    if (!isRecord(value)) {
      return null;
    }

    const shapeType = normalizeShapeType(value.shape_type);
    if (!shapeType) {
      return null;
    }

    const rawPoints = Array.isArray(value.points) ? value.points : [];
    const normalizedPoints = rawPoints.map(toPoint);
    if (!normalizedPoints.length || normalizedPoints.some((point) => !point)) {
      return null;
    }

    const points = normalizedPoints.filter((point): point is Point => Boolean(point));
    const pointValidation = validateShapePoints(shapeType, points);
    if (!pointValidation.ok) {
      return null;
    }

    const rawLabel = typeof value.label === 'string' ? value.label : '';
    const parsedLabel = parseShapeLabel(rawLabel);

    return {
      id: createShapeId(),
      shapeType,
      labelText: parsedLabel.text,
      labelMode: parsedLabel.mode,
      labelFields: shapeLabelExtrasToFieldItems(parsedLabel.extras),
      points: clonePoints(points),
      flags: isRecord(value.flags) ? { ...value.flags } : {},
      groupId: value.group_id ?? null,
      originalShape: { ...value },
    };
  };

  const createEmptyDocument = (
    imageFilename: string,
    imageWidth: number,
    imageHeight: number
  ): LabelmeDocument => ({
    version: '5.1.7',
    flags: {},
    imagePath: imageFilename,
    imageData: null,
    imageWidth,
    imageHeight,
    extras: {},
    editableShapes: [],
    shapeOrder: [],
    defaultLabelMode: 'json',
    unsupportedShapeCount: 0,
  });

  const createOcrPlaceholderDocument = (sourceDoc: LabelmeDocument): LabelmeDocument => ({
    version: sourceDoc.version,
    flags: { ...sourceDoc.flags },
    imagePath: sourceDoc.imagePath,
    imageData: null,
    imageWidth: sourceDoc.imageWidth,
    imageHeight: sourceDoc.imageHeight,
    extras: { ...sourceDoc.extras },
    editableShapes: [],
    shapeOrder: [],
    defaultLabelMode: sourceDoc.defaultLabelMode,
    unsupportedShapeCount: 0,
  });

  const buildDocumentFromValue = (
    rawValue: unknown,
    imageFilename: string,
    imageWidth: number,
    imageHeight: number
  ): LabelmeDocument => {
    if (!isRecord(rawValue)) {
      return createEmptyDocument(imageFilename, imageWidth, imageHeight);
    }
    const parsed = rawValue;

    const sourceShapes = Array.isArray(parsed.shapes) ? parsed.shapes : [];
    const editableShapes: EditableShape[] = [];
    const shapeOrder: ShapeOrderEntry[] = [];
    let defaultLabelMode: LabelMode = 'json';

    for (const sourceShape of sourceShapes) {
      const normalizedShape = normalizeEditableShape(sourceShape);
      if (normalizedShape) {
        editableShapes.push(normalizedShape);
        shapeOrder.push({ kind: 'editable', id: normalizedShape.id });
        if (normalizedShape.labelMode === 'plain') {
          defaultLabelMode = 'plain';
        }
        continue;
      }

      if (isRecord(sourceShape)) {
        shapeOrder.push({ kind: 'passthrough', shape: { ...sourceShape } });
      }
    }

    const extras = { ...parsed };
    delete extras.version;
    delete extras.flags;
    delete extras.shapes;
    delete extras.imagePath;
    delete extras.imageData;
    delete extras.imageWidth;
    delete extras.imageHeight;

    return {
      version: typeof parsed.version === 'string' ? parsed.version : '5.1.7',
      flags: isRecord(parsed.flags) ? { ...parsed.flags } : {},
      imagePath: typeof parsed.imagePath === 'string' ? parsed.imagePath : imageFilename,
      imageData: null,
      imageWidth,
      imageHeight,
      extras,
      editableShapes,
      shapeOrder,
      defaultLabelMode,
      unsupportedShapeCount: shapeOrder.filter((entry) => entry.kind === 'passthrough').length,
    };
  };

  const buildDocumentFromText = (
    rawText: string,
    imageFilename: string,
    imageWidth: number,
    imageHeight: number
  ): LabelmeDocument => {
    if (!rawText.trim()) {
      return createEmptyDocument(imageFilename, imageWidth, imageHeight);
    }

    const parsed = JSON.parse(rawText);
    return buildDocumentFromValue(parsed, imageFilename, imageWidth, imageHeight);
  };

  const buildPayloadFromDocument = (doc: LabelmeDocument, item: LabelmeItem) => {
    const editableById = new Map(doc.editableShapes.map((shape) => [shape.id, shape]));
    const shapes = doc.shapeOrder
      .map((entry) => {
        if (entry.kind === 'passthrough') {
          return entry.shape;
        }

        const shape = editableById.get(entry.id);
        if (!shape) return null;

        return {
          ...(shape.originalShape ? { ...shape.originalShape } : {}),
          label: encodeShapeLabel(shape),
          points: shape.points.map((point) => [roundCoordinate(point.x), roundCoordinate(point.y)]),
          group_id: shape.groupId ?? null,
          shape_type: shape.shapeType,
          flags: shape.flags ?? {},
        };
      })
      .filter(Boolean);

    return {
      ...doc.extras,
      version: doc.version,
      flags: doc.flags,
      shapes,
      imagePath: item.name,
      imageData: null,
      imageHeight: doc.imageHeight,
      imageWidth: doc.imageWidth,
    };
  };

  const loadImageResourceFromBlob = async (blob: Blob) => {
    const url = URL.createObjectURL(blob);
    try {
      const dimensions = await new Promise<{ width: number; height: number }>((resolve, reject) => {
        const image = new Image();
        image.onload = () => resolve({
          width: image.naturalWidth || image.width,
          height: image.naturalHeight || image.height,
        });
        image.onerror = () => reject(new Error('Failed to decode image'));
        image.src = url;
      });

      return {
        url,
        width: dimensions.width,
        height: dimensions.height,
      };
    } catch (error) {
      URL.revokeObjectURL(url);
      throw error;
    }
  };

  const replaceCurrentImageUrl = (nextUrl: string) => {
    if (currentImageUrl.value) {
      URL.revokeObjectURL(currentImageUrl.value);
    }
    currentImageUrl.value = nextUrl;
  };

  const setCurrentSourceDirty = (dirty: boolean) => {
    if (annotationSourceMode.value === 'ocr') {
      currentOcrDirty.value = dirty;
    } else {
      currentLabelmeDirty.value = dirty;
    }
  };

  const syncSelectedShapeForCurrentDoc = () => {
    const doc = currentDoc.value;
    if (!doc) {
      selectedShapeId.value = '';
      return;
    }
    if (selectedShapeId.value && doc.editableShapes.some((shape) => shape.id === selectedShapeId.value)) {
      return;
    }
    selectedShapeId.value = doc.editableShapes[0]?.id ?? '';
  };

  const clearCurrentDocument = () => {
    stopPan();
    stopDrag();
    ++ocrLoadVersion;
    currentLabelmeDoc.value = null;
    currentOcrDoc.value = null;
    selectedShapeId.value = '';
    draftRect.value = null;
    zoomMode.value = 'fit';
    zoomPercent.value = 100;
    isSpacePressed.value = false;
    toolMode.value = 'select';
    currentLabelmeDirty.value = false;
    currentOcrDirty.value = false;
    currentOcrStatus.value = 'idle';
    currentOcrError.value = '';
    if (currentImageUrl.value) {
      URL.revokeObjectURL(currentImageUrl.value);
      currentImageUrl.value = '';
    }
  };

  const updateItemCache = (item: LabelmeItem, doc: LabelmeDocument, rawText?: string) => {
    binding.onCache(item, {
      shapeCount: doc.editableShapes.length + doc.unsupportedShapeCount,
      ...(rawText === undefined ? {} : { searchContent: labelmeSearchContent(rawText) }),
    });
  };

  const getShapeById = (shapeId: string) =>
    currentDoc.value?.editableShapes.find((shape) => shape.id === shapeId) ?? null;

  const markDirty = () => {
    editVersion += 1;
    documentRevision.value += 1;
    setCurrentSourceDirty(true);
    if (annotationSourceMode.value === 'labelme' && currentLabelmeDoc.value) {
      updateItemCache(currentItem.value, currentLabelmeDoc.value);
    }
  };

  const confirmDiscardUnsavedChanges = (reason: string) => {
    if (!currentLabelmeDirty.value) return true;
    return window.confirm(`当前真实标注未保存，${reason}会丢失修改。是否继续？`);
  };

  const confirmOverwriteCurrentOcrEdits = () => {
    if (!currentOcrDirty.value) return true;
    return window.confirm('重新识别会覆盖当前 OCR 临时修改。是否继续？');
  };

  const applyActiveDocumentState = () => {
    selectedShapeId.value = currentDoc.value?.editableShapes[0]?.id ?? '';
    toolMode.value = 'select';
    draftRect.value = null;
  };

  const ensureOcrDocument = async (
    options: { force?: boolean; showErrorMessage?: boolean } = {}
  ) => {
    const { entryId, item } = state.value;
    const signal = itemSignal();
    if (isLoadingItem.value || signal.aborted) return;
    if (!options.force && currentOcrStatus.value === 'ready') {
      syncSelectedShapeForCurrentDoc();
      return;
    }
    if (!options.force && isLoadingOcr.value) return;
    if (options.force && !confirmOverwriteCurrentOcrEdits()) {
      return;
    }

    const requestVersion = ++ocrLoadVersion;
    currentOcrStatus.value = 'loading';
    currentOcrError.value = '';
    isLoadingOcr.value = true;
    if (!currentOcrDoc.value && currentLabelmeDoc.value) {
      currentOcrDoc.value = createOcrPlaceholderDocument(currentLabelmeDoc.value);
      currentOcrDirty.value = false;
    }

    try {
      const response = await fetchDeviceFileOcrPreview(entryId, {
        absolute_path: item.absolutePath,
        shape_type: DEFAULT_OCR_SHAPE_TYPE,
      }, signal);
      if (signal.aborted || requestVersion !== ocrLoadVersion
        || normalizeComparablePath(item.absolutePath) !== normalizeComparablePath(response.absolute_path)) {
        return;
      }

      const nextDoc = buildDocumentFromValue(
        response.document,
        currentItem.value.name,
        currentLabelmeDoc.value?.imageWidth ?? currentItem.value.width ?? 0,
        currentLabelmeDoc.value?.imageHeight ?? currentItem.value.height ?? 0
      );
      currentOcrDoc.value = nextDoc;
      currentOcrDirty.value = false;
      currentOcrStatus.value = 'ready';
      if (annotationSourceMode.value === 'ocr') {
        applyActiveDocumentState();
        await nextTick();
        bindStageResizeObserver();
        syncSelectedShapeForCurrentDoc();
      }
    } catch (error: any) {
      if (signal.aborted || requestVersion !== ocrLoadVersion) {
        return;
      }
      currentOcrStatus.value = 'error';
      currentOcrError.value = errorMessage(error) || 'OCR 识别失败';
      if (options.showErrorMessage !== false) {
        notifications.error(currentOcrError.value);
      }
    } finally {
      if (requestVersion === ocrLoadVersion) {
        isLoadingOcr.value = false;
      }
    }
  };

  const rerunCurrentOcr = async () => {
    await ensureOcrDocument({ force: true });
  };

  const handleAnnotationSourceModeChange = async (nextMode: unknown) => {
    const normalizedMode = nextMode === 'ocr' ? 'ocr' : 'labelme';
    if (normalizedMode === annotationSourceMode.value) {
      return;
    }
    annotationSourceMode.value = normalizedMode;
    binding.onModeChange(normalizedMode);
    applyActiveDocumentState();
    if (normalizedMode === 'ocr') {
      await ensureOcrDocument();
    } else {
      syncSelectedShapeForCurrentDoc();
    }
  };

  function itemSignal() {
    return AbortSignal.any([binding.signal, itemRequest.signal]);
  }

  const openCurrentItem = async () => {
    itemRequest.abort();
    itemRequest = new AbortController();
    clearCurrentDocument();
    isLoadingOcr.value = false;
    isSaving.value = false;
    isRenamingLabelmeItem.value = false;
    const { entryId, item } = state.value;
    const signal = itemSignal();
    if (signal.aborted) return;

    isLoadingItem.value = true;
    let imageUrl = '';
    try {
      const [blob, jsonText] = await Promise.all([
        fetchDeviceFileBlob(entryId, { absolute_path: item.absolutePath }, signal),
        fetchDeviceFileText(entryId, { absolute_path: item.jsonAbsolutePath }, signal)
          .then(result => result.text)
          .catch(error => {
            if (error?.response?.status === 404) return '';
            throw error;
          }),
      ]);
      signal.throwIfAborted();
      const image = await loadImageResourceFromBlob(blob);
      imageUrl = image.url;
      signal.throwIfAborted();
      const doc = buildDocumentFromText(jsonText, item.name, image.width, image.height);
      replaceCurrentImageUrl(imageUrl);
      imageUrl = '';
      currentLabelmeDoc.value = doc;
      if (annotationSourceMode.value === 'ocr') currentOcrDoc.value = createOcrPlaceholderDocument(doc);
      applyActiveDocumentState();
      updateItemCache(item, doc, jsonText);
      await nextTick();
      if (signal.aborted) return;
      bindStageResizeObserver();
      await fitStageToViewport();
      if (!signal.aborted && annotationSourceMode.value === 'ocr') {
        isLoadingItem.value = false;
        void ensureOcrDocument({ showErrorMessage: false });
      }
    } catch (error) {
      if (!signal.aborted) notifications.error('加载图片或标注失败');
    } finally {
      if (imageUrl) URL.revokeObjectURL(imageUrl);
      if (!signal.aborted) isLoadingItem.value = false;
    }
  };

  const saveCurrentDocument = async () => {
    const { entryId, item } = state.value;
    const doc = currentLabelmeDoc.value;
    const signal = itemSignal();
    if (!doc || isSaving.value || isRenamingLabelmeItem.value || annotationSourceMode.value !== 'labelme' || signal.aborted) return;
    const version = editVersion;

    const shapeValidationErrors = collectDocumentShapeValidationErrors(doc);
    if (shapeValidationErrors.length) {
      const firstError = shapeValidationErrors[0];
      selectedShapeId.value = firstError.shapeId;
      notifications.error(`保存前请修正第 ${firstError.shapeIndex + 1} 个标注的点集：${firstError.message}`);
      return;
    }

    const labelValidationErrors = collectDocumentLabelFieldValidationErrors(doc);
    if (labelValidationErrors.length) {
      const firstError = labelValidationErrors[0];
      selectedShapeId.value = firstError.shapeId;
      notifications.error(`保存前请修正第 ${firstError.shapeIndex + 1} 个标注的属性：${firstError.message}`);
      return;
    }

    isSaving.value = true;
    try {
      const payload = buildPayloadFromDocument(doc, item);
      const savedText = JSON.stringify(payload, null, 2) + '\n';
      await saveDeviceFileText(entryId, { absolute_path: item.jsonAbsolutePath, text: savedText }, signal);
      if (signal.aborted) return;
      if (version === editVersion) currentLabelmeDirty.value = false;
      updateItemCache(item, doc, savedText);
      notifications.success('标注已保存');
    } catch {
      if (!signal.aborted) notifications.error('保存标注失败');
    } finally {
      if (!signal.aborted) isSaving.value = false;
    }
  };

  const renameCurrentLabelmeItem = async () => {
    const { entryId, path, item } = state.value;
    const signal = itemSignal();
    if (signal.aborted || isLoadingItem.value || isSaving.value || isRenamingLabelmeItem.value || !isAbsolutePath(path)) return;
    if (currentLabelmeDirty.value) {
      notifications.warning('请先保存当前标注，再重命名文件');
      return;
    }

    isRenamingLabelmeItem.value = true;
    let targetRelativePath = '';
    try {
      const target = await requestDialog({
        title: '重命名图片与标注', description: '输入相对当前目录的目标路径，例如 d/e.jpg。图片文件和同名 JSON 会一起移动。',
        value: item.relativePath, confirm: '重命名',
      });
      signal.throwIfAborted();
      if (target === null) return;
      targetRelativePath = target.trim();
      if (!targetRelativePath || isAbsolutePath(targetRelativePath) || targetRelativePath.split(/[\\/]/).some(part => part.trim() === '..')) {
        notifications.warning('请输入当前目录内的相对路径');
        return;
      }

      const execute = (overwrite: boolean) => renameDeviceLabelmeAnnotation(entryId, {
        absolute_path: item.absolutePath,
        base_absolute_path: path,
        target_relative_path: targetRelativePath,
        overwrite,
      }, signal);

      let result;
      try {
        result = await execute(false);
      } catch (error: any) {
        if (signal.aborted || error?.response?.status !== 409) throw error;
        const detail = error.response.data?.detail;
        const overwrite = await requestDialog({
          title: '确认覆盖',
          description: '目标 "' + (detail?.target_relative_path || targetRelativePath) + '" 的图片或标注 JSON 已存在，是否覆盖？',
          confirm: '覆盖',
        });
        signal.throwIfAborted();
        if (overwrite === null) return;
        result = await execute(true);
      }

      if (signal.aborted) return;
      isRenamingLabelmeItem.value = false;
      notifications.success(result.overwritten ? '已覆盖并重命名' : '已重命名');
      binding.onRename(result.target_image_absolute_path);
    } catch (error: any) {
      if (!signal.aborted) {
        notifications.error(error?.response?.data?.detail?.message || '重命名失败');
      }
    } finally {
      if (!signal.aborted) isRenamingLabelmeItem.value = false;
    }
  };

  const openRelativeItem = (offset: number) => binding.onBrowse(offset);

  const selectShape = (shapeId: string) => {
    selectedShapeId.value = shapeId;
    toolMode.value = 'select';
  };

  const toggleDrawMode = () => {
    closeStageContextMenu();
    if (!currentDoc.value) return;
    if (toolMode.value === 'draw') {
      toolMode.value = 'select';
      draftRect.value = null;
      return;
    }
    selectedShapeId.value = '';
    toolMode.value = 'draw';
  };

  const beginRectangleDraw = (point: Point) => {
    draftRect.value = { x1: point.x, y1: point.y, x2: point.x, y2: point.y };
    beginDrag({
      mode: 'draw',
      anchor: point,
      initialPoints: [point],
    });
  };

  const addShape = (rect: Rect) => {
    if (!currentDoc.value) return;
    const normalizedRect = normalizeRect(rect);
    if ((normalizedRect.x2 - normalizedRect.x1) < MIN_RECT_EDGE || (normalizedRect.y2 - normalizedRect.y1) < MIN_RECT_EDGE) {
      return;
    }

    const shape: EditableShape = {
      id: createShapeId(),
      shapeType: 'rectangle',
      labelText: DEFAULT_LABEL_TEXT,
      labelMode: currentDoc.value.defaultLabelMode,
      labelFields: currentDoc.value.defaultLabelMode === 'json'
        ? [createShapeLabelFieldItem('score', 'string', '-1')]
        : [],
      points: [
        { x: normalizedRect.x1, y: normalizedRect.y1 },
        { x: normalizedRect.x2, y: normalizedRect.y2 },
      ],
      flags: {},
      groupId: null,
      originalShape: null,
    };

    currentDoc.value.editableShapes.push(shape);
    currentDoc.value.shapeOrder.push({ kind: 'editable', id: shape.id });
    selectedShapeId.value = shape.id;
    toolMode.value = 'select';
    markDirty();
  };

  const createDefaultRectAtPoint = (point: Point): Rect | null => {
    if (!currentDoc.value) return null;
    const rectWidth = clampNumber(roundCoordinate(currentDoc.value.imageWidth * 0.12), 48, 180);
    const rectHeight = clampNumber(roundCoordinate(currentDoc.value.imageHeight * 0.08), 40, 120);
    const halfWidth = rectWidth / 2;
    const halfHeight = rectHeight / 2;
    return ensureRectWithinBounds(
      normalizeRect({
        x1: point.x - halfWidth,
        y1: point.y - halfHeight,
        x2: point.x + halfWidth,
        y2: point.y + halfHeight,
      }),
      currentDoc.value.imageWidth,
      currentDoc.value.imageHeight
    );
  };

  const createRectangleFromContextMenu = () => {
    const point = stageContextMenu.value.imagePoint;
    closeStageContextMenu();
    if (!point) return;
    const rect = createDefaultRectAtPoint(point);
    if (!rect) return;
    addShape(rect);
  };

  const deleteSelectedShape = () => {
    if (!currentDoc.value || !selectedShape.value) return;
    const targetId = selectedShape.value.id;
    currentDoc.value.editableShapes = currentDoc.value.editableShapes.filter((shape) => shape.id !== targetId);
    currentDoc.value.shapeOrder = currentDoc.value.shapeOrder.filter(
      (entry) => entry.kind !== 'editable' || entry.id !== targetId
    );
    selectedShapeId.value = currentDoc.value.editableShapes[0]?.id ?? '';
    markDirty();
  };

  const updateSelectedShapeLabel = (value: string | number) => {
    if (!selectedShape.value) return;
    selectedShape.value.labelText = String(value ?? '');
    markDirty();
  };

  const updateField = (item: ShapeLabelFieldItem, field: 'key' | 'value', value: string) => {
    item[field] = value;
    markDirty();
  };

  const addSelectedShapeLabelField = () => {
    if (!selectedShape.value) return;
    selectedShape.value.labelFields.push(createShapeLabelFieldItem());
    markDirty();
  };

  const removeSelectedShapeLabelField = (index: number) => {
    if (!selectedShape.value) return;
    selectedShape.value.labelFields.splice(index, 1);
    markDirty();
  };

  const moveSelectedShapeLabelField = (oldIndex: number, newIndex: number) => {
    if (!selectedShape.value) return;
    const reordered = [...selectedShape.value.labelFields];
    const [moved] = reordered.splice(oldIndex, 1);
    if (!moved) return;
    reordered.splice(newIndex, 0, moved);
    selectedShape.value.labelFields = reordered;
    markDirty();
  };

  const canAppendPointToShape = (shape: EditableShape | null) =>
    shape?.shapeType === 'polygon' || shape?.shapeType === 'linestrip';

  const canRemovePointFromShape = (shape: EditableShape, pointIndex: number) =>
    pointIndex >= 0 && pointIndex < shape.points.length && shape.points.length > SHAPE_MIN_POINT_COUNTS[shape.shapeType];

  const selectedShapeCanAppendPoint = computed(() => canAppendPointToShape(selectedShape.value));

  const getSuggestedNextPoint = (shape: EditableShape, width: number, height: number): Point => {
    const lastPoint = shape.points[shape.points.length - 1] ?? { x: width / 2, y: height / 2 };
    const previousPoint = shape.points[shape.points.length - 2] ?? null;
    if (!previousPoint) {
      return clampPointWithinBounds({ x: lastPoint.x + 24, y: lastPoint.y + 24 }, width, height);
    }

    const deltaX = Math.abs(lastPoint.x - previousPoint.x) < 1 ? 24 : (lastPoint.x - previousPoint.x);
    const deltaY = Math.abs(lastPoint.y - previousPoint.y) < 1 ? 24 : (lastPoint.y - previousPoint.y);
    return clampPointWithinBounds(
      {
        x: lastPoint.x + deltaX,
        y: lastPoint.y + deltaY,
      },
      width,
      height
    );
  };

  const appendPointToSelectedShape = () => {
    if (!selectedShape.value || !currentDoc.value || !canAppendPointToShape(selectedShape.value)) return;
    selectedShape.value.points = [
      ...selectedShape.value.points,
      getSuggestedNextPoint(selectedShape.value, currentDoc.value.imageWidth, currentDoc.value.imageHeight),
    ];
    markDirty();
  };

  const removeSelectedShapePoint = (pointIndex: number) => {
    if (!selectedShape.value || !canRemovePointFromShape(selectedShape.value, pointIndex)) return;
    selectedShape.value.points = selectedShape.value.points.filter((_, index) => index !== pointIndex);
    markDirty();
  };

  const updateSelectedShapePointCoordinate = (
    pointIndex: number,
    axis: ShapeCoordinateAxis,
    value: string | number | null | undefined
  ) => {
    if (!selectedShape.value || !currentDoc.value || value === null || value === undefined) return;
    const numericValue = Number(value);
    if (!Number.isFinite(numericValue)) return;

    const nextPoints = clonePoints(selectedShape.value.points);
    const targetPoint = nextPoints[pointIndex];
    if (!targetPoint) return;
    targetPoint[axis] = roundCoordinate(clampNumber(
      numericValue,
      0,
      axis === 'x' ? currentDoc.value.imageWidth : currentDoc.value.imageHeight
    ));
    selectedShape.value.points = nextPoints;
    markDirty();
  };

  const getPointerInImage = (event: MouseEvent, clamp = false): Point | null => {
    if (!stageRef.value || !currentDoc.value) return null;
    const bounds = stageRef.value.getBoundingClientRect();
    if (bounds.width <= 0 || bounds.height <= 0) return null;

    const relativeX = event.clientX - bounds.left;
    const relativeY = event.clientY - bounds.top;
    if (!clamp && (relativeX < 0 || relativeY < 0 || relativeX > bounds.width || relativeY > bounds.height)) {
      return null;
    }

    const x = (relativeX / bounds.width) * currentDoc.value.imageWidth;
    const y = (relativeY / bounds.height) * currentDoc.value.imageHeight;
    return {
      x: roundCoordinate(clamp ? clampNumber(x, 0, currentDoc.value.imageWidth) : x),
      y: roundCoordinate(clamp ? clampNumber(y, 0, currentDoc.value.imageHeight) : y),
    };
  };

  const stopDrag = () => {
    activeDrag.value = null;
    document.removeEventListener('mousemove', handleWindowMouseMove);
    document.removeEventListener('mouseup', handleWindowMouseUp);
  };

  const beginDrag = (state: DragState) => {
    activeDrag.value = state;
    document.addEventListener('mousemove', handleWindowMouseMove);
    document.addEventListener('mouseup', handleWindowMouseUp);
  };

  const translatePointsWithinBounds = (
    initialPoints: Point[],
    deltaX: number,
    deltaY: number,
    width: number,
    height: number
  ): Point[] => {
    if (!initialPoints.length) return [];
    const minX = Math.min(...initialPoints.map((point) => point.x));
    const maxX = Math.max(...initialPoints.map((point) => point.x));
    const minY = Math.min(...initialPoints.map((point) => point.y));
    const maxY = Math.max(...initialPoints.map((point) => point.y));
    const nextDeltaX = clampNumber(deltaX, -minX, width - maxX);
    const nextDeltaY = clampNumber(deltaY, -minY, height - maxY);
    return initialPoints.map((point) => ({
      x: point.x + nextDeltaX,
      y: point.y + nextDeltaY,
    }));
  };

  const handleStageMouseDown = (event: MouseEvent) => {
    closeStageContextMenu();
    if (!currentDoc.value) return;
    const point = getPointerInImage(event);
    if (!point) return;

    if (toolMode.value !== 'draw' || event.button !== 0) return;
    event.preventDefault();
    beginRectangleDraw(point);
  };

  const handleShapeMouseDown = (shapeId: string, event: MouseEvent) => {
    if (!currentDoc.value || toolMode.value === 'draw' || event.button !== 0) return;
    const point = getPointerInImage(event);
    const shape = getShapeById(shapeId);
    if (!point || !shape) return;

    selectedShapeId.value = shapeId;
    beginDrag({
      mode: 'move',
      shapeId,
      anchor: point,
      initialPoints: clonePoints(shape.points),
    });
  };

  const handleShapePointMouseDown = (shapeId: string, pointIndex: number, event: MouseEvent) => {
    if (!currentDoc.value || toolMode.value === 'draw' || event.button !== 0) return;
    const point = getPointerInImage(event);
    const shape = getShapeById(shapeId);
    if (!point || !shape) return;

    selectedShapeId.value = shapeId;
    beginDrag({
      mode: 'move-point',
      shapeId,
      pointIndex,
      anchor: point,
      initialPoints: clonePoints(shape.points),
    });
  };

  function handleWindowMouseMove(event: MouseEvent) {
    if (!activeDrag.value || !currentDoc.value) return;
    const point = getPointerInImage(event, true);
    if (!point) return;

    if (activeDrag.value.mode === 'draw') {
      draftRect.value = normalizeRect({
        x1: activeDrag.value.anchor.x,
        y1: activeDrag.value.anchor.y,
        x2: point.x,
        y2: point.y,
      });
      return;
    }

    const shape = getShapeById(activeDrag.value.shapeId || '');
    if (!shape) return;

    if (activeDrag.value.mode === 'move') {
      shape.points = translatePointsWithinBounds(
        activeDrag.value.initialPoints,
        point.x - activeDrag.value.anchor.x,
        point.y - activeDrag.value.anchor.y,
        currentDoc.value.imageWidth,
        currentDoc.value.imageHeight
      );
      markDirty();
      return;
    }

    if (activeDrag.value.mode === 'move-point' && typeof activeDrag.value.pointIndex === 'number') {
      const nextPoints = clonePoints(activeDrag.value.initialPoints);
      const targetPoint = nextPoints[activeDrag.value.pointIndex];
      if (!targetPoint) return;
      nextPoints[activeDrag.value.pointIndex] = clampPointWithinBounds(
        point,
        currentDoc.value.imageWidth,
        currentDoc.value.imageHeight
      );
      shape.points = nextPoints;
      markDirty();
    }
  }

  function handleWindowMouseUp() {
    if (activeDrag.value?.mode === 'draw' && draftRect.value) {
      addShape(draftRect.value);
    }
    draftRect.value = null;
    stopDrag();
  }

  const handleWindowKeyDown = (event: KeyboardEvent) => {
    if (dialog.value || event.defaultPrevented) return;
    const target = event.target as HTMLElement | null;
    const isEditingText =
      !!target &&
      (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);

    if (!isEditingText && event.code === 'Space') {
      isSpacePressed.value = true;
      event.preventDefault();
      return;
    }

    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      void saveCurrentDocument();
      return;
    }

    if (!isEditingText && (event.ctrlKey || event.metaKey) && !event.altKey) {
      if (event.key === '+' || event.key === '=' || event.code === 'NumpadAdd') {
        event.preventDefault();
        zoomIn();
        return;
      }
      if (event.key === '-' || event.key === '_' || event.code === 'NumpadSubtract') {
        event.preventDefault();
        zoomOut();
        return;
      }
      if (event.key === '0' || event.code === 'Numpad0') {
        event.preventDefault();
        resetZoom();
        return;
      }
    }

    if (event.key === 'Escape') {
      if (stageContextMenu.value.visible) {
        closeStageContextMenu();
        return;
      }
      if (toolMode.value === 'draw' || activeDrag.value?.mode === 'draw') {
        toolMode.value = 'select';
        draftRect.value = null;
        stopDrag();
      }
      return;
    }

    if (!isEditingText && event.key === 'Delete') {
      event.preventDefault();
      deleteSelectedShape();
    }
  };

  const handleWindowKeyUp = (event: KeyboardEvent) => {
    if (event.code === 'Space') {
      isSpacePressed.value = false;
    }
  };

  const handleWindowBlur = () => {
    isSpacePressed.value = false;
    closeStageContextMenu();
    stopPan();
  };

  function handleDocumentMouseDown(event: MouseEvent) {
    if (!stageContextMenu.value.visible) return;
    const target = event.target as Node | null;
    if (target && stageContextMenuRef.value?.contains(target)) {
      return;
    }
    closeStageContextMenu();
  }

  function handleBeforeUnload(event: BeforeUnloadEvent) {
    if (!currentLabelmeDirty.value) return;
    event.preventDefault();
    event.returnValue = '';
  }

  watch(stageScrollRef, bindStageResizeObserver, { phase: 'afterRender' });

  watch(
    [
      () => currentDoc.value?.imageWidth ?? 0,
      () => currentDoc.value?.imageHeight ?? 0,
      () => stageViewportSize.value.width,
      () => stageViewportSize.value.height,
      zoomMode,
    ] as const,
    ([imageWidth, imageHeight, viewportWidth, viewportHeight, nextZoomMode]) => {
      if (!imageWidth || !imageHeight || !viewportWidth || !viewportHeight || nextZoomMode !== 'fit') {
        return;
      }
      void fitStageToViewport();
    }
  );

  watch([() => state.value.entryId, () => state.value.item.absolutePath], () => {
    closeStageContextMenu();
    resolveDialog(null);
    void openCurrentItem();
  });
  watch(annotationSourceMode, closeStageContextMenu);

  function mount() {
    void openCurrentItem();
    if (typeof window !== 'undefined') {
      window.addEventListener('keydown', handleWindowKeyDown);
      window.addEventListener('keyup', handleWindowKeyUp);
      window.addEventListener('blur', handleWindowBlur);
      window.addEventListener('beforeunload', handleBeforeUnload);
      document.addEventListener('mousedown', handleDocumentMouseDown);
    }
  }

  function dispose() {
    workspace.dispose();
    itemRequest.abort();
    resolveDialog(null);
    clearTimeout(noticeTimer);
    stopPan();
    stopDrag();
    stageResizeObserver?.disconnect();
    stageResizeObserver = null;
    if (currentImageUrl.value) {
      URL.revokeObjectURL(currentImageUrl.value);
    }
    if (typeof window !== 'undefined') {
      window.removeEventListener('keydown', handleWindowKeyDown);
      window.removeEventListener('keyup', handleWindowKeyUp);
      window.removeEventListener('blur', handleWindowBlur);
      window.removeEventListener('beforeunload', handleBeforeUnload);
      document.removeEventListener('mousedown', handleDocumentMouseDown);
    }
  }

  function getView() {
    void documentRevision.value;
    return {
      item: currentItem.value, doc: currentDoc.value, imageUrl: currentImageUrl.value,
      loading: isLoadingItem.value, saving: isSaving.value, renaming: isRenamingLabelmeItem.value,
      ocrLoading: isLoadingOcr.value, ocrStatus: currentOcrStatus.value, ocrError: currentOcrError.value,
      mode: annotationSourceMode.value, labelme: isLabelmeMode.value, ocr: isOcrMode.value, dirty: isDirty.value,
      hasPrevious: hasPreviousItem.value, hasNext: hasNextItem.value, tool: toolMode.value, zoom: zoomPercent.value,
      selected: selectedShape.value, selectedType: selectedShapeTypeLabel.value, points: selectedShapePointRows.value,
      canAppendPoint: selectedShapeCanAppendPoint.value, fieldErrors: selectedShapeLabelFieldErrors.value,
      draft: draftRect.value, stageStyle: stageStyle.value, workspaceStyle: stageWorkspaceStyle.value,
      contextStyle: stageContextMenuStyle.value, menu: stageContextMenu.value.visible, stageHint: stageHintText.value,
      panReady: stageScrollClasses.value['is-pan-ready'], panning: stageScrollClasses.value['is-panning'],
      strokeWidth: strokeWidth.value, hitStrokeWidth: hitStrokeWidth.value, handleRadius: handleRadius.value,
      notice: notice.value, dialog: dialog.value,
    };
  }

  return {
    mount, dispose, getView, watchView: (render: (view: ReturnType<typeof getView>) => void) => watch(getView, render),
    update: (next: LabelmeEditorState) => { state.value = next; },
    confirmDiscard: confirmDiscardUnsavedChanges,
    setStage: (element: HTMLDivElement | null) => { stageRef.value = element; },
    setStageScroll: (element: HTMLDivElement | null) => { stageScrollRef.value = element; },
    setStageMenu: (element: HTMLDivElement | null) => { stageContextMenuRef.value = element; },
    handleStageContextMenu, closeStageContextMenu, createRectangleFromContextMenu, handleStageWheel,
    handleStageViewportMouseDown, handleStageMouseDown, handleShapeMouseDown, handleShapePointMouseDown,
    renameCurrentLabelmeItem, openRelativeItem, rerunCurrentOcr, toggleDrawMode, deleteSelectedShape,
    fitStageToViewport, handleZoomSliderChange, saveCurrentDocument, handleAnnotationSourceModeChange,
    getRectangleRect, getCircleGeometry, getShapeSvgPoints, selectShape,
    updateSelectedShapeLabel, addSelectedShapeLabelField, updateField, removeSelectedShapeLabelField,
    moveSelectedShapeLabelField, appendPointToSelectedShape, removeSelectedShapePoint, canRemovePointFromShape,
    updateSelectedShapePointCoordinate, resolveDialog,
  };
}

export type LabelmeEditorController = ReturnType<typeof createLabelmeEditorController>
export type LabelmeEditorView = ReturnType<LabelmeEditorController['getView']>
