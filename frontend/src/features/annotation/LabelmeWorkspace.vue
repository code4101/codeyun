<template>
  <section class="annotation-editor-layout" v-loading="isLoadingItem">
      <section class="annotation-stage-panel panel-card">
        <div class="stage-toolbar">
          <div class="stage-toolbar-main">
            <div class="stage-title-row">
              <div class="stage-title">{{ currentItem?.name || '未选择图片' }}</div>
              <el-tag v-if="isLabelmeMode" size="small" :type="isDirty ? 'warning' : 'success'">
                {{ isDirty ? '未保存' : '已同步' }}
              </el-tag>
              <el-button
                link
                type="primary"
                size="small"
                class="rename-image-button"
                :loading="isRenamingLabelmeItem"
                :disabled="!currentItem || !isLabelmeMode"
                @click="void renameCurrentLabelmeItem()"
              >
                重命名
              </el-button>
            </div>
            <div class="stage-path">
              {{ currentItem?.relativePath || '先选择设备目录与图片' }}
            </div>
            <div class="stage-meta">
              {{ currentDoc ? `${currentDoc.imageWidth} × ${currentDoc.imageHeight}` : '--' }}
            </div>
          </div>

          <div class="stage-toolbar-actions">
            <el-popover placement="bottom" :width="300" trigger="click">
              <template #reference>
                <el-button circle plain>
                  <el-icon><QuestionFilled /></el-icon>
                </el-button>
              </template>
              <div class="help-popover">
                <div>1. 用上面的设备和路径定位目录。</div>
                <div>2. 从上方图片列表切换文件。</div>
                <div>3. 点“新矩形”后在图上拖动，或在图上右键后点“新建矩形”。</div>
                <div>4. `Ctrl + S` 保存，`Delete` 删除，`Esc` 取消新建。</div>
                <div>5. `Ctrl + 滚轮` 或 `Ctrl + +/-` 缩放，`Ctrl + 0` 适应窗口。</div>
                <div>6. 按住空格后拖动画面，或用鼠标中键拖动画面。</div>
              </div>
            </el-popover>
            <el-button :disabled="!hasPreviousItem" @click="void openRelativeItem(-1)">上一张</el-button>
            <el-button :disabled="!hasNextItem" @click="void openRelativeItem(1)">下一张</el-button>
            <el-button
              v-if="isOcrMode"
              :disabled="!currentItem"
              :loading="isLoadingOcr"
              @click="void rerunCurrentOcr()"
            >
              重新识别
            </el-button>
            <el-button
              :type="toolMode === 'draw' ? 'primary' : 'default'"
              :disabled="!currentDoc"
              @click="toggleDrawMode"
            >
              {{ toolMode === 'draw' ? '取消新矩形' : '新矩形' }}
            </el-button>
            <el-button :disabled="!selectedShape" @click="deleteSelectedShape">删除选中</el-button>
            <el-button text class="zoom-fit-button" :disabled="!currentDoc" @click="void fitStageToViewport()">
              适应
            </el-button>
            <div class="zoom-control">
              <span>缩放</span>
              <el-slider
                :model-value="zoomPercent"
                :min="MIN_ZOOM_PERCENT"
                :max="MAX_ZOOM_PERCENT"
                :step="ZOOM_STEP"
                @update:model-value="handleZoomSliderChange"
              />
              <span>{{ zoomPercent }}%</span>
            </div>
            <el-button
              v-if="isLabelmeMode"
              type="primary"
              :disabled="!currentDoc || !isDirty"
              :loading="isSaving"
              @click="void saveCurrentDocument()"
            >
              保存
            </el-button>
          </div>
        </div>

        <div v-if="currentDoc && currentItem && currentImageUrl" class="stage-body">
          <div class="stage-hint">{{ stageHintText }}</div>
          <div
            ref="stageScrollRef"
            class="stage-scroll"
            :class="stageScrollClasses"
            @wheel="handleStageWheel"
            @scroll.passive="closeStageContextMenu"
            @mousedown.capture="handleStageViewportMouseDown"
            v-context-menu.prevent="handleStageContextMenu"
          >
            <div class="stage-workspace" :style="stageWorkspaceStyle">
              <div ref="stageRef" class="annotation-stage" :style="stageStyle" @mousedown="handleStageMouseDown">
                <img class="stage-image" :src="currentImageUrl" :alt="currentItem.name" draggable="false" />

                <svg
                  class="stage-overlay"
                  :viewBox="`0 0 ${currentDoc.imageWidth} ${currentDoc.imageHeight}`"
                  preserveAspectRatio="none"
                >
                  <g v-for="shape in currentDoc.editableShapes" :key="shape.id">
                    <rect
                      v-if="shape.shapeType === 'rectangle'"
                      class="annotation-shape annotation-shape--rectangle"
                      :class="{
                        'is-selected': shape.id === selectedShapeId,
                        'is-draw-mode': toolMode === 'draw',
                      }"
                      :x="getRectangleRect(shape).x1"
                      :y="getRectangleRect(shape).y1"
                      :width="getRectangleRect(shape).x2 - getRectangleRect(shape).x1"
                      :height="getRectangleRect(shape).y2 - getRectangleRect(shape).y1"
                      :stroke-width="strokeWidth"
                      @click.stop="selectShape(shape.id)"
                      @mousedown.stop="handleShapeMouseDown(shape.id, $event)"
                    />

                    <polygon
                      v-else-if="shape.shapeType === 'polygon'"
                      class="annotation-shape annotation-shape--polygon"
                      :class="{
                        'is-selected': shape.id === selectedShapeId,
                        'is-draw-mode': toolMode === 'draw',
                      }"
                      :points="getShapeSvgPoints(shape)"
                      :stroke-width="strokeWidth"
                      @click.stop="selectShape(shape.id)"
                      @mousedown.stop="handleShapeMouseDown(shape.id, $event)"
                    />

                    <circle
                      v-else-if="shape.shapeType === 'circle'"
                      class="annotation-shape annotation-shape--circle"
                      :class="{
                        'is-selected': shape.id === selectedShapeId,
                        'is-draw-mode': toolMode === 'draw',
                      }"
                      :cx="getCircleGeometry(shape).cx"
                      :cy="getCircleGeometry(shape).cy"
                      :r="getCircleGeometry(shape).r"
                      :stroke-width="strokeWidth"
                      @click.stop="selectShape(shape.id)"
                      @mousedown.stop="handleShapeMouseDown(shape.id, $event)"
                    />

                    <template v-else-if="shape.shapeType === 'line'">
                      <line
                        class="annotation-hit-stroke"
                        :class="{ 'is-draw-mode': toolMode === 'draw' }"
                        :x1="shape.points[0]?.x ?? 0"
                        :y1="shape.points[0]?.y ?? 0"
                        :x2="shape.points[1]?.x ?? 0"
                        :y2="shape.points[1]?.y ?? 0"
                        :stroke-width="hitStrokeWidth"
                        @click.stop="selectShape(shape.id)"
                        @mousedown.stop="handleShapeMouseDown(shape.id, $event)"
                      />
                      <line
                        class="annotation-shape annotation-shape--line"
                        :class="{
                          'is-selected': shape.id === selectedShapeId,
                          'is-draw-mode': toolMode === 'draw',
                        }"
                        :x1="shape.points[0]?.x ?? 0"
                        :y1="shape.points[0]?.y ?? 0"
                        :x2="shape.points[1]?.x ?? 0"
                        :y2="shape.points[1]?.y ?? 0"
                        :stroke-width="strokeWidth"
                      />
                    </template>

                    <template v-else-if="shape.shapeType === 'linestrip'">
                      <polyline
                        class="annotation-hit-stroke"
                        :class="{ 'is-draw-mode': toolMode === 'draw' }"
                        :points="getShapeSvgPoints(shape)"
                        :stroke-width="hitStrokeWidth"
                        @click.stop="selectShape(shape.id)"
                        @mousedown.stop="handleShapeMouseDown(shape.id, $event)"
                      />
                      <polyline
                        class="annotation-shape annotation-shape--linestrip"
                        :class="{
                          'is-selected': shape.id === selectedShapeId,
                          'is-draw-mode': toolMode === 'draw',
                        }"
                        :points="getShapeSvgPoints(shape)"
                        :stroke-width="strokeWidth"
                      />
                    </template>

                    <template v-if="shape.id === selectedShapeId && toolMode !== 'draw'">
                      <circle
                        v-for="(point, pointIndex) in shape.points"
                        :key="`${shape.id}:${pointIndex}`"
                        class="annotation-handle"
                        :cx="point.x"
                        :cy="point.y"
                        :r="handleRadius"
                        @mousedown.stop="handleShapePointMouseDown(shape.id, pointIndex, $event)"
                      />
                    </template>
                  </g>

                  <rect
                    v-if="draftRect"
                    class="annotation-draft"
                    :x="draftRect.x1"
                    :y="draftRect.y1"
                    :width="draftRect.x2 - draftRect.x1"
                    :height="draftRect.y2 - draftRect.y1"
                    :stroke-width="strokeWidth"
                  />
                </svg>
              </div>
            </div>
          </div>
          <Teleport to="body">
            <div
              v-if="stageContextMenu.visible"
              ref="stageContextMenuRef"
              class="stage-context-menu"
              :style="stageContextMenuStyle"
              @mousedown.stop
              @contextmenu.prevent
            >
              <button type="button" class="stage-context-menu-item" @click="createRectangleFromContextMenu">
                新建矩形
              </button>
            </div>
          </Teleport>
        </div>

        <div v-else class="annotation-main-empty">
          <div class="empty-badge subtle">标注面板</div>
          <h3>当前还没有可编辑图片</h3>
          <p>进入一个包含图片的设备目录后，这里会显示当前图片及其 LabelMe 标注内容。</p>
        </div>
      </section>

      <aside class="annotation-inspector-panel panel-card" v-loading="isLoadingOcr">
        <div class="panel-section-head">
          <div>
            <h3>当前标注</h3>
          </div>
          <el-radio-group
            :model-value="annotationSourceMode"
            size="small"
            class="annotation-source-switch"
            @update:model-value="value => void handleAnnotationSourceModeChange(value)"
          >
            <el-radio-button value="labelme">真实标注</el-radio-button>
            <el-radio-button value="ocr">OCR</el-radio-button>
          </el-radio-group>
        </div>

        <div v-if="isOcrMode && currentOcrStatus === 'loading'" class="inspector-note">
          正在识别 OCR...
        </div>
        <div v-else-if="isOcrMode && currentOcrStatus === 'error'" class="inspector-note">
          {{ currentOcrError || 'OCR 识别失败' }}
        </div>
        <div v-if="currentDoc?.unsupportedShapeCount" class="inspector-note">
          当前文件里有 {{ currentDoc.unsupportedShapeCount }} 个暂不支持的 shape，会保留但不在这里编辑。
        </div>

        <template v-if="selectedShape">
          <div class="inspector-block">
            <div class="inspector-block-title">文本标签</div>
            <el-input
              :model-value="selectedShapeLabel"
              placeholder="输入标签"
              @update:model-value="updateSelectedShapeLabel"
            />
          </div>

          <div class="inspector-block">
            <div class="inspector-block-head">
              <div class="inspector-block-title">自定义属性</div>
              <el-button link type="primary" size="small" @click="addSelectedShapeLabelField">
                <el-icon><Plus /></el-icon>
              </el-button>
            </div>

            <div
              v-if="selectedShapeLabelFields.length"
              ref="selectedShapeLabelFieldsListRef"
              class="label-fields-list"
            >
              <div
                v-for="(item, index) in selectedShapeLabelFields"
                :key="item.localId"
                class="label-field-item"
                :class="{ 'is-invalid': hasSelectedShapeLabelFieldError(item.localId) }"
              >
                <SortableOrderHandle
                  :index="index"
                  :total="selectedShapeLabelFields.length"
                  size="xs"
                />

                <el-input
                  v-model="item.key"
                  size="small"
                  class="label-field-key"
                  placeholder="属性名"
                  @input="handleSelectedShapeLabelFieldChange"
                />

                <div class="label-field-value-shell">
                  <el-input
                    :model-value="getShapeLabelFieldTextValue(item)"
                    size="small"
                    class="label-field-value"
                    placeholder="属性值"
                    @update:model-value="value => setShapeLabelFieldTextValue(item, value)"
                  />
                </div>

                <el-button
                  link
                  type="danger"
                  size="small"
                  class="label-field-delete"
                  @click="removeSelectedShapeLabelField(index)"
                >
                  <el-icon><Close /></el-icon>
                </el-button>
              </div>
            </div>
            <div v-else class="annotation-inline-empty">
              当前只保存 `text`，需要时再添加自定义属性。
            </div>

            <div v-if="selectedShapeLabelFieldErrors.length" class="inspector-note label-field-errors">
              <div
                v-for="error in selectedShapeLabelFieldErrors"
                :key="`${error.fieldLocalId}:${error.message}`"
              >
                {{ error.message }}
              </div>
            </div>
          </div>

          <div class="inspector-block">
            <div class="inspector-block-head">
              <div class="inspector-block-title">点集坐标</div>
              <div class="shape-points-head-actions">
                <el-tag size="small" type="info">{{ selectedShapeTypeLabel }}</el-tag>
                <el-button
                  v-if="selectedShapeCanAppendPoint"
                  link
                  type="primary"
                  size="small"
                  @click="appendPointToSelectedShape"
                >
                  <el-icon><Plus /></el-icon>
                </el-button>
              </div>
            </div>
            <div class="shape-points-list">
              <div class="shape-point-columns" aria-hidden="true">
                <span class="shape-point-column-spacer"></span>
                <span class="shape-point-column-label">X</span>
                <span class="shape-point-column-label">Y</span>
                <span class="shape-point-column-spacer"></span>
              </div>
              <div
                v-for="pointItem in selectedShapePointRows"
                :key="`${selectedShape.id}:${pointItem.index}`"
                class="shape-point-item"
              >
                <div class="shape-point-index">{{ pointItem.index + 1 }}</div>
                <div class="shape-point-axis">
                  <el-input-number
                    :model-value="pointItem.point.x"
                    :step="1"
                    :min="0"
                    :max="currentDoc?.imageWidth || 0"
                    :controls="false"
                    class="shape-point-input"
                    @change="value => updateSelectedShapePointCoordinate(pointItem.index, 'x', value)"
                  />
                </div>
                <div class="shape-point-axis">
                  <el-input-number
                    :model-value="pointItem.point.y"
                    :step="1"
                    :min="0"
                    :max="currentDoc?.imageHeight || 0"
                    :controls="false"
                    class="shape-point-input"
                    @change="value => updateSelectedShapePointCoordinate(pointItem.index, 'y', value)"
                  />
                </div>
                <el-button
                  v-if="canRemovePointFromShape(selectedShape, pointItem.index)"
                  link
                  type="danger"
                  size="small"
                  class="shape-point-delete"
                  @click="removeSelectedShapePoint(pointItem.index)"
                >
                  <el-icon><Close /></el-icon>
                </el-button>
              </div>
            </div>
          </div>
        </template>
        <div v-else class="annotation-inline-empty">
          先在图里选择一个标注，再在这里改标签和点坐标。
        </div>

        <div class="inspector-block inspector-block-grow">
          <div class="inspector-block-title">标注列表</div>
          <div v-if="currentDoc?.editableShapes.length" class="shape-list">
            <button
              v-for="(shape, index) in currentDoc.editableShapes"
              :key="shape.id"
              type="button"
              class="shape-card"
              :class="{ 'is-active': shape.id === selectedShapeId }"
              @click="selectShape(shape.id)"
            >
              <div class="shape-card-top">
                <span class="shape-card-index">{{ index + 1 }}</span>
                <span class="shape-card-label">{{ shape.labelText || '未命名' }}</span>
              </div>
            </button>
          </div>
          <div v-else class="annotation-inline-empty">
            当前图片还没有标注。
          </div>
        </div>

      </aside>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { Close, Plus, QuestionFilled } from '@element-plus/icons-vue';
import {
  fetchDeviceFileBlob,
  fetchDeviceFileOcrPreview,
  fetchDeviceFileText,
  renameDeviceLabelmeAnnotation,
  saveDeviceFileText,
  type DeviceOcrShapeType,
} from '@/api/deviceFiles';
import SortableOrderHandle from '@/components/SortableOrderHandle.vue';
import { useSortableList } from '@/utils/useSortableList';
import { isAbsolutePath, normalizeComparablePath } from '@/features/files/pathConstraints';
import { labelmeSearchContent, type LabelmeItem } from './labelmeBrowserModel';
import type { AnnotationSourceMode, LabelmeEditorBinding } from './labelmeEditorContract';

const props = defineProps<{ binding: LabelmeEditorBinding }>();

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

interface EditableShape {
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

const MIN_ZOOM_PERCENT = 5;
const MAX_ZOOM_PERCENT = 400;
const ZOOM_STEP = 10;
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

let shapeSeed = 0;
let shapeLabelFieldSeed = 0;
const createShapeId = () => `device-labelme-shape-${++shapeSeed}`;
const createShapeLabelFieldId = () => `device-labelme-field-${++shapeLabelFieldSeed}`;

const isLoadingItem = ref(false);
const isSaving = ref(false);
const isRenamingLabelmeItem = ref(false);
let renamePromptOpen = false;
let editVersion = 0;
let itemRequest = new AbortController();
const currentItem = computed(() => props.binding.state.item);
const hasPreviousItem = computed(() => props.binding.state.hasPreviousItem);
const hasNextItem = computed(() => props.binding.state.hasNextItem);

const annotationSourceMode = ref<AnnotationSourceMode>(props.binding.state.sourceMode);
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
const selectedShapeLabelFieldsListRef = ref<HTMLElement | null>(null);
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
const selectedShapeLabel = computed(() => selectedShape.value?.labelText ?? '');
const selectedShapeLabelFields = computed(() => selectedShape.value?.labelFields ?? []);
const selectedShapeTypeLabel = computed(() =>
  selectedShape.value ? formatShapeTypeDisplay(selectedShape.value.shapeType) : ''
);
const selectedShapePointRows = computed(() => {
  if (!selectedShape.value) return [];
  return selectedShape.value.points.map((point, index) => ({
    index,
    point,
  }));
});
const selectedShapeLabelFieldErrors = computed(() =>
  selectedShape.value ? validateShapeLabelFieldItems(selectedShape.value.labelFields) : []
);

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
  stageContextMenu.value.visible = false;
  stageContextMenu.value.imagePoint = null;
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
  props.binding.onCache(item, {
    shapeCount: doc.editableShapes.length + doc.unsupportedShapeCount,
    ...(rawText === undefined ? {} : { searchContent: labelmeSearchContent(rawText) }),
  });
};

const getShapeById = (shapeId: string) =>
  currentDoc.value?.editableShapes.find((shape) => shape.id === shapeId) ?? null;

const markDirty = () => {
  editVersion += 1;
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
  const { entryId, item } = props.binding.state;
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
    currentOcrError.value = error?.response?.data?.detail || error?.message || 'OCR 识别失败';
    if (options.showErrorMessage !== false) {
      ElMessage.error(currentOcrError.value);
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
  props.binding.onModeChange(normalizedMode);
  applyActiveDocumentState();
  if (normalizedMode === 'ocr') {
    await ensureOcrDocument();
  } else {
    syncSelectedShapeForCurrentDoc();
  }
};

function itemSignal() {
  return AbortSignal.any([props.binding.signal, itemRequest.signal]);
}

const openCurrentItem = async () => {
  itemRequest.abort();
  itemRequest = new AbortController();
  clearCurrentDocument();
  isLoadingOcr.value = false;
  isSaving.value = false;
  isRenamingLabelmeItem.value = false;
  const { entryId, item } = props.binding.state;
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
    if (!signal.aborted) ElMessage.error('加载图片或标注失败');
  } finally {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    if (!signal.aborted) isLoadingItem.value = false;
  }
};

const saveCurrentDocument = async () => {
  const { entryId, item } = props.binding.state;
  const doc = currentLabelmeDoc.value;
  const signal = itemSignal();
  if (!doc || isSaving.value || isRenamingLabelmeItem.value || annotationSourceMode.value !== 'labelme' || signal.aborted) return;
  const version = editVersion;

  const shapeValidationErrors = collectDocumentShapeValidationErrors(doc);
  if (shapeValidationErrors.length) {
    const firstError = shapeValidationErrors[0];
    selectedShapeId.value = firstError.shapeId;
    ElMessage.error(`保存前请修正第 ${firstError.shapeIndex + 1} 个标注的点集：${firstError.message}`);
    return;
  }

  const labelValidationErrors = collectDocumentLabelFieldValidationErrors(doc);
  if (labelValidationErrors.length) {
    const firstError = labelValidationErrors[0];
    selectedShapeId.value = firstError.shapeId;
    ElMessage.error(`保存前请修正第 ${firstError.shapeIndex + 1} 个标注的属性：${firstError.message}`);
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
    ElMessage.success('标注已保存');
  } catch {
    if (!signal.aborted) ElMessage.error('保存标注失败');
  } finally {
    if (!signal.aborted) isSaving.value = false;
  }
};

const renameCurrentLabelmeItem = async () => {
  const { entryId, path, item } = props.binding.state;
  const signal = itemSignal();
  if (signal.aborted || isLoadingItem.value || isSaving.value || isRenamingLabelmeItem.value || !isAbsolutePath(path)) return;
  if (currentLabelmeDirty.value) {
    ElMessage.warning('请先保存当前标注，再重命名文件');
    return;
  }

  isRenamingLabelmeItem.value = true;
  let targetRelativePath = '';
  try {
    renamePromptOpen = true;
    const prompt = await ElMessageBox.prompt(
      '输入相对当前目录的目标路径，例如 d/e.jpg。图片文件和同名 JSON 会一起移动。',
      '重命名图片与标注',
      { inputValue: item.relativePath, inputPlaceholder: '例如 d/e.jpg', confirmButtonText: '重命名', cancelButtonText: '取消' },
    );
    renamePromptOpen = false;
    signal.throwIfAborted();
    targetRelativePath = String(prompt.value ?? '').trim();
    if (!targetRelativePath || isAbsolutePath(targetRelativePath) || targetRelativePath.split(/[\\/]/).some(part => part.trim() === '..')) {
      ElMessage.warning('请输入当前目录内的相对路径');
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
      renamePromptOpen = true;
      await ElMessageBox.confirm(
        '目标 "' + (detail?.target_relative_path || targetRelativePath) + '" 的图片或标注 JSON 已存在，是否覆盖？',
        '确认覆盖',
        { type: 'warning', confirmButtonText: '覆盖', cancelButtonText: '取消' },
      );
      renamePromptOpen = false;
      signal.throwIfAborted();
      result = await execute(true);
    }

    if (signal.aborted) return;
    isRenamingLabelmeItem.value = false;
    ElMessage.success(result.overwritten ? '已覆盖并重命名' : '已重命名');
    props.binding.onRename(result.target_image_absolute_path);
  } catch (error: any) {
    if (!signal.aborted && error !== 'cancel' && error !== 'close') {
      ElMessage.error(error?.response?.data?.detail?.message || '重命名失败');
    }
  } finally {
    renamePromptOpen = false;
    if (!signal.aborted) isRenamingLabelmeItem.value = false;
  }
};

const openRelativeItem = (offset: number) => props.binding.onBrowse(offset);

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

const getShapeLabelFieldTextValue = (item: ShapeLabelFieldItem) =>
  String(item.value ?? '');

const hasSelectedShapeLabelFieldError = (fieldLocalId: string) =>
  selectedShapeLabelFieldErrors.value.some((error) => error.fieldLocalId === fieldLocalId);

const handleSelectedShapeLabelFieldChange = () => {
  if (!selectedShape.value) return;
  markDirty();
};

const setShapeLabelFieldTextValue = (item: ShapeLabelFieldItem, value: string | number) => {
  item.value = String(value ?? '');
  handleSelectedShapeLabelFieldChange();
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

useSortableList({
  listRef: selectedShapeLabelFieldsListRef,
  getDeps: () => [selectedShapeId.value, selectedShapeLabelFields.value.length] as const,
  isEnabled: () => Boolean(selectedShape.value) && selectedShapeLabelFields.value.length > 1,
  onReorder: moveSelectedShapeLabelField,
});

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

watch(stageScrollRef, () => {
  bindStageResizeObserver();
});

watch(
  () => [
    currentDoc.value?.imageWidth ?? 0,
    currentDoc.value?.imageHeight ?? 0,
    stageViewportSize.value.width,
    stageViewportSize.value.height,
    zoomMode.value,
  ] as const,
  ([imageWidth, imageHeight, viewportWidth, viewportHeight, nextZoomMode]) => {
    if (!imageWidth || !imageHeight || !viewportWidth || !viewportHeight || nextZoomMode !== 'fit') {
      return;
    }
    void fitStageToViewport();
  }
);

watch(() => props.binding.state.item.absolutePath, () => {
  closeStageContextMenu();
  if (renamePromptOpen) ElMessageBox.close();
  void openCurrentItem();
}, { immediate: true });

watch(annotationSourceMode, closeStageContextMenu);
defineExpose({ confirmDiscardUnsavedChanges });

if (typeof window !== 'undefined') {
  window.addEventListener('keydown', handleWindowKeyDown);
  window.addEventListener('keyup', handleWindowKeyUp);
  window.addEventListener('blur', handleWindowBlur);
  window.addEventListener('beforeunload', handleBeforeUnload);
  document.addEventListener('mousedown', handleDocumentMouseDown);
}

onBeforeUnmount(() => {
  itemRequest.abort();
  if (renamePromptOpen) ElMessageBox.close();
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
});
</script>

<style scoped>
.panel-card {
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid rgba(148, 163, 184, 0.18);
  border-radius: 24px;
  box-shadow: 0 18px 40px rgba(15, 23, 42, 0.08);
}

.empty-badge.subtle {
  margin: 0 0 12px;
  width: fit-content;
  padding: 6px 12px;
  border-radius: 999px;
  background: #edf3f7;
  color: #486070;
}

.annotation-editor-layout {
  flex: 0 0 auto;
  min-height: 0;
  height: 80vh;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 16px;
}

.panel-card {
  min-height: 0;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.annotation-source-switch {
  flex: 0 0 auto;
}

.annotation-source-switch :deep(.el-radio-button__inner) {
  min-width: 64px;
  padding-inline: 12px;
}

.section-kicker {
  color: #64748b;
  font-size: 12px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.panel-section-head h3,
.annotation-main-empty h3 {
  margin: 0;
  color: #0f172a;
  font-size: 22px;
  line-height: 1.15;
}

.shape-list {
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.shape-card {
  border: 1px solid #dbe4ea;
  border-radius: 14px;
  background: #ffffff;
  padding: 10px;
  cursor: pointer;
  text-align: left;
  transition: border-color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.shape-card:hover,
.shape-card:focus-visible {
  border-color: #c8d4dc;
  box-shadow: 0 10px 20px rgba(15, 23, 42, 0.06);
}

.shape-card.is-active {
  border-color: #d35f1a;
  background: #fff6f0;
}

.shape-card-index {
  width: 28px;
  height: 28px;
  border-radius: 10px;
  background: #eef3f7;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #435867;
  font-size: 12px;
  font-weight: 700;
}

.shape-card-label {
  display: block;
  min-width: 0;
  font-size: 14px;
  font-weight: 700;
  color: #163042;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.annotation-stage-panel {
  padding: 0;
  overflow: hidden;
}

.annotation-inspector-panel {
  min-height: 0;
}

.stage-toolbar {
  padding: 18px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
  display: flex;
  justify-content: space-between;
  gap: 16px;
}

.stage-toolbar-main {
  min-width: 0;
}

.stage-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.stage-title {
  font-size: 22px;
  font-weight: 800;
  color: #173042;
}

.stage-path {
  margin-top: 6px;
  color: #687b8a;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stage-meta {
  margin-top: 4px;
  color: #8a99a6;
  font-size: 12px;
  line-height: 1.4;
}

.stage-toolbar-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 10px;
}

.zoom-fit-button {
  padding-inline: 4px;
}

.zoom-control {
  width: 220px;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 8px;
  align-items: center;
  color: #556877;
  font-size: 13px;
}

.help-popover {
  display: flex;
  flex-direction: column;
  gap: 8px;
  line-height: 1.6;
  color: #4d6170;
}

.stage-body {
  flex: 1;
  min-height: 0;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.stage-hint {
  color: #5d7080;
  font-size: 13px;
}

.stage-context-menu {
  position: fixed;
  z-index: 2200;
  min-width: 132px;
  padding: 6px;
  border: 1px solid rgba(209, 221, 232, 0.92);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.98);
  box-shadow: 0 18px 40px rgba(15, 23, 42, 0.16);
  backdrop-filter: blur(10px);
}

.stage-context-menu-item {
  width: 100%;
  border: 0;
  border-radius: 10px;
  background: transparent;
  padding: 9px 12px;
  text-align: left;
  color: #173042;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.stage-context-menu-item:hover {
  background: rgba(64, 158, 255, 0.08);
}

.stage-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  background:
    linear-gradient(180deg, rgba(243, 248, 251, 0.95), rgba(235, 242, 247, 0.92)),
    radial-gradient(circle at top left, rgba(235, 161, 84, 0.18), transparent 28%);
  padding: 16px;
}

.stage-scroll.is-pan-ready,
.stage-scroll.is-pan-ready * {
  cursor: grab !important;
}

.stage-scroll.is-panning,
.stage-scroll.is-panning * {
  cursor: grabbing !important;
}

.stage-workspace {
  min-width: 100%;
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
}

.annotation-stage {
  position: relative;
  flex: 0 0 auto;
  user-select: none;
}

.stage-image,
.stage-overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}

.stage-image {
  object-fit: contain;
}

.annotation-shape {
  fill: rgba(27, 132, 232, 0.12);
  stroke: #1b84e8;
  cursor: move;
}

.annotation-shape.is-selected {
  fill: rgba(211, 95, 26, 0.18);
  stroke: #d35f1a;
}

.annotation-shape.is-draw-mode {
  pointer-events: none;
}

.annotation-shape--line,
.annotation-shape--linestrip {
  fill: none;
  pointer-events: none;
}

.annotation-hit-stroke {
  fill: none;
  stroke: rgba(27, 132, 232, 0.001);
  stroke-linecap: round;
  stroke-linejoin: round;
  cursor: move;
}

.annotation-hit-stroke.is-draw-mode {
  pointer-events: none;
}

.annotation-handle {
  fill: #ffffff;
  stroke: #d35f1a;
  stroke-width: 2px;
  cursor: move;
}

.annotation-draft {
  fill: rgba(211, 95, 26, 0.12);
  stroke: #d35f1a;
  stroke-dasharray: 10 8;
}

.annotation-main-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 28px;
  color: #657786;
}

.annotation-main-empty p {
  margin: 0;
  line-height: 1.7;
}

.meta-grid {
  display: grid;
  grid-template-columns: 48px minmax(0, 1fr);
  gap: 10px 12px;
}

.meta-label {
  color: #738493;
  font-size: 12px;
}

.meta-value {
  color: #223a49;
  font-size: 13px;
  word-break: break-all;
}

.inspector-note {
  color: #7b5c35;
  background: #fff5e8;
  border-radius: 12px;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.6;
}

.inspector-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.inspector-block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.inspector-block-grow {
  flex: 1;
  min-height: 0;
}

.inspector-block-title {
  color: #516472;
  font-size: 13px;
  font-weight: 700;
}

.shape-points-head-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.shape-points-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.shape-point-columns,
.shape-point-item {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) minmax(0, 1fr) 24px;
  column-gap: 8px;
  align-items: center;
}

.shape-point-columns {
  padding: 0 8px;
}

.shape-point-column-label {
  color: #627482;
  font-size: 12px;
  font-weight: 700;
  line-height: 1;
}

.shape-point-item {
  padding: 6px 8px;
  border-radius: 10px;
  border: 1px solid #dbe4ea;
  background: #ffffff;
}

.shape-point-index {
  width: 28px;
  height: 28px;
  border-radius: 10px;
  background: #eef3f7;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #435867;
  font-size: 12px;
  font-weight: 700;
}

.shape-point-axis {
  min-width: 0;
}

.shape-point-input {
  width: 100%;
  min-width: 0;
}

.shape-point-axis :deep(.el-input-number) {
  width: 100%;
}

.shape-point-axis :deep(.el-input__wrapper) {
  border-radius: 10px;
}

.shape-point-delete {
  justify-self: center;
  min-width: 24px;
}

.label-fields-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.label-field-item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  column-gap: 8px;
  row-gap: 8px;
  align-items: start;
  padding: 10px;
  border-radius: 14px;
  border: 1px solid #dbe4ea;
  background: #ffffff;
}

.label-field-item.is-invalid {
  border-color: rgba(217, 83, 79, 0.45);
  background: #fff7f7;
}

.label-field-key,
.label-field-value {
  width: 100%;
}

.label-field-item :deep(.sortable-order-handle) {
  grid-column: 1;
  grid-row: 1 / span 2;
  align-self: start;
}

.label-field-key,
.label-field-value-shell {
  min-width: 0;
}

.label-field-key {
  grid-column: 2;
  grid-row: 1;
}

.label-field-value-shell {
  grid-column: 2 / 3;
  grid-row: 2;
  min-width: 0;
}

.label-field-value.is-json :deep(.el-textarea__inner) {
  min-height: 72px;
  font-family: Consolas, 'Courier New', monospace;
}

.label-field-delete {
  grid-column: 3;
  grid-row: 1;
  align-self: center;
  justify-self: center;
  min-width: 24px;
}

.label-field-errors {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.shape-card-top {
  display: flex;
  align-items: center;
  gap: 10px;
}

@media (max-width: 1320px) {
  .annotation-editor-layout {
    grid-template-columns: 1fr;
  }

}

@media (max-width: 980px) {
  .stage-toolbar {
    flex-direction: column;
    align-items: stretch;
  }

  .annotation-editor-layout {
    grid-template-columns: 1fr;
  }

  .stage-toolbar-actions {
    justify-content: flex-start;
  }

  .zoom-control {
    width: 100%;
  }

}
</style>
