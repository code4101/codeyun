import React, { Fragment, lazy, Suspense, useLayoutEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import JumpTrail from './JumpTrail'
import PaperBadgesView from './PaperBadgesView'
import PaperImg from './PaperImg'
import { PaperMetaHeader } from './PaperMetaHeader'
import ScrollRuler from './ScrollRuler'
import { createPaperArticle, type PaperArticleProps, type PaperBlock } from './paperArticleController'
import './paperArticle.css'

const Explanation = lazy(() => import('./PaperExplanation'))
const QaPop = lazy(() => import('./QaPop'))

function Markup({ as: Element = 'div', markup = '', ...props }: React.HTMLAttributes<HTMLElement> & {
  as?: 'div' | 'span' | 'p' | 'h1'; markup?: string | null
}) {
  // Keep the payload stable when the article controller decorates this DOM with highlights.
  const html = useMemo(() => ({ __html: markup ?? '' }), [markup])
  return <Element {...props} dangerouslySetInnerHTML={html} />
}

export default function PaperArticle(props: PaperArticleProps) {
  return <ArticleView key={props.paper} {...props} />
}

function ArticleView(props: PaperArticleProps) {
  const [controller] = useState(() => createPaperArticle(props))
  const { state: s, actions: a } = controller
  useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  useLayoutEffect(() => { controller.start(); return controller.dispose }, [controller])
  useLayoutEffect(() => { controller.update(props); controller.commit() })
  const roots = useMemo(() => ({
    paper: (el: HTMLDivElement | null) => { s.paperEl.value = el },
    menu: (el: HTMLDivElement | null) => { s.readMenuEl.value = el },
    tip: (el: HTMLDivElement | null) => { s.tipEl.value = el },
    selection: (el: HTMLDivElement | null) => { s.selBarEl.value = el },
  }), [s])
  const focusNote = useMemo(() => (el: HTMLTextAreaElement | null) => { if (s.note.value?.focus) el?.focus() }, [s])

  const doc = s.doc.value, error = s.error.value, mode = s.mode.value, lang = s.lang.value
  const attachment = s.attachments.value, onlyHighlights = s.highlightsOnly.value
  if (error) return <p className="paper-article-error" role="alert">论文加载失败：{error}</p>
  if (!doc) return <p className="paper-article-loading" role="status">论文加载中…</p>

  function display(block: PaperBlock) { return mode === 'en' ? block.en : a.zhOf(block) }

  function pin(block: PaperBlock) {
    const count = s.threadsAt.value.get(block.id)?.length ?? 0
    if (!count) return null
    return <button type="button" className="qa-pin"
      title={`${block.t === 'p' ? '这段' : '这张图表'}被引用提问过 ${count} 次，点开看问答`}
      onClick={event => { event.stopPropagation(); a.openQa(block.id, event) }}>💬{count > 1 && <span>{count}</span>}</button>
  }

  function draw(block: PaperBlock) {
    const id = block.id
    const target = s.targetBlock.value === id ? ' attachment-target' : ''
    const asked = s.threadsAt.value.has(id) ? ' asked' : ''
    const box = s.boxEdge.value.get(id) ?? ''
    if (block.t === 'title') {
      const appearance = s.titleAppearance.value
      return <header id={id} className="title">
        <Markup as="h1" style={appearance.style} title={appearance.title} markup={display(block)} />
        {mode === 'both' && block.zh && block.zh !== block.en && <Markup as="p" className="sub" style={appearance.style} markup={block.en} />}
        <PaperMetaHeader meta={props.meta} affiliations={doc!.affiliations} authorGroups={doc!.author_groups}
          navigation={props.navigation} lang={mode} />
      </header>
    }
    if (onlyHighlights && block.t !== 'h' && !s.contexts.value.has(id)) return <section id={id} className="excerpt"
      onClick={event => { if (!(event.target as HTMLElement).closest('mark, .excerpt-note') && !a.hasSel()) a.expandContext(id) }}>
      {s.excerpts.value.get(id)?.map((entry, index) => <Fragment key={entry.id}>
        {index > 0 && <span className="excerpt-gap">…</span>}
        <mark className={`hl${entry.note ? ' has-note' : ''}`} data-hl={entry.id}>{entry.text}</mark>
        {entry.note && <p className="excerpt-note">{entry.note}</p>}
      </Fragment>)}
      <button type="button" className="excerpt-expand" title="展开整段" aria-label="展开整段"
        onClick={event => { event.stopPropagation(); a.expandContext(id) }}>⌄</button>
    </section>
    if (id === 'bib') return <details id="bib" className="refs" onClick={() => void a.ensureRefs()}>
      <summary><Markup as="span" markup={display(block)} />（{s.refs.value.length}）</summary>
      <ol>{s.refs.value.map(reference => {
        const info = s.refInfo.value[reference.id], appearance = a.refAppearance(reference.id), link = a.refLink(reference.id)
        return <li id={reference.id} key={reference.id} style={appearance.style} title={appearance.title}>
          <Markup as="span" className="ref-entry" markup={reference.en} />
          {mode !== 'en' && info?.title_zh && <><br /><span className="ref-zh">{a.zhTitle(info)}</span></>}
          <PaperBadgesView metrics={info?.metrics} small />
          {link && <a className="ref-open" href={link} target="_blank" rel="noopener">{info?.pdf || info?.paper ? '读原文' : '出处'}</a>}
        </li>
      })}</ol>
    </details>
    const zh = a.zhOf(block)
    const sideBySide = <><Markup key="en" className="en" data-lang="en" markup={block.en} />
      <Markup key="zh" className="zh" data-lang="zh" markup={zh} /></>
    if (block.t === 'h') return <div id={id} className={`h l${block.level}${target}`}>
      {mode === 'both' ? sideBySide : <Markup as="span" key={lang} data-lang={lang} markup={display(block)} />}
    </div>
    if (block.t === 'p') {
      const expanded = s.opened.value.has(id), other = s.other.value
      return <div id={id} className={`p${block.li ? ' li' : ''}${expanded ? ' open' : ''}${asked}${block.en === zh ? ' same' : ''}${target} ${box}`}
        onClick={event => { if (mode !== 'both' && !(event.target as HTMLElement).closest('a, mark[data-hl], sup.fn') && !a.hasSel()) a.toggle(id) }}>
        {mode === 'both' && block.en !== zh ? sideBySide : <>
          <Markup key={lang} data-lang={lang} markup={display(block)} />
          {expanded && <Markup key={`alt-${other}`} className="alt" data-lang={other} markup={mode === 'en' ? zh : block.en} />}
        </>}
        {pin(block)}
      </div>
    }
    if (block.t === 'eq') return <Markup id={id} className="eq" markup={block.html} />
    return <figure id={id} className={`fig${asked}${target} ${box}`}>
      {pin(block)}
      {block.codes?.map((code, index) => <pre key={index} className="code">{code}</pre>)}
      {!!block.svgs?.length && <div className="imgs">{block.svgs.map((value, index) => <Markup key={index} className="svg" markup={value} />)}</div>}
      {!!block.imgs?.length && <div className="imgs">{block.imgs.map(asset => {
        const src = a.assetUrl(asset), ocr = block.ocr?.[asset]
        return <PaperImg key={asset} src={src} ocr={mode === 'en' ? null : ocr} onClick={() => { s.zoom.value = { src, ocr } }} />
      })}</div>}
      {block.html && (mode === 'en' || !block.html_zh) ? <Markup className="tbl" markup={block.html} />
        : block.html_zh && <Markup className="tbl zh" markup={block.html_zh} />}
      {block.en && <figcaption>{mode === 'both' ? <>
        <div className="en"><b>{block.tag}</b> <Markup as="span" data-lang="en" markup={block.en} /></div>
        <div className="zh"><b>{block.tag}</b> <Markup as="span" data-lang="zh" markup={zh} /></div>
      </> : <div><b>{block.tag}</b> <Markup as="span" key={lang} data-lang={lang} markup={display(block)} /></div>}</figcaption>}
    </figure>
  }

  const readMenu = s.readMenu.value, zoom = s.zoom.value, tip = s.tip.value, selection = s.selBar.value
  const note = s.note.value, noteHl = s.noteHl.value, qa = s.qa.value
  const quoted = qa && s.threadsAt.value.get(qa.id)
  const outline = props.tocTo !== null && <nav className={`toc${props.tocTo ? ' out' : ''}`} onClick={event => {
    if (props.tocTo) { event.stopPropagation(); a.onClick(event) }
  }}>
    {s.tocShown.value.map(heading => {
      const depth = s.tocDepth.value.get(heading.id) ?? 0
      return <div key={heading.id} className={`ti${depth ? ' sub' : ''}${s.current.value === heading.id ? ' on' : ''}`}
        style={{ '--d': depth } as React.CSSProperties}>
        {s.hasKids.value.has(heading.id) && <button type="button" className={`fold${a.isOpen(heading.id) ? ' open' : ''}`}
          onClick={() => a.toggleToc(heading.id)}>▸</button>}
        <a href={`#${heading.id}`} title={a.tocTip(heading)}><Markup as="span" className="tx" style={a.tocMark(heading.id)} markup={display(heading)} /></a>
      </div>
    })}
  </nav>

  return <div className="paper-html">
    <div ref={roots.paper} className={`paper m-${mode}${props.tocTo !== undefined ? ' toc-out' : ''}${s.width.value < 760 ? ' w-narrow' : ''}${s.width.value < 1000 ? ' w-stack' : ''}${props.attachmentDraft ? ' attachment-picking' : ''}`}
      onClick={a.onClick} onClickCapture={a.pickAttachment} onDragOver={a.overAttachment} onDrop={a.dropAttachment} onDragLeave={a.leaveAttachment}
      onAuxClick={event => { if (event.button === 1) a.openRef(event) }} onMouseDown={a.onDblDown} onMouseOver={a.onOver}
      onMouseLeave={event => { if (!a.touch()) a.hideTipSoon(); a.lightSentence(event.target as HTMLElement) }}>
      {(props.attachmentDraft || attachment.error) && <div className="attachment-bar" role="status">
        {props.attachmentDraft && <><span>{attachment.busy ? '正在保存讲解…' : props.attachmentDragging ? '拖到目标段落，松手附到正文' : '点击要附到的正文段落'}</span>
          <button type="button" onClick={props.onAttachmentDone}>取消</button></>}
        {attachment.error && <span className="attachment-error">{attachment.error}</span>}
      </div>}
      <ScrollRuler root={s.paperEl.value} sections={s.rulerSecs.value} version={s.rulerVer.value} />
      {props.tocTo ? createPortal(<div className="paper-html-layer">{outline}</div>, props.tocTo) : outline}
      <article tabIndex={0} data-context-menu-native onContextMenu={a.openReadMenu}>
        <div className="touch-reading-actions"><button type="button" aria-haspopup="menu" aria-expanded={!!readMenu}
          onClick={event => { event.stopPropagation(); void a.showReadMenu(event.clientX, event.clientY) }}>阅读设置</button></div>
        {onlyHighlights && !s.excerpts.value.size && <p className="loading">还没有高亮。在全文中选中文字，点击「高亮」即可收藏重点。</p>}
        {s.shownBody.value.map(block => <Fragment key={block.id}>
          {draw(block)}
          {attachment.byBlock.get(block.id)?.map(item => <Suspense key={item.id} fallback={null}>
            <Explanation item={item} editable={attachment.editable} busy={attachment.busy}
              onDetach={() => void a.detach(item, block.id)} onSave={change => void a.saveExplanation(item, change)}
              onPromote={() => void a.saveExplanation(item, { in_faq: true })} onSource={props.onOpenSource ?? ignoreSource} />
          </Suspense>)}
        </Fragment>)}
      </article>
      <JumpTrail scroller={s.reading.value.scroller} trail={s.reading.value.trail} onBack={a.back} />
      {qa && quoted && <Suspense fallback={null}><QaPop list={quoted} x={qa.x} y={qa.y}
        onOpen={thread => { s.qa.value = null; props.onOpenThread?.(thread) }} /></Suspense>}
      {tip && <div ref={roots.tip} className={`tip${tip.ref ? ' card' : ''}`} style={{ left: tip.x, top: tip.y, width: tip.width }}
        onMouseEnter={a.keepTip} onMouseLeave={() => { if (!a.touch()) a.hideTipSoon() }} dangerouslySetInnerHTML={{ __html: tip.html }} />}
      {note && noteHl && <div className="hl-pop" style={{ left: note.x, top: note.y }}>
        <textarea key={note.id} value={noteHl.note} rows={4} placeholder="写笔记（自动保存）" ref={focusNote}
          onChange={event => a.setNote(event.target.value)} />
        <div className="hl-acts"><button type="button" className="del" onClick={a.removeHl}>删除高亮</button>
          <button type="button" onClick={() => { s.note.value = null }}>完成</button></div>
      </div>}
    </div>
    {(readMenu || zoom || selection) && createPortal(<div className="paper-html-layer" onClick={event => event.stopPropagation()}>
      {readMenu && <div ref={roots.menu} className="read-menu" role="menu" aria-label="阅读设置" style={{ left: readMenu.x, top: readMenu.y }}
        onKeyDown={a.menuKeys} onContextMenu={event => event.preventDefault()}>
        <div className="read-menu-label">显示语言</div>
        {a.LANGS.map(([label, title]) => <button key={label} type="button" role="menuitemcheckbox" aria-checked={a.langOn(label)}
          disabled={a.langOn(label) && mode !== 'both'} onClick={() => a.toggleLang(label)}><span>{a.langOn(label) ? '✓' : ''}</span>{title}</button>)}
        <div className="read-menu-separator" role="separator" />
        <button type="button" role="menuitemcheckbox" aria-checked={onlyHighlights} onClick={() => { void a.setHighlightsOnly(!onlyHighlights); s.readMenu.value = null }}>
          <span>{onlyHighlights ? '✓' : ''}</span>只看高亮</button>
      </div>}
      {zoom && <div className="paper-zoom" onClick={() => { s.zoom.value = null }}>
        {zoom.src ? <PaperImg src={zoom.src} ocr={mode === 'en' ? null : zoom.ocr} big /> : <img src={zoom.url} alt="" />}
      </div>}
      {selection && (s.editable.value || props.canQuote) && <div ref={roots.selection} className={`sel-bar${selection.mobile ? ' mobile' : ''}`}
        style={{ left: selection.x, top: selection.y }} onPointerDown={event => event.preventDefault()} onMouseDown={event => event.preventDefault()}>
        {s.editable.value && <><button type="button" onClick={() => void a.mark(false)}>高亮</button>
          <button type="button" onClick={() => void a.mark(true)}>笔记</button></>}
        {props.canQuote && <button type="button" onClick={a.quoteSel}>引用</button>}
      </div>}
    </div>, document.body)}
  </div>
}

function ignoreSource() { /* The standalone reader has no chat panel. */ }
