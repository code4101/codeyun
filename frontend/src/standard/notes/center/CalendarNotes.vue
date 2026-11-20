<template>
  <div class="calendar-notes-layout" :class="{ 'is-workbench': workbench }">
    <div class="filter-section">
      <div class="backend-filter-panel">
        <div v-if="!workbench" class="backend-filter-header">
          <div class="backend-filter-title">后端筛选</div>
          <div class="backend-filter-help">{{ backendFilterHelp }}</div>
        </div>

        <div class="backend-filter-toolbar">
          <div class="backend-filter-controls">
            <el-segmented
              v-model="calendarScale"
              :options="calendarScaleOptions"
              size="small"
              @change="onScaleChange"
            />
            <el-date-picker
              v-if="calendarScale === 'month'"
              v-model="currentMonth"
              type="month"
              placeholder="选择月份"
              :clearable="false"
              @change="onPeriodChange"
            />
            <el-date-picker
              v-else-if="calendarScale === 'year'"
              v-model="currentMonth"
              type="year"
              placeholder="选择年份"
              :clearable="false"
              @change="onPeriodChange"
            />
            <el-select
              v-else-if="calendarScale === 'volume'"
              class="volume-picker"
              :model-value="currentVolume.id"
              placeholder="选择分卷"
              @change="onVolumeSelectChange"
            >
              <el-option
                v-for="volume in calendarVolumeOptions"
                :key="volume.id"
                :label="volume.label"
                :value="volume.id"
              />
            </el-select>
            <div v-if="calendarScale !== 'era'" class="period-nav-buttons">
              <el-button
                v-if="calendarScale !== 'year'"
                @click="prevYearPeriod"
                :icon="DArrowLeft"
                circle
                title="上一年"
              />
              <el-button @click="prevPeriod" :icon="ArrowLeft" circle :title="prevPeriodTitle" />
              <el-button @click="nextPeriod" :icon="ArrowRight" circle :title="nextPeriodTitle" />
              <el-button
                v-if="calendarScale !== 'year'"
                @click="nextYearPeriod"
                :icon="DArrowRight"
                circle
                title="下一年"
              />
            </div>
            <el-button v-if="calendarScale === 'month'" @click="goToToday">今天</el-button>
            <div
              v-if="calendarScale === 'year' || calendarScale === 'volume' || calendarScale === 'era'"
              class="period-limit-control"
              :title="monthVisibleLimitTitle"
            >
              <span>{{ activeVisibleLimitLabel }}</span>
              <input v-if="visibleLimitEditing" ref="visibleLimitInput" v-model="visibleLimitDraft"
                type="text" inputmode="numeric" class="period-limit-input" aria-label="显示条数"
                :style="{ width: `${Math.max(1, visibleLimitDraft.length)}ch` }"
                @blur="commitVisibleLimit" @keydown.enter.stop.prevent="commitVisibleLimit"
                @keydown.esc.stop.prevent="visibleLimitEditing = false" />
              <button v-else type="button" class="period-limit-value" title="双击编辑显示条数"
                @dblclick.stop="editVisibleLimit" @keydown.enter.stop.prevent="editVisibleLimit"
              >{{ activeMonthVisibleLimit }}</button>
              <span>条</span>
            </div>
          </div>

          <div v-if="lingnetWorkloadStatusText || lingnetWorkloadError" class="backend-filter-tags">
            <el-tag
              v-if="lingnetWorkloadStatusText"
              :type="lingnetWorkloadStatusType"
              :title="lingnetWorkloadError || undefined"
            >
              {{ lingnetWorkloadStatusText }}
            </el-tag>
            <el-button
              v-if="lingnetWorkloadError"
              size="small"
              text
              :icon="Refresh"
              @click="refreshLingnetWorkloadStats"
            >
              重试
            </el-button>
          </div>
        </div>
      </div>
    </div>

    <Teleport v-if="showFrontFilter && (!workbench || filterTarget)" :to="filterTarget || 'body'" :disabled="!workbench">
      <div v-show="!workbench || active !== false" class="filter-section front-filter-section" :class="{ 'workbench-filter': workbench }">
        <AsyncNoteProgramBar
          v-if="workbench"
          v-model="dataProgramDraft"
          title="加载筛选"
          hint-text=""
          apply-text="执行"
          reset-text="默认配置"
          inline-rules
          enable-full-text
          :loading="loading"
          @apply="applyDataProgram"
          @reset="resetDataProgram"
        />
        <AsyncNoteProgramBar
          v-model="viewProgram"
          :title="workbench ? '显示筛选' : '前端筛选'"
          :help-text="workbench ? '' : frontFilterHelp"
          :inline-rules="workbench"
          hint-text=""
          apply-text=""
          reset-text="默认配置"
          @reset="resetViewProgram"
        />
      </div>
    </Teleport>

    <div ref="calendarWorkspaceElement" class="calendar-workspace"
      :class="{ 'calendar-workspace--month': calendarScale === 'month', 'calendar-workspace--expanded': calendarScale === 'month' && calendarLayout === 'expanded', 'calendar-workspace--compact': calendarScale === 'month' && compactEntries }">
      <div class="calendar-main-view">
        <div v-if="calendarScale === 'month'" class="calendar-container"
          v-context-menu.prevent.stop="($event: MouseEvent) => openDayContextMenu($event)">
          <div class="weekday-header">
            <div v-for="day in weekDays" :key="day" class="weekday-cell">{{ day }}</div>
          </div>

          <div class="days-grid" :style="{ gridTemplateRows }">
            <div
              v-for="day in gridDays"
              :key="day.dateStr"
              class="day-cell"
              :class="{ 'is-outside': !day.isCurrentMonth }"
              v-context-menu.prevent.stop="($event: MouseEvent) => (openDayContextMenu($event, day.date))"
            >
              <div class="day-number" :class="{ 'is-today': isToday(day.date) }">
                <div class="day-left">
                  <span class="solar-day" :class="{ 'is-rest-text': day.isRest }">{{ day.dayNum }}</span>
                  <span
                    v-if="showLingnetWorkload && shouldShowLingnetDailyMetric(day.date)"
                    class="lingnet-hours"
                  >
                    {{ formatLingnetDailyMetric(day.date) }}
                  </span>
                  <span v-if="isToday(day.date)" class="today-tag">今天</span>
                  <button v-if="compactEntries && expandedCompactDays.has(day.dateStr)" type="button"
                    class="compact-day-collapse" @click.stop="expandedCompactDays.delete(day.dateStr)">收起</button>
                  <span v-if="day.holidayName" class="holiday-marker" :class="{ 'is-rest': day.isRest === true, 'is-work': day.isRest === false }">
                    {{ day.isRest === true ? '休' : '班' }}
                  </span>
                  <button
                    v-if="allowCreate"
                    class="create-note-btn"
                    type="button"
                    title="添加笔记"
                    aria-label="添加笔记"
                    @click.stop="createNoteForDay(day.date)"
                  >
                    +
                  </button>
                </div>
                <div class="day-right">
                  <span class="lunar-info" :class="{ 'is-festival': day.festival || day.jieQi }">
                    {{ day.festival || day.jieQi || day.lunarDay }}
                  </span>
                </div>
              </div>
              <div class="day-content" :style="getCompactDayStyle(day.dateStr)">
                <div
                  v-for="note in getDisplayedDayNotes(day.date, day.dateStr)"
                  :key="note.id"
                  class="note-item"
                  :style="getNoteStyle(note, day.dateStr)"
                  @mouseenter="showClippedNoteTitle($event, note)"
                  @click.stop="openNote(note, $event)"
                >
                  <span v-if="useSplitNoteTitle(note)" class="note-title note-title--split" :style="getNoteTitleStyle(note)">
                    <span class="note-title-layer" :style="getNoteSplitLayerStyle(note, 'fill', day.dateStr)">
                      <NoteFormBadge v-if="props.nodeStyles?.form !== false" :form="note.note_form" compact />
                      <span class="note-title-text" :style="getNoteTitleTextStyle(note, true, true)">{{ note.title }}</span>
                    </span>
                    <span class="note-title-layer" :style="getNoteSplitLayerStyle(note, 'empty', day.dateStr)">
                      <NoteFormBadge v-if="props.nodeStyles?.form !== false" :form="note.note_form" compact />
                      <span class="note-title-text" :style="getNoteTitleTextStyle(note, true, true)">{{ note.title }}</span>
                    </span>
                  </span>
                  <span v-else class="note-title" :style="getNoteTitleStyle(note)">
                    <NoteFormBadge v-if="props.nodeStyles?.form !== false" :form="note.note_form" compact />
                    <span class="note-title-text" :style="getNoteTitleTextStyle(note)">{{ note.title }}</span>
                  </span>
                </div>
                <button v-if="compactMonthPlans.get(day.dateStr)?.hiddenCount" type="button"
                  class="compact-day-more"
                  :style="{ top: `${compactMonthPlans.get(day.dateStr)?.moreTop}px` }"
                  :aria-label="`展开当天剩余 ${compactMonthPlans.get(day.dateStr)?.hiddenCount} 条节点`"
                  @click.stop="expandedCompactDays.add(day.dateStr)">+{{ compactMonthPlans.get(day.dateStr)?.hiddenCount }}</button>
              </div>
            </div>
          </div>
        </div>

        <div v-else-if="calendarScale === 'year'" class="year-container" v-loading="loading">
          <div class="year-summary">
            <div class="year-summary-heading">
              <span class="year-summary-title">{{ currentYear }}年</span>
              <input
                v-if="editingYearTitleKey === currentYearTitleKey"
                :ref="setYearTitleInputRef"
                v-model="yearTitleDraft"
                class="year-title-input"
                placeholder="年标题"
                @click.stop
                @dblclick.stop
                @keydown.esc.prevent.stop="cancelYearTitleEdit"
                @keydown.enter.prevent.stop="saveYearTitleEdit"
                @blur="saveYearTitleEdit"
              />
              <button
                v-else
                type="button"
                class="year-title-text"
                :class="{ 'is-empty': !getYearTitle(currentYearTitleKey) }"
                :title="getYearTitle(currentYearTitleKey) || undefined"
                @dblclick.stop="startYearTitleEdit(currentYearTitleKey)"
              >
                <span v-if="getYearTitle(currentYearTitleKey)">{{ getYearTitle(currentYearTitleKey) }}</span>
                <span v-else class="year-title-placeholder">写标题</span>
              </button>
              <button type="button" class="year-title-regenerate" :disabled="generatingYearTitles.has(currentYearTitleKey)"
                title="根据月份标题生成年度标题，缺失月份自动补齐" aria-label="重新生成年度标题"
                @click.stop="regenerateYearTitle(currentYearTitleKey)">{{ generatingYearTitles.has(currentYearTitleKey) ? '生成中' : '↻' }}</button>
            </div>
            <div class="year-summary-meta">
              {{ yearDisplayedNoteCount }}/{{ yearVisibleNoteCount }} 个节点
            </div>
          </div>

          <div class="year-month-table" :class="{ 'is-resizing': isResizingMonthLabel }" :style="{ '--month-label-width': `${monthLabelWidth}px` }">
                <div class="month-label-resizer" role="separator" aria-label="调整月份标题列宽度" aria-orientation="vertical"
                  tabindex="0" :aria-valuenow="Math.round(monthLabelWidth)" :aria-valuemin="80" :aria-valuemax="600"
                  title="拖拽调整列宽，双击恢复默认"
                  @pointerdown.stop.prevent="startMonthLabelResize" @pointermove="moveMonthLabelResize"
                  @pointerup="finishMonthLabelResize" @pointercancel="finishMonthLabelResize" @lostpointercapture="finishMonthLabelResize"
                  @dblclick.stop="resetMonthLabelWidth" @keydown.left.prevent="adjustMonthLabelWidth(-8)" @keydown.right.prevent="adjustMonthLabelWidth(8)" />
            <div
              v-for="month in yearMonthSummaries"
              :key="month.monthIndex"
              class="year-month-row"
              :class="{ 'is-current-month': month.isCurrentMonth }"
            >
              <div class="year-month-label">
                <div class="year-month-heading">
                  <button
                    type="button"
                    class="year-month-name-button"
                    :title="`${month.monthLabel}，点击进入月视图`"
                    @click="openMonthFromYear(month.monthIndex)"
                  >
                    {{ month.monthLabel }}
                  </button>
                  <span
                    v-if="showLingnetWorkload && shouldShowLingnetHours(month.lingnetSeconds)"
                    class="lingnet-hours year-month-lingnet-hours"
                  >
                    {{ formatLingnetHours(month.lingnetSeconds) }}
                  </span>
                  <button type="button" class="month-title-regenerate"
                    :disabled="generatingMonthTitles.has(month.memoKey)" title="根据当月日记重新生成标题"
                    :aria-label="`重新生成${month.monthLabel}标题`" @click.stop="regenerateMonthTitle(month.memoKey)">
                    {{ generatingMonthTitles.has(month.memoKey) ? '生成中' : '↻' }}
                  </button>
                </div>

                <textarea
                  v-if="editingYearMonthMemoKey === month.memoKey"
                  :ref="setYearMonthMemoTextareaRef"
                  v-model="yearMonthMemoDraft"
                  class="year-month-memo-input"
                  rows="3"
                  placeholder="阅读日记、总结"
                  @click.stop
                  @dblclick.stop
                  @keydown.esc.prevent.stop="cancelYearMonthMemoEdit"
                  @keydown.ctrl.enter.prevent.stop="saveYearMonthMemoEdit"
                  @blur="saveYearMonthMemoEdit"
                />
                <button
                  v-else
                  type="button"
                  class="year-month-memo"
                  :class="{ 'is-empty': !getYearMonthMemo(month.memoKey) }"
                  :title="getYearMonthMemoTitle(month.memoKey)"
                  @click.stop
                  @dblclick.stop="startYearMonthMemoEdit(month.memoKey)"
                >
                  <span v-if="getYearMonthMemo(month.memoKey)">{{ getYearMonthMemo(month.memoKey) }}</span>
                  <span v-else class="year-month-memo-placeholder">写总结</span>
                </button>

              </div>

              <div class="year-month-events" :class="{ 'is-sparse': month.isSparse }">
                <button
                  v-for="(note, noteIndex) in month.visibleNotes"
                  :key="note.id"
                  type="button"
                  class="year-event"
                  :style="getYearEventStyle(note)"
                  :title="getYearEventTitle(note)"
                  @click.stop="openNote(note, $event)"
                >
                  <CalendarRepresentativeLabel :title="formatYearEventTitle(note)"
                    :day="shouldShowYearEventDay(month.visibleNotes, noteIndex) ? formatYearEventDay(note) : undefined"
                    :fill-ratio="getNoteDisplayTheme(note).partialFillRatio" :fill-text-color="getNoteDisplayTheme(note).fillTextColor" />
                  <span v-if="getNoteProgressPercent(note) !== null" class="year-event-progress">
                    <span :style="getYearEventProgressStyle(note)" />
                  </span>
                </button>

                <button
                  v-if="month.hiddenCount > 0"
                  type="button"
                  class="year-more"
                  :title="`加载更多（剩余 ${month.hiddenCount} 条）`"
                  :disabled="loadingMoreBuckets.has(getYearSummaryBucketKey(currentYear, month.monthIndex))"
                  @click="loadMoreCalendarBucket(getYearSummaryBucketKey(currentYear, month.monthIndex))"
                >
                  +{{ month.hiddenCount }}
                </button>

              </div>
            </div>
          </div>
        </div>

        <div v-else-if="calendarScale === 'volume'" class="volume-container" v-loading="loading">
          <div class="year-summary">
            <div class="year-summary-title">{{ currentVolume.label }}</div>
            <div class="year-summary-meta">
              {{ formatDateFull(volumeStartTs) }} - {{ formatDateFull(volumeEndTs - 1) }}
            </div>
          </div>

          <div class="volume-year-table">
            <div
              v-for="year in volumeYearSummaries"
              :key="year.year"
              class="volume-year-row"
              :class="{ 'is-current-year': year.isCurrentYear }"
            >
              <div class="volume-year-label">
                <button
                  type="button"
                  class="volume-year-name-button"
                  :title="`${year.periodLabel}，点击进入年视图`"
                  @click="openYearFromVolume(year.year)"
                >
                  {{ year.yearLabel }}
                </button>
                <input
                  v-if="editingYearTitleKey === year.titleKey"
                  :ref="setYearTitleInputRef"
                  v-model="yearTitleDraft"
                  class="volume-year-title-input"
                  placeholder="年标题"
                  @click.stop
                  @dblclick.stop
                  @keydown.esc.prevent.stop="cancelYearTitleEdit"
                  @keydown.enter.prevent.stop="saveYearTitleEdit"
                  @blur="saveYearTitleEdit"
                />
                <button
                  v-else
                  type="button"
                  class="volume-year-title-text"
                  :class="{ 'is-empty': !year.title }"
                  :title="getYearTitle(year.titleKey) || undefined"
                  @dblclick.stop="startYearTitleEdit(year.titleKey)"
                >
                  <span v-if="year.title">{{ year.title }}</span>
                  <span v-else class="year-title-placeholder">写标题</span>
                </button>
              </div>

              <div class="volume-year-months">
                <div
                  v-for="month in year.months"
                  :key="month.monthIndex"
                  class="volume-month-group"
                >
                  <button
                    type="button"
                    class="volume-month-label"
                    :title="`${year.year}年${month.monthLabel}，点击进入月视图`"
                    @click="openMonthFromVolume(year.year, month.monthIndex)"
                  >
                    {{ month.monthLabel }}
                  </button>
                  <div class="volume-month-events">
                    <button
                      v-for="note in month.visibleNotes"
                      :key="note.id"
                      type="button"
                      class="year-event volume-event"
                      :style="getYearEventStyle(note)"
                      :title="getYearEventTitle(note)"
                      @click.stop="openNote(note, $event)"
                    >
                      <CalendarRepresentativeLabel :title="formatYearEventTitle(note)"
                        :fill-ratio="getNoteDisplayTheme(note).partialFillRatio" :fill-text-color="getNoteDisplayTheme(note).fillTextColor" />
                      <span v-if="getNoteProgressPercent(note) !== null" class="year-event-progress">
                        <span :style="getYearEventProgressStyle(note)" />
                      </span>
                    </button>
                    <button v-if="month.hiddenCount > 0" type="button" class="year-more"
                      :title="`加载更多（剩余 ${month.hiddenCount} 条）`"
                      :disabled="loadingMoreBuckets.has(getVolumeSummaryBucketKey(currentVolume.id, year.year, month.monthIndex))"
                      @click="loadMoreCalendarBucket(getVolumeSummaryBucketKey(currentVolume.id, year.year, month.monthIndex))"
                    >+{{ month.hiddenCount }}</button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div v-else class="era-container" v-loading="loading">
          <div class="year-summary">
            <div class="year-summary-title">纪</div>
            <div class="year-summary-meta">
              {{ formatDateFull(eraStartTs) }} - {{ formatDateFull(eraEndTs - 1) }}
            </div>
          </div>

          <div class="era-volume-table">
            <div
              v-for="volume in eraVolumeSummaries"
              :key="volume.id"
              class="era-volume-row"
            >
              <div class="era-volume-label">
                <button
                  type="button"
                  class="era-volume-name-button"
                  :title="`${volume.label}，点击进入卷视图`"
                  @click="openVolumeFromEra(volume.id)"
                >
                  <span
                    v-for="(segment, index) in formatVolumeLabelSegments(volume.label)"
                    :key="index"
                    class="era-volume-name-segment"
                  >
                    {{ segment }}
                  </span>
                </button>
              </div>

              <div class="era-year-list">
                <div
                  v-for="year in volume.years"
                  :key="year.year"
                  class="era-year-item"
                >
                  <button
                    type="button"
                    class="era-year-button"
                    :title="`${year.periodLabel}，点击进入年视图`"
                    @click="openYearFromVolume(year.year)"
                  >
                    {{ year.yearLabel }}
                  </button>
                  <div class="era-year-content">
                    <span v-if="year.title" class="era-year-title">{{ year.title }}</span>
                    <button
                      v-for="note in year.visibleNotes"
                      :key="note.id"
                      type="button"
                      class="year-event era-event"
                      :style="getYearEventStyle(note)"
                      :title="getYearEventTitle(note)"
                      @click.stop="openNote(note, $event)"
                    >
                      <CalendarRepresentativeLabel :title="formatYearEventTitle(note)"
                        :fill-ratio="getNoteDisplayTheme(note).partialFillRatio" :fill-text-color="getNoteDisplayTheme(note).fillTextColor" />
                      <span v-if="getNoteProgressPercent(note) !== null" class="year-event-progress">
                        <span :style="getYearEventProgressStyle(note)" />
                      </span>
                    </button>
                    <button
                      v-if="year.hiddenCount > 0"
                      type="button"
                      class="year-more"
                      :title="`加载更多（剩余 ${year.hiddenCount} 条）`"
                      :disabled="loadingMoreBuckets.has(getEraSummaryBucketKey(volume.id, year.year))"
                      @click="loadMoreCalendarBucket(getEraSummaryBucketKey(volume.id, year.year))"
                    >
                      +{{ year.hiddenCount }}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div
      v-if="dayContextMenu.visible"
      ref="dayContextMenuElement"
      class="day-context-menu"
      :style="{ left: `${dayContextMenu.x}px`, top: `${dayContextMenu.y}px` }"
      @click.stop
      role="menu"
      aria-label="日历操作"
    >
      <div class="day-context-menu-heading">周高</div>
      <button v-for="mode in calendarLayoutModes" :key="mode.value" type="button"
        class="day-context-menu-item" role="menuitemradio"
        :aria-checked="calendarLayout === mode.value" :title="mode.description"
        @click="setCalendarLayout(mode.value)">
        <span class="layout-check">{{ calendarLayout === mode.value ? '✓' : '' }}</span>{{ mode.label }}
      </button>
      <div class="day-context-menu-divider" />
      <div class="day-context-menu-heading">条目排列</div>
      <button type="button" class="day-context-menu-item" role="menuitemcheckbox"
        :aria-checked="compactEntries" @click="setCompactEntries(!compactEntries)">
        <span class="layout-check">{{ compactEntries ? '✓' : '' }}</span>紧凑排布
      </button>
      <template v-if="allowCreate && dayContextMenu.date">
      <div class="day-context-menu-divider" />
      <button type="button" class="day-context-menu-item" @click="createNoteFromContextMenu('html')">
        新建 HTML 节点
      </button>
      <button type="button" class="day-context-menu-item" @click="createNoteFromContextMenu('plate')">新建 Plate 节点</button>
      <button
        type="button"
        class="day-context-menu-item"
        :disabled="lingnetDiaryImporting"
        @click="importLingnetDiaryFromContextMenu"
      >
        整理灵网日记
      </button>
      </template>
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch, toRaw, defineAsyncComponent, defineComponent, h } from 'vue';
import { useRouter } from 'vue-router';
import { useNoteDetailsSource } from './noteDetailsWorkspace';
import { createCalendarDataCache } from './calendarDataCache';
import { selectCalendarRepresentatives } from './selectCalendarRepresentatives';
import { compactCalendarDay, compactProgress, type CompactDayPlan, type CompactPlacement } from './compactCalendarLayout';
import {
  useNoteStore,
  type NoteNode,
  type NoteProgramChannel,
  type NoteProgramRule,
  type NoteProgramRequest,
  type NoteProgramResponse,
  type NoteCalendarSummaryBucketResponse,
  type NoteCalendarSummaryRequest,
  fetchNoteCalendarSummary,
  type CodexDiaryImportRunResponse as LingnetDiaryImportRunResponse,
  applyNoteProgramChannelLocally,
  buildScanNoteProgramRequest,
  cloneNoteProgramChannel,
  createFixedRangeProgram,
  createIncludeAllProgram,
  normalizeNoteProgramRule,
  normalizeNoteProgramChannel,
  getEnabledNoteProgramRules,
  startCodexDiaryImportRun as startLingnetDiaryImportRun,
  fetchCodexDiaryImportRun as fetchLingnetDiaryImportRun,
  regenerateCalendarYearTitle,
  regenerateCalendarMonthTitle,
  fetchCalendarYearMonthMemos,
  noteKey,
  saveCalendarYearMonthMemos
} from '@/api/notes';
import { useUserStore } from '@/store/userStore';
import { noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs';
import { fetchLingnetWorkload } from '@/api/notes';
import { ArrowLeft, ArrowRight, DArrowLeft, DArrowRight, Refresh } from '@element-plus/icons-vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { Solar, HolidayUtil } from 'lunar-javascript';
import { ensureNoteTypePaletteLoaded, getNodeDisplayStyleFromTheme, getNodeTheme } from '@/features/notes/nodeConfig';
import { noteTypePaletteItemsState } from '@/features/notes/noteTypePaletteState';
import NoteFormBadge from '@/features/notes/components/NoteFormBadge.vue';
import CalendarRepresentativeLabel from './CalendarRepresentativeLabel.vue';
import { formatNoteDateShort } from '@/utils/dateFormat';
import { getNoteWeightScaleFactor, NOTE_WEIGHT_DEFAULT } from '@/features/notes/noteWeight';
import { resolveCompletionProgressFillRatio } from '@/features/notes/noteProgress';
import { monitorPolledTask } from '@/utils/longTask';

const router = useRouter();
const noteStore = useNoteStore();
const userStore = useUserStore();
const props = withDefaults(defineProps<{
  tabId: string;
  /** 工作台仅迁移筛选 UI，查询与视图状态仍由日历实例管理。 */
  workbench?: boolean;
  filterTarget?: HTMLElement | null;
  active?: boolean;
  dataFilterRules?: NoteProgramRule[];
  fixedViewFilterRules?: NoteProgramRule[];
  showFrontFilter?: boolean;
  allowCreate?: boolean;
  showLingnetWorkload?: boolean;
  compactDayRows?: number;
  nodeStyles?: { category: boolean; form: boolean; stage: boolean };
}>(), {
  allowCreate: true,
  showFrontFilter: true,
  showLingnetWorkload: true,
});

const showFrontFilter = computed(() => props.showFrontFilter !== false);
const allowCreate = computed(() => props.allowCreate !== false);
const showLingnetWorkload = computed(() => props.showLingnetWorkload !== false);
const isActive = computed(() => props.active !== false);

const session = computed(() => noteStore.getTabSession(props.tabId));
const cacheOwner = computed(() => noteWorkspaceOwner(userStore.user?.id, userStore.token));
let calendarQueryCache = createCalendarDataCache<CalendarQueryCacheEntry>(`notes.calendar.data.v5:${cacheOwner.value}`);
let calendarSummaryCache = createCalendarDataCache<CalendarSummaryCacheEntry>(`notes.calendar.summary.v6:${cacheOwner.value}`);
const calendarSummaryInFlight = new Map<string, Promise<CalendarSummaryCacheEntry['response']>>();
let latestCalendarLoad = 0;
let calendarCacheRevision = 0;
const calendarBackgroundRefreshKeys = new Set<string>();
const calendarSummaryKey = ref('');
const calendarSummaryBuckets = ref<Record<string, CalendarSummaryBucketState>>({});

type CalendarScale = 'month' | 'year' | 'volume' | 'era';
type YearMonthMemoMap = Record<string, string>;
type YearTitleMap = Record<string, string>;
type LingnetWorkloadDaySeconds = Record<string, number>;
type CalendarQueryCacheEntry = {
  request: NoteProgramRequest;
  response: NoteProgramResponse;
  cachedAt: number;
};
type CalendarSummaryCacheEntry = {
  request: NoteCalendarSummaryRequest;
  response: {
    buckets: NoteCalendarSummaryBucketResponse[];
    nodes: NoteNode[];
    total_nodes: number;
  };
  cachedAt: number;
};
type CalendarSummaryBucketState = {
  total_nodes: number;
  nodes: NoteNode[];
};
type CalendarRefreshOptions = {
  silent?: boolean;
  skipCache?: boolean;
  background?: boolean;
};
type CalendarVolumeDefinition = {
  id: string;
  label: string;
  start: [number, number, number];
  endExclusive: [number, number, number];
};
type CalendarVolumeRange = CalendarVolumeDefinition & {
  startTs: number;
  endTs: number;
};

const YEAR_MONTH_VISIBLE_LIMIT_DEFAULT = 15;
const VOLUME_MONTH_VISIBLE_LIMIT_DEFAULT = 4;
const ERA_YEAR_VISIBLE_LIMIT_DEFAULT = 4;
const MONTH_VISIBLE_LIMIT_MIN = 1;
const MONTH_VISIBLE_LIMIT_MAX = 24;
const YEAR_MONTH_SPARSE_TOTAL_LIMIT = 4;
const CALENDAR_QUERY_LIMIT_DEFAULT = 5000;
const CALENDAR_VOLUME_QUERY_LIMIT = 10000;
const CALENDAR_ERA_QUERY_LIMIT = 30000;
const CALENDAR_QUERY_CACHE_TTL_MS = 120_000;
const NOTE_RENDER_META_CACHE_LIMIT = 40000;
const CALENDAR_REFRESH_DEBOUNCE_MS = 120;
const MONTH_WEEK_ROW_MIN_HEIGHT = 44;
const MONTH_WEEK_ROW_UNIT_HEIGHT = 16;
const MONTH_WEEK_ROW_MAX_HEIGHT = 200;
const LINGNET_WORKLOAD_AUTO_REFRESH_COOLDOWN_MS = 60_000;
const LINGNET_WORKLOAD_HOUR_SECONDS = 3600;

const calendarPerfEnabled = typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('perf');
const calendarPerfStart = calendarPerfEnabled ? performance.now() : 0;

const recordCalendarPerf = (entry: Record<string, unknown>) => {
  ((window as any).__codeyunCalendarPerfEvents ||= []).push(entry);
  document.documentElement.setAttribute(
    'data-codeyun-calendar-perf',
    JSON.stringify((window as any).__codeyunCalendarPerfEvents),
  );
};

const logCalendarPerf = (label: string, startedAt: number) => {
  if (!calendarPerfEnabled) return;
  const duration = performance.now() - startedAt;
  recordCalendarPerf({ label, duration });
  console.info(`[CalendarNotes perf] ${label}: ${duration.toFixed(1)}ms`);
};

const logCalendarPerfSinceStart = (label: string) => {
  if (!calendarPerfEnabled) return;
  const duration = performance.now() - calendarPerfStart;
  recordCalendarPerf({ label, duration, sinceStart: true });
  console.info(`[CalendarNotes perf] ${label}: ${duration.toFixed(1)}ms since module setup`);
};

const measureCalendarPerf = async <T>(label: string, task: () => Promise<T>): Promise<T> => {
  const startedAt = calendarPerfEnabled ? performance.now() : 0;
  try {
    return await task();
  } finally {
    logCalendarPerf(label, startedAt);
  }
};

const NoteProgramBarPlaceholder = defineComponent({
  name: 'NoteProgramBarPlaceholder',
  setup() {
    return () => h('div', {
      class: 'note-program-bar-placeholder',
      'aria-hidden': 'true',
    });
  },
});

const AsyncNoteProgramBar = defineAsyncComponent({
  suspensible: false,
  delay: 0,
  loadingComponent: NoteProgramBarPlaceholder,
  loader: async () => {
    const startedAt = calendarPerfEnabled ? performance.now() : 0;
    const component = await import('@/features/notes/components/NoteProgramBar.vue');
    logCalendarPerf('NoteProgramBar import', startedAt);
    return component;
  },
});

const CALENDAR_VOLUME_DEFINITIONS: CalendarVolumeDefinition[] = [
  { id: 'v1', label: '卷一 开辟鸿蒙~2008.7', start: [1992, 1, 1], endExclusive: [2008, 8, 1] },
  { id: 'v2', label: '卷二 高中学涯~2011.7', start: [2008, 8, 1], endExclusive: [2011, 8, 1] },
  { id: 'v3', label: '卷三 大学编程~2015.7，CODE', start: [2011, 8, 1], endExclusive: [2015, 8, 1] },
  { id: 'v4', label: '卷四 模式识别~2017.7，XLPR', start: [2015, 8, 1], endExclusive: [2017, 8, 1] },
  { id: 'v5', label: '卷五 快乐学习~2020.6，KLXX', start: [2017, 8, 1], endExclusive: [2020, 7, 1] },
  { id: 'v6', label: '卷六 人工智能~2023.7，RGZN', start: [2020, 7, 1], endExclusive: [2023, 8, 1] },
  { id: 'v7', label: '卷七 北京商汤~2024.12，ST', start: [2023, 8, 1], endExclusive: [2025, 1, 1] },
  { id: 'v8', label: '卷八', start: [2025, 1, 1], endExclusive: [2027, 1, 1] }
];

const formatVolumeLabelSegments = (label: string) => {
  const text = label.trim();
  const splitIndex = text.indexOf('~');
  if (splitIndex < 0) return [text];

  const prefix = text.slice(0, splitIndex).trim();
  const suffix = text.slice(splitIndex).trim();
  return [prefix, suffix].filter(Boolean);
};

const getVolumeTopicTitle = (volumeId: string) => {
  const volume = CALENDAR_VOLUME_DEFINITIONS.find(item => item.id === volumeId);
  const label = volume?.label.trim() || '';
  return label
    .replace(/^卷[一二三四五六七八九十]+\s*/, '')
    .split('~')[0]
    .trim();
};

const normalizeCalendarScale = (value: unknown): CalendarScale => {
  if (value === 'era' || value === 'overview') return 'era';
  return value === 'year' || value === 'volume' ? value : 'month';
};
const normalizeYearMonthVisibleLimit = (value: unknown) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return YEAR_MONTH_VISIBLE_LIMIT_DEFAULT;
  return Math.min(MONTH_VISIBLE_LIMIT_MAX, Math.max(MONTH_VISIBLE_LIMIT_MIN, Math.round(n)));
};
const normalizeVolumeMonthVisibleLimit = (value: unknown) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return VOLUME_MONTH_VISIBLE_LIMIT_DEFAULT;
  return Math.min(MONTH_VISIBLE_LIMIT_MAX, Math.max(MONTH_VISIBLE_LIMIT_MIN, Math.round(n)));
};
const normalizeEraYearVisibleLimit = (value: unknown) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return ERA_YEAR_VISIBLE_LIMIT_DEFAULT;
  return Math.min(MONTH_VISIBLE_LIMIT_MAX, Math.max(MONTH_VISIBLE_LIMIT_MIN, Math.round(n)));
};
const normalizeYearMonthMemos = (value: unknown): YearMonthMemoMap => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([key, text]) => /^\d{4}-\d{2}$/.test(key) && typeof text === 'string')
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text)
  );
};
const normalizeYearTitles = (value: unknown): YearTitleMap => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([key, text]) => /^\d{4}$/.test(key) && typeof text === 'string')
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text)
  );
};

const calendarScale = ref<CalendarScale>(normalizeCalendarScale(session.value?.viewState.calendarScale));
const monthLabelWidthKey = `codeyun.notes.month-label-width.v1:${noteWorkspaceOwner(userStore.user?.id, userStore.token)}`;
const monthLabelWidth = ref((() => {
  try { const saved = Number(localStorage.getItem(monthLabelWidthKey)); return saved >= 80 && saved <= 600 ? saved : 118; }
  catch { return 118; }
})());
const isResizingMonthLabel = ref(false);
let monthLabelResize: { x: number; width: number; maximum: number } | null = null;
const persistMonthLabelWidth = () => { try { localStorage.setItem(monthLabelWidthKey, String(monthLabelWidth.value)); } catch { /* 当前页面仍可调整。 */ } };
const startMonthLabelResize = (event: PointerEvent) => {
  if (event.button !== 0) return;
  const handle = event.currentTarget as HTMLElement;
  const table = handle.parentElement!;
  const label = table.querySelector('.year-month-label') as HTMLElement;
  isResizingMonthLabel.value = true;
  monthLabelResize = { x: event.clientX, width: label.getBoundingClientRect().width, maximum: Math.min(600, table.clientWidth / 2) };
  handle.setPointerCapture(event.pointerId);
};
const moveMonthLabelResize = (event: PointerEvent) => {
  if (!monthLabelResize) return;
  monthLabelWidth.value = Math.max(80, Math.min(monthLabelResize.maximum, monthLabelResize.width + event.clientX - monthLabelResize.x));
};
const finishMonthLabelResize = () => { if (monthLabelResize) { monthLabelResize = null; isResizingMonthLabel.value = false; persistMonthLabelWidth(); } };
const resetMonthLabelWidth = () => { monthLabelWidth.value = 118; persistMonthLabelWidth(); };
const adjustMonthLabelWidth = (delta: number) => { monthLabelWidth.value = Math.max(80, Math.min(600, monthLabelWidth.value + delta)); persistMonthLabelWidth(); };

const calendarScaleOptions = [
  { label: '月', value: 'month' },
  { label: '年', value: 'year' },
  { label: '卷', value: 'volume' },
  { label: '纪', value: 'era' }
];
const currentMonth = ref<Date>(
  session.value?.viewState.currentMonth ? new Date(session.value.viewState.currentMonth) : new Date()
);
const viewProgram = ref(normalizeNoteProgramChannel(
  session.value?.viewState.viewProgram ?? createIncludeAllProgram()
));
const appliedDataProgram = ref(normalizeNoteProgramChannel(
  session.value?.viewState.dataProgram ?? createIncludeAllProgram()
));
const dataProgramDraft = ref(cloneNoteProgramChannel(appliedDataProgram.value));
const yearMonthVisibleLimit = ref(normalizeYearMonthVisibleLimit(session.value?.viewState.yearMonthVisibleLimit));
const volumeMonthVisibleLimit = ref(normalizeVolumeMonthVisibleLimit(session.value?.viewState.volumeMonthVisibleLimit));
const eraYearVisibleLimit = ref(normalizeEraYearVisibleLimit(session.value?.viewState.eraYearVisibleLimit));
const yearMonthMemos = ref<YearMonthMemoMap>(normalizeYearMonthMemos(session.value?.viewState.yearMonthMemos));
const yearTitles = ref<YearTitleMap>(normalizeYearTitles(session.value?.viewState.yearTitles));
const yearMonthMemosLoaded = ref(false);
const editingYearMonthMemoKey = ref('');
const yearMonthMemoDraft = ref('');
const yearMonthMemoTextareaRef = ref<HTMLTextAreaElement | null>(null);
const setYearMonthMemoTextareaRef = (el: unknown) => {
  yearMonthMemoTextareaRef.value = el instanceof HTMLTextAreaElement ? el : null;
};
const editingYearTitleKey = ref('');
const yearTitleDraft = ref('');
const yearTitleInputRef = ref<HTMLInputElement | null>(null);
const setYearTitleInputRef = (el: unknown) => {
  yearTitleInputRef.value = el instanceof HTMLInputElement ? el : null;
};
const weekDays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const currentNoteId = ref('');
const loading = ref(false);
const lingnetDiaryImporting = ref(false);
const lingnetHistoricalSecondsByDay = ref<LingnetWorkloadDaySeconds>({});
const lingnetWorkloadError = ref('');
const LINGNET_DIARY_IMPORT_POLL_INTERVAL_MS = 1500;
const LINGNET_DIARY_IMPORT_WAIT_TIMEOUT_MS = 16 * 60 * 1000;
let latestLingnetWorkloadRequestId = 0;
let scheduledLingnetWorkloadRefreshTimer: ReturnType<typeof setTimeout> | null = null;
const dayContextMenu = ref({
  visible: false,
  x: 0,
  y: 0,
  date: null as Date | null
});
type CalendarLayout = 'weighted' | 'uniform' | 'expanded';
const calendarLayoutModes: { value: CalendarLayout; label: string; description: string }[] = [
  { value: 'weighted', label: '按内容分配', description: '内容多的周分配更多高度，日期格内独立滚动' },
  { value: 'uniform', label: '均匀网格', description: '每周等高，日期格内独立滚动' },
  { value: 'expanded', label: '完整展开', description: '显示全部条目，仅整个日历滚动' },
];
const CALENDAR_LAYOUT_KEY = 'codeyun.notes.calendar-layout.v1';
const CALENDAR_COMPACT_KEY = 'codeyun.notes.calendar-compact.v1';
const compactEntries = ref((() => {
  try {
    const saved = localStorage.getItem(CALENDAR_COMPACT_KEY);
    return saved === null ? localStorage.getItem(CALENDAR_LAYOUT_KEY) === 'compact' : saved === 'true';
  } catch { return false; }
})());
const calendarWorkspaceElement = ref<HTMLElement>();
const compactDayWidth = ref(180);
let calendarResizeObserver: ResizeObserver | undefined;
function measureCompactDayWidth() {
  const element = calendarWorkspaceElement.value;
  if (!element) return;
  const content = element.querySelector<HTMLElement>('.day-content');
  // clientWidth excludes the reserved scrollbar gutter in fixed-height weeks.
  const width = content ? content.clientWidth - 2 : (element.clientWidth - 2) / 7 - 8;
  if (width > 0 && Math.abs(width - compactDayWidth.value) > .5) compactDayWidth.value = width;
}
watch(calendarWorkspaceElement, element => {
  calendarResizeObserver?.disconnect();
  if (!element) return;
  calendarResizeObserver = new ResizeObserver(measureCompactDayWidth);
  calendarResizeObserver.observe(element);
}, { flush: 'post' });
const calendarLayout = ref<CalendarLayout>((() => {
  try {
    const saved = localStorage.getItem(CALENDAR_LAYOUT_KEY);
    // 兼容首版混合选项；迁移后周高与条目排列各自独立持久化。
    if (saved === 'compact') return 'expanded';
    return calendarLayoutModes.find(mode => mode.value === saved)?.value ?? 'weighted';
  } catch { return 'weighted'; }
})());
watch([calendarScale, calendarLayout, compactEntries], async () => { await nextTick(); measureCompactDayWidth(); });
const dayContextMenuElement = ref<HTMLElement>();
function setCalendarLayout(mode: CalendarLayout) {
  calendarLayout.value = mode;
  persistCalendarPresentation();
  closeDayContextMenu();
}
function setCompactEntries(enabled: boolean) {
  compactEntries.value = enabled;
  persistCalendarPresentation();
  closeDayContextMenu();
}
function persistCalendarPresentation() {
  try {
    localStorage.setItem(CALENDAR_LAYOUT_KEY, calendarLayout.value);
    localStorage.setItem(CALENDAR_COMPACT_KEY, String(compactEntries.value));
  } catch { /* 存储不可用时仍可切换。 */ }
}
function handleCalendarMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeDayContextMenu();
}
const formatDateShort = (value: Date | string | number | null | undefined) => formatNoteDateShort(value);
const formatDateFull = (value: number) => new Date(value).toLocaleDateString('zh-CN', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit'
});

const pad2 = (n: number) => String(n).padStart(2, '0');

const toDateStr = (d: Date) => {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
};

const dateFromTuple = ([year, month, day]: CalendarVolumeDefinition['start']) => new Date(year, month - 1, day);

const calendarVolumeRanges = computed<CalendarVolumeRange[]>(() => (
  CALENDAR_VOLUME_DEFINITIONS.map(volume => ({
    ...volume,
    startTs: dateFromTuple(volume.start).getTime(),
    endTs: dateFromTuple(volume.endExclusive).getTime(),
  }))
));
const notePaletteRenderSignature = computed(() => JSON.stringify(
  Object.values(noteTypePaletteItemsState.value || {})
    .map((item: any) => [
      String(item?.key || ''),
      String(item?.color || ''),
      String(item?.label || ''),
      Number(item?.order ?? 0),
    ])
    .sort((left, right) => String(left[0]).localeCompare(String(right[0]), 'zh-Hans-CN'))
));

const getVolumeForDate = (date: Date) => {
  const ts = date.getTime();
  const matched = calendarVolumeRanges.value.find(volume => ts >= volume.startTs && ts < volume.endTs);
  if (matched) return matched;

  const fallbackStartYear = Math.floor(date.getFullYear() / 4) * 4;
  return {
    id: `fallback-${fallbackStartYear}`,
    label: `${fallbackStartYear}-${fallbackStartYear + 3}年`,
    start: [fallbackStartYear, 1, 1],
    endExclusive: [fallbackStartYear + 4, 1, 1],
  } satisfies CalendarVolumeDefinition;
};

const monthAnchor = computed(() => {
  const d = currentMonth.value instanceof Date ? currentMonth.value : new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1);
});

const currentYear = computed(() => monthAnchor.value.getFullYear());
const currentYearTitleKey = computed(() => String(currentYear.value));
const currentVolume = computed(() => getVolumeForDate(monthAnchor.value));
const calendarVolumeOptions = computed(() => {
  const options = [...CALENDAR_VOLUME_DEFINITIONS];
  return options.some(volume => volume.id === currentVolume.value.id)
    ? options
    : [...options, currentVolume.value];
});
const eraStartTs = computed(() => dateFromTuple(CALENDAR_VOLUME_DEFINITIONS[0]!.start).getTime());
const eraEndTs = computed(() => dateFromTuple(CALENDAR_VOLUME_DEFINITIONS[CALENDAR_VOLUME_DEFINITIONS.length - 1]!.endExclusive).getTime());
const volumeStartTs = computed(() => dateFromTuple(currentVolume.value.start).getTime());
const volumeEndTs = computed(() => dateFromTuple(currentVolume.value.endExclusive).getTime());
const yearStartTs = computed(() => new Date(currentYear.value, 0, 1).getTime());
const yearEndTs = computed(() => new Date(currentYear.value + 1, 0, 1).getTime());
const monthStartTs = computed(() => monthAnchor.value.getTime());
const monthEndTs = computed(() => new Date(monthAnchor.value.getFullYear(), monthAnchor.value.getMonth() + 1, 1).getTime());
const activeMonthVisibleLimit = computed(() => {
  if (calendarScale.value === 'era') return eraYearVisibleLimit.value;
  return calendarScale.value === 'volume' ? volumeMonthVisibleLimit.value : yearMonthVisibleLimit.value;
});
const activeVisibleLimitLabel = computed(() => (calendarScale.value === 'era' ? '每年' : '每月'));
const prevPeriodTitle = computed(() => {
  if (calendarScale.value === 'year') return '上一年';
  if (calendarScale.value === 'volume') return '上一卷';
  return '上个月';
});
const nextPeriodTitle = computed(() => {
  if (calendarScale.value === 'year') return '下一年';
  if (calendarScale.value === 'volume') return '下一卷';
  return '下个月';
});
const monthVisibleLimitTitle = computed(() => {
  if (calendarScale.value === 'era') return '控制纪视图每年最多直接显示的代表性文档节点数';
  return calendarScale.value === 'volume'
    ? '控制卷视图每个月最多直接显示的节点数'
    : '控制年度视图每个月最多直接显示的节点数';
});
const backendFilterHelp = computed(() => {
  if (calendarScale.value === 'era') return '纪视图按全部分卷时间范围从后端加载节点；按卷和年份展示代表性文档节点。';
  if (calendarScale.value === 'volume') return '卷视图按当前卷的时间范围从后端加载节点；每月按配置数量展示高价值节点。';
  if (calendarScale.value === 'year') return '年视图仅统计权重≥1的节点；每月按配置数量展示，其余可原位加载更多。';
  return '日历按当前月视图可见日期范围从后端加载节点；切换月份会立即重载并保存。';
});
const frontFilterHelp = computed(() => {
  if (calendarScale.value === 'era') return '基于当前纪视图已加载的节点实时筛选并渲染代表性文档节点，修改后立即生效并保存。';
  if (calendarScale.value === 'volume') return '基于当前卷已加载的节点实时筛选并渲染月度节点，修改后立即生效并保存。';
  if (calendarScale.value === 'year') return '基于当前年份已加载的节点实时筛选并渲染年度摘要，修改后立即生效并保存。';
  return '基于当前月份已加载的节点实时筛选并渲染日历，修改后立即生效并保存。';
});

const requireLoginForLingnetDiary = () => {
  if (!userStore.isAuthenticated) {
    ElMessageBox.confirm('该功能需要登录账号后才可用。是否前往登录？', '提示', {
      confirmButtonText: '前往登录',
      cancelButtonText: '取消',
      type: 'info'
    }).then(() => {
      router.push({ path: '/login', query: { redirect: router.currentRoute.value.fullPath } });
    }).catch(() => {});
    return false;
  }
  return true;
};

const createNoteForDay = async (date: Date, format: 'html' | 'plate' = 'html') => {
  const now = new Date();
  const isTargetToday = isToday(date);
  
  const yy = String(date.getFullYear()).slice(-2);
  const mm = pad2(date.getMonth() + 1);
  const dd = pad2(date.getDate());
  
  let hh = '00';
  let min = '00';
  let startAt: number;

  if (isTargetToday) {
    hh = pad2(now.getHours());
    min = pad2(now.getMinutes());
    // 如果是今天，保留当前时分秒
    startAt = new Date(date.getFullYear(), date.getMonth(), date.getDate(), now.getHours(), now.getMinutes(), now.getSeconds()).getTime();
  } else {
    // 非今天，时分秒归零
    startAt = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 0, 0, 0, 0).getTime();
  }
  
  const defaultTitle = `${yy}${mm}${dd}_${hh}${min}`;

  const newNote = await noteStore.createDocument({ title: defaultTitle, format, startAt });
  if (newNote) {
    noteStore.addNoteToTab(props.tabId, newNote.id);
    currentNoteId.value = noteKey(newNote.id);
    ElMessage.success('已创建节点');
  }
};

const openDayContextMenu = async (event: MouseEvent, date: Date | null = null) => {
  dayContextMenu.value = {
    visible: true,
    x: event.clientX,
    y: event.clientY,
    date: date ? new Date(date) : null
  };
  await nextTick();
  const menu = dayContextMenuElement.value;
  if (menu) {
    dayContextMenu.value.x = Math.max(4, Math.min(event.clientX, window.innerWidth - menu.offsetWidth - 4));
    dayContextMenu.value.y = Math.max(4, Math.min(event.clientY, window.innerHeight - menu.offsetHeight - 4));
  }
};

const closeDayContextMenu = () => {
  dayContextMenu.value.visible = false;
};

const closeContextMenus = () => {
  closeDayContextMenu();
};

const createNoteFromContextMenu = async (format: 'html' | 'plate' = 'html') => {
  const date = dayContextMenu.value.date;
  closeDayContextMenu();
  if (!date) return;
  await createNoteForDay(date, format);
};

const isLingnetDiaryImportActive = (status: string | undefined | null) => status === 'pending' || status === 'running';
const showLingnetDiaryImportError = async (message?: string | null) => {
  await ElMessageBox.alert(message || '灵网日记导入失败', '灵网日记导入失败', {
    confirmButtonText: '知道了',
    type: 'error'
  }).catch(() => undefined);
};

const waitForLingnetDiaryImportRun = async (runId: string): Promise<LingnetDiaryImportRunResponse> => {
  const initial = await fetchLingnetDiaryImportRun(runId);
  return monitorPolledTask<LingnetDiaryImportRunResponse>({
    initial,
    poll: () => fetchLingnetDiaryImportRun(runId),
    isRunning: (run) => isLingnetDiaryImportActive(run.status),
    getUpdatedAt: (run) => run.heartbeat_at ?? run.updated_at,
    getError: (run) => run.status === 'failed' ? (run.error_message || '灵网日记导入失败') : '',
    pollIntervalMs: LINGNET_DIARY_IMPORT_POLL_INTERVAL_MS,
    idleTimeoutMs: LINGNET_DIARY_IMPORT_WAIT_TIMEOUT_MS,
  });
};

const startLingnetDiaryImport = async (date: Date, confirmDuplicate = false): Promise<LingnetDiaryImportRunResponse | null> => {
  try {
    return await startLingnetDiaryImportRun({
      date: toDateStr(date),
      confirm_duplicate: confirmDuplicate
    });
  } catch (error) {
    const maybeError = error as {
      response?: {
        status?: number;
        data?: {
          detail?: string | { code?: string; message?: string; duplicate_count?: number };
        };
      };
      message?: string;
    };
    const detail = maybeError.response?.data?.detail;
    if (typeof detail === 'object' && detail?.code === 'active_import') {
      const activeRunId = typeof detail.run_id === 'string' ? detail.run_id.trim() : '';
      if (activeRunId) {
        ElMessage.info(detail.message || '灵网日记仍在导入中，继续等待当前任务');
        return await fetchLingnetDiaryImportRun(activeRunId);
      }
      await showLingnetDiaryImportError(detail.message || '该日期的 灵网日记仍在导入中，请稍后再试。');
      return null;
    }
    if (maybeError.response?.status === 409 && !confirmDuplicate) {
      const message = typeof detail === 'object' && detail?.message
        ? detail.message
        : '该日期已导入过 灵网日记，继续会重复生成一批新节点。';
      try {
        await ElMessageBox.confirm(message, '重复导入确认', {
          confirmButtonText: '继续导入',
          cancelButtonText: '取消',
          type: 'warning'
        });
      } catch {
        return null;
      }
      return startLingnetDiaryImport(date, true);
    }
    await showLingnetDiaryImportError(
      (typeof maybeError.response?.data?.detail === 'string' && maybeError.response.data.detail)
      || maybeError.message
    );
    return null;
  }
};

const importLingnetDiaryForDay = async (date: Date) => {
  if (!requireLoginForLingnetDiary() || lingnetDiaryImporting.value) return;
  lingnetDiaryImporting.value = true;
  const targetDate = new Date(date);
  try {
    const startedRun = await startLingnetDiaryImport(targetDate);
    if (!startedRun) return;
    ElMessage.info('正在导入 灵网日记');
    const completedRun = await waitForLingnetDiaryImportRun(startedRun.id);
    if (completedRun.status === 'failed') {
      await showLingnetDiaryImportError(completedRun.error_message);
      return;
    }
    if (isLingnetDiaryImportActive(completedRun.status)) {
      ElMessage.warning('灵网日记仍在运行，请稍后刷新日历查看结果');
      return;
    }
    if (completedRun.status !== 'completed') {
      await showLingnetDiaryImportError(completedRun.error_message || `灵网日记状态异常：${completedRun.status}`);
      return;
    }
    clearCalendarQueryCache();
    await refreshData({ silent: true });
    completedRun.created_note_ids.forEach(noteId => noteStore.addNoteToTab(props.tabId, noteId));
    if (completedRun.created_note_ids.length > 0) {
      currentNoteId.value = noteKey(completedRun.created_note_ids[0]);
      ElMessage.success(completedRun.stage_label || `已创建 ${completedRun.created_note_ids.length} 个节点`);
    } else {
      ElMessage.info(completedRun.stage_label || '当天没有可导入的 灵网任务记录');
    }
  } catch (error) {
    const maybeError = error as {
      response?: { data?: { detail?: string; message?: string } };
      message?: string;
    };
    await showLingnetDiaryImportError(
      maybeError.response?.data?.detail
      || maybeError.response?.data?.message
      || maybeError.message
    );
  } finally {
    lingnetDiaryImporting.value = false;
  }
};

const importLingnetDiaryFromContextMenu = async () => {
  const date = dayContextMenu.value.date;
  closeDayContextMenu();
  if (!date) return;
  await importLingnetDiaryForDay(date);
};

const refreshLingnetWorkloadStats = async () => {
  if (!showLingnetWorkload.value || !userStore.isAuthenticated) return;
  const requestId = ++latestLingnetWorkloadRequestId;
  lingnetWorkloadError.value = '';
  try {
    const response = await fetchLingnetWorkload();
    if (requestId !== latestLingnetWorkloadRequestId) return;
    const available = response.lingnet_available !== false;
    lingnetHistoricalSecondsByDay.value = available
      ? response.day_seconds
      : { ...lingnetHistoricalSecondsByDay.value, ...response.day_seconds };
    if (!available) lingnetWorkloadError.value = '读取灵网统计失败';
  } catch (error: any) {
    if (requestId !== latestLingnetWorkloadRequestId) return;
    lingnetWorkloadError.value = error?.response?.data?.detail || error?.message || '读取灵网统计失败';
  } finally {
    if (requestId === latestLingnetWorkloadRequestId && isActive.value && userStore.isAuthenticated) {
      scheduleLingnetWorkloadRefresh(LINGNET_WORKLOAD_AUTO_REFRESH_COOLDOWN_MS);
    }
  }
};
const scheduleLingnetWorkloadRefresh = (delay = 300) => {
  if (scheduledLingnetWorkloadRefreshTimer !== null) clearTimeout(scheduledLingnetWorkloadRefreshTimer);
  scheduledLingnetWorkloadRefreshTimer = setTimeout(() => {
    scheduledLingnetWorkloadRefreshTimer = null;
    if (isActive.value) void refreshLingnetWorkloadStats();
    else inactiveCalendarRefreshPending = true;
  }, delay);
};

let scheduledCalendarRefreshToken = 0;
let scheduledCalendarRefreshTimer: ReturnType<typeof setTimeout> | null = null;
let inactiveCalendarRefreshPending = false;

const scheduleCalendarRefresh = () => {
  if (!isActive.value) {
    inactiveCalendarRefreshPending = true;
    return;
  }
  const token = ++scheduledCalendarRefreshToken;
  if (scheduledCalendarRefreshTimer !== null) {
    clearTimeout(scheduledCalendarRefreshTimer);
  }
  scheduledCalendarRefreshTimer = setTimeout(() => {
    scheduledCalendarRefreshTimer = null;
    if (token !== scheduledCalendarRefreshToken) return;
    void refreshData({ silent: true });
  }, CALENDAR_REFRESH_DEBOUNCE_MS);
};

const onPeriodChange = (value: Date | string | number | undefined) => {
  const d = value instanceof Date ? value : value ? new Date(value) : new Date();
  if (Number.isNaN(d.getTime())) return;
  currentMonth.value = calendarScale.value !== 'month'
    ? new Date(d.getFullYear(), 0, 1)
    : new Date(d.getFullYear(), d.getMonth(), 1);
  scheduleCalendarRefresh();
};

const onScaleChange = () => {
  scheduleCalendarRefresh();
};

const onVolumeSelectChange = (value: string | number | boolean | undefined) => {
  const volumeId = String(value ?? '');
  const volume = calendarVolumeOptions.value.find(item => item.id === volumeId);
  if (!volume) return;
  currentMonth.value = dateFromTuple(volume.start);
  scheduleCalendarRefresh();
};

const openVolumeFromEra = (volumeId: string) => {
  const volume = calendarVolumeOptions.value.find(item => item.id === volumeId);
  if (!volume) return;
  currentMonth.value = dateFromTuple(volume.start);
  calendarScale.value = 'volume';
  scheduleCalendarRefresh();
};

const prevPeriod = () => {
  if (calendarScale.value === 'era') return;
  const d = monthAnchor.value;
  if (calendarScale.value === 'volume') {
    const previousDay = new Date(volumeStartTs.value - 1);
    currentMonth.value = new Date(previousDay.getFullYear(), previousDay.getMonth(), 1);
  } else {
    currentMonth.value = calendarScale.value === 'year'
      ? new Date(d.getFullYear() - 1, 0, 1)
      : new Date(d.getFullYear(), d.getMonth() - 1, 1);
  }
  scheduleCalendarRefresh();
};

const nextPeriod = () => {
  if (calendarScale.value === 'era') return;
  const d = monthAnchor.value;
  if (calendarScale.value === 'volume') {
    const nextDay = new Date(volumeEndTs.value);
    currentMonth.value = new Date(nextDay.getFullYear(), nextDay.getMonth(), 1);
  } else {
    currentMonth.value = calendarScale.value === 'year'
      ? new Date(d.getFullYear() + 1, 0, 1)
      : new Date(d.getFullYear(), d.getMonth() + 1, 1);
  }
  scheduleCalendarRefresh();
};

const shiftYearPeriod = (delta: number) => {
  if (calendarScale.value === 'era') return;
  const d = monthAnchor.value;
  currentMonth.value = new Date(d.getFullYear() + delta, d.getMonth(), 1);
  scheduleCalendarRefresh();
};

const prevYearPeriod = () => {
  shiftYearPeriod(-1);
};

const nextYearPeriod = () => {
  shiftYearPeriod(1);
};

const goToToday = () => {
  const d = new Date();
  currentMonth.value = new Date(d.getFullYear(), d.getMonth(), 1);
  scheduleCalendarRefresh();
};

const openMonthFromYear = (monthIndex: number) => {
  currentMonth.value = new Date(currentYear.value, monthIndex, 1);
  calendarScale.value = 'month';
  scheduleCalendarRefresh();
};

const openYearFromVolume = (year: number) => {
  currentMonth.value = new Date(year, 0, 1);
  calendarScale.value = 'year';
  scheduleCalendarRefresh();
};

const openMonthFromVolume = (year: number, monthIndex: number) => {
  currentMonth.value = new Date(year, monthIndex, 1);
  calendarScale.value = 'month';
  scheduleCalendarRefresh();
};

const visibleLimitEditing = ref(false);
const visibleLimitDraft = ref('');
const visibleLimitInput = ref<HTMLInputElement | null>(null);
const editVisibleLimit = async () => {
  visibleLimitDraft.value = String(activeMonthVisibleLimit.value);
  visibleLimitEditing.value = true;
  await nextTick();
  visibleLimitInput.value?.focus();
  visibleLimitInput.value?.select();
};
const commitVisibleLimit = () => {
  if (!visibleLimitEditing.value) return;
  visibleLimitEditing.value = false;
  const text = visibleLimitDraft.value.trim();
  // 草稿期间不加载数据；提交后沿用原有范围校验、视图偏好和查询缓存。
  if (/^\d+$/.test(text)) setActiveMonthVisibleLimit(Number(text));
};
watch(calendarScale, () => { visibleLimitEditing.value = false; });

const setYearMonthVisibleLimit = (value: number | undefined) => {
  yearMonthVisibleLimit.value = normalizeYearMonthVisibleLimit(value);
};

const setVolumeMonthVisibleLimit = (value: number | undefined) => {
  volumeMonthVisibleLimit.value = normalizeVolumeMonthVisibleLimit(value);
};

const setEraYearVisibleLimit = (value: number | undefined) => {
  eraYearVisibleLimit.value = normalizeEraYearVisibleLimit(value);
};

const setActiveMonthVisibleLimit = (value: number | undefined) => {
  if (calendarScale.value === 'era') {
    setEraYearVisibleLimit(value);
    return;
  }
  if (calendarScale.value === 'volume') {
    setVolumeMonthVisibleLimit(value);
    return;
  }
  setYearMonthVisibleLimit(value);
};

const isToday = (d: Date) => {
  const now = new Date();
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
};

type CalendarDay = {
  date: Date;
  dateStr: string;
  dayNum: number;
  isCurrentMonth: boolean;
  lunarDay: string;
  festival?: string;
  jieQi?: string;
  holidayName?: string;
  isRest?: boolean | null;
};

const buildDayMeta = (date: Date) => {
  let lunarDay = '';
  let festival: string | undefined;
  let jieQi: string | undefined;
  let holidayName: string | undefined;
  let isRest: boolean | null | undefined;

  try {
    const solar = Solar.fromDate(date as any);
    const lunar = solar.getLunar?.();
    const dayInChinese = lunar?.getDayInChinese?.();
    const monthInChinese = lunar?.getMonthInChinese?.();
    lunarDay = dayInChinese === '初一' && monthInChinese ? `${monthInChinese}月` : (dayInChinese || '');

    const lunarFestivals: string[] = lunar?.getFestivals?.() || [];
    const solarFestivals: string[] = solar.getFestivals?.() || [];
    festival = [...lunarFestivals, ...solarFestivals][0];
    jieQi = lunar?.getJieQi?.() || undefined;

    const h = HolidayUtil.getHoliday?.(date.getFullYear(), date.getMonth() + 1, date.getDate());
    if (h) {
      holidayName = h.getName?.() || h.getName || undefined;
      if (typeof h.isWork === 'function') isRest = !h.isWork();
      else if (typeof h.isRest === 'function') isRest = h.isRest();
      else if (typeof h.getWork === 'function') isRest = h.getWork() !== 1;
      else isRest = true;
    }
  } catch (e) {
    lunarDay = '';
  }

  return { lunarDay, festival, jieQi, holidayName, isRest: isRest ?? null };
};

const startPadding = computed(() => {
  const first = new Date(monthAnchor.value.getFullYear(), monthAnchor.value.getMonth(), 1);
  const day = first.getDay();
  return (day + 6) % 7;
});

const gridDays = computed<CalendarDay[]>(() => {
  const d = monthAnchor.value;
  const year = d.getFullYear();
  const month = d.getMonth();
  const dayCount = new Date(year, month + 1, 0).getDate();

  const totalCells = Math.ceil((startPadding.value + dayCount) / 7) * 7;
  const gridStart = new Date(year, month, 1 - startPadding.value);

  const list: CalendarDay[] = [];
  for (let i = 0; i < totalCells; i += 1) {
    const date = new Date(gridStart);
    date.setDate(gridStart.getDate() + i);
    const meta = buildDayMeta(date);
    list.push({
      date,
      dateStr: toDateStr(date),
      dayNum: date.getDate(),
      isCurrentMonth: date.getFullYear() === year && date.getMonth() === month,
      lunarDay: meta.lunarDay,
      festival: meta.festival,
      jieQi: meta.jieQi,
      holidayName: meta.holidayName,
      isRest: meta.isRest
    });
  }
  return list;
});

// 空周只保留日期所需空间，把高度优先留给有内容的周。
const WEEK_BASE_WEIGHT = 2;

const getWeekLevelFromCount = (count: number) => {
  if (count <= 0) return 0;
  // 1, 3, 6, 10... 条对应 1, 2, 3, 4 级；中间数量平滑落在小数级别。
  return (Math.sqrt(1 + 8 * count) - 1) / 2;
};

const isCurrentWeekRow = (week: CalendarDay[]) => week.some(day => isToday(day.date));

const gridTemplateRows = computed(() => {
  const days = gridDays.value;
  if (!days.length) return '';

  const rowsCount = days.length / 7;
  if (calendarLayout.value === 'expanded') return `repeat(${rowsCount}, max-content)`;
  if (calendarLayout.value === 'uniform') return `repeat(${rowsCount}, 108px)`;
  const weekRows = Array.from({ length: rowsCount }, (_, i) => days.slice(i * 7, i * 7 + 7));
  const weekNoteCounts = weekRows.map(week => week.reduce((sum, day) => sum + getNotesForDay(day.date).length, 0));
  const maxWeekNoteCount = Math.max(...weekNoteCounts, 0);

  return weekRows.map((week, index) => {
    const weekNoteCount = weekNoteCounts[index];
    const effectiveCount = isCurrentWeekRow(week) ? Math.max(weekNoteCount, maxWeekNoteCount) : weekNoteCount;
    const level = getWeekLevelFromCount(effectiveCount);
    const weight = Number((WEEK_BASE_WEIGHT + level).toFixed(3));
    const height = Math.min(
      MONTH_WEEK_ROW_MAX_HEIGHT,
      Math.max(MONTH_WEEK_ROW_MIN_HEIGHT, Math.round(weight * MONTH_WEEK_ROW_UNIT_HEIGHT))
    );
    return `${height}px`;
  }).join(' ');
});

const gridStartTs = computed(() => gridDays.value[0]?.date.getTime() ?? monthStartTs.value);
const gridEndTs = computed(() => {
  const last = gridDays.value[gridDays.value.length - 1]?.date;
  if (!last) return monthEndTs.value;
  return new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1).getTime();
});
const periodStartTs = computed(() => {
  if (calendarScale.value === 'era') return eraStartTs.value;
  if (calendarScale.value === 'volume') return volumeStartTs.value;
  if (calendarScale.value === 'year') return yearStartTs.value;
  return gridStartTs.value;
});
const periodEndTs = computed(() => {
  if (calendarScale.value === 'era') return eraEndTs.value;
  if (calendarScale.value === 'volume') return volumeEndTs.value;
  if (calendarScale.value === 'year') return yearEndTs.value;
  return gridEndTs.value;
});

const fixedViewProgram = computed(() => ({
  default: true,
  rules: (props.fixedViewFilterRules || []).map(rule => normalizeNoteProgramRule(rule))
}));

const isIncludeAllMatcher = (matcher: NoteProgramRule['matcher']) => normalizeNoteProgramRule({
  action: 'include',
  matcher
}).matcher.kind === 'all';

const isAllVisibleProgram = (program: NoteProgramChannel) => {
  const rules = getEnabledNoteProgramRules(program);
  if (program.default && rules.length === 0) return true;
  if (!program.default && rules.length === 1) {
    const [rule] = rules;
    return rule?.action === 'include' && isIncludeAllMatcher(rule.matcher);
  }
  return false;
};

const isSummaryPushdownRule = (rule: NoteProgramRule) => {
  const normalized = normalizeNoteProgramRule(rule);
  const matcher = normalized.matcher;
  if (matcher.kind !== 'field' || !matcher.field) return false;

  const field = String(matcher.field);
  if (normalized.action === 'exclude' && field.startsWith('custom_fields.')) {
    return matcher.op !== 'regex_search';
  }

  return normalized.action === 'filter'
    && field !== 'id'
    && field !== 'start_at'
    && field !== 'updated_at'
    && !field.startsWith('custom_fields.')
    && matcher.op !== 'regex_search'
    && matcher.op !== 'not_contains';
};

const getSummaryPushdownRules = (program: NoteProgramChannel) => {
  if (isAllVisibleProgram(program)) return [];
  const normalizedRules = getEnabledNoteProgramRules(program).map(rule => normalizeNoteProgramRule(rule));
  const [first, ...rest] = normalizedRules;
  if (!program.default && !(first?.action === 'include' && isIncludeAllMatcher(first.matcher))) return null;
  const rules = program.default ? normalizedRules : rest;
  return rules.every(isSummaryPushdownRule) ? rules : null;
};
const dataSummaryRules = computed(() => getSummaryPushdownRules(appliedDataProgram.value));

const applyCalendarViewProgram = (notes: NoteNode[], program: NoteProgramChannel) => (
  isAllVisibleProgram(program) ? notes : applyNoteProgramChannelLocally(notes, program)
);

const visibleNotes = computed(() => {
  const tabNotes = noteStore.getTabNotes(props.tabId);
  const fixedNotes = applyCalendarViewProgram(tabNotes, fixedViewProgram.value);
  return applyCalendarViewProgram(fixedNotes, viewProgram.value);
});

const notesByDay = computed(() => {
  const map = new Map<string, NoteNode[]>();

  for (const note of visibleNotes.value) {
    const ts = note.start_at || note.created_at;
    if (!ts) continue;
    const key = toDateStr(new Date(ts));
    const arr = map.get(key) || [];
    arr.push(note);
    map.set(key, arr);
  }

  for (const arr of map.values()) {
    // 每天优先按权重降序排序，权重相同时再按时间（start_at 或 created_at）升序。
    arr.sort((a, b) => {
      const weightDiff = (Number(b.weight) || 0) - (Number(a.weight) || 0);
      if (weightDiff !== 0) return weightDiff;
      const timeA = a.start_at || a.created_at;
      const timeB = b.start_at || b.created_at;
      return timeA - timeB;
    });
  }

  return map;
});

const getNotesForDay = (date: Date) => {
  return notesByDay.value.get(toDateStr(date)) || [];
};

const openNote = (note: NoteNode, event: MouseEvent) => {
  detailsTool.select(noteKey(note.id), event.ctrlKey || event.metaKey);
};

type NoteRenderMeta = {
  signature: string;
  displayStyle: ReturnType<typeof getNodeDisplayStyleFromTheme>;
  theme: ReturnType<typeof getNodeTheme>;
  progressRatio: number | null;
  progressPercent: number | null;
  scale: number;
  height: number;
  fontSize: number;
  maxLines: number;
};

const noteRenderMetaCache = new Map<string, NoteRenderMeta>();
const WEIGHTED_NOTE_FOREGROUND = '#dc2626';

// Keep explicit progress visible in gray when category coloring is disabled.
const NEUTRAL_CALENDAR_THEME = { ...getNodeTheme('uncategorized'), baseColor: '#64748b', lightColor: '#f1f5f9' };
const getCalendarVisualStage = (note: NoteNode) => props.nodeStyles?.stage === false
  ? undefined
  : note.lifecycle_stage ?? note.node_status;

const getCalendarNoteDisplayStyle = (note: NoteNode, theme: NoteRenderMeta['theme'], progressRatio: number | null) => {
  const style = getNodeDisplayStyleFromTheme(theme, getCalendarVisualStage(note), progressRatio);
  if (props.nodeStyles?.stage === false) style.borderStyle = 'none';
  const color = WEIGHTED_NOTE_FOREGROUND;
  const weight = Number(note.weight ?? 0);
  return weight > 0
    ? { ...style, color, fillTextColor: color, emptyTextColor: color, fontWeight: weight >= 2 ? 'bold' : style.fontWeight }
    : style;
};

const buildNoteRenderSignature = (note: NoteNode) => {
  const rawNote = toRaw(note);
  return JSON.stringify([
    rawNote.primary_category ?? rawNote.node_type,
    rawNote.lifecycle_stage ?? rawNote.node_status,
    rawNote.color ?? '',
    rawNote.note_categories ?? rawNote.note_types ?? null,
    rawNote.completion_progress ?? null,
    rawNote.completion_progress_expr ?? null,
    rawNote.custom_fields ?? null,
    rawNote.weight ?? 0,
    rawNote.weight_mode ?? '',
    notePaletteRenderSignature.value,
    props.nodeStyles?.category,
    props.nodeStyles?.stage,
  ]);
};

const pruneNoteRenderMetaCache = () => {
  while (noteRenderMetaCache.size > NOTE_RENDER_META_CACHE_LIMIT) {
    const firstKey = noteRenderMetaCache.keys().next().value;
    if (!firstKey) break;
    noteRenderMetaCache.delete(firstKey);
  }
};

const getNoteRenderMeta = (note: NoteNode): NoteRenderMeta => {
  const rawNote = toRaw(note);
  const key = noteKey(rawNote.id);
  const signature = buildNoteRenderSignature(rawNote);
  const cached = noteRenderMetaCache.get(key);
  if (cached?.signature === signature) return cached;

  const progressRatio = resolveCompletionProgressFillRatio({
    lifecycleStage: getCalendarVisualStage(rawNote),
    completionProgress: rawNote.completion_progress,
    completionProgressExpr: rawNote.completion_progress_expr,
    customFields: rawNote.custom_fields,
  });
  const scale = getNoteWeightScaleFactor(rawNote.weight, rawNote.node_type, rawNote.weight_mode);
  const height = Math.round(20 * scale);
  const fontSize = Math.min(14, Math.max(11, Math.round(11 + (scale - 1) * 2)));
  const maxLines = Math.max(1, Math.floor(height / (fontSize * 1.25)));
  const theme = props.nodeStyles?.category === false
    ? NEUTRAL_CALENDAR_THEME
    : getNodeTheme(rawNote.primary_category ?? rawNote.node_type, rawNote.color, rawNote.note_categories ?? rawNote.note_types);
  const displayStyle = getCalendarNoteDisplayStyle(rawNote, theme, progressRatio);
  const meta: NoteRenderMeta = {
    signature,
    displayStyle,
    theme,
    progressRatio,
    progressPercent: typeof progressRatio === 'number'
      ? Math.round(Math.min(1, Math.max(0, progressRatio)) * 100)
      : null,
    scale,
    height,
    fontSize,
    maxLines,
  };
  noteRenderMetaCache.set(key, meta);
  pruneNoteRenderMetaCache();
  return meta;
};

const expandedCompactDays = ref(new Set<string>());
watch(periodStartTs, () => expandedCompactDays.value.clear());
const compactMonthPlans = computed(() => {
  const result = new Map<string, Omit<CompactDayPlan, 'items'> & { items: Map<string, CompactPlacement> }>();
  if (!compactEntries.value || calendarScale.value !== 'month') return result;
  for (const day of gridDays.value) {
    const items = getNotesForDay(day.date).map(note => {
      const meta = getNoteRenderMeta(note);
      return { id: String(note.id), title: note.title || '', weight: Number(note.weight ?? 0), height: meta.height, fontSize: meta.fontSize,
        badge: props.nodeStyles?.form !== false && ['document', 'memo', 'music', 'video', 'game', 'book'].includes(note.note_form || '') };
    });
    const plan = compactCalendarDay(items, compactDayWidth.value, expandedCompactDays.value.has(day.dateStr), props.compactDayRows);
    result.set(day.dateStr, { ...plan, items: new Map(plan.items.map(item => [item.id, item])) });
  }
  return result;
});
const getDisplayedDayNotes = (date: Date, key: string) => {
  const notes = getNotesForDay(date);
  const plan = compactMonthPlans.value.get(key);
  return plan?.hiddenCount ? notes.slice(0, plan.items.size) : notes;
};
const getCompactDayStyle = (date: string) => {
  const plan = compactMonthPlans.value.get(date);
  return plan ? { height: `${plan.height}px` } : undefined;
};
const getCompactPlacement = (note: NoteNode, date: string) => compactMonthPlans.value.get(date)?.items.get(String(note.id));
const getMonthNoteVisualStyle = (note: NoteNode, date: string) => {
  const meta = getNoteRenderMeta(note);
  const placement = getCompactPlacement(note, date);
  if (!placement || meta.displayStyle.partialFillRatio === null || meta.progressRatio === null) return meta.displayStyle;
  return getCalendarNoteDisplayStyle(toRaw(note), meta.theme,
    compactProgress(meta.progressRatio, placement.width / compactDayWidth.value));
};
function showClippedNoteTitle(event: MouseEvent, note: NoteNode) {
  const element = event.currentTarget as HTMLElement;
  const clipped = [...element.querySelectorAll<HTMLElement>('.note-title-text')]
    .some(text => text.scrollWidth > text.clientWidth || text.scrollHeight > text.clientHeight);
  if (clipped) element.title = note.title || '';
  else element.removeAttribute('title');
}

const clearCalendarRenderCaches = () => {
  noteRenderMetaCache.clear();
};

const getNoteDisplayTheme = (note: NoteNode) => getNoteRenderMeta(note).displayStyle;

const getNoteTime = (note: NoteNode) => note.start_at || note.created_at || 0;

const getNoteProgressRatio = (note: NoteNode) => getNoteRenderMeta(note).progressRatio;

const getNoteProgressPercent = (note: NoteNode) => {
  return getNoteRenderMeta(note).progressPercent;
};


const lingnetSecondsByDay = computed(() => new Map<string, number>(Object.entries(lingnetHistoricalSecondsByDay.value)));

const lingnetSecondsByMonth = computed(() => {
  const map = new Map<string, number>();
  for (const [dateKey, seconds] of lingnetSecondsByDay.value.entries()) {
    const monthKey = dateKey.slice(0, 7);
    map.set(monthKey, (map.get(monthKey) || 0) + seconds);
  }
  return map;
});

const getLingnetSecondsForDate = (date: Date) => lingnetSecondsByDay.value.get(toDateStr(date)) || 0;
const getLingnetSecondsForYearMonth = (year: number, monthIndex: number) => (
  lingnetSecondsByMonth.value.get(`${year}-${pad2(monthIndex + 1)}`) || 0
);

const shouldShowLingnetHours = (seconds: number) => Math.round(seconds / LINGNET_WORKLOAD_HOUR_SECONDS) > 0;
const formatLingnetHours = (seconds: number) => `${Math.round(seconds / LINGNET_WORKLOAD_HOUR_SECONDS)}h`;
const shouldShowLingnetDailyMetric = (date: Date) => shouldShowLingnetHours(getLingnetSecondsForDate(date));
const formatLingnetDailyMetric = (date: Date) => formatLingnetHours(getLingnetSecondsForDate(date));
const lingnetWorkloadStatusText = computed(() => {
  if (!showLingnetWorkload.value) return '';
  if (lingnetWorkloadError.value) {
    return userStore.isAuthenticated ? '灵网统计读取失败' : '登录后显示灵网统计';
  }
  return '';
});
const lingnetWorkloadStatusType = computed(() => (
  lingnetWorkloadError.value && userStore.isAuthenticated ? 'warning' : 'info'
));



type RepresentativeBucket = {
  totalCount: number;
  rankedNotes: NoteNode[];
};

const createRepresentativeBucket = (): RepresentativeBucket => ({
  totalCount: 0,
  rankedNotes: [],
});

const compareNoteTimeAsc = (a: NoteNode, b: NoteNode) => getNoteTime(a) - getNoteTime(b);

const compareYearRepresentativePriority = (a: NoteNode, b: NoteNode) => Number(b.weight || 0) - Number(a.weight || 0);
const CALENDAR_SUMMARY_MIN_WEIGHT = 0;

const addRepresentativeNote = (bucket: RepresentativeBucket, note: NoteNode) => {
  if (Number(note.weight ?? 0) < CALENDAR_SUMMARY_MIN_WEIGHT) return;
  bucket.totalCount += 1;
  bucket.rankedNotes.push(note);
};

const takeRepresentativeNotes = (notes: NoteNode[], key: string, pageSize: number) => (
  selectCalendarRepresentatives(
    notes, bucketVisibleLimit(key, pageSize), compareYearRepresentativePriority, compareNoteTimeAsc, getNoteTime, pageSize,
  )
);

const monthLabels = Array.from({ length: 12 }, (_, index) => `${index + 1}月`);
const getYearMonthMemoKey = (year: number, monthIndex: number) => `${year}-${pad2(monthIndex + 1)}`;
const getYearMonthMemo = (key: string) => yearMonthMemos.value[key]?.trim() || '';
const getYearMonthMemoTitle = (key: string) => getYearMonthMemo(key) || undefined;
const getYearTitle = (key: string) => yearTitles.value[key]?.trim() || '';

let yearMonthMemosLoadPromise: Promise<void> | null = null;

const loadYearMonthMemos = async () => {
  if (yearMonthMemosLoaded.value) return;
  if (yearMonthMemosLoadPromise) return yearMonthMemosLoadPromise;

  const perfStartedAt = calendarPerfEnabled ? performance.now() : 0;
  yearMonthMemosLoadPromise = (async () => {
    try {
      const response = await fetchCalendarYearMonthMemos();
      const remoteMemos = normalizeYearMonthMemos(response.memos);
      const remoteYearTitles = normalizeYearTitles(response.year_titles);
      yearMonthMemosLoaded.value = true;
      if (Object.keys(remoteMemos).length === 0 && Object.keys(remoteYearTitles).length === 0) return;

      const mergedMemos = normalizeYearMonthMemos({
        ...yearMonthMemos.value,
        ...remoteMemos
      });
      const mergedYearTitles = normalizeYearTitles({
        ...yearTitles.value,
        ...remoteYearTitles
      });
      yearMonthMemos.value = mergedMemos;
      yearTitles.value = mergedYearTitles;
      noteStore.updateTabViewState(props.tabId, {
        yearMonthMemos: { ...mergedMemos },
        yearTitles: { ...mergedYearTitles }
      });
    } catch (error) {
      console.warn('Failed to load calendar year-month memos:', error);
    } finally {
      yearMonthMemosLoadPromise = null;
      logCalendarPerf('loadYearMonthMemos', perfStartedAt);
    }
  })();

  return yearMonthMemosLoadPromise;
};

const persistCalendarTextSettings = (errorMessage: string) => {
  noteStore.updateTabViewState(props.tabId, {
    yearMonthMemos: { ...yearMonthMemos.value },
    yearTitles: { ...yearTitles.value }
  });
  void saveCalendarYearMonthMemos(yearMonthMemos.value, yearTitles.value).catch(error => {
    console.warn('Failed to save calendar text settings:', error);
    ElMessage.error(errorMessage);
  });
};

const generatingYearTitles = ref(new Set<string>());
const regenerateYearTitle = async (year: string) => {
  if (generatingYearTitles.value.has(year)) return;
  generatingYearTitles.value.add(year);
  try {
    const result = await regenerateCalendarYearTitle(year);
    yearTitles.value = { ...yearTitles.value, ...result.year_titles };
    yearMonthMemos.value = { ...yearMonthMemos.value, ...result.memos };
    noteStore.updateTabViewState(props.tabId, { yearTitles: { ...yearTitles.value }, yearMonthMemos: { ...yearMonthMemos.value } });
    ElMessage.success('年度标题已更新');
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || error?.message || '生成失败，原标题已保留');
  } finally { generatingYearTitles.value.delete(year); }
};
const generatingMonthTitles = ref(new Set<string>());
const regenerateMonthTitle = async (month: string) => {
  if (generatingMonthTitles.value.has(month)) return;
  generatingMonthTitles.value.add(month);
  try {
    const result = await regenerateCalendarMonthTitle(month);
    yearMonthMemos.value = { ...yearMonthMemos.value, [month]: result.title };
    noteStore.updateTabViewState(props.tabId, { yearMonthMemos: { ...yearMonthMemos.value } });
    ElMessage.success('月份标题已更新');
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || error?.message || '生成失败，原标题已保留');
  } finally { generatingMonthTitles.value.delete(month); }
};
const persistYearMonthMemos = () => persistCalendarTextSettings('保存月总结失败');
const persistYearTitles = () => persistCalendarTextSettings('保存年标题失败');

const startYearMonthMemoEdit = async (key: string) => {
  editingYearMonthMemoKey.value = key;
  yearMonthMemoDraft.value = getYearMonthMemo(key);
  await nextTick();
  yearMonthMemoTextareaRef.value?.focus();
  yearMonthMemoTextareaRef.value?.select();
};

const saveYearMonthMemoEdit = () => {
  const key = editingYearMonthMemoKey.value;
  if (!key) return;

  const previous = getYearMonthMemo(key);
  const next = yearMonthMemoDraft.value.trim();
  const memos = { ...yearMonthMemos.value };
  if (next) memos[key] = next;
  else delete memos[key];

  editingYearMonthMemoKey.value = '';
  yearMonthMemoDraft.value = '';

  if (next === previous) return;
  yearMonthMemos.value = memos;
  persistYearMonthMemos();
};

const cancelYearMonthMemoEdit = () => {
  editingYearMonthMemoKey.value = '';
  yearMonthMemoDraft.value = '';
};

const startYearTitleEdit = async (key: string) => {
  editingYearTitleKey.value = key;
  yearTitleDraft.value = getYearTitle(key);
  await nextTick();
  yearTitleInputRef.value?.focus();
  yearTitleInputRef.value?.select();
};

const saveYearTitleEdit = () => {
  const key = editingYearTitleKey.value;
  if (!key) return;

  const previous = getYearTitle(key);
  const next = yearTitleDraft.value.trim();
  const titles = { ...yearTitles.value };
  if (next) titles[key] = next;
  else delete titles[key];

  editingYearTitleKey.value = '';
  yearTitleDraft.value = '';

  if (next === previous) return;
  yearTitles.value = titles;
  persistYearTitles();
};

const cancelYearTitleEdit = () => {
  editingYearTitleKey.value = '';
  yearTitleDraft.value = '';
};

type YearMonthSummary = {
  monthIndex: number;
  monthLabel: string;
  memoKey: string;
  totalCount: number;
  visibleNotes: NoteNode[];
  hiddenCount: number;
  lingnetSeconds: number;
  isCurrentMonth: boolean;
  isSparse: boolean;
};

const yearMonthRepresentativeBuckets = computed(() => {
  const buckets = Array.from({ length: 12 }, () => createRepresentativeBucket());
  const start = yearStartTs.value;
  const end = yearEndTs.value;

  for (const note of visibleNotes.value) {
    const ts = getNoteTime(note);
    if (!ts || ts < start || ts >= end) continue;
    const date = new Date(ts);
    const bucket = buckets[date.getMonth()];
    if (bucket) addRepresentativeNote(bucket, note);
  }
  return buckets;
});

const yearMonthSummaries = computed<YearMonthSummary[]>(() => {
  const now = new Date();
  const hasSummary = calendarScale.value === 'year'
    && hasCalendarSummaryBucket(getYearSummaryBucketKey(currentYear.value, 0));
  if (hasSummary) {
    return Array.from({ length: 12 }, (_, monthIndex) => {
      const summaryBucket = getCalendarSummaryBucket(getYearSummaryBucketKey(currentYear.value, monthIndex));
      const totalCount = summaryBucket?.total_nodes ?? 0;
      const visible = (summaryBucket?.nodes || []).slice().sort(compareNoteTimeAsc);
      return {
        monthIndex,
        monthLabel: monthLabels[monthIndex] || `${monthIndex + 1}月`,
        memoKey: getYearMonthMemoKey(currentYear.value, monthIndex),
        totalCount,
        visibleNotes: visible,
        hiddenCount: Math.max(0, totalCount - visible.length),
        lingnetSeconds: getLingnetSecondsForYearMonth(currentYear.value, monthIndex),
        isCurrentMonth: currentYear.value === now.getFullYear() && monthIndex === now.getMonth(),
        isSparse: totalCount > 0 && totalCount <= YEAR_MONTH_SPARSE_TOTAL_LIMIT
      };
    });
  }
  return yearMonthRepresentativeBuckets.value.map((bucket, monthIndex) => {
    const totalCount = bucket.totalCount;
    const visible = takeRepresentativeNotes(bucket.rankedNotes, getYearSummaryBucketKey(currentYear.value, monthIndex), yearMonthVisibleLimit.value);

    return {
      monthIndex,
      monthLabel: monthLabels[monthIndex] || `${monthIndex + 1}月`,
      memoKey: getYearMonthMemoKey(currentYear.value, monthIndex),
      totalCount,
      visibleNotes: visible,
      hiddenCount: Math.max(0, totalCount - visible.length),
      lingnetSeconds: getLingnetSecondsForYearMonth(currentYear.value, monthIndex),
      isCurrentMonth: currentYear.value === now.getFullYear() && monthIndex === now.getMonth(),
      isSparse: totalCount > 0 && totalCount <= YEAR_MONTH_SPARSE_TOTAL_LIMIT
    };
  });
});

const yearVisibleNoteCount = computed(() => yearMonthSummaries.value.reduce((sum, month) => sum + month.totalCount, 0));
const yearDisplayedNoteCount = computed(() => yearMonthSummaries.value.reduce((sum, month) => sum + month.visibleNotes.length, 0));

type VolumeMonthSummary = {
  hiddenCount: number;
  monthIndex: number;
  monthLabel: string;
  visibleNotes: NoteNode[];
};

type VolumeYearSummary = {
  year: number;
  yearLabel: string;
  periodLabel: string;
  titleKey: string;
  title: string;
  months: VolumeMonthSummary[];
  isCurrentYear: boolean;
};

type CalendarYearSegment = {
  volumeId: string;
  year: number;
  index: number;
  count: number;
  startTs: number;
  endTs: number;
};

const volumeYearSegmentMap = computed(() => {
  const map = new Map<string, CalendarYearSegment>();
  const yearSegments = new Map<number, Omit<CalendarYearSegment, 'index' | 'count'>[]>();
  for (const volume of calendarVolumeRanges.value) {
    const start = new Date(volume.startTs);
    const end = new Date(volume.endTs - 1);
    for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
      const yearStartTs = new Date(year, 0, 1).getTime();
      const yearEndTs = new Date(year + 1, 0, 1).getTime();
      const startTs = Math.max(volume.startTs, yearStartTs);
      const endTs = Math.min(volume.endTs, yearEndTs);
      if (startTs >= endTs) continue;
      const segments = yearSegments.get(year) || [];
      segments.push({ volumeId: volume.id, year, startTs, endTs });
      yearSegments.set(year, segments);
    }
  }

  for (const segments of yearSegments.values()) {
    segments.sort((a, b) => a.startTs - b.startTs);
    segments.forEach((segment, index) => {
      map.set(`${segment.volumeId}:${segment.year}`, {
        ...segment,
        index,
        count: segments.length,
      });
    });
  }
  return map;
});

const getYearSegment = (volumeId: string, year: number) => (
  volumeYearSegmentMap.value.get(`${volumeId}:${year}`)
);

const getYearSegmentSuffix = (segment?: CalendarYearSegment) => {
  if (!segment || segment.count <= 1) return '';
  if (segment.count === 2) return segment.index === 0 ? '上' : '下';
  return String(segment.index + 1);
};

const getYearSegmentLabel = (volumeId: string, year: number) => {
  const suffix = getYearSegmentSuffix(getYearSegment(volumeId, year));
  return suffix ? `${year}${suffix}` : `${year}年`;
};

const getYearSegmentPeriodLabel = (volumeId: string, year: number) => {
  const segment = getYearSegment(volumeId, year);
  if (!segment || segment.count <= 1) return `${year}年`;
  return `${getYearSegmentLabel(volumeId, year)}（${formatDateShort(segment.startTs)} - ${formatDateShort(segment.endTs - 1)}）`;
};

const getYearSegmentTitle = (volumeId: string, year: number) => {
  const title = getYearTitle(String(year));
  const segment = getYearSegment(volumeId, year);
  if (!title || !segment || segment.count <= 1) return title;

  const parts = title.split(/\s*[\/／]\s*/).map(part => part.trim()).filter(Boolean);
  if (parts.length < segment.count) {
    return segment.index > 0 ? getVolumeTopicTitle(volumeId) || title : title;
  }
  return parts[Math.min(segment.index, parts.length - 1)] || title;
};

const volumeYears = computed(() => {
  const start = dateFromTuple(currentVolume.value.start);
  const end = new Date(volumeEndTs.value - 1);
  const years: number[] = [];
  for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
    years.push(year);
  }
  return years;
});

const volumeYearMonthRepresentativeBuckets = computed(() => {
  const start = volumeStartTs.value;
  const end = volumeEndTs.value;
  const bucketsByYear = new Map<number, RepresentativeBucket[]>();

  for (const note of visibleNotes.value) {
    const ts = getNoteTime(note);
    if (!ts || ts < start || ts >= end) continue;
    const date = new Date(ts);
    const year = date.getFullYear();
    const monthIndex = date.getMonth();
    let buckets = bucketsByYear.get(year);
    if (!buckets) {
      buckets = Array.from({ length: 12 }, () => createRepresentativeBucket());
      bucketsByYear.set(year, buckets);
    }
    const bucket = buckets[monthIndex];
    if (bucket) addRepresentativeNote(bucket, note);
  }

  return bucketsByYear;
});

const buildVolumeMonthSummaries = (monthBuckets: RepresentativeBucket[], year: number) => (
  monthBuckets.flatMap((bucket, monthIndex) => {
    if (bucket.totalCount === 0) return [];

    const source = bucket.rankedNotes;
    const visibleNotes = takeRepresentativeNotes(source, getVolumeSummaryBucketKey(currentVolume.value.id, year, monthIndex), volumeMonthVisibleLimit.value);

    if (visibleNotes.length === 0) return [];
    return [{
      monthIndex,
      monthLabel: `${pad2(monthIndex + 1)}月`,
      hiddenCount: Math.max(0, bucket.totalCount - visibleNotes.length),
      visibleNotes
    }];
  })
);

const volumeYearSummaries = computed<VolumeYearSummary[]>(() => {
  const now = new Date();
  const hasSummary = calendarScale.value === 'volume'
    && Object.keys(calendarSummaryBuckets.value).some(key => key.startsWith(`volume:${currentVolume.value.id}:`));
  return volumeYears.value.map(year => {
    const monthBuckets = hasSummary
      ? null
      : volumeYearMonthRepresentativeBuckets.value.get(year)
        || Array.from({ length: 12 }, () => createRepresentativeBucket());
    return {
      year,
      yearLabel: getYearSegmentLabel(currentVolume.value.id, year),
      periodLabel: getYearSegmentPeriodLabel(currentVolume.value.id, year),
      titleKey: String(year),
      title: getYearSegmentTitle(currentVolume.value.id, year),
      months: hasSummary
        ? Array.from({ length: 12 }, (_, monthIndex) => {
          const summaryBucket = getCalendarSummaryBucket(getVolumeSummaryBucketKey(currentVolume.value.id, year, monthIndex));
          if (!summaryBucket?.total_nodes) return null;
          const visibleNotes = summaryBucket.nodes.slice().sort(compareNoteTimeAsc);
          if (visibleNotes.length === 0) return null;
          return {
            monthIndex,
            monthLabel: `${pad2(monthIndex + 1)}月`,
            hiddenCount: Math.max(0, summaryBucket.total_nodes - visibleNotes.length),
            visibleNotes,
          };
        }).filter((month): month is VolumeMonthSummary => Boolean(month))
        : buildVolumeMonthSummaries(monthBuckets || [], year),
      isCurrentYear: year === now.getFullYear()
    };
  });
});

type EraYearSummary = {
  year: number;
  yearLabel: string;
  periodLabel: string;
  title: string;
  visibleNotes: NoteNode[];
  hiddenCount: number;
};

type EraVolumeSummary = {
  id: string;
  label: string;
  years: EraYearSummary[];
};

const findVolumeDefinitionByTime = (ts: number) => (
  calendarVolumeRanges.value.find(item => ts >= item.startTs && ts < item.endTs)
);

const eraVolumeYearRepresentativeBuckets = computed(() => {
  const bucketsByVolumeYear = new Map<string, Map<number, RepresentativeBucket>>();

  for (const note of visibleNotes.value) {
    const ts = getNoteTime(note);
    if (!ts || ts < eraStartTs.value || ts >= eraEndTs.value) continue;
    const volume = findVolumeDefinitionByTime(ts);
    if (!volume) continue;

    const year = new Date(ts).getFullYear();
    let yearMap = bucketsByVolumeYear.get(volume.id);
    if (!yearMap) {
      yearMap = new Map<number, RepresentativeBucket>();
      bucketsByVolumeYear.set(volume.id, yearMap);
    }
    let bucket = yearMap.get(year);
    if (!bucket) {
      bucket = createRepresentativeBucket();
      yearMap.set(year, bucket);
    }
    addRepresentativeNote(bucket, note);
  }

  return bucketsByVolumeYear;
});

const eraVolumeSummaries = computed<EraVolumeSummary[]>(() => {
  const hasSummary = calendarScale.value === 'era'
    && Object.keys(calendarSummaryBuckets.value).some(key => key.startsWith('era:'));
  return calendarVolumeRanges.value.flatMap(volume => {
    const start = new Date(volume.startTs);
    const end = new Date(volume.endTs - 1);
    const yearMap = hasSummary
      ? new Map<number, RepresentativeBucket>()
      : eraVolumeYearRepresentativeBuckets.value.get(volume.id) || new Map<number, RepresentativeBucket>();
    const years: EraYearSummary[] = [];

    for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
      const title = getYearTitle(String(year));
      const bucket = yearMap.get(year);
      const summaryBucket = hasSummary ? getCalendarSummaryBucket(getEraSummaryBucketKey(volume.id, year)) : undefined;
      const totalCount = summaryBucket?.total_nodes ?? bucket?.totalCount ?? 0;
      if (!title && !totalCount) continue;

      const source = bucket?.rankedNotes || [];
      const candidateCount = totalCount;
      const visibleYearNotes = summaryBucket
        ? summaryBucket.nodes.slice().sort(compareNoteTimeAsc)
        : takeRepresentativeNotes(source, getEraSummaryBucketKey(volume.id, year), eraYearVisibleLimit.value);

      years.push({
        year,
        yearLabel: getYearSegmentLabel(volume.id, year),
        periodLabel: getYearSegmentPeriodLabel(volume.id, year),
        title: getYearSegmentTitle(volume.id, year),
        visibleNotes: visibleYearNotes,
        hiddenCount: Math.max(0, candidateCount - visibleYearNotes.length)
      });
    }

    return years.length > 0 ? [{ id: volume.id, label: volume.label, years }] : [];
  });
});

const formatYearEventDay = (note: NoteNode) => pad2(new Date(getNoteTime(note)).getDate());
const getYearEventDateKey = (note: NoteNode) => {
  const date = new Date(getNoteTime(note));
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
};

const shouldShowYearEventDay = (notes: NoteNode[], index: number) => {
  if (index <= 0) return true;
  const note = notes[index];
  const previous = notes[index - 1];
  if (!note || !previous) return true;
  return getYearEventDateKey(note) !== getYearEventDateKey(previous);
};

const formatYearEventTitle = (note: NoteNode) => {
  const title = (note.title || '').trim();
  if (!title) return '无标题';
  return title.replace(/^w\d{6}\s*[:：]\s*/i, '').trim() || title;
};

const getYearEventTitle = (note: NoteNode) => (
  `${note.title?.trim() || '无标题'}\n权重：${note.weight || 0}`
);

const getYearEventStyle = (note: NoteNode) => {
  const style = getNoteRenderMeta(note).displayStyle;
  const weight = Math.max(0, Number(note.weight || 0));
  return {
    color: style.color,
    fontWeight: style.fontWeight,
    textDecoration: style.textDecoration,
    borderColor: style.borderColor,
    ...(style.borderStyle === 'none' ? { borderStyle: 'none' } : {}),
    borderLeftColor: style.borderColor,
    borderLeftWidth: `${Math.min(5, 2 + weight)}px`,
    backgroundColor: style.backgroundColor,
    backgroundImage: style.backgroundImage,
    opacity: style.opacity,
  } as any;
};

const getYearEventProgressStyle = (note: NoteNode) => {
  const meta = getNoteRenderMeta(note);
  const percent = meta.progressPercent ?? 0;
  const style = meta.displayStyle;
  return {
    width: `${percent}%`,
    backgroundColor: style.borderColor
  };
};

const getNoteStyle = (note: NoteNode, date: string) => {
  const meta = getNoteRenderMeta(note);
  const style = getMonthNoteVisualStyle(note, date);
  const placement = getCompactPlacement(note, date);

    return {
      marginBottom: '2px',
      padding: '0 4px',
      borderRadius: '3px',
      borderColor: style.borderColor,
      borderWidth: style.borderWidth,
      borderStyle: style.borderStyle,
      backgroundColor: style.backgroundColor,
      backgroundImage: style.backgroundImage,
      opacity: style.opacity,
      cursor: 'pointer',
      overflow: 'hidden',
    height: `${meta.height}px`,
    display: 'flex',
    alignItems: 'center',
    ...(placement ? { position: 'absolute', left: `${placement.x}px`, top: `${placement.y}px`,
      width: `${placement.width}px`, marginBottom: 0 } : {})
  } as any;
};

const getNoteTitleStyle = (note: NoteNode) => {
  const meta = getNoteRenderMeta(note);
  const style = meta.displayStyle;

  return {
    color: style.color,
    fontWeight: style.fontWeight,
    textDecoration: style.textDecoration,
    fontSize: `${meta.fontSize}px`,
    width: '100%',
    display: 'flex',
    alignItems: 'center',
    gap: '4px',
    minWidth: 0
  } as any;
};

const getNoteTitleTextStyle = (note: NoteNode, singleLine: boolean = false, inheritColor: boolean = false) => {
  const meta = getNoteRenderMeta(note);
  const style = meta.displayStyle;

  return {
    ...(inheritColor ? {} : { color: style.color }),
    fontWeight: style.fontWeight,
    textDecoration: style.textDecoration,
    fontSize: `${meta.fontSize}px`,
    lineHeight: 1.25,
    minWidth: 0,
    flex: 1,
    ...(singleLine ? {
      display: 'block',
      whiteSpace: 'nowrap',
      overflow: 'hidden',
      textOverflow: 'clip',
      wordBreak: 'normal'
    } : {
      // 直接裁切保留的行，避免 line-clamp 用省略号占用标题空间。
      display: 'block',
      maxHeight: `${meta.maxLines * 1.25}em`,
      overflow: 'hidden',
      wordBreak: 'break-all'
    })
  } as any;
};

const useSplitNoteTitle = (note: NoteNode) => {
  const ratio = getNoteRenderMeta(note).displayStyle.partialFillRatio;
  return typeof ratio === 'number' && ratio > 0 && ratio < 1;
};

const getNoteSplitLayerStyle = (note: NoteNode, mode: 'fill' | 'empty', date: string) => {
  const style = getMonthNoteVisualStyle(note, date);
  const ratio = style.partialFillRatio ?? 0;
  return {
    color: mode === 'fill' ? style.fillTextColor : style.emptyTextColor,
    clipPath: mode === 'fill'
      ? `inset(0 ${(100 - ratio * 100).toFixed(2)}% 0 0)`
      : `inset(0 0 0 ${(ratio * 100).toFixed(2)}%)`
  } as any;
};

const toApiSeconds = (value: number) => value / 1000;

const getYearSummaryBucketKey = (year: number, monthIndex: number) => `year:${year}:${pad2(monthIndex + 1)}`;
const getVolumeSummaryBucketKey = (volumeId: string, year: number, monthIndex: number) => (
  `volume:${volumeId}:${year}:${pad2(monthIndex + 1)}`
);
const getEraSummaryBucketKey = (volumeId: string, year: number) => `era:${volumeId}:${year}`;

const getCalendarSummaryBucket = (key: string): CalendarSummaryBucketState | undefined => (
  calendarSummaryBuckets.value[key]
);

const hasCalendarSummaryBucket = (key: string) => (
  Object.prototype.hasOwnProperty.call(calendarSummaryBuckets.value, key)
);

const applyCalendarSummaryBuckets = (key: string, buckets: NoteCalendarSummaryBucketResponse[]) => {
  const next: Record<string, CalendarSummaryBucketState> = {};
  for (const bucket of buckets) {
    next[bucket.key] = {
      total_nodes: Number(bucket.total_nodes || 0),
      nodes: bucket.nodes || [],
    };
  }
  calendarSummaryKey.value = key;
  calendarSummaryBuckets.value = next;
};

const clearCalendarSummary = () => {
  calendarSummaryKey.value = '';
  calendarSummaryBuckets.value = {};
};

const buildCalendarProgram = () => {
  const base = createFixedRangeProgram(periodStartTs.value, periodEndTs.value - 1, 'start_at');
  const [range] = base.rules;
  const dataProgram = appliedDataProgram.value;
  const fixedRules = (props.dataFilterRules || []).map(rule => normalizeNoteProgramRule(rule));
  const enabledRules = getEnabledNoteProgramRules(dataProgram);
  const [first, ...rest] = enabledRules;
  const startsWithAll = first?.action === 'include' && isIncludeAllMatcher(first.matcher);
  // A leading "all" means the current period. For general programs, clamp
  // again after includes so an added match cannot escape the calendar period.
  const rules: NoteProgramRule[] = dataSummaryRules.value !== null
    ? [range, ...dataSummaryRules.value]
    : [
        ...(dataProgram.default || startsWithAll ? [range] : []),
        ...(startsWithAll ? rest : enabledRules),
        { ...range, action: 'filter' },
      ];
  return {
    ...base,
    rules: [
      ...rules,
      ...(calendarScale.value !== 'month' ? [{ action: 'filter' as const, matcher: { kind: 'field' as const, field: 'weight', op: 'gte', value: CALENDAR_SUMMARY_MIN_WEIGHT } }] : []),
      ...fixedRules
    ]
  };
};
const getCalendarQueryLimit = () => {
  if (calendarScale.value === 'era') return CALENDAR_ERA_QUERY_LIMIT;
  if (calendarScale.value === 'volume') return CALENDAR_VOLUME_QUERY_LIMIT;
  return CALENDAR_QUERY_LIMIT_DEFAULT;
};

const buildCalendarQueryRequest = () => buildScanNoteProgramRequest(buildCalendarProgram(), {
  limit: getCalendarQueryLimit(),
  include_edges: false,
  order_by: 'start_at',
  order_desc: false
});

const canUseCalendarSummaryQuery = () => (
  calendarScale.value !== 'month'
  && dataSummaryRules.value !== null
  && getSummaryPushdownRules({
    default: true,
    rules: (props.dataFilterRules || []).map(rule => normalizeNoteProgramRule(rule)),
  }) !== null
  && getSummaryPushdownRules(fixedViewProgram.value) !== null
  && getSummaryPushdownRules(viewProgram.value) !== null
);

const buildCalendarSummaryRequest = (query: NoteProgramRequest): NoteCalendarSummaryRequest | null => {
  if (!canUseCalendarSummaryQuery()) return null;
  const fixedPushdownRules = getSummaryPushdownRules(fixedViewProgram.value) || [];
  const viewPushdownRules = getSummaryPushdownRules(viewProgram.value) || [];
  const summaryQuery: NoteProgramRequest = {
    ...query,
    program: {
      ...query.program,
      select: {
        ...query.program.select,
        rules: [
          ...query.program.select.rules,
          ...fixedPushdownRules,
          ...viewPushdownRules,
        ],
      },
    },
  };
  const limit = activeMonthVisibleLimit.value;
  const summaryOptions = { query: summaryQuery, min_weight: CALENDAR_SUMMARY_MIN_WEIGHT, include_flat_nodes: false, compact: true };
  if (calendarScale.value === 'year') {
    return {
      ...summaryOptions,
      buckets: Array.from({ length: 12 }, (_, monthIndex) => {
        const start = new Date(currentYear.value, monthIndex, 1).getTime();
        const end = new Date(currentYear.value, monthIndex + 1, 1).getTime() - 1;
        return {
          key: getYearSummaryBucketKey(currentYear.value, monthIndex),
          start_at: toApiSeconds(start),
          end_at: toApiSeconds(end),
          mode: 'year',
          limit,
        };
      }),
    };
  }
  if (calendarScale.value === 'volume') {
    return {
      ...summaryOptions,
      buckets: volumeYears.value.flatMap(year => (
        Array.from({ length: 12 }, (_, monthIndex) => {
          const monthStart = new Date(year, monthIndex, 1).getTime();
          const monthEnd = new Date(year, monthIndex + 1, 1).getTime() - 1;
          const start = Math.max(monthStart, volumeStartTs.value);
          const end = Math.min(monthEnd, volumeEndTs.value - 1);
          if (start > end) return null;
          return {
            key: getVolumeSummaryBucketKey(currentVolume.value.id, year, monthIndex),
            start_at: toApiSeconds(start),
            end_at: toApiSeconds(end),
            mode: 'volume' as const,
            limit,
          };
        }).filter((bucket): bucket is NonNullable<typeof bucket> => Boolean(bucket))
      )),
    };
  }
  return {
    ...summaryOptions,
    buckets: calendarVolumeRanges.value.flatMap(volume => {
      const start = new Date(volume.startTs);
      const end = new Date(volume.endTs - 1);
      const buckets = [];
      for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
        const yearStart = new Date(year, 0, 1).getTime();
        const yearEnd = new Date(year + 1, 0, 1).getTime() - 1;
        const bucketStart = Math.max(yearStart, volume.startTs);
        const bucketEnd = Math.min(yearEnd, volume.endTs - 1);
        if (bucketStart > bucketEnd) continue;
        buckets.push({
          key: getEraSummaryBucketKey(volume.id, year),
          start_at: toApiSeconds(bucketStart),
          end_at: toApiSeconds(bucketEnd),
          mode: 'era' as const,
          limit,
        });
      }
      return buckets;
    }),
  };
};

const loadingMoreBuckets = ref(new Set<string>());
const fallbackBucketPages = ref<Record<string, number>>({});
const bucketVisibleLimit = (key: string, pageSize: number) => pageSize * (fallbackBucketPages.value[key] ?? 1);

/** 只请求当前分组未展示的下一批；已有节点保持不变，展开结果一起进入缓存。 */
const loadMoreCalendarBucket = async (bucketKey: string) => {
  if (loadingMoreBuckets.value.has(bucketKey)) return;
  const request = buildCalendarSummaryRequest(buildCalendarQueryRequest());
  const bucket = request?.buckets.find(item => item.key === bucketKey);
  const current = getCalendarSummaryBucket(bucketKey);
  if (!request) {
    fallbackBucketPages.value[bucketKey] = (fallbackBucketPages.value[bucketKey] ?? 1) + 1;
    return;
  }
  if (!bucket || !current || current.nodes.length >= current.total_nodes) return;
  const target = Math.min(current.total_nodes, (Math.floor(current.nodes.length / bucket.limit) + 1) * bucket.limit);
  const key = calendarSummaryKey.value;
  if (key !== getCalendarSummaryCacheKey(request)) return;
  const revision = calendarCacheRevision;
  loadingMoreBuckets.value.add(bucketKey);
  try {
    const response = await fetchNoteCalendarSummary({ ...request, buckets: [{ ...bucket,
      limit: target - current.nodes.length,
      exclude_ids: current.nodes.map(note => note.id),
    }] });
    if (revision !== calendarCacheRevision || calendarSummaryKey.value !== key) return;
    const extra = response.buckets[0];
    if (!extra) return;
    const nodes = new Map(current.nodes.map(note => [String(note.id), note]));
    for (const note of extra.nodes) nodes.set(String(note.id), note);
    calendarSummaryBuckets.value[bucketKey] = { total_nodes: extra.total_nodes, nodes: [...nodes.values()] };
    const buckets = Object.entries(calendarSummaryBuckets.value).map(([key, bucket]) => ({key, ...bucket}));
    rememberCalendarSummary(key, request, { buckets, nodes: [], total_nodes: buckets.reduce((sum,b) => sum+b.total_nodes,0) });
  } catch (error) {
    console.error('加载更多日历节点失败', error);
    ElMessage.error('加载失败，请重试');
  } finally { loadingMoreBuckets.value.delete(bucketKey); }
};

const getCalendarQueryCacheKey = (request: NoteProgramRequest) => JSON.stringify({
  scale: calendarScale.value,
  request,
});

const getCalendarSummaryCacheKey = (request: NoteCalendarSummaryRequest) => JSON.stringify({
  scale: calendarScale.value,
  request,
});

const rememberCalendarQuery = (key: string, request: NoteProgramRequest, response: NoteProgramResponse) => {
  calendarQueryCache.set(key, { request, response, cachedAt: Date.now() });
};
const rememberCalendarSummary = (key: string, request: NoteCalendarSummaryRequest, response: CalendarSummaryCacheEntry['response']) => {
  calendarSummaryCache.set(key, { request, response, cachedAt: Date.now() });
};

const clearCalendarQueryCache = () => {
  ++calendarCacheRevision;
  ++latestCalendarLoad;
  calendarSummaryInFlight.clear();
  calendarQueryCache.clear();
  calendarSummaryCache.clear();
  calendarBackgroundRefreshKeys.clear();
};

const queueCalendarBackgroundRefresh = (key: string) => {
  if (!isActive.value) {
    inactiveCalendarRefreshPending = true;
    return;
  }
  if (calendarBackgroundRefreshKeys.has(key)) return;
  calendarBackgroundRefreshKeys.add(key);
  void nextTick(async () => {
    try {
      const current = buildCalendarQueryRequest();
      const summary = buildCalendarSummaryRequest(current);
      if ((summary ? getCalendarSummaryCacheKey(summary) : getCalendarQueryCacheKey(current)) !== key) return;
      await refreshData({ silent: true, skipCache: true, background: true });
    } finally {
      calendarBackgroundRefreshKeys.delete(key);
    }
  });
};

const refreshData = async (options: CalendarRefreshOptions = {}) => {
  const token = ++latestCalendarLoad;
  const revision = calendarCacheRevision;
  const perfStartedAt = calendarPerfEnabled ? performance.now() : 0;
  const request = buildCalendarQueryRequest();
  const summaryRequest = buildCalendarSummaryRequest(request);
  const cacheKey = summaryRequest ? getCalendarSummaryCacheKey(summaryRequest) : getCalendarQueryCacheKey(request);
  let usedCache = false;
  try {
    if (summaryRequest) {
      const cached = options.skipCache ? undefined : calendarSummaryCache.get(cacheKey);
      if (cached) {
        applyCalendarSummaryBuckets(cacheKey, cached.response.buckets);
        usedCache = true;
        const hasMorePages = cached.response.buckets.some(bucket => bucket.nodes.length > activeMonthVisibleLimit.value);
        if (!hasMorePages && Date.now() - cached.cachedAt > CALENDAR_QUERY_CACHE_TTL_MS) {
          queueCalendarBackgroundRefresh(cacheKey);
        }
        return;
      }
      if (!options.background) loading.value = true;
      let pending = calendarSummaryInFlight.get(cacheKey);
      if (!pending) {
        pending = fetchNoteCalendarSummary(summaryRequest);
        calendarSummaryInFlight.set(cacheKey, pending);
      }
      let response: CalendarSummaryCacheEntry['response'];
      try { response = await pending; }
      finally { if (calendarSummaryInFlight.get(cacheKey) === pending) calendarSummaryInFlight.delete(cacheKey); }
      if (revision !== calendarCacheRevision) return;
      if (options.background && calendarSummaryKey.value === cacheKey && summaryRequest.buckets.some(bucket => (
        loadingMoreBuckets.value.has(bucket.key) || (getCalendarSummaryBucket(bucket.key)?.nodes.length ?? 0) > bucket.limit
      ))) return;
      rememberCalendarSummary(cacheKey, summaryRequest, response);
      if (token !== latestCalendarLoad) return;
      applyCalendarSummaryBuckets(cacheKey, response.buckets);
    } else {
      const cached = options.skipCache ? undefined : calendarQueryCache.get(cacheKey);
      if (cached) {
        noteStore.applyQueryResponseToTab(props.tabId, cached.request, cached.response);
        clearCalendarSummary(); usedCache = true;
        if (Date.now() - cached.cachedAt > CALENDAR_QUERY_CACHE_TTL_MS) queueCalendarBackgroundRefresh(cacheKey);
        return;
      }
      if (!options.background) loading.value = true;
      const result = await noteStore.queryNoteProgramForTab(props.tabId, request);
      if (result?.data) {
        rememberCalendarQuery(cacheKey, request, result.data);
        if (token === latestCalendarLoad) clearCalendarSummary();
      }
    }
    if (!options.silent && token === latestCalendarLoad) ElMessage.success('已刷新');
  } catch (error) {
    if (token === latestCalendarLoad && !options.background) ElMessage.error('日历加载失败，请稍后重试');
    console.warn('Calendar query failed', error);
  } finally {
    if (token === latestCalendarLoad) loading.value = false;
    logCalendarPerf(usedCache ? 'refreshData(cache-hit)' : 'refreshData(query-program)', perfStartedAt);
  }
};

watch(cacheOwner, owner => {
  ++latestCalendarLoad;
  ++calendarCacheRevision;
  calendarSummaryInFlight.clear();
  calendarQueryCache = createCalendarDataCache<CalendarQueryCacheEntry>(`notes.calendar.data.v5:${owner}`);
  calendarSummaryCache = createCalendarDataCache<CalendarSummaryCacheEntry>(`notes.calendar.summary.v6:${owner}`);
  fallbackBucketPages.value = {};
  appliedDataProgram.value = normalizeNoteProgramChannel(session.value?.viewState.dataProgram ?? createIncludeAllProgram());
  dataProgramDraft.value = cloneNoteProgramChannel(appliedDataProgram.value);
  clearCalendarSummary();
  scheduleCalendarRefresh();
});
watch(activeMonthVisibleLimit, () => { if (calendarScale.value !== 'month') scheduleCalendarRefresh(); });

const applyDataProgram = () => {
  appliedDataProgram.value = normalizeNoteProgramChannel(dataProgramDraft.value);
  noteStore.updateTabViewState(props.tabId, { dataProgram: appliedDataProgram.value });
  void refreshData({ skipCache: true, silent: true });
};

const resetDataProgram = () => {
  dataProgramDraft.value = createIncludeAllProgram();
  applyDataProgram();
};

const resetViewProgram = () => {
  viewProgram.value = createIncludeAllProgram();
};

const handleNoteUpdate = () => {
  clearCalendarQueryCache();
  clearCalendarRenderCaches();
  if (calendarScale.value !== 'month') scheduleCalendarRefresh();
};

const handleNoteDelete = (noteId: string) => {
  clearCalendarQueryCache();
  clearCalendarRenderCaches();
  if (currentNoteId.value === noteId) currentNoteId.value = '';
};

const handleNoteCreate = (note: NoteNode) => {
  clearCalendarQueryCache();
  clearCalendarRenderCaches();
  noteStore.addNoteToTab(props.tabId, note.id);
  currentNoteId.value = noteKey(note.id);
};

const detailsTool = useNoteDetailsSource(props.tabId, {
  noteId: currentNoteId, update: handleNoteUpdate, remove: handleNoteDelete, create: handleNoteCreate,
});

onMounted(() => {
  logCalendarPerfSinceStart('mounted');
  void measureCalendarPerf('nextTick after mounted', () => nextTick());
  ensureNoteTypePaletteLoaded()
    .then(() => {
      clearCalendarRenderCaches();
    })
    .catch(error => {
      console.warn('Failed to load note category palette:', error);
    });
  if (calendarScale.value !== 'month') {
    void loadYearMonthMemos();
  }
  if (showLingnetWorkload.value) {
    if (isActive.value) {
      scheduleLingnetWorkloadRefresh();
    } else {
      inactiveCalendarRefreshPending = true;
    }
  }
  if (isActive.value) {
    refreshData({ silent: true });
  } else {
    inactiveCalendarRefreshPending = true;
  }
  window.addEventListener('click', closeContextMenus);
  window.addEventListener('keydown', handleCalendarMenuKeydown);
  window.addEventListener('scroll', closeContextMenus, true);
});

onBeforeUnmount(() => {
  calendarResizeObserver?.disconnect();
  if (scheduledCalendarRefreshTimer !== null) {
    clearTimeout(scheduledCalendarRefreshTimer);
    scheduledCalendarRefreshTimer = null;
  }
  if (scheduledLingnetWorkloadRefreshTimer !== null) {
    clearTimeout(scheduledLingnetWorkloadRefreshTimer);
    scheduledLingnetWorkloadRefreshTimer = null;
  }
  window.removeEventListener('click', closeContextMenus);
  window.removeEventListener('keydown', handleCalendarMenuKeydown);
  window.removeEventListener('scroll', closeContextMenus, true);
});

watch(currentMonth, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    currentMonth: value.toISOString()
  });
});

watch(calendarScale, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    calendarScale: value
  });
  if (value !== 'month') {
    void loadYearMonthMemos();
  }
});

watch([calendarScale, periodStartTs, periodEndTs], () => {
  scheduleCalendarRefresh();
});

watch(yearMonthVisibleLimit, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    yearMonthVisibleLimit: value
  });
});

watch(volumeMonthVisibleLimit, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    volumeMonthVisibleLimit: value
  });
});

watch(eraYearVisibleLimit, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    eraYearVisibleLimit: value
  });
});

watch(viewProgram, (value) => {
  noteStore.updateTabViewState(props.tabId, {
    viewProgram: normalizeNoteProgramChannel(value)
  });
  if (calendarScale.value !== 'month') scheduleCalendarRefresh();
}, { deep: true });

watch(() => userStore.isAuthenticated, (isAuthenticated) => {
  if (!showLingnetWorkload.value) return;
  if (!isActive.value) {
    inactiveCalendarRefreshPending = true;
    return;
  }
  if (isAuthenticated) {
    scheduleLingnetWorkloadRefresh();
  } else {
    if (scheduledLingnetWorkloadRefreshTimer !== null) {
      clearTimeout(scheduledLingnetWorkloadRefreshTimer);
      scheduledLingnetWorkloadRefreshTimer = null;
    }
    latestLingnetWorkloadRequestId += 1;
    lingnetHistoricalSecondsByDay.value = {};
    lingnetWorkloadError.value = '';
  }
});

watch(isActive, (active) => {
  if (!active) {
    if (scheduledLingnetWorkloadRefreshTimer !== null) {
      clearTimeout(scheduledLingnetWorkloadRefreshTimer);
      scheduledLingnetWorkloadRefreshTimer = null;
    }
    return;
  }
  if (inactiveCalendarRefreshPending) {
    inactiveCalendarRefreshPending = false;
    void refreshData({ silent: true });
  } else if (noteStore.getTabNotes(props.tabId).length === 0) {
    void refreshData({ silent: true });
  }
  if (showLingnetWorkload.value) {
    scheduleLingnetWorkloadRefresh();
  }
});

</script>

<style scoped>
.is-workbench.calendar-notes-layout { padding: 4px; }
.is-workbench .backend-filter-panel { padding: 0 0 4px; border: 0; border-radius: 0; background: transparent; }
.is-workbench .filter-section { margin-bottom: 0; }
.is-workbench .backend-filter-toolbar { gap: 8px; justify-content: flex-start; }
.is-workbench .backend-filter-controls { gap: 6px; }
.is-workbench .backend-filter-tags { gap: 4px; }
.is-workbench .backend-filter-controls :deep(.el-date-editor) { width: 140px; }
.workbench-filter { margin-bottom: 0; display: grid; gap: 8px; min-width: 0; }
.workbench-filter > :deep(.program-bar + .program-bar) { border-top: 1px solid var(--el-border-color-lighter); padding-top: 10px; }
.workbench-filter :deep(.program-bar) { padding: 4px 0; border: 0; border-radius: 0; background: transparent; }
.workbench-filter :deep(.add-row) { flex-wrap: wrap; }

.calendar-notes-layout {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background-color: #fff;
  padding: 20px;
  box-sizing: border-box;
  overflow-x: hidden;
  overflow-y: auto;
}

.filter-section {
  margin-bottom: 12px;
}

.front-filter-section {
  margin-bottom: 16px;
}

.note-program-bar-placeholder {
  min-height: 112px;
  border: 1px solid #ebeef5;
  border-radius: 10px;
  background:
    linear-gradient(90deg, rgba(226, 232, 240, 0.52) 25%, rgba(241, 245, 249, 0.9) 37%, rgba(226, 232, 240, 0.52) 63%),
    linear-gradient(180deg, #fcfdff 0%, #f7f9fc 100%);
  background-size: 200% 100%, 100% 100%;
  animation: note-program-bar-placeholder-shimmer 1.1s linear infinite;
}

@keyframes note-program-bar-placeholder-shimmer {
  0% {
    background-position: 100% 0, 0 0;
  }
  100% {
    background-position: -100% 0, 0 0;
  }
}

.calendar-workspace {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.calendar-workspace--month .calendar-main-view {
  width: 100%;
}

.backend-filter-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
  border: 1px solid #ebeef5;
  border-radius: 10px;
  background: linear-gradient(180deg, #fcfdff 0%, #f7f9fc 100%);
}

.backend-filter-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.backend-filter-title {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
}

.backend-filter-help {
  font-size: 11px;
  color: #909399;
  line-height: 1.5;
}

.backend-filter-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.backend-filter-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.period-nav-buttons {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.period-nav-buttons :deep(.el-button + .el-button) {
  margin-left: 0;
}

.backend-filter-tags {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.period-limit-control {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #606266;
  font-size: 13px;
  white-space: nowrap;
}

.period-limit-value,.period-limit-input{font:inherit;font-variant-numeric:tabular-nums;color:inherit}
.period-limit-value{padding:0;border:0;background:transparent;cursor:text}
.period-limit-input{box-sizing:content-box;min-width:1ch;padding:1px 2px;border:1px solid var(--el-color-primary);border-radius:3px;outline:none}

.volume-picker {
  width: 280px;
}

.calendar-container {
  height: auto;
  /* 宽度交给工作台分栏；表头与日期共享七个等宽列。 */
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  grid-template-rows: auto minmax(0, 1fr);
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  overflow: visible;
  min-height: 0;
}


.year-container,
.volume-container,
.era-container {
  height: auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  overflow: visible;
  background: #fff;
}

.era-volume-table {
  flex: none;
  min-height: 0;
  overflow: visible;
  display: block;
}

.era-volume-row {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  min-height: 78px;
  border-bottom: 1px solid #ebeef5;
}

.era-volume-row:last-child {
  border-bottom: none;
}

.era-volume-label {
  border-right: 1px solid #dcdfe6;
  background: #f8fafc;
  padding: 9px 10px;
  min-width: 0;
}

.era-volume-name-button {
  appearance: none;
  border: none;
  background: transparent;
  color: #303133;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.35;
}

.era-volume-name-segment {
  display: block;
}

.era-volume-name-button:hover {
  color: #409eff;
}

.era-year-list {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 8px 10px;
}

.era-year-item {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 5px;
  align-items: center;
  min-width: 0;
}

.era-year-button {
  appearance: none;
  border: none;
  background: transparent;
  color: #303133;
  height: 24px;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  line-height: 1.3;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
}

.era-year-button:hover {
  color: #409eff;
}

.era-year-content {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}

.era-year-title {
  flex: none;
  max-width: 160px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  color: #303133;
  font-size: 13px;
  font-weight: 700;
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.era-event {
  max-width: min(300px, 100%);
  padding-left: 6px;
}

.volume-year-table {
  flex: none;
  min-height: 0;
  overflow: visible;
  display: block;
}

.volume-year-row {
  display: grid;
  grid-template-columns: 118px minmax(0, 1fr);
  min-height: 74px;
  border-bottom: 1px solid #ebeef5;
}

.volume-year-row:last-child {
  border-bottom: none;
}

.volume-year-row.is-current-year .volume-year-label {
  background: #ecf5ff;
}

.volume-year-label {
  border-right: 1px solid #dcdfe6;
  background: #f8fafc;
  color: #303133;
  padding: 8px;
  text-align: left;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 5px;
  min-width: 0;
  overflow: hidden;
}

.volume-year-name-button {
  appearance: none;
  border: none;
  background: transparent;
  color: #303133;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  font-size: 16px;
  font-weight: 700;
  line-height: 1.2;
}

.volume-year-name-button:hover {
  color: #409eff;
}

.volume-year-title-text,
.volume-year-title-input {
  width: 100%;
  box-sizing: border-box;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.35;
}

.volume-year-title-text {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #606266;
  padding: 1px 0;
  text-align: left;
  cursor: text;
  display: block;
  word-break: break-word;
}

.volume-year-title-text:hover {
  color: #303133;
}

.volume-year-title-text.is-empty {
  color: #c0c4cc;
}

.volume-year-label:not(:hover) .volume-year-title-text.is-empty .year-title-placeholder {
  opacity: 0;
}

.volume-year-title-input {
  min-height: 24px;
  border: 1px solid #409eff;
  border-radius: 3px;
  background: #fff;
  color: #303133;
  padding: 2px 4px;
  outline: none;
}

.volume-year-months {
  background: #fff;
  color: #303133;
  padding: 7px 10px;
  font-size: 13px;
  line-height: 1.35;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.volume-month-group {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.volume-month-label {
  appearance: none;
  border: none;
  background: transparent;
  color: #606266;
  height: 24px;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
}

.volume-month-label:hover {
  color: #409eff;
}

.volume-month-events {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.volume-event {
  max-width: min(300px, 100%);
  padding-left: 6px;
}

.year-summary {
  flex: none;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-bottom: 1px solid #dcdfe6;
  background: #f5f7fa;
}

.year-summary-title {
  font-size: 18px;
  font-weight: 700;
  color: #303133;
}

.year-summary-heading {
  min-width: 0;
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
}

.year-title-text,
.year-title-input {
  min-width: 0;
  max-width: 360px;
  box-sizing: border-box;
  font-family: inherit;
  font-size: 16px;
  line-height: 1.3;
}

.year-title-text {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #606266;
  padding: 0;
  text-align: left;
  cursor: text;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.year-title-text:hover {
  color: #303133;
}

.year-title-text.is-empty {
  color: #c0c4cc;
}

.year-summary-heading:not(:hover) .year-title-text.is-empty .year-title-placeholder {
  opacity: 0;
}

.year-title-input {
  width: 220px;
  height: 28px;
  border: 1px solid #409eff;
  border-radius: 3px;
  background: #fff;
  color: #303133;
  padding: 2px 6px;
  outline: none;
}

.year-summary-meta {
  font-size: 12px;
  color: #606266;
  white-space: nowrap;
}

.year-month-table {
  position: relative;
  flex: none;
  min-height: 0;
  overflow: visible;
  display: block;
}

.year-month-row {
  display: grid;
  grid-template-columns: min(var(--month-label-width, 118px), 50%) minmax(0, 1fr);
  min-height: 68px;
  border-bottom: 1px solid #ebeef5;
}

.year-month-row:last-child {
  border-bottom: none;
}

.month-label-resizer{position:absolute;left:min(var(--month-label-width,118px),50%);transform:translateX(-100%);top:0;bottom:0;width:6px;cursor:col-resize;touch-action:none;user-select:none;z-index:1}
.month-label-resizer:hover,.month-label-resizer:focus-visible,.year-month-table.is-resizing .month-label-resizer{background:#409eff44;outline:none}
.month-label-resizer::after{content:"";position:absolute;right:0;top:0;bottom:0;width:2px;background:var(--el-color-primary,#409eff);opacity:0}
.month-label-resizer:hover::after,.month-label-resizer:focus-visible::after,.year-month-table.is-resizing .month-label-resizer::after{opacity:1}
.year-month-row.is-current-month .year-month-label {
  background: #ecf5ff;
}

.year-month-label {
  position:relative;
  border-right: 1px solid #dcdfe6;
  background: #f8fafc;
  color: #303133;
  padding: 6px 8px;
  text-align: left;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}

.year-month-name-button {
  appearance: none;
  border: none;
  background: transparent;
  color: #303133;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
}

.year-month-name-button:hover {
  color: #409eff;
}

.year-title-regenerate,.month-title-regenerate{border:0;background:transparent;color:#7b8492;cursor:pointer;padding:2px 4px;visibility:hidden;font-size:14px}
.year-summary-heading:hover .year-title-regenerate,.year-summary-heading:focus-within .year-title-regenerate,.year-title-regenerate:disabled,.year-month-label:hover .month-title-regenerate,.year-month-label:focus-within .month-title-regenerate,.month-title-regenerate:focus-visible,.month-title-regenerate:disabled{visibility:visible}
@media (hover:none){.month-title-regenerate{visibility:visible}}
.year-month-heading {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}

.year-month-name-button {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.2;
}

.year-month-memo,
.year-month-memo-input {
  width: 100%;
  box-sizing: border-box;
  border-radius: 3px;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.35;
}

.year-month-memo {
  appearance: none;
  min-height: 28px;
  border: 1px solid transparent;
  background: transparent;
  color: #606266;
  padding: 2px 3px;
  text-align: left;
  cursor: text;
  display: block;
  word-break: break-word;
}

.year-month-memo:hover {
  color: #303133;
}

.year-month-memo.is-empty {
  color: #c0c4cc;
}

.year-month-label:not(:hover) .year-month-memo.is-empty .year-month-memo-placeholder {
  opacity: 0;
}

.year-month-memo-input {
  min-height: 48px;
  border: 1px solid #409eff;
  background: #fff;
  color: #303133;
  padding: 4px 5px;
  outline: none;
  resize: vertical;
}

.year-month-events {
  min-width: 0;
  padding: 6px 8px;
  display: flex;
  flex-wrap: wrap;
  align-content: flex-start;
  align-items: flex-start;
  gap: 5px 4px;
  overflow: hidden;
}

.year-event {
  position: relative;
  max-width: min(96px, 100%);
  height: 24px;
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid;
  border-left-style: solid;
  border-radius: 4px;
  padding: 0 5px;
  cursor: pointer;
  overflow: hidden;
  line-height: 1.4;
  font-size: 12px;
  font-family: inherit;
}

.year-month-events.is-sparse .year-event {
  max-width: 100%;
}

.year-event:hover {
  transform: translateY(-1px);
  box-shadow: 0 2px 5px rgba(15, 23, 42, 0.12);
}

.year-event-progress {
  position: absolute;
  left: 6px;
  right: 6px;
  bottom: 0;
  height: 2px;
  background: rgba(144, 147, 153, 0.18);
}

.year-event-progress > span {
  display: block;
  height: 100%;
}

.year-more {
  height: 24px;
  padding: 0 7px;
  border: 1px dashed #c0c4cc;
  border-radius: 4px;
  background: #fff;
  color: #606266;
  font-size: 12px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
}

.year-more:hover {
  border-color: #409eff;
  color: #409eff;
  background: #ecf5ff;
}

.weekday-header {
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
  background-color: #f5f7fa;
  border-bottom: 1px solid #ebeef5;
}

.weekday-cell {
  padding: 5px;
  font-size: 12px;
  text-align: center;
  font-weight: bold;
  color: #606266;
  border-right: 1px solid #ebeef5;
}

.weekday-cell:last-child {
  border-right: none;
}

.days-grid {
  flex: none;
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
  grid-auto-rows: 108px;
  overflow: hidden;
}

.day-cell {
  min-width: 0;
  box-sizing: border-box;
  border-right: 1px solid #ebeef5;
  border-bottom: 1px solid #ebeef5;
  padding: 3px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.day-cell:nth-child(7n) {
  border-right: none;
}

.padding-cell {
  background-color: #fcfcfc;
}

.day-cell.is-outside {
  background-color: #fcfcfc;
}

.day-cell.is-outside .solar-day {
  color: #909399;
}

.day-cell.is-outside .lunar-info {
  color: #c0c4cc;
}

.create-note-btn {
  flex: none;
  width: 18px;
  height: 18px;
  margin-left: 0;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: #409eff;
  cursor: pointer;
  font-size: 16px;
  font-weight: 600;
  line-height: 18px;
  text-align: center;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.15s ease, background-color 0.15s ease, color 0.15s ease;
}

.day-cell:hover .create-note-btn,
.create-note-btn:focus-visible {
  opacity: 1;
  pointer-events: auto;
  background-color: #ecf5ff;
  outline: none;
}

/* 触屏没有悬浮态，保留直接添加入口。 */
@media (hover: none) {
  .create-note-btn {
    opacity: 1;
    pointer-events: auto;
  }
}

.day-number {
  font-size: 12px;
  font-weight: bold;
  color: #303133;
  margin-bottom: 2px;
  flex: none;
  display: flex;
  justify-content: space-between;
  align-items: center;
  min-width: 0;
}

.day-left {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  max-width: calc(100% - 34px);
}

.lingnet-hours {
  flex: none;
  color: #168466;
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
  white-space: nowrap;
}

.year-month-lingnet-hours {
  font-size: 12px;
}

.solar-day.is-rest-text {
  color: #f56c6c;
}

.day-right {
  display: flex;
  align-items: center;
  min-width: 0;
}

.lunar-info {
  font-size: 11px;
  font-weight: normal;
  color: #909399;
}

.lunar-info.is-festival {
  color: #f56c6c;
}

.holiday-marker {
  font-size: 10px;
  padding: 1px 2px;
  border-radius: 2px;
  line-height: 1;
}

.holiday-marker.is-rest {
  background-color: #fef0f0;
  color: #f56c6c;
}

.holiday-marker.is-work {
  background-color: #ecf5ff;
  color: #409eff;
}

.is-today {
  color: #409eff;
}

.today-tag {
  font-size: 10px;
  background-color: #ecf5ff;
  color: #409eff;
  padding: 1px 4px;
  border-radius: 2px;
}

.day-content {
  flex: 1;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  padding-right: 2px;
  scrollbar-gutter: stable;
  overscroll-behavior: contain;
}

.day-content::-webkit-scrollbar {
  width: 6px;
}

.day-content::-webkit-scrollbar-thumb {
  background: #dcdfe6;
  border-radius: 999px;
}

.day-content::-webkit-scrollbar-track {
  background: transparent;
}

.note-item {
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
  transition: all 0.2s;
}

.note-item:hover {
  transform: translateY(-1px);
  box-shadow: 0 2px 4px rgba(0,0,0,0.1);
}

.note-title {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.note-title--split {
  display: grid !important;
  width: 100%;
}

.note-title-layer {
  grid-area: 1 / 1;
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}

.note-title-text {
  min-width: 0;
}

.day-context-menu {
  position: fixed;
  z-index: 2200;
  width: max-content;
  max-width: calc(100vw - 8px);
  max-height: calc(100vh - 8px);
  overflow: auto;
  box-sizing: border-box;
  padding: 4px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  background: #fff;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
}

.day-context-menu-heading { padding: 4px 10px; color: #909399; font-size: 12px; }
.day-context-menu-divider { height: 1px; margin: 4px 0; background: #ebeef5; }
.layout-check { width: 14px; flex: none; color: #409eff; }
/* 展开模式让内容决定周高，滚动只发生在日历容器，表头保持可见。 */
.calendar-workspace.calendar-workspace--expanded .calendar-container { grid-template-rows: auto max-content; }
.calendar-workspace--expanded .days-grid { overflow: visible; }
.calendar-workspace--expanded .day-cell { overflow: visible; min-height: 44px; }
.calendar-workspace--expanded .day-content { flex: none; overflow: visible; scrollbar-gutter: auto; }
.calendar-workspace--expanded .weekday-header { position: sticky; top: 0; z-index: 1; }
.calendar-workspace--compact { scrollbar-gutter: stable; }
.calendar-workspace--compact .day-content { position: relative; }
.compact-day-more, .compact-day-collapse {
  border: 0;
  background: transparent;
  color: var(--el-color-primary);
  cursor: pointer;
  font: inherit;
  font-size: 11px;
}
.compact-day-more { position: absolute; inset-inline-start: 0; height: 20px; padding: 0 6px; }
.compact-day-collapse { padding: 0 2px; }
.calendar-workspace--compact .note-item { transition: box-shadow .2s, transform .2s; }

.day-context-menu-item {
  width: 100%;
  height: 30px;
  padding: 0 10px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #303133;
  font-size: 13px;
  line-height: 30px;
  text-align: left;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 6px;
}

.day-context-menu-item:hover:not(:disabled) {
  background: #f5f7fa;
}

.day-context-menu-item:disabled {
  color: #c0c4cc;
  cursor: not-allowed;
}
</style>
