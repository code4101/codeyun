<template>
  <div
    class="shared-note-editor"
    :class="[`is-${effectiveEditorLayout}`, { 'is-readonly-presentation': readonlyPresentationActive, 'is-body-reading': bodyReadingActive, 'has-workspace-header': Boolean(props.headerTargets?.title && props.headerTargets?.actions) }]"
    @keydown.capture="handleLocalUndoRedoKeydown"
  >
    <div v-if="props.loading" class="state-line">
      <el-icon class="is-loading"><Loading /></el-icon> 加载内容中...
    </div>
    <div v-else-if="!currentNote" class="state-block">
      <el-empty :description="props.emptyText || '未选择内容'" />
    </div>
    <div v-else class="panel-content" :class="`is-${effectiveEditorLayout}`">
      <div v-if="!props.compact" class="editor-header" :class="{ 'is-properties-collapsed': !detailedHeaderActive, 'is-header-external': Boolean(props.headerTargets?.title && props.headerTargets?.actions), 'has-properties': detailedHeaderActive }">
        <Teleport :to="props.headerTargets?.title || 'body'" :disabled="!props.headerTargets?.title">
        <div class="header-row primary-row" :class="{ 'is-tool-title': Boolean(props.headerTargets?.title) }">
          <el-input
            v-if="props.headerTargets?.title ? toolTitleEditing : !readonlyPresentationActive && !bodyReadingActive"
            ref="titleInput"
            v-model="currentNote.title"
            placeholder="节点标题"
            class="title-input"
            :readonly="titleReadonly"
            @focus="beginLocalEditHistory('title')"
            @input="handleTitleInput"
            @blur="finishTitleEdit"
            @keydown.enter.prevent="finishTitleEdit"
          />
          <h1 v-else class="readonly-title" @mouseenter="showClippedHeaderTitle" @dblclick.stop="editToolTitle">{{ currentNote.title || '未命名文档' }}</h1>
          <span class="header-updated-at" :title="`更新时间：${formatNoteDateTime(currentNote.updated_at)}`">{{ formatNoteDateTimeDetailed(currentNote.updated_at, 'minute') }}</span>
        </div>
        </Teleport>
        <Teleport :to="props.headerTargets?.actions || 'body'" :disabled="!props.headerTargets?.actions">
        <div class="header-row editor-actions-row">
          <button
            v-if="detailedHeaderAvailable"
            type="button"
            class="properties-toggle"
            :aria-expanded="propertiesExpanded"
            :title="propertiesExpanded ? '收起属性' : '展开属性'"
            @click="propertiesExpanded = !propertiesExpanded"
          >
            <el-icon><ArrowDown v-if="propertiesExpanded" /><ArrowRight v-else /></el-icon>
            属性
          </button>
          <div class="title-actions-group"><slot name="actions" :note="currentNote" :readonly="effectiveReadonly" /></div>
        </div>
        </Teleport>

        <div v-if="detailedHeaderActive" class="header-row secondary-row">
          <div class="meta-group">
            <span class="time-tag start-time-tag">
              <span class="property-label">起始:</span>
              <input v-if="startEditingPart === 'date'" ref="startDateTimeInput" v-model="startDateTimeDraft"
                class="start-inline-input start-date-input" type="text" aria-label="起始日期" :aria-invalid="startDateTimeInvalid"
                @input="startDateTimeInvalid = false" @blur="commitStartDateTime"
                @keydown.enter.stop.prevent="commitStartDateTime" @keydown.esc.stop.prevent="cancelStartDateTime" />
              <button v-else type="button" class="start-inline-value" :disabled="effectiveReadonly"
                :title="formatStartDate(true)" @dblclick.stop="editStartDateTime('date')"
                @keydown.enter.stop.prevent="editStartDateTime('date')">{{ formatStartDate(false) }}</button>
              <input v-if="startEditingPart === 'time'" ref="startDateTimeInput" v-model="startDateTimeDraft"
                class="start-inline-input start-time-input" type="text" aria-label="起始时间" :aria-invalid="startDateTimeInvalid"
                @input="startDateTimeInvalid = false" @blur="commitStartDateTime"
                @keydown.enter.stop.prevent="commitStartDateTime" @keydown.esc.stop.prevent="cancelStartDateTime" />
              <button v-else type="button" class="start-inline-value" :disabled="effectiveReadonly"
                :title="`${localTimeText(currentNote.start_at)}；双击编辑，支持1610等简写，未输入部分保留原值`"
                @dblclick.stop="editStartDateTime('time')" @keydown.enter.stop.prevent="editStartDateTime('time')"
              >{{ localTimeText(currentNote.start_at).slice(0, 5) }}</button>
            </span>
          <div class="inline-control property-field weight-control">
            <span class="label">权重:</span>
            <InlineEditableValue :model-value="currentNote.weight ?? 0" :identity="String(currentNote.id)"
              label="权重" :readonly="effectiveReadonly" :validate="isValidWeightValue" inputmode="numeric"
              @commit="value => onWeightChange(Number(value))" />
          </div>

          <div v-if="resolvedShowPrivateToggle" class="inline-control property-field private-control">
            <span class="label">私密:</span>
            <InlineEditableValue :model-value="currentNote.private_level ?? 0" :identity="String(currentNote.id)"
              label="私密" :readonly="effectiveReadonly" :validate="isValidPrivateValue" inputmode="numeric"
              @commit="value => onPrivateLevelChange(Number(value))" />
          </div>
          <el-button v-if="customFieldsTotalCount === 0 && !effectiveReadonly"
            class="add-custom-field add-empty-custom-field" link type="primary" size="small"
            aria-label="添加自定义属性" title="添加自定义属性" @click="addCustomField">
            <el-icon><Plus /></el-icon>
          </el-button>
          </div>
          <div v-if="effectiveReadonly" class="save-status">
            <span class="status-readonly">只读</span>
          </div>
        </div>

        <div v-if="detailedHeaderActive" ref="propertyGridRef" class="header-row tertiary-row property-grid"
          :style="{ gridTemplateColumns: propertyTracks }">
          <NoteTypeSelector
            class="property-field category-field"
            appearance="inline"
            :model-value="currentNote.note_categories"
            :legacy-type="currentNote.primary_category"
            :legacy-color="currentNote.color"
            label="分类"
            :show-label="true"
            :show-help-icon="true"
            :disabled="nodeTypeReadonly"
            @update:model-value="handleNoteCategoriesChange"
            @show-help="showHelpDialog = true"
          />

          <NodeSelector
            class="property-field form-field"
            appearance="inline"
            mode="form"
            v-model="currentNote.note_form"
            :related-type="currentPrimaryType"
            :custom-color="currentNote.color"
            :note-types="currentNote.note_categories"
            label="形态"
            :show-label="true"
            :show-help-icon="false"
            :disabled="formReadonly"
            @change="handleNoteFormChange"
          />

          <NodeSelector
            class="property-field stage-field"
            appearance="inline"
            mode="status"
            v-model="currentNote.lifecycle_stage"
            :related-type="currentPrimaryType"
            :custom-color="currentNote.color"
            :note-types="currentNote.note_categories"
            :completion-progress="currentCompletionProgress"
            label="阶段"
            :show-label="true"
            :show-help-icon="false"
            :disabled="effectiveReadonly"
            @change="handleLifecycleStageChange"
          />

          <div v-if="showCompletionProgressControl" class="inline-control property-field progress-control">
            <span class="label">进度:</span>
            <InlineEditableValue class="progress-expr-input"
              :model-value="completionProgressExpr" :identity="String(currentNote.id)" label="进度"
              :readonly="effectiveReadonly" :validate="isValidProgressValue" hint="默认1；支持小数、百分比或分数"
              @edit="beginLocalEditHistory('completion-progress')" @cancel="endLocalEditHistory"
              @commit="commitProgressValue" />
          </div>

        </div>


        <Teleport :to="props.toolTargets?.utilities || 'body'" :disabled="!props.toolTargets?.utilities">
          <div v-if="$slots['meta-actions'] && (props.toolTargets ? props.toolTargets.utilities : detailedHeaderActive)"
            class="meta-actions-slot" :class="{ 'is-tool': Boolean(props.toolTargets) }">
            <slot name="meta-actions" :note="currentNote" :readonly="effectiveReadonly" />
          </div>
        </Teleport>

        <div v-if="detailedHeaderActive && (customFieldsTotalCount > 0 || (!props.toolTargets && !effectiveReadonly))" class="custom-fields-row"
          :class="{ 'is-collapsed': customFieldsCollapsed, 'is-empty': customFieldsTotalCount === 0 }">
          <div class="custom-fields-label">
            <div v-if="customFieldsTotalCount > 0" class="custom-fields-main">
              <button
                type="button"
                class="custom-fields-toggle"
                :aria-expanded="String(!customFieldsCollapsed)"
                @click="toggleCustomFieldsCollapsed"
              >
                <el-icon class="custom-fields-toggle-icon">
                  <ArrowRight v-if="customFieldsCollapsed" />
                  <ArrowDown v-else />
                </el-icon>
                <span class="label">自定义属性</span>
                <span class="custom-fields-count">
                  {{ customFieldsSummary }}
                </span>
              </button>
              <el-button class="add-custom-field" link type="primary" size="small" :disabled="effectiveReadonly"
                aria-label="添加自定义属性" title="添加自定义属性" @click="addCustomField">
                <el-icon><Plus /></el-icon>
              </el-button>
            </div>
            <div v-if="!props.toolTargets" class="history-toggle">
              <el-button size="small" :type="historyButtonType" :icon="List" @click="showHistory = !showHistory">
                操作日志
              </el-button>
            </div>
          </div>

          <div v-show="customFieldsTotalCount > 0 && !customFieldsCollapsed" class="custom-fields-container" :style="customFieldColumnStyle">
            <div ref="ownCustomFieldsListRef" class="custom-fields-list">
              <div
                v-for="(item, index) in customFieldsList"
                :key="item.localId"
                class="custom-field-item own-field"
                :class="{ 'is-richtext-field': item.type === 'richtext' }"
              >
                <SortableOrderHandle
                  :index="index"
                  :total="customFieldsList.length"
                  size="xs"
                  :disabled="effectiveReadonly"
                />

                <el-input
                  v-model="item.key"
                  size="small"
                  placeholder="Key"
                  class="field-key"
                  :readonly="effectiveReadonly"
                  @focus="beginLocalEditHistory('custom-field')"
                  @input="handleCustomFieldChange"
                  @blur="endLocalEditHistory"
                />

                <button
                  type="button"
                  class="field-width-resizer"
                  title="拖拽调整名称列宽度，双击恢复自动宽度"
                  aria-label="拖拽调整名称列宽度，双击恢复自动宽度"
                  @pointerdown="startCustomFieldKeyResize"
                  @dblclick="resetCustomFieldKeyWidthAuto"
                ></button>

                <el-select
                  v-model="item.type"
                  size="small"
                  class="field-type-select"
                  :disabled="effectiveReadonly"
                  @change="handleCustomFieldTypeChange(item)"
                >
                  <el-option label="文本" value="string" />
                  <el-option label="富文本" value="richtext" />
                  <el-option label="数值" value="number" />
                  <el-option label="布尔" value="boolean" />
                </el-select>

                <div class="field-value-container">
                  <el-input
                    v-if="item.type === 'string'"
                    :model-value="getTextFieldValue(item)"
                    size="small"
                    type="textarea"
                    autosize
                    class="field-value"
                    :readonly="effectiveReadonly"
                    @focus="beginLocalEditHistory('custom-field')"
                    @update:model-value="value => setTextFieldValue(item, value)"
                    @blur="endLocalEditHistory"
                  />

                  <div v-else-if="item.type === 'richtext'" class="field-richtext-editor">
                    <NoteEditor
                      :model-value="getTextFieldValue(item)"
                      layout="flow"
                      :readOnly="effectiveReadonly"
                      :show-toolbar="false"
                      :auto-focus-on-empty="false"
                      :min-height="84"
                      @update:model-value="value => setTextFieldValue(item, value)"
                    />
                  </div>

                  <el-input
                    v-else-if="item.type === 'number'"
                    :model-value="getTextFieldValue(item)"
                    size="small"
                    class="field-value"
                    :readonly="effectiveReadonly"
                    @focus="beginLocalEditHistory('custom-field')"
                    @update:model-value="value => setNumberFieldValue(item, value)"
                    @blur="endLocalEditHistory"
                  />

                  <el-switch
                    v-else
                    :model-value="getBooleanFieldValue(item)"
                    size="small"
                    :disabled="effectiveReadonly"
                    @update:model-value="value => setBooleanFieldValue(item, value)"
                  />
                </div>

                <el-button
                  link
                  type="danger"
                  size="small"
                  class="field-action-btn"
                  :disabled="effectiveReadonly"
                  @click="removeCustomField(index)"
                >
                  <el-icon><Close /></el-icon>
                </el-button>
              </div>
            </div>

            <div
              v-for="(item, key) in inheritedDirectFields"
              :key="`direct-${key}`"
              class="custom-field-item inherited-field"
              :class="{ 'is-richtext-field': item.type === 'richtext' }"
            >
              <div class="inherited-indicator">父</div>
              <span class="field-key-read">{{ key }}</span>
              <div class="field-width-resizer-spacer" aria-hidden="true"></div>
              <span class="field-type-read">{{ getFieldTypeLabel(item.type, item.value) }}</span>
              <div class="field-value-container">
                <div
                  v-if="item.type === 'richtext'"
                  class="field-value-richtext-read"
                  v-html="getInheritedRichTextHtml(item.value)"
                ></div>
                <span v-else class="field-value-read">{{ formatInheritedValue(item.value) }}</span>
              </div>
              <el-button
                link
                type="primary"
                size="small"
                class="field-action-btn"
                :disabled="effectiveReadonly"
                @click="addInheritedField(String(key), item.value, item.type)"
              >
                <el-icon><Plus /></el-icon>
              </el-button>
            </div>

            <div
              v-for="(item, key) in inheritedAncestorFields"
              :key="`ancestor-${key}`"
              class="custom-field-item inherited-field ancestor-field"
              :class="{ 'is-richtext-field': item.type === 'richtext' }"
            >
              <div class="inherited-indicator ancestor">祖</div>
              <span class="field-key-read">{{ key }}</span>
              <div class="field-width-resizer-spacer" aria-hidden="true"></div>
              <span class="field-type-read">{{ getFieldTypeLabel(item.type, item.value) }}</span>
              <div class="field-value-container">
                <div
                  v-if="item.type === 'richtext'"
                  class="field-value-richtext-read"
                  v-html="getInheritedRichTextHtml(item.value)"
                ></div>
                <span v-else class="field-value-read">{{ formatInheritedValue(item.value) }}</span>
              </div>
              <el-button
                link
                type="primary"
                size="small"
                class="field-action-btn"
                :disabled="effectiveReadonly"
                @click="addInheritedField(String(key), item.value, item.type)"
              >
                <el-icon><Plus /></el-icon>
              </el-button>
            </div>
          </div>
        </div>

        <Teleport :to="props.toolTargets?.utilities || 'body'" :disabled="!props.toolTargets?.utilities">
        <section v-if="props.toolTargets ? props.toolTargets.utilities : detailedHeaderActive && showHistory"
          class="history-panel" :class="{ 'is-tool': Boolean(props.toolTargets) }" aria-label="操作日志">
          <h3 v-if="props.toolTargets" class="history-heading">操作日志</h3>
          <div v-if="!currentNote.history || currentNote.history.length === 0" class="state-line">暂无操作记录</div>
          <div v-else class="history-list">
            <div v-for="(entry, index) in sortedHistory" :key="index" class="history-item">
              <span class="history-time">{{ formatDateDetailed(entry.ts * 1000) }}</span>
              <span class="history-content">
                <el-tag size="small" :type="getFieldTagType(entry.f)" class="field-tag">{{ getFieldName(entry.f) }}</el-tag>
                <span class="history-value">{{ formatHistoryValue(entry.f, entry.v) }}</span>
              </span>
            </div>
          </div>
        </section>
        </Teleport>
      </div>

      <NoteBodyTool
        v-if="bodyReadingActive"
        :note="currentNote"
        :editable="!effectiveReadonly"
        :show-toolbar="false"
        @edit="emit('edit-body')"
      />
      <div
        v-else-if="showSourceHtmlEditor"
        ref="sourceHtmlEditorRef"
        class="source-html-preview"
        :class="`is-${effectiveEditorLayout}`"
        :contenteditable="!effectiveReadonly"
        :aria-readonly="String(effectiveReadonly)"
        @click="handleSourceHtmlClick"
        @focus="beginLocalEditHistory('content')"
        @input="handleSourceHtmlInput"
        @blur="handleSourceHtmlEditBlur"
      ></div>
      <PlateEditor
        v-else-if="currentNote.format_type === 'plate' || currentNote.format_type === 'markdown'"
        ref="plateEditorRef"
        :key="`${currentNote.id}:${currentNote.format_type}`"
        :model-value="currentNote.content ?? ''"
        :markdown="currentNote.format_type === 'markdown'"
        @update:model-value="currentNote.content = $event"
        :read-only="effectiveReadonly"
        :submit-draft="agentDocumentActive ? submitPlateDraft : undefined"
        :agent-capability="agentDocumentActive ? agentCapability : undefined"
        @change="handleContentChange"
        @save="flush"
      />
      <NoteEditor
        v-else
        :key="currentNote.id || 'new'"
        v-model="currentNote.content"
        :layout="effectiveEditorLayout"
        :embedded="Boolean(props.headerTargets)"
        :readOnly="effectiveReadonly"
        :show-toolbar="!readonlyPresentationActive"
        :show-wrap-toggle="!readonlyPresentationActive"
        :min-height="props.editorMinHeight"
        @change="handleContentChange"
      />
      <div
        v-if="sourceImageMenu.visible"
        class="source-image-menu"
        :style="sourceImageMenuStyle"
        @mousedown.prevent
        @click.stop
      >
        <el-button-group>
          <el-button size="small" @click="setSourceImageWidth('30%')">30%</el-button>
          <el-button size="small" @click="setSourceImageWidth('50%')">50%</el-button>
          <el-button size="small" @click="setSourceImageWidth('100%')">100%</el-button>
          <el-button size="small" @click="openSourceImage">原图</el-button>
          <el-button size="small" @click="copySourceImageUrl">复制链接</el-button>
          <el-button v-if="!effectiveReadonly" size="small" type="danger" @click="deleteSourceImage">删除</el-button>
        </el-button-group>
      </div>
    </div>

    <NodeHelpDialog v-model="showHelpDialog" />
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, h, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { ArrowDown, ArrowRight, Close, List, Loading, Plus } from '@element-plus/icons-vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import type { NoteNode } from '@/api/notes';
import NodeHelpDialog from './NodeHelpDialog.vue';
import NodeSelector from './NodeSelector.vue';
import NoteTypeSelector from './NoteTypeSelector.vue';
import SortableOrderHandle from '../../../components/SortableOrderHandle.vue';
import { localTimeText, replaceLocalDate, replaceLocalTime } from '@/utils/smartTime';
import NoteBodyTool from '../body-tools/NoteBodyTool.vue';
import InlineEditableValue from '../../../components/InlineEditableValue.vue';
import { notePropertyColumns } from '@/features/notes/notePropertyLayout';
import { platePlainText, readPlateContent, writePlateContent } from '../../../components/rich-text/plateDocument';
import { formatNoteDateTime, formatNoteDateTimeDetailed } from '@/utils/dateFormat';
import {
  applyEditableNoteSnapshot,
  areEditableNoteSnapshotsEqual,
  buildEditableNotePatch,
  buildEditableNoteExpectedFields,
  buildNoteDraftStorageKey,
  buildScopedNoteDraftStorageKey,
  cloneEditableNoteSnapshot,
  convertNoteCustomFieldValue,
  createEditableNoteSnapshot,
  createNoteCustomFieldItem,
  getEditableNoteChangedFields,
  isEditableNoteSaveConflict,
  mergeEditableNoteDraft,
  noteCustomFieldItemsToList,
  noteCustomFieldsToItems,
  noteSnapshotToNode,
  normalizeNoteCustomFieldType,
  type EditableNotePatch,
  type EditableNoteExpectedFields,
  type EditableNoteFieldName,
  type EditableNoteSnapshot,
  type EditableNoteSaveResult,
  type NoteCustomFieldItem,
  type NoteCustomFieldType
} from '@/features/notes/noteAutoSave';
import {
  evaluateCompletionProgressExpr,
  getCompletionProgressExprFromCustomFields,
  isDefaultFullCompletionProgressExpr,
  mergeEditableCustomFieldsWithSystemFields,
  normalizeCompletionProgressExpr,
  resolveCompletionProgressFillRatio,
  stripNoteSystemCustomFields,
} from '@/features/notes/noteProgress';
import { NOTE_WEIGHT_DEFAULT, normalizeNoteWeight } from '@/features/notes/noteWeight';
import { noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs';
import { useUiBooleanPreference } from '@/utils/uiBooleanPreference';
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '@/features/notes/noteEditorHeader';
import { useAutoSave, type AutoSaveDraftCandidate } from '@/utils/useAutoSave';
import { submitConversationDraft } from '@/api/agentTasks';
import { adoptSubmittedConversation, requestErrorText, type PlateDraftSubmission } from '../../agent-tasks/agentTaskModel';
import { useDocumentAgentTasks } from '../../agent-tasks/documentAgentTasks';
import { getSaveClientInstanceId } from '@/utils/saveMutationIdentity';
import { derivePrimaryNodeType, getNodeStatusConfig, getNodeTypeConfig, normalizeNoteTypeAssignments } from '@/features/notes/nodeConfig';
import { useSortableList } from '@/utils/useSortableList';
import {
  derivePrimaryCategory,
  deriveLegacySemanticsFromTaxonomy,
  deriveNoteTaxonomyFromLegacy,
  NOTE_CATEGORY_DEFAULT,
  NOTE_FORM_DEFAULT,
  NOTE_LIFECYCLE_STAGE_DEFAULT,
  NOTE_SCENE_DEFAULT,
  normalizeNoteCategories
} from '@/features/notes/noteSemantics';

const PlateEditor = defineAsyncComponent(() => import('../../../components/PlateEditor.vue'));
const NoteEditor = defineAsyncComponent(() => import('../../../components/NoteEditor.vue'));

const props = defineProps<{
  modelValue?: NoteNode;
  headerTargets?: NoteEditorHeaderTargets;
  toolTargets?: NoteEditorToolTargets;
  loading?: boolean;
  readonly?: boolean;
  emptyText?: string;
  showPrivateToggle?: boolean;
  lockTitle?: boolean;
  lockNodeType?: boolean;
  lockNoteForm?: boolean;
  readonlyPresentation?: boolean;
  /** Host-controlled reading view. The original note data stays untouched while
   * the body is presented as a tool; switching this off mounts the real editor. */
  bodyReading?: boolean;
  /** Embedded presentation (e.g. a pgraph body panel): body only, the host owns the title;
   * metadata, custom fields and history stay on the standalone document page. */
  compact?: boolean;
  editorLayout?: 'fill' | 'flow';
  editorMinHeight?: number;
  draftStorageKey?: string | null;
  /** Independent document identity (/api/note-docs ref) for explicit
   * conversation submission. Hosts without it never offer local agent runs. */
  agentDocumentId?: string | null;
  onSave?: (note: NoteNode, patch?: EditableNotePatch, expectedFields?: EditableNoteExpectedFields) => Promise<EditableNoteSaveResult>;
  onSaveKeepalive?: (note: NoteNode, patch?: EditableNotePatch, expectedFields?: EditableNoteExpectedFields) => void;
}>();

const effectiveEditorLayout = computed(() => props.editorLayout || 'fill');

const emit = defineEmits<{
  (e: 'update:modelValue', note: NoteNode): void;
  (e: 'change', note: NoteNode): void;
  (e: 'draft-change', note: NoteNode): void;
  (e: 'dirty-change', dirty: boolean): void;
  (e: 'edit-body'): void;
}>();

interface InheritedFieldItem {
  type: NoteCustomFieldType;
  value: string | number | boolean;
}

interface LocalNoteHistoryEntry {
  snapshot: EditableNoteSnapshot;
  key: string;
  reason: string;
  createdAt: number;
}

interface DraftDiffRow {
  label: string;
  serverText: string;
  draftText: string;
}

const CONTENT_SAVE_DELAY_MS = 1000;
const META_SAVE_DELAY_MS = 500;
const SAVE_CONFLICT_RETRY_LIMIT = 4;
const INTERACTIVE_CONFLICT_FIELDS = new Set<EditableNoteFieldName>(['title', 'content', 'custom_fields']);
const LOCAL_NOTE_UNDO_STACK_LIMIT = 40;
const EMPTY_RICH_TEXT_HTML_VALUES = new Set(['', '<p><br></p>', '<p></p>']);
const CUSTOM_FIELD_KEY_WIDTH_MIN = 96;
const CUSTOM_FIELD_KEY_WIDTH_MAX = 360;
const CUSTOM_FIELD_KEY_WIDTH_PADDING = 32;
const CUSTOM_FIELDS_COLLAPSED_KEY = 'codeyun.note-editor.custom-fields-collapsed.v1';
const CUSTOM_FIELDS_COLLAPSED_EVENT = 'codeyun:note-editor-custom-fields-collapsed';

const currentNote = ref<NoteNode | undefined>();
function showClippedHeaderTitle(event: MouseEvent) {
  const element = event.currentTarget as HTMLElement;
  if (element.scrollWidth > element.clientWidth) element.title = currentNote.value?.title || '';
  else element.removeAttribute('title');
}
const saveStatus = ref<'saved' | 'saving' | 'unsaved'>('saved');
const showHistory = ref(false);
const showHelpDialog = ref(false);
const historyButtonType = computed<'primary' | undefined>(() => showHistory.value ? 'primary' : undefined);
const effectiveReadonly = computed(() => Boolean(props.readonly) || currentNote.value?.can_edit === false);
const titleReadonly = computed(() => effectiveReadonly.value || Boolean(props.lockTitle));
const toolTitleEditing = ref(false);
const titleInput = ref<{ focus: () => void; select: () => void } | null>(null);
async function editToolTitle() {
  if (!props.headerTargets?.title || titleReadonly.value) return;
  toolTitleEditing.value = true;
  await nextTick();
  titleInput.value?.focus();
  titleInput.value?.select();
}
function finishTitleEdit() {
  endLocalEditHistory();
  toolTitleEditing.value = false;
}
// 草稿使用字符串 ID，保存响应可能返回数字；同一文档的保存回写不能结束改名。
watch(() => String(props.modelValue?.id ?? ''), () => { toolTitleEditing.value = false; });
const nodeTypeReadonly = computed(() => effectiveReadonly.value || Boolean(props.lockNodeType));
const formReadonly = computed(() => effectiveReadonly.value || Boolean(props.lockNoteForm));
const resolvedShowPrivateToggle = computed(() => Boolean(props.showPrivateToggle));
const readonlyPresentationActive = computed(() => Boolean(props.readonlyPresentation) && effectiveReadonly.value);
const bodyReadingActive = computed(() => Boolean(props.bodyReading));
const detailedHeaderAvailable = computed(() => !readonlyPresentationActive.value && !props.compact);
let preferenceOwner = 'local';
try { preferenceOwner = noteWorkspaceOwner(undefined, globalThis.localStorage.getItem('token')); } catch { /* Local-only fallback. */ }
// 展开是用户偏好，不随节点、编辑器重建或正文阅读模式自动重置。
const propertiesExpanded = useUiBooleanPreference(`codeyun.note-editor.properties-expanded.v1:${preferenceOwner}`);
const detailedHeaderActive = computed(() => detailedHeaderAvailable.value && propertiesExpanded.value);
const isReady = computed(() => !!currentNote.value && currentNote.value.content !== undefined);
const currentPrimaryType = computed(() => derivePrimaryNodeType(
  currentNote.value?.note_categories,
  currentNote.value?.primary_category ?? (currentNote.value?.note_categories?.length ? NOTE_CATEGORY_DEFAULT : null)
));
const showCompletionProgressControl = computed(() => getNodeStatusConfig(currentNote.value?.lifecycle_stage ?? NOTE_LIFECYCLE_STAGE_DEFAULT).id === 'done');

const propertyGridRef = ref<HTMLElement | null>(null);
const propertyTracks = ref('minmax(0, max-content)');
let propertyLayoutObserver: ResizeObserver | null = null;
const observePropertyLayout = () => {
  propertyLayoutObserver?.disconnect();
  propertyLayoutObserver = null;
  const grid = propertyGridRef.value;
  if (!grid) return;
  const fields = Array.from(grid.children) as HTMLElement[];
  const update = () => {
    if (!grid.clientWidth) return; // A closed Tool has no measurable width.
    const widths = fields.map(field => {
      // Choose the row layout using compact widths. Grid then distributes
      // spare width up to each column's natural content width.
      const children = Array.from(field.children).filter(child => {
        const style = getComputedStyle(child);
        return child.getBoundingClientRect().width > 0 && style.position !== 'absolute' && style.position !== 'fixed';
      });
      return children.reduce((sum, child) => sum + (child.classList.contains('is-inline-selector')
        ? parseFloat(getComputedStyle(child).minWidth)
        : child.getBoundingClientRect().width), 0)
        + Math.max(0, children.length - 1) * (parseFloat(getComputedStyle(field).columnGap) || 0);
    });
    const columns = notePropertyColumns(widths, grid.clientWidth, parseFloat(getComputedStyle(grid).columnGap) || 0);
    const minimums = Array<number>(columns).fill(0);
    widths.forEach((width, index) => {
      const column = index % columns;
      minimums[column] = Math.max(minimums[column], width);
    });
    propertyTracks.value = minimums.map(width => `minmax(min(${width}px, 100%), max-content)`).join(' ');
  };
  propertyLayoutObserver = new ResizeObserver(update);
  [grid, ...fields, ...fields.flatMap(field => Array.from(field.children))].forEach(element => propertyLayoutObserver!.observe(element));
  update();
};
watch(propertyGridRef, observePropertyLayout, { flush: 'post' });
watch(showCompletionProgressControl, () => { void nextTick(observePropertyLayout); });
onUnmounted(() => propertyLayoutObserver?.disconnect());
const isOneNoteImportedNote = computed(() => {
  const source = String(getStoredCustomFieldValue(currentNote.value?.custom_fields, 'source') ?? '');
  const sourceKind = String(getStoredCustomFieldValue(currentNote.value?.custom_fields, 'source_kind') ?? '');
  return source.startsWith('onenote') || sourceKind === 'onenote_page';
});
const showSourceHtmlEditor = computed(() => (
  currentNote.value?.format_type !== 'plate'
  && isOneNoteImportedNote.value
  && !bodyReadingActive.value
  && !readonlyPresentationActive.value
  && Boolean(currentNote.value?.content)
));

const customFieldsList = ref<NoteCustomFieldItem[]>([]);
const ownCustomFieldsListRef = ref<HTMLElement | null>(null);
const sourceHtmlEditorRef = ref<HTMLElement | null>(null);
const sourceImageMenu = ref({
  visible: false,
  left: 0,
  top: 0,
  src: '',
  alt: '',
});
const localUndoStack = ref<LocalNoteHistoryEntry[]>([]);
const localRedoStack = ref<LocalNoteHistoryEntry[]>([]);
const sourceImageMenuStyle = computed(() => ({
  left: `${sourceImageMenu.value.left}px`,
  top: `${sourceImageMenu.value.top}px`,
}));
const customFieldKeyWidthMode = ref<'auto' | 'manual'>('auto');
const customFieldKeyWidth = ref(120);
const customFieldsCollapsed = ref(readCustomFieldsCollapsed());
const inheritedDirectFields = ref<Record<string, InheritedFieldItem>>({});
const inheritedAncestorFields = ref<Record<string, InheritedFieldItem>>({});
const inheritedFieldSource = ref<NoteNode['inherited_fields'] | null>(null);
const startEditingPart = ref<'date' | 'time' | null>(null);
const startDateTimeDraft = ref('');
const startDateTimeInvalid = ref(false);
const startDateTimeInput = ref<HTMLInputElement | null>(null);
const currentDraftKey = ref<string | null>(null);
const legacyDraftKey = ref<string | null>(null);
let customFieldKeyResizePointerId: number | null = null;
let customFieldKeyResizeStartX = 0;
let customFieldKeyResizeStartWidth = customFieldKeyWidth.value;
let customFieldKeyMeasureCanvas: HTMLCanvasElement | null = null;
let selectedSourceImageElement: HTMLImageElement | null = null;
let suppressLocalHistory = false;
let activeLocalEditHistoryEntry: LocalNoteHistoryEntry | null = null;
let activeLocalEditHistoryCommitted = false;
let pendingDraftResolutionNoteId: string | null = null;
let pendingDraftResolutionServerNote: NoteNode | null = null;
let draftResolutionSequence = 0;

const removeLocalDraftByKey = (draftKey: string | null) => {
  if (!draftKey || typeof window === 'undefined' || typeof window.localStorage === 'undefined') return;
  try {
    window.localStorage.removeItem(draftKey);
  } catch {
    // Ignore storage access errors. The in-memory autosave state is still reset below when active.
  }
};

function readCustomFieldsCollapsed() {
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') return false;
  return window.localStorage.getItem(CUSTOM_FIELDS_COLLAPSED_KEY) === '1';
}

const setCustomFieldsCollapsed = (collapsed: boolean, options: { broadcast?: boolean } = {}) => {
  customFieldsCollapsed.value = collapsed;
  if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') return;
  window.localStorage.setItem(CUSTOM_FIELDS_COLLAPSED_KEY, collapsed ? '1' : '0');
  if (options.broadcast !== false) {
    window.dispatchEvent(new CustomEvent(CUSTOM_FIELDS_COLLAPSED_EVENT, { detail: { collapsed } }));
  }
};

const toggleCustomFieldsCollapsed = () => {
  setCustomFieldsCollapsed(!customFieldsCollapsed.value);
};

const handleCustomFieldsCollapsedStorage = (event: StorageEvent) => {
  if (event.key !== CUSTOM_FIELDS_COLLAPSED_KEY || event.newValue == null) return;
  customFieldsCollapsed.value = event.newValue === '1';
};

const handleCustomFieldsCollapsedEvent = (event: Event) => {
  const collapsed = (event as CustomEvent<{ collapsed?: unknown }>).detail?.collapsed;
  if (typeof collapsed === 'boolean') {
    customFieldsCollapsed.value = collapsed;
  }
};

const sortedHistory = computed(() => currentNote.value?.history ? [...currentNote.value.history].sort((a, b) => b.ts - a.ts) : []);
// 完成阶段的默认值直接显示为1；只由用户覆盖时存储表达式。
const completionProgressExpr = computed(() => {
  const expr = normalizeCompletionProgressExpr(currentNote.value?.completion_progress_expr);
  const stage = currentNote.value?.lifecycle_stage;
  return expr || (stage === 'done' || stage === 'predone' ? '1' : '');
});
const currentCompletionProgress = computed(() => resolveCompletionProgressFillRatio({
  lifecycleStage: currentNote.value?.lifecycle_stage,
  completionProgress: currentNote.value?.completion_progress,
  completionProgressExpr: currentNote.value?.completion_progress_expr,
  customFields: currentNote.value?.custom_fields,
}));
const customFieldKeyTexts = computed(() => {
  const texts = [
    ...customFieldsList.value.map(item => item.key),
    ...Object.keys(inheritedDirectFields.value),
    ...Object.keys(inheritedAncestorFields.value),
  ]
    .map(item => String(item ?? '').trim())
    .filter(Boolean);
  return texts.length ? texts : ['Key'];
});
const autoCustomFieldKeyWidth = computed(() => {
  const longestWidth = customFieldKeyTexts.value.reduce((maxWidth, text) => (
    Math.max(maxWidth, measureCustomFieldKeyTextWidth(text))
  ), 0);
  return clampCustomFieldKeyWidth(longestWidth + CUSTOM_FIELD_KEY_WIDTH_PADDING);
});
const resolvedCustomFieldKeyWidth = computed(() => (
  customFieldKeyWidthMode.value === 'manual' ? customFieldKeyWidth.value : autoCustomFieldKeyWidth.value
));
const customFieldColumnStyle = computed(() => ({
  '--custom-field-key-width': `${resolvedCustomFieldKeyWidth.value}px`
}));
const inheritedCustomFieldCount = computed(() => (
  Object.keys(inheritedDirectFields.value).length + Object.keys(inheritedAncestorFields.value).length
));
const customFieldsTotalCount = computed(() => customFieldsList.value.length + inheritedCustomFieldCount.value);
const customFieldsSummary = computed(() => {
  if (customFieldsTotalCount.value === 0) return '';
  if (inheritedCustomFieldCount.value > 0) {
    return `${customFieldsTotalCount.value} 项，含继承 ${inheritedCustomFieldCount.value}`;
  }
  return `${customFieldsTotalCount.value} 项`;
});

const clampCustomFieldKeyWidth = (value: number) => Math.max(
  CUSTOM_FIELD_KEY_WIDTH_MIN,
  Math.min(CUSTOM_FIELD_KEY_WIDTH_MAX, Math.round(value))
);

const getCustomFieldKeyMeasureFont = () => {
  if (typeof window === 'undefined') return '14px sans-serif';
  const bodyStyle = window.getComputedStyle(document.body);
  const fontSize = bodyStyle.fontSize || '14px';
  const fontFamily = bodyStyle.fontFamily || 'sans-serif';
  return `${fontSize} ${fontFamily}`;
};

const measureCustomFieldKeyTextWidth = (text: string) => {
  if (typeof document === 'undefined') return text.length * 9;
  customFieldKeyMeasureCanvas ??= document.createElement('canvas');
  const context = customFieldKeyMeasureCanvas.getContext('2d');
  if (!context) return text.length * 9;
  context.font = getCustomFieldKeyMeasureFont();
  return context.measureText(text).width;
};

const getStoredCustomFieldValue = (fields: unknown, key: string): unknown => {
  if (!Array.isArray(fields)) return undefined;
  for (const item of fields) {
    if (Array.isArray(item) && item[0] === key) return item[2];
    if (item && typeof item === 'object') {
      const record = item as Record<string, unknown>;
      if ((record.key === key || record.name === key) && 'value' in record) return record.value;
    }
  }
  return undefined;
};

const sanitizeSourcePreviewHtml = (html: string) => {
  const source = String(html || '');
  if (!source || typeof DOMParser === 'undefined') return source;

  try {
    const doc = new DOMParser().parseFromString(source, 'text/html');
    doc.body.querySelectorAll('script, iframe, object, embed, link, meta, title').forEach(element => element.remove());
    doc.body.querySelectorAll<HTMLElement>('*').forEach(element => {
      Array.from(element.attributes).forEach(attribute => {
        const name = attribute.name.toLowerCase();
        const value = attribute.value.trim().toLowerCase();
        if (name.startsWith('on')) {
          element.removeAttribute(attribute.name);
          return;
        }
        if ((name === 'href' || name === 'src') && value.startsWith('javascript:')) {
          element.removeAttribute(attribute.name);
        }
      });
    });
    return doc.body.innerHTML;
  } catch {
    return source;
  }
};

const syncSourceHtmlEditor = () => {
  const element = sourceHtmlEditorRef.value;
  if (!element || !showSourceHtmlEditor.value) return;
  if (typeof document !== 'undefined' && document.activeElement === element) return;
  const nextHtml = sanitizeSourcePreviewHtml(currentNote.value?.content || '');
  if (element.innerHTML !== nextHtml) element.innerHTML = nextHtml;
};

const hideSourceImageMenu = () => {
  sourceImageMenu.value.visible = false;
  sourceImageMenu.value.src = '';
  sourceImageMenu.value.alt = '';
  selectedSourceImageElement = null;
};

const getSourceImageAbsoluteUrl = () => {
  const src = sourceImageMenu.value.src;
  if (!src || typeof window === 'undefined') return src;
  try {
    return new URL(src, window.location.href).href;
  } catch {
    return src;
  }
};

const persistSourceHtmlEditorContent = (options: { immediate?: boolean } = {}) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const element = sourceHtmlEditorRef.value;
  if (!element) return;
  const sanitizedHtml = sanitizeSourcePreviewHtml(element.innerHTML);
  if (element.innerHTML !== sanitizedHtml) element.innerHTML = sanitizedHtml;
  if (currentNote.value.content !== sanitizedHtml) currentNote.value.content = sanitizedHtml;
  queueAutoSave({ immediate: false, delayMs: CONTENT_SAVE_DELAY_MS });
};

const showSourceImageMenu = (image: HTMLImageElement, event: MouseEvent) => {
  selectedSourceImageElement = image;
  const menuWidth = 390;
  const menuHeight = 38;
  const margin = 8;
  const viewportWidth = typeof window === 'undefined' ? menuWidth : window.innerWidth;
  const viewportHeight = typeof window === 'undefined' ? menuHeight : window.innerHeight;
  sourceImageMenu.value = {
    visible: true,
    left: Math.max(margin, Math.min(event.clientX + margin, viewportWidth - menuWidth - margin)),
    top: Math.max(margin, Math.min(event.clientY + margin, viewportHeight - menuHeight - margin)),
    src: image.getAttribute('src') || image.currentSrc || '',
    alt: image.getAttribute('alt') || '',
  };
};

const setSourceImageWidth = (width: string) => {
  if (!selectedSourceImageElement || effectiveReadonly.value) return;
  pushLocalUndoSnapshot('source-image');
  selectedSourceImageElement.style.width = width;
  selectedSourceImageElement.style.maxWidth = '100%';
  selectedSourceImageElement.style.height = 'auto';
  persistSourceHtmlEditorContent({ immediate: true });
};

const openSourceImage = () => {
  const url = getSourceImageAbsoluteUrl();
  if (!url || typeof window === 'undefined') return;
  const opened = window.open(url, '_blank');
  if (opened) opened.opener = null;
  hideSourceImageMenu();
};

const copySourceImageUrl = async () => {
  const url = getSourceImageAbsoluteUrl();
  if (!url) return;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(url);
    } else {
      const textarea = document.createElement('textarea');
      textarea.value = url;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      textarea.remove();
    }
    ElMessage.success('已复制图片链接');
  } catch {
    ElMessage.error('复制失败');
  }
};

const deleteSourceImage = () => {
  if (!selectedSourceImageElement || effectiveReadonly.value) return;
  pushLocalUndoSnapshot('source-image');
  selectedSourceImageElement.remove();
  hideSourceImageMenu();
  persistSourceHtmlEditorContent({ immediate: true });
};

const handleSourceHtmlInput = () => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const element = sourceHtmlEditorRef.value;
  if (!element) return;
  hideSourceImageMenu();
  currentNote.value.content = element.innerHTML;
  recordLocalEditHistory('content');
  queueAutoSave({ immediate: false, delayMs: CONTENT_SAVE_DELAY_MS });
};

const handleSourceHtmlClick = (event: MouseEvent) => {
  const targetNode = event.target instanceof Node ? event.target : null;
  const target = targetNode instanceof Element ? targetNode : targetNode?.parentElement ?? null;
  const root = sourceHtmlEditorRef.value;

  const image = target?.closest('img[src]') as HTMLImageElement | null;
  if (image && root?.contains(image)) {
    event.preventDefault();
    event.stopPropagation();
    showSourceImageMenu(image, event);
    return;
  }

  hideSourceImageMenu();

  const link = target?.closest('a[href]') as HTMLAnchorElement | null;
  if (!link || !root?.contains(link)) return;

  const rawHref = link.getAttribute('href')?.trim() || '';
  if (!rawHref || rawHref.toLowerCase().startsWith('javascript:')) return;

  event.preventDefault();
  event.stopPropagation();
  const opened = window.open(link.href, '_blank');
  if (opened) {
    opened.opener = null;
  } else {
    window.location.assign(link.href);
  }
};

const handleSourceHtmlBlur = () => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const element = sourceHtmlEditorRef.value;
  if (!element) return;
  hideSourceImageMenu();
  const sanitizedHtml = sanitizeSourcePreviewHtml(element.innerHTML);
  if (element.innerHTML !== sanitizedHtml) element.innerHTML = sanitizedHtml;
  if (currentNote.value.content !== sanitizedHtml) {
    currentNote.value.content = sanitizedHtml;
    queueAutoSave({ immediate: false, delayMs: CONTENT_SAVE_DELAY_MS });
  }
};

const handleSourceHtmlEditBlur = () => {
  handleSourceHtmlBlur();
  endLocalEditHistory();
};

const formatStartDate = (full: boolean) => {
  const date = new Date(currentNote.value?.start_at || 0);
  const parts = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')];
  return (full ? parts : parts.slice(1)).join('/');
};
const cancelStartDateTime = () => {
  startEditingPart.value = null;
  startDateTimeInvalid.value = false;
};
const editStartDateTime = async (part: 'date' | 'time') => {
  if (!currentNote.value || effectiveReadonly.value) return;
  startDateTimeDraft.value = part === 'date' ? formatStartDate(true) : localTimeText(currentNote.value.start_at);
  startDateTimeInvalid.value = false;
  startEditingPart.value = part;
  await nextTick();
  startDateTimeInput.value?.focus();
  startDateTimeInput.value?.select();
};
const commitStartDateTime = () => {
  if (!startEditingPart.value || !currentNote.value || effectiveReadonly.value) return;
  const previous = currentNote.value.start_at;
  const value = startEditingPart.value === 'date'
    ? replaceLocalDate(previous, startDateTimeDraft.value)
    : replaceLocalTime(previous, startDateTimeDraft.value);
  if (value === null) { startDateTimeInvalid.value = true; return; }
  if (value !== previous) {
    pushLocalUndoSnapshot(`start-${startEditingPart.value}`);
    currentNote.value.start_at = value;
    queueMetaAutoSave();
  }
  cancelStartDateTime();
};
// 同一节点自动保存回写不重置编辑；切换到别的节点才退出。
watch(() => String(currentNote.value?.id ?? ''), cancelStartDateTime);

const buildStoredCustomFields = () => mergeEditableCustomFieldsWithSystemFields(
  currentNote.value?.custom_fields,
  noteCustomFieldItemsToList(customFieldsList.value),
  currentNote.value?.completion_progress_expr ?? null
);

const syncCompletionProgressState = (
  customFields: unknown,
  source?: Partial<NoteNode> | null
) => {
  if (!currentNote.value) return;
  const expr = normalizeCompletionProgressExpr(
    source?.completion_progress_expr ?? getCompletionProgressExprFromCustomFields(customFields)
  );
  currentNote.value.completion_progress_expr = expr || null;
  currentNote.value.completion_progress = evaluateCompletionProgressExpr(expr);
};

const buildCurrentSnapshot = (): EditableNoteSnapshot | null => createEditableNoteSnapshot(currentNote.value, buildStoredCustomFields());

const getLocalHistorySnapshotKey = (snapshot: EditableNoteSnapshot) => JSON.stringify(snapshot);

const trimLocalHistoryStack = (stack: LocalNoteHistoryEntry[]) => {
  while (stack.length > LOCAL_NOTE_UNDO_STACK_LIMIT) {
    stack.shift();
  }
};

const createLocalHistoryEntry = (reason: string): LocalNoteHistoryEntry | null => {
  if (suppressLocalHistory || effectiveReadonly.value) return null;
  const snapshot = buildCurrentSnapshot();
  if (!snapshot) return null;
  const clonedSnapshot = cloneEditableNoteSnapshot(snapshot);
  return {
    snapshot: clonedSnapshot,
    key: getLocalHistorySnapshotKey(clonedSnapshot),
    reason,
    createdAt: Date.now()
  };
};

const pushLocalUndoEntry = (
  entry: LocalNoteHistoryEntry | null | undefined,
  options: { skipCurrentCompare?: boolean } = {}
) => {
  if (!entry || suppressLocalHistory) return;
  const currentSnapshot = buildCurrentSnapshot();
  if (!currentSnapshot) return;
  if (!options.skipCurrentCompare && getLocalHistorySnapshotKey(currentSnapshot) === entry.key) return;
  const lastEntry = localUndoStack.value[localUndoStack.value.length - 1];
  if (lastEntry?.key === entry.key) return;
  localUndoStack.value.push(entry);
  trimLocalHistoryStack(localUndoStack.value);
  localRedoStack.value = [];
};

const pushLocalUndoSnapshot = (reason: string) => {
  pushLocalUndoEntry(createLocalHistoryEntry(reason), { skipCurrentCompare: true });
};

const resetLocalUndoHistory = () => {
  localUndoStack.value = [];
  localRedoStack.value = [];
  activeLocalEditHistoryEntry = null;
  activeLocalEditHistoryCommitted = false;
};

const beginLocalEditHistory = (reason: string) => {
  if (effectiveReadonly.value) return;
  activeLocalEditHistoryEntry = createLocalHistoryEntry(reason);
  activeLocalEditHistoryCommitted = false;
};

const recordLocalEditHistory = (reason: string) => {
  if (activeLocalEditHistoryCommitted) return;
  if (!activeLocalEditHistoryEntry) {
    activeLocalEditHistoryEntry = createLocalHistoryEntry(reason);
  }
  pushLocalUndoEntry(activeLocalEditHistoryEntry);
  activeLocalEditHistoryCommitted = true;
};

const endLocalEditHistory = () => {
  activeLocalEditHistoryEntry = null;
  activeLocalEditHistoryCommitted = false;
};

const restoreLocalHistorySnapshot = (snapshot: EditableNoteSnapshot) => {
  if (!currentNote.value) return;
  suppressLocalHistory = true;
  try {
    syncCurrentNoteFromSnapshot(cloneEditableNoteSnapshot(snapshot), currentNote.value);
    if (currentNote.value) {
      emit('change', currentNote.value);
    }
  } finally {
    suppressLocalHistory = false;
  }
  queueAutoSave({ immediate: true, delayMs: 0 });
  window.setTimeout(syncSourceHtmlEditor, 0);
};

const undoLocalNoteChange = () => {
  const entry = localUndoStack.value.pop();
  if (!entry) return false;
  const currentEntry = createLocalHistoryEntry('redo');
  if (currentEntry) {
    localRedoStack.value.push(currentEntry);
    trimLocalHistoryStack(localRedoStack.value);
  }
  restoreLocalHistorySnapshot(entry.snapshot);
  return true;
};

const redoLocalNoteChange = () => {
  const entry = localRedoStack.value.pop();
  if (!entry) return false;
  const currentEntry = createLocalHistoryEntry('undo');
  if (currentEntry) {
    localUndoStack.value.push(currentEntry);
    trimLocalHistoryStack(localUndoStack.value);
  }
  restoreLocalHistorySnapshot(entry.snapshot);
  return true;
};

const isUndoShortcut = (event: KeyboardEvent) => (
  (event.ctrlKey || event.metaKey)
  && !event.altKey
  && event.key.toLowerCase() === 'z'
  && !event.shiftKey
);

const isRedoShortcut = (event: KeyboardEvent) => (
  (event.ctrlKey || event.metaKey)
  && !event.altKey
  && (
    event.key.toLowerCase() === 'y'
    || (event.key.toLowerCase() === 'z' && event.shiftKey)
  )
);

const shouldLetFocusedEditorHandleUndoRedo = (target: EventTarget | null) => {
  if (!(target instanceof HTMLElement)) return false;
  if (target.closest('[data-slate-editor]')) return true;
  if (target.closest('.field-richtext-editor')) return true;
  if (target.closest('.title-input, .field-key, .field-value, .progress-expr-input, .source-html-preview')) {
    return true;
  }
  const tagName = target.tagName.toLowerCase();
  if (tagName === 'input' || tagName === 'textarea' || target.isContentEditable) return true;
  return false;
};

const handleLocalUndoRedoKeydown = (event: KeyboardEvent) => {
  if (effectiveReadonly.value || event.defaultPrevented) return;
  if (!isUndoShortcut(event) && !isRedoShortcut(event)) return;
  if (shouldLetFocusedEditorHandleUndoRedo(event.target)) return;

  const handled = isUndoShortcut(event)
    ? undoLocalNoteChange()
    : redoLocalNoteChange();
  if (!handled) return;
  event.preventDefault();
  event.stopPropagation();
};

const normalizeDiffText = (value: unknown) => String(value ?? '').replace(/\s+/g, ' ').trim();

const htmlToDiffText = (html: unknown) => {
  const raw = String(html ?? '');
  if (!raw) return '';
  if (typeof window !== 'undefined' && typeof DOMParser !== 'undefined') {
    try {
      const doc = new DOMParser().parseFromString(raw, 'text/html');
      return normalizeDiffText(doc.body.textContent || '');
    } catch {
      // Fall back to the lightweight tag strip below.
    }
  }
  return normalizeDiffText(raw.replace(/<[^>]*>/g, ' '));
};

const truncateDiffText = (value: unknown, maxLength = 500) => {
  const text = normalizeDiffText(value);
  if (!text) return '空';
  return text.length > maxLength ? `${text.slice(0, maxLength)}...` : text;
};

const diffValueText = (snapshot: EditableNoteSnapshot, key: keyof EditableNoteSnapshot) => {
  if (key === 'content') return currentNote.value?.format_type === 'plate' ? platePlainText(snapshot.content) : htmlToDiffText(snapshot.content);
  if (key === 'start_at') return formatDateDetailed(snapshot.start_at);
  if (key === 'note_categories') {
    return snapshot.note_categories
      .map(item => String((item as { label?: string; key?: string }).label || (item as { key?: string }).key || ''))
      .filter(Boolean)
      .join('、') || '无';
  }
  if (key === 'custom_fields') return snapshot.custom_fields.map(item => `${item[0]}=${String(item[2])}`).join('；') || '无';
  const value = snapshot[key];
  if (Array.isArray(value)) return JSON.stringify(value);
  return String(value ?? '');
};

const buildDraftDiffRows = (
  draftSnapshot: EditableNoteSnapshot,
  serverSnapshot: EditableNoteSnapshot,
  fieldNames: EditableNoteFieldName[] = getEditableNoteChangedFields(serverSnapshot, draftSnapshot)
): DraftDiffRow[] => {
  const fieldLabels: Record<EditableNoteFieldName, string> = {
    title: '标题',
    content: '正文',
    weight: '权重',
    start_at: '起始时间',
    note_categories: '分类',
    primary_category: '主分类',
    note_form: '形态',
    lifecycle_stage: '阶段',
    color: '颜色',
    private_level: '私密',
    custom_fields: '自定义属性'
  };
  const fields: Array<[EditableNoteFieldName, string]> = [
    ['title', '标题'],
    ['content', '正文'],
    ['weight', '权重'],
    ['start_at', '起始时间'],
    ['note_categories', '分类'],
    ['primary_category', '主分类'],
    ['note_form', '形态'],
    ['lifecycle_stage', '阶段'],
    ['color', '颜色'],
    ['private_level', '私密'],
    ['custom_fields', '自定义属性']
  ].filter(([key]) => fieldNames.includes(key));

  return fields
    .map(([key, label]) => {
      const serverText = diffValueText(serverSnapshot, key);
      let draftText = diffValueText(draftSnapshot, key);
      if (normalizeDiffText(serverText) === normalizeDiffText(draftText)) {
        draftText = `${draftText || '空'}（底层${fieldLabels[key]}结构不同）`;
      }
      return { label, serverText, draftText };
    })
    .filter((item): item is DraftDiffRow => Boolean(item));
};

const buildDraftRestoreMessage = (
  pendingDraft: AutoSaveDraftCandidate<EditableNoteSnapshot>,
  serverSnapshot: EditableNoteSnapshot,
  conflictingFields: EditableNoteFieldName[]
) => {
  const rows = buildDraftDiffRows(pendingDraft.snapshot, serverSnapshot, conflictingFields);
  const summary = `检测到 ${formatDateDetailed(pendingDraft.updatedAt)} 的未保存编辑，服务器也修改了相同字段。`;

  return h('div', { class: 'draft-restore-message' }, [
    h('p', { class: 'draft-restore-summary' }, summary),
    h('div', { class: 'draft-diff-panel' }, rows.length
      ? [
          h('div', { class: 'draft-diff-head' }, [
            h('span', '字段'),
            h('span', '服务器版本'),
            h('span', '本地草稿')
          ]),
          ...rows.slice(0, 6).map(row => h('div', { class: 'draft-diff-row' }, [
            h('span', { class: 'draft-diff-label' }, row.label),
            h('span', { class: 'draft-diff-value', title: normalizeDiffText(row.serverText) }, truncateDiffText(row.serverText)),
            h('span', { class: 'draft-diff-value is-draft', title: normalizeDiffText(row.draftText) }, truncateDiffText(row.draftText))
          ])),
          rows.length > 6
            ? h('div', { class: 'draft-diff-more' }, `还有 ${rows.length - 6} 项差异`)
            : null
        ]
      : [h('div', { class: 'draft-diff-empty' }, '没有检测到可展示的字段差异')]
    )
  ]);
};

const normalizeIncomingNote = (note: NoteNode) => {
  const cloned = JSON.parse(JSON.stringify(note)) as NoteNode;
  if (cloned.start_at && cloned.start_at < 10000000000) cloned.start_at *= 1000;
  if (cloned.updated_at && cloned.updated_at < 10000000000) cloned.updated_at *= 1000;
  if (cloned.created_at && cloned.created_at < 10000000000) cloned.created_at *= 1000;
  const hasExplicitCategories = Array.isArray(cloned.note_categories);
  const hasLegacyCategoryInput = (Array.isArray(cloned.note_types) && cloned.note_types.length > 0)
    || (typeof cloned.node_type === 'string' && cloned.node_type.trim() && !['note', 'doc', 'memo'].includes(cloned.node_type.trim()));
  const taxonomy = Array.isArray(cloned.note_categories) || cloned.primary_category
    ? deriveLegacySemanticsFromTaxonomy(
      cloned.note_categories,
      cloned.primary_category ?? (hasExplicitCategories ? null : NOTE_CATEGORY_DEFAULT),
      cloned.note_form ?? NOTE_FORM_DEFAULT,
      cloned.note_scene ?? cloned.note_kind ?? NOTE_SCENE_DEFAULT,
      cloned.lifecycle_stage ?? cloned.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
    )
    : (cloned.note_form || cloned.note_scene || cloned.lifecycle_stage) && !hasLegacyCategoryInput
      ? deriveLegacySemanticsFromTaxonomy(
        [],
        null,
        cloned.note_form ?? NOTE_FORM_DEFAULT,
        cloned.note_scene ?? cloned.note_kind ?? NOTE_SCENE_DEFAULT,
        cloned.lifecycle_stage ?? cloned.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
      )
    : deriveNoteTaxonomyFromLegacy(
      cloned.note_types,
      cloned.node_type ?? 'note',
      cloned.note_kind ?? NOTE_SCENE_DEFAULT,
      cloned.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
    );
  cloned.note_categories = taxonomy.note_categories;
  cloned.primary_category = taxonomy.primary_category;
  cloned.note_form = taxonomy.note_form;
  cloned.note_scene = taxonomy.note_scene;
  cloned.lifecycle_stage = taxonomy.lifecycle_stage;
  cloned.note_types = taxonomy.note_types ?? cloned.note_types;
  cloned.node_type = taxonomy.node_type ?? cloned.node_type;
  cloned.note_kind = taxonomy.note_kind ?? cloned.note_kind;
  cloned.node_status = taxonomy.node_status ?? cloned.node_status;
  cloned.can_edit = Boolean(cloned.can_edit);
  return cloned;
};

const cloneInheritedFieldSource = (source: NoteNode['inherited_fields'] | null | undefined) => (
  source ? JSON.parse(JSON.stringify(source)) as NoteNode['inherited_fields'] : null
);

const assignInheritedField = (
  target: Record<string, InheritedFieldItem>,
  ownKeys: Set<string>,
  seenInheritedKeys: Set<string>,
  key: unknown,
  type: unknown,
  value: unknown
) => {
  if (typeof key !== 'string') return;
  const normalizedKey = key.trim();
  if (!normalizedKey || ownKeys.has(normalizedKey) || seenInheritedKeys.has(normalizedKey)) return;
  target[normalizedKey] = {
    type: normalizeNoteCustomFieldType(type),
    value: typeof value === 'boolean' || typeof value === 'number' ? value : String(value ?? '')
  };
  seenInheritedKeys.add(normalizedKey);
};

const refreshInheritedFields = (source?: Partial<NoteNode> | null) => {
  inheritedDirectFields.value = {};
  inheritedAncestorFields.value = {};
  if (source?.inherited_fields) {
    inheritedFieldSource.value = cloneInheritedFieldSource(source.inherited_fields);
  }

  const inheritedFields = source?.inherited_fields || inheritedFieldSource.value;
  if (!inheritedFields) return;

  const ownKeys = new Set(customFieldsList.value.map(item => item.key.trim()).filter(Boolean));
  const seenInheritedKeys = new Set<string>();
  const appendFields = (target: Record<string, InheritedFieldItem>, list: unknown) => {
    if (!Array.isArray(list)) return;
    list.forEach(item => {
      if (Array.isArray(item) && item.length >= 3) {
        assignInheritedField(target, ownKeys, seenInheritedKeys, item[0], item[1], item[2]);
      }
    });
  };

  appendFields(inheritedDirectFields.value, inheritedFields.direct);
  appendFields(inheritedAncestorFields.value, inheritedFields.ancestors);
};

const syncCurrentNoteFromSnapshot = (snapshot: EditableNoteSnapshot, source?: Partial<NoteNode> | null) => {
  if (!currentNote.value && !source) return;
  currentNote.value = applyEditableNoteSnapshot((source ? { ...(currentNote.value as NoteNode | undefined), ...source } : currentNote.value!) as NoteNode, snapshot);
  syncCompletionProgressState(snapshot.custom_fields, source);
  customFieldsList.value = noteCustomFieldsToItems(stripNoteSystemCustomFields(snapshot.custom_fields));
  refreshInheritedFields(source ?? currentNote.value);
  if (currentNote.value) emit('update:modelValue', currentNote.value);
};

const stopCustomFieldKeyResize = () => {
  if (customFieldKeyResizePointerId === null) return;
  customFieldKeyResizePointerId = null;
  window.removeEventListener('pointermove', handleCustomFieldKeyResizeMove);
  window.removeEventListener('pointerup', stopCustomFieldKeyResize);
  window.removeEventListener('pointercancel', stopCustomFieldKeyResize);
  document.body.style.cursor = '';
  document.body.style.userSelect = '';
};

function handleCustomFieldKeyResizeMove(event: PointerEvent) {
  if (customFieldKeyResizePointerId === null) return;
  const deltaX = event.clientX - customFieldKeyResizeStartX;
  const nextWidth = clampCustomFieldKeyWidth(customFieldKeyResizeStartWidth + deltaX);
  customFieldKeyWidth.value = nextWidth;
}

const startCustomFieldKeyResize = (event: PointerEvent) => {
  customFieldKeyWidthMode.value = 'manual';
  customFieldKeyResizePointerId = event.pointerId;
  customFieldKeyResizeStartX = event.clientX;
  customFieldKeyResizeStartWidth = resolvedCustomFieldKeyWidth.value;
  customFieldKeyWidth.value = resolvedCustomFieldKeyWidth.value;
  document.body.style.cursor = 'col-resize';
  document.body.style.userSelect = 'none';
  window.addEventListener('pointermove', handleCustomFieldKeyResizeMove);
  window.addEventListener('pointerup', stopCustomFieldKeyResize);
  window.addEventListener('pointercancel', stopCustomFieldKeyResize);
  event.preventDefault();
};

const resetCustomFieldKeyWidthAuto = () => {
  customFieldKeyWidthMode.value = 'auto';
  customFieldKeyWidth.value = autoCustomFieldKeyWidth.value;
};

useSortableList({
  listRef: ownCustomFieldsListRef,
  getDeps: () => [currentNote.value?.id ?? '', effectiveReadonly.value, customFieldsList.value.length] as const,
  isEnabled: () => Boolean(currentNote.value?.id) && !effectiveReadonly.value && customFieldsList.value.length > 1,
  ghostClass: 'custom-field-sortable-ghost',
  onReorder: (oldIndex, newIndex) => {
    const reordered = [...customFieldsList.value];
    const [movedItem] = reordered.splice(oldIndex, 1);
    if (!movedItem) return;
    pushLocalUndoSnapshot('custom-field-reorder');
    reordered.splice(Math.min(newIndex, reordered.length), 0, movedItem);
    customFieldsList.value = reordered;
    syncCustomFields();
  }
});

const autoSave = useAutoSave<EditableNoteSnapshot>({
  debounceMs: CONTENT_SAVE_DELAY_MS,
  retryDelayMs: 1500,
  maxRetryDelayMs: 30000,
  equals: areEditableNoteSnapshotsEqual,
  storageKey: () => currentDraftKey.value,
  save: async snapshot => {
    if (!props.onSave) return snapshot;
    let baseline = autoSave.getBaselineSnapshot();
    let candidateSnapshot = cloneEditableNoteSnapshot(snapshot);
    let sourceNote = currentNote.value;
    let keepLocalConflictFields = false;

    for (let attempt = 0; attempt <= SAVE_CONFLICT_RETRY_LIMIT; attempt += 1) {
      const patch = buildEditableNotePatch(candidateSnapshot, baseline);
      if (!Object.keys(patch).length) return candidateSnapshot;
      const expectedFields = buildEditableNoteExpectedFields(patch, baseline);
      const saveResult = await props.onSave(
        noteSnapshotToNode(sourceNote, candidateSnapshot),
        patch,
        expectedFields
      );

      if (!isEditableNoteSaveConflict(saveResult)) {
        const normalizedSavedNote = saveResult ? normalizeIncomingNote(saveResult) : null;
        const canonicalSnapshot = createEditableNoteSnapshot(
          normalizedSavedNote || noteSnapshotToNode(sourceNote, candidateSnapshot)
        ) ?? candidateSnapshot;
        if (currentNote.value?.id === snapshot.id) {
          const latestSnapshot = buildCurrentSnapshot() ?? autoSave.getLatestSnapshot();
          const hasNewerLocalDraft = latestSnapshot
            ? !areEditableNoteSnapshotsEqual(latestSnapshot, snapshot)
            : false;
          syncCurrentNoteFromSnapshot(
            hasNewerLocalDraft && latestSnapshot ? latestSnapshot : canonicalSnapshot,
            normalizedSavedNote
          );
          emit('change', currentNote.value!);
        }
        return canonicalSnapshot;
      }

      const latestNote = normalizeIncomingNote(saveResult.latestNote);
      const latestServerSnapshot = createEditableNoteSnapshot(latestNote);
      if (!latestServerSnapshot) throw new Error('无法读取服务器最新版本');
      const merge = mergeEditableNoteDraft(candidateSnapshot, baseline, latestServerSnapshot);
      const interactiveConflicts = merge.conflictingFields.filter(field => INTERACTIVE_CONFLICT_FIELDS.has(field));

      if (interactiveConflicts.length > 0 && !keepLocalConflictFields) {
        const pendingDraft: AutoSaveDraftCandidate<EditableNoteSnapshot> = {
          updatedAt: Date.now(),
          snapshot: cloneEditableNoteSnapshot(candidateSnapshot),
          baselineSnapshot: baseline ? cloneEditableNoteSnapshot(baseline) : null,
          hasConflict: true
        };
        try {
          await ElMessageBox.confirm(
            buildDraftRestoreMessage(pendingDraft, latestServerSnapshot, interactiveConflicts),
            '合并同时发生的编辑',
            {
              confirmButtonText: '保留我的编辑',
              cancelButtonText: '使用服务器版本',
              customClass: 'draft-restore-dialog',
              type: 'warning'
            }
          );
          keepLocalConflictFields = true;
        } catch {
          syncCurrentNoteFromSnapshot(latestServerSnapshot, latestNote);
          ElMessage.info('已使用服务器版本');
          return latestServerSnapshot;
        }
      }

      candidateSnapshot = merge.mergedSnapshot;
      baseline = latestServerSnapshot;
      sourceNote = latestNote;
      syncCurrentNoteFromSnapshot(candidateSnapshot, latestNote);
      emit('draft-change', noteSnapshotToNode(latestNote, candidateSnapshot));
    }

    throw new Error('当前修改暂未同步，系统将继续重试');
  },
  onError: error => {
    // 草稿和后台重试由 useAutoSave 托管，临时同步失败不打断编辑。
    console.error(error);
  },
  saveOnPageHide: (snapshot, baselineSnapshot) => {
    if (!props.onSaveKeepalive) return;
    const patch = buildEditableNotePatch(snapshot, baselineSnapshot);
    if (!Object.keys(patch).length) return;
    const expectedFields = buildEditableNoteExpectedFields(patch, baselineSnapshot);
    props.onSaveKeepalive(noteSnapshotToNode(currentNote.value, snapshot), patch, expectedFields);
  }
});

watch(autoSave.saveStatus, value => { saveStatus.value = value; });
watch(autoSave.hasUnsavedChanges, value => { emit('dirty-change', value); }, { immediate: true });

const migrateLegacyDraftToCurrentTab = () => {
  const sourceKey = legacyDraftKey.value;
  const targetKey = currentDraftKey.value;
  if (!sourceKey || !targetKey || sourceKey === targetKey || typeof window === 'undefined') return;
  try {
    if (window.localStorage.getItem(targetKey) != null) return;
    const legacyDraft = window.localStorage.getItem(sourceKey);
    if (legacyDraft == null) return;
    window.localStorage.setItem(targetKey, legacyDraft);
    window.localStorage.removeItem(sourceKey);
  } catch {
    // Draft storage is best-effort; autosave continues in memory when unavailable.
  }
};

watch(() => props.modelValue, async newVal => {
  if (currentNote.value && autoSave.hasUnsavedChanges.value && (!newVal || currentNote.value.id !== newVal.id)) {
    await autoSave.flush();
  }

  if (!newVal) {
    draftResolutionSequence += 1;
    pendingDraftResolutionNoteId = null;
    pendingDraftResolutionServerNote = null;
    currentDraftKey.value = null;
    legacyDraftKey.value = null;
    currentNote.value = undefined;
    customFieldsList.value = [];
    inheritedFieldSource.value = null;
    refreshInheritedFields(null);
    autoSave.loadSnapshot(null, { draftStrategy: 'discard' });
    resetLocalUndoHistory();
    return;
  }

  const note = normalizeIncomingNote(newVal);
  const serverSnapshot = createEditableNoteSnapshot(note);
  if (!serverSnapshot) return;
  legacyDraftKey.value = props.draftStorageKey ?? buildNoteDraftStorageKey(note.id, note.title);
  currentDraftKey.value = buildScopedNoteDraftStorageKey(
    legacyDraftKey.value,
    getSaveClientInstanceId()
  );
  migrateLegacyDraftToCurrentTab();

  // A reactive store refresh may arrive while the recovery dialog is open.
  // Keep one recovery decision per document and advance its server snapshot
  // instead of starting another modal from the same local draft.
  if (pendingDraftResolutionNoteId === String(note.id)) {
    pendingDraftResolutionServerNote = note;
    syncCurrentNoteFromSnapshot(serverSnapshot, note);
    return;
  }

  if ((!currentNote.value || currentNote.value.id !== note.id) && note.inherited_fields == null) {
    inheritedFieldSource.value = null;
  }

  if (currentNote.value && currentNote.value.id === note.id) {
    if (autoSave.hasUnsavedChanges.value) {
      const liveSnapshot = buildCurrentSnapshot() ?? autoSave.getLatestSnapshot();
      const mergedSource = { ...(currentNote.value as NoteNode), ...note };
      if (liveSnapshot) syncCurrentNoteFromSnapshot(liveSnapshot, mergedSource);
      else {
        currentNote.value = mergedSource;
        refreshInheritedFields(currentNote.value);
        emit('update:modelValue', currentNote.value);
      }
      return;
    }

    const { snapshot: cleanSnapshot } = autoSave.loadSnapshot(serverSnapshot, { draftStrategy: 'discard' });
    syncCurrentNoteFromSnapshot(cleanSnapshot ?? serverSnapshot, note);
    saveStatus.value = autoSave.saveStatus.value;
    showHistory.value = false;
    return;
  }

  const { pendingDraft, expiredDraft } = autoSave.loadSnapshot(serverSnapshot);

  // Establish the new document identity before any asynchronous recovery UI.
  // Otherwise every store refresh still sees the previous document and opens
  // another copy of the same dialog.
  syncCurrentNoteFromSnapshot(serverSnapshot, note);
  resetLocalUndoHistory();
  saveStatus.value = autoSave.saveStatus.value;
  showHistory.value = false;

  if (expiredDraft) ElMessage.info('发现过期本地草稿，已忽略');

  if (pendingDraft) {
    const initialMerge = mergeEditableNoteDraft(
      pendingDraft.snapshot,
      pendingDraft.baselineSnapshot,
      serverSnapshot
    );

    // A draft with no local delta is a stale recovery artifact, not user work.
    if (initialMerge.localChangedFields.length === 0) {
      autoSave.loadSnapshot(serverSnapshot, { draftStrategy: 'discard' });
      return;
    }

    // Mature optimistic editors rebase independent fields automatically. The
    // backend enforces the same field-level preconditions on the actual write.
    if (initialMerge.conflictingFields.length === 0) {
      autoSave.loadSnapshot(serverSnapshot, { draftStrategy: 'discard' });
      syncCurrentNoteFromSnapshot(initialMerge.mergedSnapshot, note);
      autoSave.markDirty(initialMerge.mergedSnapshot, {
        immediate: false,
        delayMs: CONTENT_SAVE_DELAY_MS
      });
      return;
    }

    const draftKeyForPrompt = currentDraftKey.value;
    const promptNoteId = String(note.id);
    const promptSequence = ++draftResolutionSequence;
    pendingDraftResolutionNoteId = promptNoteId;
    pendingDraftResolutionServerNote = note;

    try {
      await ElMessageBox.confirm(
        buildDraftRestoreMessage(pendingDraft, serverSnapshot, initialMerge.conflictingFields),
        '合并未保存的编辑',
        {
        confirmButtonText: '保留本地编辑',
        cancelButtonText: '使用服务器版本',
        customClass: 'draft-restore-dialog',
        type: 'warning'
      });

      if (
        promptSequence !== draftResolutionSequence
        || String(props.modelValue?.id ?? '') !== promptNoteId
      ) return;
      const latestServerNote = pendingDraftResolutionServerNote ?? note;
      const latestServerSnapshot = createEditableNoteSnapshot(latestServerNote) ?? serverSnapshot;
      const latestMerge = mergeEditableNoteDraft(
        pendingDraft.snapshot,
        pendingDraft.baselineSnapshot,
        latestServerSnapshot
      );
      autoSave.loadSnapshot(latestServerSnapshot, { draftStrategy: 'discard' });
      syncCurrentNoteFromSnapshot(latestMerge.mergedSnapshot, latestServerNote);
      autoSave.markDirty(latestMerge.mergedSnapshot, {
        immediate: false,
        delayMs: CONTENT_SAVE_DELAY_MS
      });
    } catch {
      removeLocalDraftByKey(draftKeyForPrompt);
      if (
        promptSequence !== draftResolutionSequence
        || String(props.modelValue?.id ?? '') !== promptNoteId
      ) return;
      const latestServerNote = pendingDraftResolutionServerNote ?? note;
      const latestServerSnapshot = createEditableNoteSnapshot(latestServerNote) ?? serverSnapshot;
      const { snapshot: cleanSnapshot } = autoSave.loadSnapshot(latestServerSnapshot, { draftStrategy: 'discard' });
      syncCurrentNoteFromSnapshot(cleanSnapshot ?? latestServerSnapshot, latestServerNote);
    } finally {
      if (promptSequence === draftResolutionSequence) {
        pendingDraftResolutionNoteId = null;
        pendingDraftResolutionServerNote = null;
      }
    }
  }
}, { immediate: true });

watch(
  () => [showSourceHtmlEditor.value, currentNote.value?.id, currentNote.value?.content] as const,
  () => {
    window.setTimeout(syncSourceHtmlEditor, 0);
  },
  { immediate: true }
);

onMounted(() => {
  customFieldsCollapsed.value = readCustomFieldsCollapsed();
  window.addEventListener('storage', handleCustomFieldsCollapsedStorage);
  window.addEventListener(CUSTOM_FIELDS_COLLAPSED_EVENT, handleCustomFieldsCollapsedEvent);
  window.addEventListener('click', hideSourceImageMenu);
});

const plateEditorRef = ref<{ focus: () => void; flush: () => Promise<void>; organize: () => Promise<{ changed: boolean; organized: number; skipped: number }> } | null>(null);
/** Persist everything typed so far: pull the Plate frame's final keystroke,
 * then save through the regular autosave (drafts and conflicts included).
 * Hosts call this before switching documents or leaving edit mode. */
async function flush(): Promise<boolean> {
  await plateEditorRef.value?.flush();
  // False: still unsaved (retrying); the local draft keeps the edits.
  return autoSave.hasUnsavedChanges.value ? autoSave.flush() : true;
}

async function organize() {
  if (effectiveReadonly.value || currentNote.value?.format_type !== 'plate' || !plateEditorRef.value) throw new Error('请先切换到 Plate 正文编辑模式');
  const result = await plateEditorRef.value.organize();
  if (!await flush()) throw new Error('整理已保留为本地草稿，尚未保存，请重试保存');
  return result;
}
/** Caret into the Plate body; false while it is not mounted yet. */
const focus = () => { if (!plateEditorRef.value) return false; plateEditorRef.value.focus(); return true; };
defineExpose({ flush, organize, focus, hasUnsavedChanges: autoSave.hasUnsavedChanges });

// Conversation submit: the server verifies the stored draft, so save first,
// then adopt the returned document in place (only this body reloads).
let agentTasks: ReturnType<typeof useDocumentAgentTasks> | null = null;
watch(() => props.agentDocumentId || '', id => {
  agentTasks?.release();
  agentTasks = id ? useDocumentAgentTasks(id) : null;
}, { immediate: true });
onUnmounted(() => { agentTasks?.release(); agentTasks = null; });
const agentDocumentActive = computed(() => !!props.agentDocumentId && !effectiveReadonly.value);
const agentCapability = () => agentTasks?.capability() ?? Promise.resolve(false);
async function submitPlateDraft(submission: PlateDraftSubmission): Promise<{ notice?: string }> {
  const documentId = props.agentDocumentId;
  const noteId = currentNote.value?.id;
  if (!documentId || effectiveReadonly.value || !agentTasks) throw new Error('当前文档不可提交');
  if (!await flush()) throw new Error('正文尚未保存，草稿已保留；请稍后再提交');
  let result;
  try {
    result = await submitConversationDraft({ documentId, ...submission, submissionKey: submission.draftId });
  } catch (error) { throw new Error(requestErrorText(error, '提交失败，草稿已保留', { submit: true })); }
  if (props.agentDocumentId !== documentId || currentNote.value?.id !== noteId) return {};
  if (result.task) agentTasks?.submitted(result.task);
  // An idempotent replay may find the document unreadable; the task still exists.
  if (!result.document) return { notice: '任务已存在，但文档暂时无法读取；草稿保留，刷新后可查看新一轮' };
  adoptSubmittedNote(result.document, submission.conversationId);
  return {};
}
function adoptSubmittedNote(document: NoteNode, conversationId: string) {
  const note = normalizeIncomingNote(document);
  const serverSnapshot = createEditableNoteSnapshot(note);
  if (!serverSnapshot || !currentNote.value || String(note.id) !== String(currentNote.value.id)) return;
  if (autoSave.hasUnsavedChanges.value) {
    // Edits elsewhere during the request: rebase them onto the submitted
    // version. Only the submitted conversation comes from the server (its
    // draft was frozen), so the old draft can never be saved back.
    const live = buildCurrentSnapshot();
    let merged: unknown[] | null = null;
    try { if (live) merged = adoptSubmittedConversation(readPlateContent(live.content), readPlateContent(serverSnapshot.content), conversationId); } catch { merged = null; }
    if (!live || !merged) { ElMessage.warning('已提交；提交期间的编辑与新版本无法自动合并，保存时请确认'); return; }
    autoSave.loadSnapshot(serverSnapshot, { draftStrategy: 'discard' });
    syncCurrentNoteFromSnapshot({ ...live, content: writePlateContent(merged) }, note);
    emit('change', currentNote.value!);
    queueAutoSave();
    return;
  }
  const { snapshot } = autoSave.loadSnapshot(serverSnapshot, { draftStrategy: 'discard' });
  syncCurrentNoteFromSnapshot(snapshot ?? serverSnapshot, note);
  saveStatus.value = autoSave.saveStatus.value;
  emit('change', currentNote.value!);
}

onUnmounted(() => {
  stopCustomFieldKeyResize();
  window.removeEventListener('storage', handleCustomFieldsCollapsedStorage);
  window.removeEventListener(CUSTOM_FIELDS_COLLAPSED_EVENT, handleCustomFieldsCollapsedEvent);
  window.removeEventListener('click', hideSourceImageMenu);
});

const queueAutoSave = (options: { immediate?: boolean; delayMs?: number } = {}) => {
  if (!isReady.value || effectiveReadonly.value) return;
  const snapshot = buildCurrentSnapshot();
  if (!snapshot) return;
  currentNote.value!.custom_fields = snapshot.custom_fields;
  autoSave.markDirty(snapshot, options);
  if (options.immediate) void autoSave.flush();
  emit('draft-change', noteSnapshotToNode(currentNote.value, snapshot));
};

const queueMetaAutoSave = (options: { immediate?: boolean } = {}) => {
  const immediate = options.immediate ?? false;
  queueAutoSave({ immediate, delayMs: immediate ? 0 : META_SAVE_DELAY_MS });
};

const handleTitleInput = () => {
  recordLocalEditHistory('title');
  queueMetaAutoSave();
};

const handleContentChange = (html: string) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  currentNote.value.content = html;
  queueAutoSave({ immediate: false, delayMs: CONTENT_SAVE_DELAY_MS });
};

const syncCustomFields = (options: { immediate?: boolean } = {}) => {
  if (!currentNote.value) return;
  currentNote.value.custom_fields = buildStoredCustomFields();
  syncCompletionProgressState(currentNote.value.custom_fields, currentNote.value);
  refreshInheritedFields(currentNote.value);
  queueMetaAutoSave(options);
};

const onWeightChange = (value: number | undefined) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const baseline = autoSave.getBaselineSnapshot();
  if (value == null || Number.isNaN(value)) {
    const nextWeight = baseline ? normalizeNoteWeight(baseline.weight) : NOTE_WEIGHT_DEFAULT;
    if (currentNote.value.weight !== nextWeight) {
      pushLocalUndoSnapshot('weight');
      currentNote.value.weight = nextWeight;
    }
    return;
  }
  const nextWeight = normalizeNoteWeight(value);
  const hasChangedFromBaseline = baseline
    ? nextWeight !== normalizeNoteWeight(baseline.weight)
    : currentNote.value.weight !== nextWeight;
  if (currentNote.value.weight !== nextWeight) {
    pushLocalUndoSnapshot('weight');
    currentNote.value.weight = nextWeight;
  }
  if (hasChangedFromBaseline) queueMetaAutoSave();
};


const normalizePrivateLevel = (value: number) => Math.max(0, Math.trunc(value));

const onPrivateLevelChange = (value: number | undefined) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const baseline = autoSave.getBaselineSnapshot();
  if (value == null || Number.isNaN(value)) {
    const nextPrivateLevel = baseline ? normalizePrivateLevel(baseline.private_level) : 0;
    if (currentNote.value.private_level !== nextPrivateLevel) {
      pushLocalUndoSnapshot('private-level');
      currentNote.value.private_level = nextPrivateLevel;
    }
    return;
  }
  const nextPrivateLevel = normalizePrivateLevel(value);
  const hasChangedFromBaseline = baseline
    ? nextPrivateLevel !== normalizePrivateLevel(baseline.private_level)
    : currentNote.value.private_level !== nextPrivateLevel;
  if (currentNote.value.private_level !== nextPrivateLevel) {
    pushLocalUndoSnapshot('private-level');
    currentNote.value.private_level = nextPrivateLevel;
  }
  if (hasChangedFromBaseline) queueMetaAutoSave({ immediate: true });
};


const syncLegacyFieldsFromTaxonomy = () => {
  if (!currentNote.value) return;
  const legacy = deriveLegacySemanticsFromTaxonomy(
    currentNote.value.note_categories,
    currentNote.value.primary_category ?? (currentNote.value.note_categories?.length ? NOTE_CATEGORY_DEFAULT : null),
    currentNote.value.note_form ?? NOTE_FORM_DEFAULT,
    currentNote.value.note_scene ?? currentNote.value.note_kind ?? NOTE_SCENE_DEFAULT,
    currentNote.value.lifecycle_stage ?? NOTE_LIFECYCLE_STAGE_DEFAULT
  );
  currentNote.value.note_categories = legacy.note_categories;
  currentNote.value.primary_category = legacy.primary_category;
  currentNote.value.note_form = legacy.note_form;
  currentNote.value.note_scene = legacy.note_scene;
  currentNote.value.lifecycle_stage = legacy.lifecycle_stage;
  currentNote.value.note_types = legacy.note_types;
  currentNote.value.node_type = legacy.node_type;
  currentNote.value.note_kind = legacy.note_kind;
  currentNote.value.node_status = legacy.node_status;
};

const handleNoteCategoriesChange = (value: unknown) => {
  if (!currentNote.value || nodeTypeReadonly.value) return;
  const hasIncomingCategories = Array.isArray(value) && value.length > 0;
  const nextNoteCategories = normalizeNoteCategories(
    value,
    hasIncomingCategories ? (currentNote.value.primary_category ?? NOTE_CATEGORY_DEFAULT) : null
  );
  if (JSON.stringify(nextNoteCategories) === JSON.stringify(currentNote.value.note_categories ?? [])) return;
  pushLocalUndoSnapshot('note-categories');
  currentNote.value.note_categories = nextNoteCategories;
  currentNote.value.primary_category = nextNoteCategories.length
    ? derivePrimaryCategory(nextNoteCategories, currentNote.value.primary_category ?? NOTE_CATEGORY_DEFAULT)
    : null;
  syncLegacyFieldsFromTaxonomy();
  queueMetaAutoSave({ immediate: true });
};

const handleNoteFormChange = (value: string) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const nextNoteForm = value || NOTE_FORM_DEFAULT;
  if (currentNote.value.note_form === nextNoteForm) return;
  pushLocalUndoSnapshot('note-form');
  currentNote.value.note_form = nextNoteForm;
  syncLegacyFieldsFromTaxonomy();
  queueMetaAutoSave({ immediate: true });
};

const handleLifecycleStageChange = (value: string) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const nextLifecycleStage = value || NOTE_LIFECYCLE_STAGE_DEFAULT;
  if (currentNote.value.lifecycle_stage === nextLifecycleStage) return;
  pushLocalUndoSnapshot('lifecycle-stage');
  currentNote.value.lifecycle_stage = nextLifecycleStage;
  if (
    nextLifecycleStage === 'done'
    && isDefaultFullCompletionProgressExpr(currentNote.value.completion_progress_expr)
  ) {
    currentNote.value.completion_progress_expr = null;
    currentNote.value.completion_progress = null;
  }
  syncLegacyFieldsFromTaxonomy();
  queueMetaAutoSave({ immediate: true });
};

const handleCompletionProgressExprChange = (value: string | number) => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const expr = normalizeCompletionProgressExpr(value);
  if ((currentNote.value.completion_progress_expr ?? null) === (expr || null)) return;
  currentNote.value.completion_progress_expr = expr || null;
  currentNote.value.completion_progress = evaluateCompletionProgressExpr(expr);
  recordLocalEditHistory('completion-progress');
  syncCustomFields();
};

const handleCompletionProgressExprBlur = () => {
  if (!currentNote.value || effectiveReadonly.value) return;
  const normalizedExpr = normalizeCompletionProgressExpr(currentNote.value.completion_progress_expr);
  if ((currentNote.value.completion_progress_expr ?? null) !== (normalizedExpr || null)) {
    currentNote.value.completion_progress_expr = normalizedExpr || null;
    currentNote.value.completion_progress = evaluateCompletionProgressExpr(normalizedExpr);
    recordLocalEditHistory('completion-progress');
    syncCustomFields({ immediate: true });
    return;
  }
  currentNote.value.completion_progress_expr = normalizedExpr || null;
  currentNote.value.completion_progress = evaluateCompletionProgressExpr(normalizedExpr);
  syncCustomFields({ immediate: true });
};

const isValidProgressValue = (value: string) => !value || evaluateCompletionProgressExpr(value) !== null;
const isValidWeightValue = (value: string) => /^[+-]?\d+$/.test(value) && Number.isSafeInteger(Number(value));
const isValidPrivateValue = (value: string) => /^\d+$/.test(value) && Number.isSafeInteger(Number(value));
const commitProgressValue = (value: string) => {
  const stage = currentNote.value?.lifecycle_stage;
  const expr = (stage === 'done' || stage === 'predone') && isDefaultFullCompletionProgressExpr(value) ? '' : value;
  handleCompletionProgressExprChange(expr);
  handleCompletionProgressExprBlur();
  endLocalEditHistory();
};

const addCustomField = () => {
  if (effectiveReadonly.value) return;
  pushLocalUndoSnapshot('custom-field');
  setCustomFieldsCollapsed(false);
  customFieldsList.value.push(createNoteCustomFieldItem());
};

const addInheritedField = (key: string, value: string | number | boolean, typeFromInheritance?: string) => {
  if (effectiveReadonly.value) return;
  let type: NoteCustomFieldType = 'string';
  if (typeFromInheritance && ['string', 'richtext', 'number', 'boolean'].includes(typeFromInheritance)) type = typeFromInheritance as NoteCustomFieldType;
  else if (typeof value === 'boolean') type = 'boolean';
  else if (typeof value === 'number') type = 'number';
  pushLocalUndoSnapshot('custom-field');
  customFieldsList.value.push(createNoteCustomFieldItem(key, type, value));
  syncCustomFields();
};

const removeCustomField = (index: number) => {
  if (effectiveReadonly.value) return;
  pushLocalUndoSnapshot('custom-field');
  customFieldsList.value.splice(index, 1);
  syncCustomFields();
};

const handleCustomFieldChange = () => {
  if (effectiveReadonly.value) return;
  recordLocalEditHistory('custom-field');
  syncCustomFields();
};

const handleCustomFieldTypeChange = (item: NoteCustomFieldItem) => {
  if (effectiveReadonly.value) return;
  pushLocalUndoSnapshot('custom-field');
  item.value = convertNoteCustomFieldValue(item.type, item.value);
  syncCustomFields({ immediate: true });
};

const getTextFieldValue = (item: NoteCustomFieldItem) => item.type === 'boolean' ? '' : String(item.value);
const getBooleanFieldValue = (item: NoteCustomFieldItem) => item.type === 'boolean' ? Boolean(item.value) : false;

const setTextFieldValue = (item: NoteCustomFieldItem, value: string | number) => {
  if (effectiveReadonly.value || item.type === 'boolean') return;
  const nextValue = String(value ?? '');
  if (item.value === nextValue) return;
  if (!activeLocalEditHistoryEntry) pushLocalUndoSnapshot('custom-field');
  item.value = nextValue;
  handleCustomFieldChange();
};

const setNumberFieldValue = (item: NoteCustomFieldItem, value: string | number) => {
  if (effectiveReadonly.value || item.type !== 'number') return;
  const nextValue = String(value ?? '');
  if (item.value === nextValue) return;
  if (!activeLocalEditHistoryEntry) pushLocalUndoSnapshot('custom-field');
  item.value = nextValue;
  handleCustomFieldChange();
};

const setBooleanFieldValue = (item: NoteCustomFieldItem, value: string | number | boolean) => {
  if (effectiveReadonly.value || item.type !== 'boolean') return;
  const nextValue = Boolean(value);
  if (item.value === nextValue) return;
  pushLocalUndoSnapshot('custom-field');
  item.value = nextValue;
  handleCustomFieldChange();
};

const formatDateDetailed = (timestamp: number) => formatNoteDateTimeDetailed(timestamp);
const getFieldName = (field: string) => ({ n: '主分类', nt: '分类组', s: '阶段', t: '标题', w: '权重', cl: '颜色', p: '私密', c: '内容' }[field] || field);
const getFieldTagType = (field: string): 'primary' | 'success' | 'info' | 'warning' | 'danger' | undefined => (({ n: 'primary', nt: 'primary', s: 'warning', t: undefined, w: 'success', cl: 'success', p: 'danger', c: 'info' } as const)[field]);

const formatHistoryValue = (field: string, value: any) => {
  if (field === 'n') return getNodeTypeConfig(value).label;
  if (field === 'nt') return normalizeNoteTypeAssignments(value).map(item => `${getNodeTypeConfig(item.key).label}${item.weight >= 100 ? '' : `(${item.weight})`}`).join('，');
  if (field === 's') return getNodeStatusConfig(value).label;
  if (field === 'cl') return value ? String(value).toUpperCase() : '跟随类型';
  if (field === 'p') return `值 ${normalizePrivateLevel(Number(value) || 0)}`;
  if (field === 'c') return `${value} 字`;
  return value;
};

const getInheritedRichTextHtml = (value: unknown) => {
  const html = String(value ?? '').trim();
  if (EMPTY_RICH_TEXT_HTML_VALUES.has(html)) return '<p class="field-richtext-empty">空</p>';
  return html;
};

const formatInheritedValue = (value: any) => typeof value === 'boolean' ? (value ? 'True' : 'False') : String(value);

const getFieldTypeLabel = (type: unknown, value?: any) => {
  if (type === 'string' || type === 'richtext' || type === 'number' || type === 'boolean') {
    const normalizedType = normalizeNoteCustomFieldType(type);
    return normalizedType === 'boolean'
      ? '布尔'
      : normalizedType === 'number'
        ? '数值'
        : normalizedType === 'richtext'
          ? '富文本'
          : '文本';
  }
  if (typeof type === 'boolean') return '布尔';
  if (typeof type === 'number') return '数值';
  const rawValue = value === undefined ? type : value;
  const text = String(rawValue ?? '');
  return !Number.isNaN(Number(text)) && text.trim() !== '' ? '数值' : '文本';
};
</script>

<style scoped>
.shared-note-editor{display:flex;flex-direction:column;flex:1;min-height:0}
.shared-note-editor.is-fill{overflow-y:auto;overflow-x:hidden}
.shared-note-editor.is-flow{overflow:visible}
.panel-content{display:flex;flex-direction:column;flex:1;min-height:0}
.panel-content.is-fill{flex:1 0 auto;min-height:100%;overflow:visible}
.panel-content.is-flow{flex:none;overflow:visible}
.editor-header{display:flex;flex-direction:column;gap:10px;margin-bottom:12px;padding-bottom:0;container-type:inline-size;container-name:note-properties}
.editor-header.is-properties-collapsed{gap:4px;margin-bottom:8px}
.editor-header.is-header-external{margin:0;padding:0;border:0}
.editor-header.is-header-external.has-properties{margin-bottom:12px}
.editor-header.has-properties{border-bottom:1px solid var(--el-border-color-lighter, #e8ebef);padding-bottom:8px}
.editor-header.is-header-external .secondary-row{border-top:0;padding-top:0}
.primary-row.is-tool-title{width:100%;max-width:100%;min-width:0;overflow:hidden;flex-wrap:nowrap}
.is-tool-title .readonly-title{font-size:13px;font-weight:600;line-height:1.4;white-space:nowrap;overflow:hidden;text-overflow:clip}
.is-tool-title .title-input{font-size:13px}
.is-tool-title .title-input :deep(.el-input__wrapper){min-height:26px}
.properties-toggle{display:inline-flex;align-items:center;gap:3px;flex:none;padding:3px 5px;border:0;border-radius:3px;background:transparent;color:var(--el-text-color-secondary);font:inherit;font-size:12px;cursor:pointer}
.properties-toggle:hover{color:var(--el-color-primary);background:var(--el-fill-color-light)}
.header-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.primary-row{gap:8px;flex-wrap:nowrap;overflow:hidden}.secondary-row{font-size:12px;color:#87909c;border-top:1px solid #e8ebef;padding-top:10px}
.title-input{width:100%;min-width:0;font-size:14px}.title-input :deep(.el-input__wrapper){min-height:32px}
.readonly-title{flex:0 1 auto;min-width:0;margin:0;color:#303642;font-size:18px;font-weight:600;line-height:1.4;word-break:break-word}
.editor-actions-row{flex-wrap:nowrap;min-height:24px;gap:4px}
.title-actions-group{display:flex;align-items:center;gap:4px;margin-left:auto}
.title-actions-group :deep(.el-button + .el-button){margin-left:0}
.meta-group,.meta-actions-slot,.inline-control,.save-status,.time-tag{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.weight-control,.private-control{flex-wrap:nowrap}
.progress-control{flex-wrap:nowrap}.label,.custom-fields-label .label{font-size:12px;color:#7b8492;white-space:nowrap}
.history-toggle{margin-left:auto}
.secondary-row .meta-group{width:100%;gap:4px 12px}
.secondary-row .meta-group > *{flex:none}
.add-empty-custom-field{opacity:0;pointer-events:none;margin-left:0}
.editor-header:hover .add-empty-custom-field,.editor-header:focus-within .add-empty-custom-field{opacity:1;pointer-events:auto}
@media (hover:none){.add-empty-custom-field{opacity:1;pointer-events:auto}}
.secondary-row .start-time-tag{display:inline-flex;flex-wrap:nowrap;gap:0;max-width:100%}
.start-time-tag > .property-label{margin-right:6px}
.start-time-tag > :last-child{margin-left:4px}
.header-updated-at{flex:0 1000 auto;min-width:0;overflow:hidden;white-space:nowrap;font-size:11px;font-weight:400;color:#87909c}
.start-inline-value{padding:0;border:0;background:transparent;color:#50627a;font:inherit;line-height:24px;white-space:nowrap;cursor:text}
.start-inline-value:disabled{opacity:1;cursor:default}
.start-inline-input{box-sizing:content-box;height:22px;padding:0 3px;border:1px solid var(--el-border-color);border-radius:3px;font:inherit;color:#50627a;outline:none}
.start-inline-input:focus{border-color:var(--el-color-primary)}
.start-inline-input[aria-invalid="true"]{border-color:var(--el-color-danger)}
.start-date-input{width:10ch}.start-time-input{width:8ch}
.property-grid{display:grid;justify-content:start;gap:4px 8px;max-width:100%;font-size:12px}
.property-field{display:flex;gap:6px;align-items:center;min-width:0;flex-wrap:nowrap}
.property-field :deep(.label-row){gap:4px;min-width:0}
.property-field :deep(.field-label){color:#7b8492}
.property-field :deep(.selector-trigger){min-width:44px;box-sizing:border-box;width:max-content;height:22px;padding:0 3px;gap:4px;border-radius:3px;transition:filter .2s}
.property-field :deep(.selector-trigger > .el-icon){flex:none;font-size:10px;width:10px;height:10px}
.property-field :deep(.trigger-text),.property-field :deep(.trigger-form-content){flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:clip}
.property-field :deep(.label-row){flex:none}
.property-field :deep(.trigger-text),.property-field :deep(.trigger-form-content),.property-field :deep(.trigger-status-content){margin-right:0}
.property-grid :deep(.el-input__wrapper){min-height:26px;box-sizing:border-box}
.property-grid :deep(.el-input-number){height:26px;line-height:24px}
.meta-actions-slot{flex-wrap:nowrap;gap:6px;border-top:1px solid #e8ebef;padding-top:10px}
.meta-actions-slot :deep(.el-button){margin-left:0;height:26px;padding:0 9px;font-size:12px}
.custom-fields-row{display:flex;flex-direction:column;gap:4px;margin-top:0}.custom-fields-row.is-collapsed{gap:0}.custom-fields-label{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:22px}
.custom-fields-row.is-empty{display:none}
.editor-header:hover .custom-fields-row.is-empty,.editor-header:focus-within .custom-fields-row.is-empty{display:flex}
@media (hover:none){.custom-fields-row.is-empty{display:flex}}
.history-toggle :deep(.el-button){height:24px;padding:0 8px}
@container note-properties (max-width:300px){
  .meta-actions-slot{flex-wrap:wrap}
}
.custom-fields-main{display:flex;align-items:center;gap:5px;min-width:0}
.custom-fields-toggle{display:inline-flex;align-items:center;gap:4px;padding:0;border:0;background:transparent;color:#606266;cursor:pointer}
.custom-fields-toggle:hover .label,.custom-fields-toggle:focus-visible .label{color:#409eff}.custom-fields-toggle:focus-visible{outline:1px solid #a0cfff;outline-offset:2px;border-radius:3px}
.custom-fields-toggle-icon{font-size:12px;color:#909399}.custom-fields-count{color:#909399;font-size:12px;white-space:nowrap}
.custom-fields-container{width:100%;box-sizing:border-box;display:flex;flex-direction:column;border:1px solid #f2f2f2;border-radius:4px;overflow:hidden}
.custom-fields-list{display:flex;flex-direction:column}
.custom-field-item{display:flex;align-items:center;gap:6px;padding:4px 8px;border-bottom:1px solid #f2f2f2}
.custom-field-item:last-child{border-bottom:none}
.custom-field-item.is-richtext-field{align-items:flex-start}
.own-field{background:#f0f9eb}.inherited-field{background:#fdf6ec;opacity:.85}.ancestor-field{background:#f4f4f5;opacity:.7}
.field-key,.field-key-read{width:var(--custom-field-key-width,120px);min-width:var(--custom-field-key-width,120px)}
.field-key-read,.field-type-read{display:inline-flex;align-items:center}
.field-width-resizer,.field-width-resizer-spacer{width:10px;min-width:10px;flex:0 0 10px}
.field-width-resizer{position:relative;align-self:stretch;padding:0;border:none;background:transparent;cursor:col-resize;touch-action:none}
.field-width-resizer::before{content:'';position:absolute;top:4px;bottom:4px;left:50%;width:1px;background:#dcdfe6;transform:translateX(-50%);transition:background-color .15s ease}
.field-width-resizer:hover::before,.field-width-resizer:focus-visible::before{background:#409eff}
.field-width-resizer:focus-visible{outline:none}
.field-type-select,.field-type-read{width:70px;min-width:70px;font-size:12px;color:#909399}
.field-value-container{flex:1;display:flex;align-items:center;min-width:0}
.custom-field-item.is-richtext-field .field-value-container{align-self:stretch;align-items:stretch}
.field-value,.field-value-read{width:100%}
.field-value-read{color:#606266;padding-top:2px}
.field-action-btn{margin-left:auto}
.field-richtext-editor{width:100%;min-width:0}
.field-value-richtext-read{width:100%;padding:8px 10px;color:#606266;background:rgba(255,255,255,.75);border:1px solid rgba(220,223,230,.75);border-radius:4px;overflow:auto}
.field-value-richtext-read :deep(p),
.field-value-richtext-read :deep(li),
.field-value-richtext-read :deep(blockquote),
.field-value-richtext-read :deep(td),
.field-value-richtext-read :deep(th){line-height:1}
.field-value-richtext-read :deep(p){margin:6px 0}
.field-value-richtext-read :deep(img){max-width:100%;height:auto;display:block;margin:8px 0}
.field-value-richtext-read :deep(.field-richtext-empty){margin:0;color:#909399}
.inherited-indicator{font-size:10px;color:#fff;background:#e6a23c;padding:1px 4px;border-radius:2px;line-height:1.2}.inherited-indicator.ancestor{background:#909399}
.custom-field-sortable-ghost{opacity:.7;background-color:#ecf5ff !important}
.history-panel{margin-top:15px;padding:10px;background:#f8f9fb;border-radius:4px;max-height:200px;overflow-y:auto;font-size:13px;border:1px solid #ebeef5}
.history-list{display:flex;flex-direction:column}.history-item{display:flex;align-items:flex-start;gap:15px;padding:6px 0;border-bottom:1px dashed #ebeef5}.history-item:last-child{border-bottom:none}
.history-time{color:#909399;white-space:nowrap;font-family:monospace}.history-content{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.field-tag{min-width:40px;text-align:center}.history-value{color:#303133;word-break:break-all}
.status-readonly{color:#909399}
.state-line,.state-block{display:flex;justify-content:center;align-items:center;color:#909399}.state-line{gap:8px;font-size:14px}.state-block{flex:1;min-height:0}
.source-html-preview{box-sizing:border-box;width:100%;padding:12px;color:#1f2933;background:#fff;border:1px solid #dcdfe6;overflow:auto}
.source-html-preview[contenteditable='true']{cursor:text}
.source-html-preview[contenteditable='true']:focus{outline:1px solid #409eff;outline-offset:-1px}
.source-html-preview.is-fill{flex:1;min-height:320px}
.source-html-preview.is-flow{min-height:260px}
.source-html-preview :deep(table){max-width:100%;border-collapse:collapse}
.source-html-preview :deep(td),
.source-html-preview :deep(th){border:1px solid #c8cdd3}
.source-html-preview :deep(img){max-width:100%;height:auto}
.source-html-preview :deep(a){color:#2f7edb;cursor:pointer}
.source-image-menu{position:fixed;z-index:2600;padding:4px;background:#fff;border:1px solid #dcdfe6;border-radius:4px;box-shadow:0 6px 18px rgba(31,41,51,.16)}
:global(.draft-restore-dialog){width:min(920px, calc(100vw - 32px));max-width:calc(100vw - 32px)}
:global(.draft-restore-dialog .el-message-box__content){align-items:flex-start}
:global(.draft-restore-dialog .el-message-box__message){width:100%;min-width:0}
:global(.draft-restore-message){width:100%;max-width:100%}
:global(.draft-restore-summary){margin:0 0 10px;color:#606266;line-height:1.5}
:global(.draft-diff-panel){max-width:100%;overflow:auto;border:1px solid #ebeef5;border-radius:4px;background:#fff}
:global(.draft-diff-head),:global(.draft-diff-row){display:grid;min-width:720px;grid-template-columns:82px minmax(280px,1fr) minmax(280px,1fr);gap:0;border-bottom:1px solid #f0f2f5}
:global(.draft-diff-head){background:#f8f9fb;color:#909399;font-size:12px;font-weight:600}
:global(.draft-diff-head span),:global(.draft-diff-row span){padding:7px 9px;border-right:1px solid #f0f2f5}
:global(.draft-diff-head span:last-child),:global(.draft-diff-row span:last-child){border-right:0}
:global(.draft-diff-row:last-child){border-bottom:0}
:global(.draft-diff-label){color:#606266;font-weight:600}
:global(.draft-diff-value){max-height:128px;overflow:auto;color:#303133;line-height:1.45;white-space:pre-wrap;word-break:break-word}
:global(.draft-diff-value.is-draft){background:#fdf6ec}
:global(.draft-diff-more),:global(.draft-diff-empty){padding:8px 10px;color:#909399;font-size:12px}
.shared-note-editor.is-readonly-presentation .editor-header{margin-bottom:8px;padding-bottom:0;border-bottom:none}
.shared-note-editor.is-body-reading .editor-header{margin-bottom:5px;padding-bottom:0;border-bottom:none}
.shared-note-editor .editor-header.has-properties{border-bottom:1px solid var(--el-border-color-lighter, #e8ebef);padding-bottom:8px}
.shared-note-editor.is-body-reading .panel-content.is-fill{min-height:0;flex:1 0 auto}
.shared-note-editor.is-readonly-presentation :deep(.editor-container){border:0;cursor:default}
.shared-note-editor.is-readonly-presentation :deep(.w-e-text-container){background:transparent !important}
.shared-note-editor.is-readonly-presentation :deep(.w-e-text-container [data-slate-editor]){padding-top:8px}
</style>

<style scoped>
.meta-actions-slot.is-tool{flex:none;flex-wrap:wrap;gap:5px;padding:8px 10px;border-top:0;border-bottom:1px solid var(--el-border-color-lighter)}
.history-panel.is-tool{flex:1;min-height:0;max-height:none;margin:0;padding:8px 10px;border:0;border-radius:0;background:transparent;overflow:auto}
.history-heading{margin:0 0 8px;font-size:12px;font-weight:600;color:var(--el-text-color-secondary)}
</style>
