import React, { useId, useRef, useState } from 'react'
import { getOrderedNoteForms, type NoteFormItem } from '../nodeConfig'
import { NOTE_PROGRESS_HELP, parseNoteProgress } from '../noteProgress'
import { NoteFormIcon, NoteProgressOutline } from './NoteVisuals'
import { NoteDialog } from './NoteDialog'

const categories = [
  ['业务归类', '分类用来表达“这个节点属于哪一类工作对象或业务语义”。名称由你自己定义，系统不会限制成固定几种。'],
  ['颜色主题', '每个分类会绑定一套颜色主题，节点在日历、星图、列表等视图里的颜色统一由分类颜色决定。'],
  ['权重混色', '一个节点可以同时挂多个分类，并给每个分类分配权重；系统会按权重自动混色，得到最终展示色。'],
  ['筛选与组织', '分类不仅影响颜色，也参与筛选、统计、批量整理和工作视图组织，是节点最核心的业务维度之一。'],
  ['主分类显示', '当一个节点存在多个分类时，系统会根据权重推导主分类，用于简化显示；但底层仍会完整保留多分类信息。'],
  ['可长期演化', '分类体系可以随着你的工作方式逐步调整。新增、改名、换色、重排顺序，都会反映到整套笔记系统里。'],
] as const

const progressSamples = [
  { expr: '-0', label: '想法' }, { expr: '0', label: '待办' },
  { expr: '60%', label: '已确认' }, { expr: '-60%', label: '未确认' },
  { expr: '130%', label: '超额' }, { expr: '60%x', label: '废弃' },
].map(sample => ({ ...sample, progress: parseNoteProgress(sample.expr) }));

const getFormRule = (form: NoteFormItem) => {
  const map: Record<string, string> = {
    note: '默认通用形态，标题旁不额外显示图标。',
    document: '适合正文排版和长内容，会显示文档图标。',
    memo: '适合短平快记录和轻量便签，会显示备忘图标。',
    music: '适合音乐作品、专辑和音频素材，会显示音乐图标。',
    video: '适合电影、剧集和视频资料，会显示影视图标。',
    game: '适合游戏作品、攻略记录和游玩资料，会显示游戏图标。',
    book: '适合书籍、电子书和长篇阅读内容，会显示书籍图标。'
  };
  return map[form.id] || form.description;
};

const tabs = ['分类', '形态', '进度']

export function NoteHelpDialog({ onClose }: { onClose: () => void }) {
  const [active, setActive] = useState(0)
  const buttons = useRef<Array<HTMLButtonElement | null>>([])
  const id = useId()
  return <NoteDialog title="节点维度说明" className="note-help-dialog" onClose={onClose}>
    <div className="note-help-tabs" role="tablist" aria-label="节点维度">
      {tabs.map((label, index) => <button type="button" role="tab" key={label} ref={element => { buttons.current[index] = element }}
        id={`${id}-tab-${index}`} aria-controls={`${id}-panel-${index}`} aria-selected={active === index}
        tabIndex={active === index ? 0 : -1} onClick={() => setActive(index)} onKeyDown={event => {
          const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
            : event.key === 'ArrowRight' ? (index + 1) % tabs.length
              : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : null
          if (next === null) return
          event.preventDefault()
          setActive(next)
          buttons.current[next]?.focus()
        }}>{label}</button>)}
    </div>
    {tabs.map((label, index) => <div className="help-content" role="tabpanel" key={label}
      id={`${id}-panel-${index}`} aria-labelledby={`${id}-tab-${index}`} hidden={active !== index}>
      {active === index && (index === 0 ? <CategoryHelp /> : index === 1 ? <FormHelp /> : <ProgressHelp />)}
    </div>)}
  </NoteDialog>
}

function CategoryHelp() {
  return <>
    <p className="section-intro">分类可按自己的业务结构自定义。</p>
    <div className="category-guide">{categories.map(([title, description]) => <section className="category-card" key={title}>
      <div className="category-card-title">{title}</div>
      <div className="category-card-desc">{description}</div>
    </section>)}</div>
  </>
}

function FormHelp() {
  return <>
    <p className="section-intro">形态表示节点的内容载体。笔记默认省略图标，其它形态显示各自的图标。</p>
    <div className="legend-grid">
      <div className="legend-header"><span>样式示例</span><span>名称</span><span>使用场景</span></div>
      {getOrderedNoteForms().map(form => <div className="legend-row" key={form.id}>
        <div className="form-sample"><NoteFormIcon form={form.id} />{form.label}</div>
        <span>{form.label}</span><div className="legend-desc">{getFormRule(form)}</div>
      </div>)}
    </div>
  </>
}

function ProgressHelp() {
  return <>
    <ol className="progress-guide">{NOTE_PROGRESS_HELP.split('\n').map(line => <li key={line}>{line.slice(3)}</li>)}</ol>
    <div className="progress-samples">
      {progressSamples.map(({ expr, label, progress }) => <span key={expr}
        className={`sample-box${progress.discarded ? ' is-discarded' : ''}`}>
        {label} <code>{expr}</code><NoteProgressOutline progress={progress} />
      </span>)}
    </div>
  </>
}

