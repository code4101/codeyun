'use strict'
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)]
const {meta,chapters,appendices}=window.BOOK_DATA, main=$('main'), modal=$('dialog')
const dirInput=$('#dirSearch'), dirClear=$('#dirSearchClear')
const names=['用户行为','信息架构','导航与路标','页面布局','列表','动作与命令','复杂数据','表单与控件','社交媒体','移动设计','视觉风格']
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const pad=n=>String(n).padStart(2,'0'), join=(items,fn)=>items.map(fn).join('')
const byId=Object.create(null),patterns=[],sections=[],linear=[],refs=[],partLabels=['它是什么','什么时候使用','为什么使用','如何使用','示例']
const store=(key,val)=>{try{localStorage.setItem('tidwell.'+key,JSON.stringify(val))}catch{}}
const read=(key,d)=>{try{return JSON.parse(localStorage.getItem('tidwell.'+key))??d}catch{return d}}
let theme=read('theme','light'),size=read('size',17)
let compare=read('compare',[]),route={},page,dirQuery='',gallery=[],photo=0,scale=1,toastTimer
const storedCollapsed=read('collapsed',[])
let collapsed=Array.isArray(storedCollapsed)?storedCollapsed.filter(k=>typeof k==='string'):[]
const svgCache={}
function register(o,c,t,blocks){
 Object.assign(o,{c,t,blocks,figs:[...(o.leadFigures||[]),...blocks.flatMap(k=>k.figures||[])]})
 o.index=linear.length
 byId[o.id]=o;linear.push(o)
}
chapters.forEach((c,i)=>{
 c.n=i+1;c.name=names[i];c.full=c.title.replace(/^第\d+章\s*/,'')
 c.pats=c.sections.flatMap(s=>s.patterns)
 c.sections.forEach(s=>{
  register(s,c,'section',[{paras:s.intro,figures:s.introFigures}]);sections.push(s)
  s.patterns.forEach(p=>{
   const blocks=p.content.map(k=>({...k,figures:k.figures.slice()}))
   if(!blocks.length)blocks.push({paras:p.raw,figures:p.rawFigures||[]})
   else for(const f of p.rawFigures||[]){
     const num=f.caption.replace(/\s/g,'').match(/^图\d+-\d+/)?.[0]
     const target=num&&blocks.find(k=>k.paras.some(t=>new RegExp(num+'(?![0-9])').test(t.replace(/\s/g,''))))
     ;(target||blocks.at(-1)).figures.push(f)
   }
   register(p,c,'pattern',blocks)
   p.s=s;p.n=patterns.push(p);p.summary=p.blocks[0].paras[0]
   svgCache[p.n]=drawing(p.n)
  })
 })
})
appendices.forEach(a=>(a.parts||[a]).forEach(r=>{register(r,null,'appendix',[{paras:r.paras,figures:r.figures||[]}]);refs.push(r)}))
compare=compare.filter(id=>byId[id])
const url=(path,opts={})=>'#'+path+(Object.keys(opts).length?'?'+new URLSearchParams(opts):'')
const article=(o,block)=>url('read/'+o.id,{...(block!=null?{b:block}:{})})
const chapter=c=>'#chapter/'+c.n
const asset=src=>/^(?:https?:|\/|materials\/)/.test(src)?src:'materials/'+src
function icoBtn(act,i,title,cls='',data=''){return `<button class="icon ${cls}" title="${title}" aria-label="${title}" data-act="${act}" ${data}>${icon(i)}</button>`}
function toast(msg){$('#toast').textContent=msg;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),1700)}
function applyTheme(){
 document.documentElement.classList.toggle('dark',theme==='dark')
 const btn=$('[data-act="theme"]');btn.innerHTML=icon(theme==='dark'?'sun':'moon',21);btn.title=theme==='dark'?'浅色模式':'深色模式'
}
function markText(text){
 const s=String(text??''),q=dirQuery.trim().toLowerCase()
 if(!q)return esc(s)
 const lower=s.toLowerCase()
 let out='',from=0
 while(from<s.length){
  const at=lower.indexOf(q,from)
  if(at<0){out+=esc(s.slice(from));break}
  out+=esc(s.slice(from,at))+'<mark>'+esc(s.slice(at,at+q.length))+'</mark>'
  from=at+q.length
 }
 return out
}
function sideTree(){
 const q=dirQuery.trim().toLowerCase()
 const current=page==='read'?byId[route.id]:null
 const hit=text=>text.toLowerCase().includes(q)
 const isFolded=key=>!q&&collapsed.includes(key)
 const foldBtn=(key,label)=>{
  const folded=isFolded(key)
  return `<button class="fold" type="button" data-act="fold" data-fold="${esc(key)}" aria-expanded="${!folded}" aria-label="${folded?'展开':'折叠'} ${esc(label)}" title="${folded?'展开':'折叠'}">${icon('down',12)}</button>`
 }
 const groups=[]
 for(const c of chapters){
  const chMatch=!q||hit(c.title)||hit(c.name||'')
  const sectionHtml=[]
  for(const s of c.sections){
   const secMatch=chMatch||hit(s.title)
   const allPats=s.patterns||[]
   const pats=allPats.filter(p=>!q||chMatch||secMatch||hit(p.title))
   if(!secMatch&&!pats.length)continue
   const hasPats=allPats.length>0
   const secFolded=hasPats&&isFolded(s.id)
   const branch=current&&current.t==='pattern'&&current.s===s?' branch':''
   const here=current===s?' here':''
   const leaves=pats.length&&!secFolded?`<div class="sidePatterns">${join(pats,p=>`<a class="sidePattern${current===p?' here':''}" href="${article(p)}" title="${esc(p.title)}"><span class="sideLabel">${markText(p.title)}</span></a>`)}</div>`:''
   const fold=hasPats&&!q?foldBtn(s.id,s.title):'<span class="fold blank"></span>'
   sectionHtml.push(`<div class="sideSecRow">${fold}<a class="sideSection${here}${branch}" href="${article(s)}" title="${esc(s.title)}"><span class="sideLabel">${markText(s.title)}</span></a></div>${leaves}`)
  }
  if(!chMatch&&!sectionHtml.length)continue
  const inChapter=current?.c===c||(page==='chapter'&&Number(route.id)===c.n)
  const hasSections=sectionHtml.length>0
  const chFolded=hasSections&&isFolded(c.id)
  const fold=hasSections&&!q?foldBtn(c.id,c.name||c.title):'<span class="fold blank"></span>'
  groups.push(`<section class="sideGroup"><div class="sideRow">${fold}<a class="sideChapter${inChapter?' active':''}" href="${chapter(c)}" title="${esc(c.title)}"><span class="num">${pad(c.n)}</span><span class="sideLabel">${markText(c.name||c.title)}</span><em>${c.pats.length}</em></a></div>${chFolded?'':`<div class="sideSub">${sectionHtml.join('')}</div>`}</section>`)
 }
 const appendixGroup=(a,mark)=>{
  const parts=a.parts||[a]
  const groupMatch=!q||hit(a.title)
  const rows=parts.filter(r=>!q||groupMatch||hit(r.title))
  if(!rows.length)return ''
  if(parts.length===1){
   const r=parts[0]
   return `<section class="sideGroup"><div class="sideRow"><span class="fold blank"></span><a class="sideChapter${current===r?' active':''}" href="${article(r)}" title="${esc(r.title)}"><span class="num">${mark}</span><span class="sideLabel">${markText(r.title)}</span></a></div></section>`
  }
  const active=parts.includes(current)
  const folded=isFolded(a.id)
  const fold=!q?foldBtn(a.id,a.title):'<span class="fold blank"></span>'
  return `<section class="sideGroup"><div class="sideRow">${fold}<a class="sideChapter${active?' active':''}" href="${article(parts[0])}" title="${esc(a.title)}"><span class="num">${mark}</span><span class="sideLabel">${markText(a.title)}</span><em>${rows.length}</em></a></div>${folded?'':`<div class="sideSub">${join(rows,r=>`<div class="sideSecRow"><span class="fold blank"></span><a class="sideSection${current===r?' here':''}" href="${article(r)}" title="${esc(r.title)}"><span class="sideLabel">${markText(r.title)}</span></a></div>`)}</div>`}</section>`
 }
 const html=appendices.slice(0,1).map(a=>appendixGroup(a,'前')).join('')+groups.join('')+appendices.slice(1).map(a=>appendixGroup(a,'附')).join('')
 return html||'<p class="sideEmpty">没有匹配的目录条目</p>'
}
function renderTree(){
 const nav=$('.sideNav'), y=nav?.scrollTop||0
 $('#sideTree').innerHTML=sideTree()
 if(nav)nav.scrollTop=y
}
function revealSide(){
 const nav=$('.sideNav')
 const target=$('#sideTree .sidePattern.here')||$('#sideTree .sideSection.here')||$('#sideTree .sideChapter.active')
 if(!nav||!target)return
 const nr=nav.getBoundingClientRect(),tr=target.getBoundingClientRect(),pad=10
 if(tr.top>=nr.top+pad&&tr.bottom<=nr.bottom-pad)return
 nav.scrollTop+=(tr.top+tr.height/2)-(nr.top+nr.height/2)
}
function expandRoute(){
 const keys=[]
 if(page==='chapter'){
  const c=chapters[Number(route.id)-1]
  if(c)keys.push(c.id)
 }else if(page==='read'){
  const o=byId[route.id]
  if(o?.c)keys.push(o.c.id)
  if(o?.s)keys.push(o.s.id)
  if(o?.t==='appendix'){
   const a=appendices.find(x=>(x.parts||[x]).includes(o))
   if(a&&(a.parts||[]).length>1)keys.push(a.id)
  }
 }
 if(!keys.length)return
 const next=collapsed.filter(k=>!keys.includes(k))
 if(next.length!==collapsed.length){collapsed=next;store('collapsed',collapsed)}
}
function initSidebar(){
 $('#sideBrand').innerHTML=`${logo}<div><strong>${esc(meta.title)}</strong><small>${esc(meta.subtitle)}</small></div>`
}
function sidebar(){
 renderTree()
}
function home(){
 const first=chapters[0]
 return `<section class="home">
 <span class="homeLogo">${logo}</span>
 <p class="eyebrow">${esc(meta.subtitle)} · ${esc(meta.edition)}</p>
 <h1>${esc(meta.title)}</h1>
 <p class="homeMeta">${esc(meta.author)} 著　${esc(meta.translator)} 译</p>
 <p class="homeHint">从左侧目录选择章节、小节或模式，右侧会展示对应内容。</p>
 <div class="homeStats"><span><b>${chapters.length}</b> 章</span><span><b>${patterns.length}</b> 个模式</span></div>
 ${first?`<a class="btn yellow" href="${chapter(first)}">开始阅读 第 1 章 ${icon('arrow',16)}</a>`:''}
 </section>`
}
function chapterLinks(c){
 return `<div class="foot">${[chapters[c.n-2],chapters[c.n]].map((k,i)=>k?`<a href="${chapter(k)}"><small>${i?'下一章 →':'← 上一章'}</small>${k.name}</a>`:'<span></span>').join('')}</div>`
}
function patternDoc(p){
 const raw=p.raw?.length>0
 const lead=join(p.leadFigures||[],figure)
 const blocks=join(p.blocks,(k)=>{
  const content=bodyContent(k,raw)
  if(!content.trim())return ''
  return `<section class="patBlock">${k.label?`<h4>${esc(k.label)}</h4>`:''}${content}</section>`
 })
 return `<article class="patDoc" id="doc-${esc(p.id)}" data-pattern-id="${esc(p.id)}">
 <div class="patHead">${svgCache[p.n]||''}<div class="patTitleWrap"><span class="patNo">${esc(p.no?'模式 '+p.no:'模式')}</span><h3><a href="${article(p)}" title="单独查看这个模式">${esc(p.title)}</a></h3></div></div>
 ${contentOrScan(p,lead+blocks)}
 </article>`
}
function sectionDoc(s){
 const introRaw=join(s.blocks||[],k=>bodyContent(k,false))
 const intro=introRaw.trim()?`<div class="secIntro">${introRaw}</div>`:(s.scanPages?.length?`<div class="secIntro">${scanPages(s)}</div>`:'')
 const pats=join(s.patterns||[],patternDoc)
 return `<section class="secDoc" id="doc-${esc(s.id)}">
 <h2 class="secTitle">${esc(s.title)}</h2>
 ${intro}
 ${pats?`<div class="secPatterns">${pats}</div>`:''}
 ${!intro&&!pats?'<p class="missingText">本节暂无可展示的正文。</p>':''}
 </section>`
}
function sectionLinks(s){
 const list=s.c?.sections||[],i=list.indexOf(s)
 const prev=list[i-1],next=list[i+1]
 if(!prev&&!next)return ''
 const link=(k,step)=>k?`<a href="${article(k)}"><small>${step<0?'← 上一节':'下一节 →'}</small>${esc(k.title)}</a>`:'<span></span>'
 return `<div class="foot">${link(prev,-1)}${link(next,1)}</div>`
}
function chapterView(c){
 const toc=[]
 for(const s of c.sections){
  toc.push(`<button data-act="jumpTo" data-target="doc-${esc(s.id)}">${esc(s.title)}</button>`)
  for(const p of s.patterns||[])toc.push(`<button class="localSub" data-act="jumpTo" data-target="doc-${esc(p.id)}"><span class="num">${esc(p.no||'')}</span>${esc(p.title)}</button>`)
 }
 return `<div class="bar readbar">
 <div class="crumb"><button data-act="back">${icon('back',17)}返回</button>${icon('right',13)}<a href="#all">${esc(meta.title)}</a>${icon('right',13)}<strong>${esc(c.title)}</strong></div>
 <div class="group">${icoBtn('focusSearch','search','搜索目录','focusSearch')}${icoBtn('copy','link','复制链接')}<button class="icon" data-act="font" title="切换字号" aria-label="切换字号">Aa</button></div>
 </div>
 <div class="reader">
 <article class="bookDoc">
 <div class="chapterHead"><div class="chapterCopy"><div class="eyebrow">CHAPTER ${pad(c.n)}</div><h1>${esc(c.full||c.title)}</h1><p class="chapterMeta">${c.sections.length} 节 · ${c.pats.length} 个模式</p></div>${plate(c.n)}</div>
 ${join(c.sections,sectionDoc)||'<p class="missingText">本章暂无可展示的正文。</p>'}
 ${chapterLinks(c)}
 </article>
 <aside class="local" aria-label="本章目录"><h4>本章目录</h4>${toc.join('')}</aside>
 </div>`
}
function sectionView(s){
 const c=s.c
 const introRaw=join(s.blocks||[],k=>bodyContent(k,false))
 const scanOnly=!introRaw.trim()&&!!s.scanPages?.length
 const introHtml=introRaw.trim()?introRaw:(scanOnly?scanPages(s):'')
 const pats=join(s.patterns||[],patternDoc)
 const local=[]
 if(introHtml)local.push(`<button data-act="jumpTo" data-target="sec-intro"><span class="num">${scanOnly?'页':'导'}</span>${scanOnly?'原书扫描页':'本节导读'}</button>`)
 for(const p of s.patterns||[])local.push(`<button data-act="jumpTo" data-target="doc-${esc(p.id)}"><span class="num">${esc(p.no||'')}</span>${esc(p.title)}</button>`)
 return `<div class="bar readbar">
 <div class="crumb"><button data-act="back">${icon('back',17)}返回</button>${icon('right',13)}<a href="${chapter(c)}">第 ${c.n} 章 · ${esc(c.name)}</a>${icon('right',13)}<strong>${esc(s.title)}</strong></div>
 <div class="group">${icoBtn('focusSearch','search','搜索目录','focusSearch')}${icoBtn('copy','link','复制链接')}<button class="icon" data-act="font" title="切换字号" aria-label="切换字号">Aa</button></div>
 </div>
 <div class="reader">
 <article class="bookDoc secPage">
 <div class="secPageHead"><div class="eyebrow">第 ${c.n} 章 · ${esc(c.name)}</div><h1>${esc(s.title)}</h1><p class="pageMeta">${s.patterns.length?s.patterns.length+' 个模式':scanOnly?'原书扫描页':'章节导读'}</p></div>
 ${introHtml?`<div id="sec-intro" class="secIntro">${introHtml}</div>`:''}
 ${pats?`<div class="secPatterns">${pats}</div>`:''}
 ${!introHtml&&!pats?'<p class="missingText">本节暂无可展示的正文。</p>':''}
 ${sectionLinks(s)}
 </article>
 <aside class="local" aria-label="本节内容"><h4>本节内容</h4>${local.join('')}</aside>
 </div>`
}


function scanPages(o){
 const pages=o?.scanPages
 if(!pages?.length)return ''
 return `<div class="scanPages">${join(pages,pg=>{
  const image=typeof pg==='string'?pg:pg?.image
  if(!image)return ''
  const caption=typeof pg==='string'?'原书扫描页':(pg.caption||'原书扫描页')
  const i=gallery.push({image,caption})-1
  return `<figure class="scanPage"><button data-act="zoom" data-id="${i}" aria-label="放大查看 ${esc(caption)}"><img src="${esc(asset(image))}" loading="lazy" alt="${esc(caption)}"></button><figcaption>${esc(caption)}</figcaption></figure>`
 })}</div>`
}
function contentOrScan(o,html){
 if(html&&html.trim())return html
 return scanPages(o)||'<p class="missingText">本页暂无结构化正文。</p>'
}
function figure(f){
 let body=''
 if(f.image){
  const [w,h]=dims[f.image]||[],i=gallery.push(f)-1
  body=`<button data-act="zoom" data-id="${i}" aria-label="放大查看 ${esc(f.caption)}"><img src="${esc(asset(f.image))}" loading="lazy"${w&&h?` width="${w}" height="${h}"`:''} alt="${esc(f.caption)}"></button>`
 }
 return `<figure class="${body?'':'missing'}">${body}<figcaption>${esc(f.caption)}${body?'':' · 仅有图注'}</figcaption></figure>`
}
// Link the first mention of another pattern within a pattern document.
function crossReferences(o,root){
 if(!o||!root)return
 const targets=patterns.filter(p=>p!==o&&p.title.length>2).sort((a,b)=>b.title.length-a.title.length)
 const used=new Set()
 for(const para of root.querySelectorAll('section p')){
  const nodes=[...para.childNodes].filter(n=>n.nodeType===Node.TEXT_NODE)
  for(const node of nodes){
   let rest=node
   while(rest.length){
    let at=rest.length,target
    for(const p of targets){
     if(used.has(p))continue
     const i=rest.data.indexOf(p.title)
     if(i>=0&&i<at){at=i;target=p}
    }
    if(!target)break
    const match=rest.splitText(at)
    rest=match.splitText(target.title.length)
    const a=document.createElement('a')
    a.href=article(target);a.textContent=target.title;a.title='阅读模式 · '+target.title
    match.replaceWith(a)
    used.add(target)
   }
  }
 }
}
function paragraph(s){
 const split=s.length>350?s.replace(/([。！？][”’）]?)/g,'$1\n').split('\n'):[s]
 let groups=['']
 for(let part of split){
  if(groups.at(-1).length>=140&&part)groups.push('')
  groups[groups.length-1]+=part
 }
 return join(groups,t=>`<p class="${/^[·•]/.test(t)?'bullet':''}">${esc(t)}</p>`)
}
function bodyContent(k,raw=false){
 const rest=k.figures.slice()
 return join(k.paras,(s,i)=>{
  const n=s.replace(/\s/g,'')
  const html=raw&&!i?`<blockquote>${esc(s)}</blockquote>`:paragraph(s)
  let after=''
  while(rest.length){
   const id=rest[0].caption.replace(/\s/g,'').match(/^图\d+-\d+/)?.[0]
   if(!id||!new RegExp(id+'(?![0-9])').test(n))break
   after+=figure(rest.shift())
  }
  return html+after
 })+join(rest,figure)
}
function neighbor(o,step){
 const k=linear[o.index+step]
 return k?`<a href="${article(k)}"><small>${step<0?'← 上一篇':'下一篇 →'}</small>${esc(k.title)}</a>`:'<span></span>'
}
function reader(o){
 const c=o.c,raw=o.raw?.length>0,struct=o.content?.length>0
 const jumps=struct?join(o.blocks,(k,i)=>`<button data-act="jump" data-id="${i}" data-target="block${i}">${esc(k.label)}</button>`):''
 const related=patterns.filter(p=>p!==o&&p.title.length>2&&o.blocks.some(k=>k.paras.some(t=>t.includes(p.title)))).slice(0,8)
 const neighbors=o.n?c.pats:c?c.sections:refs
 const local=join(neighbors,k=>`<a class="${k===o?'current':''}" href="${article(k)}">${esc(k.title)}</a>`)
 const body=join(o.blocks,(k,i)=>`<section id="block${i}" data-target="block${i}">${k.label?`<h2>${esc(k.label)}</h2>`:''}${bodyContent(k,raw)}</section>`)
 return `<div class="bar readbar">
 <div class="crumb"><button data-act="back">${icon('back',17)}返回</button>${icon('right',13)}${c?`<a href="${chapter(c)}">第 ${c.n} 章 · ${esc(c.name)}</a>`:'<span>附录</span>'}${icon('right',13)}<strong>${esc(o.title)}</strong></div>
 <div class="group">${icoBtn('focusSearch','search','搜索目录','focusSearch')}${icoBtn('copy','link','复制链接')}<button class="icon" data-act="font" title="切换字号" aria-label="切换字号">Aa</button>
 ${o.n?`<button class="outline" data-act="addCompare" aria-label="加入模式对比" data-id="${o.id}">${icon('compare',17)}<span>对比</span></button>`:''}</div></div>
 <div class="reader">
 <article class="${o.t==='pattern'?'patSingle':'docSingle'}"><div class="sectionHead">${o.n?svgCache[o.n]:''}<h1>${esc(o.title)}</h1></div>
 ${jumps?`<div class="quick">${jumps}</div>`:''}
 ${join(o.leadFigures||[],figure)}
 ${body.trim()?body:contentOrScan(o,'')}
 ${related.length&&o.n?`<h2>文中提到的模式</h2><div class="links">${join(related,p=>`<a href="${article(p)}">${esc(p.title)}</a>`)}</div>`:''}
 <div class="foot">${neighbor(o,-1)}${neighbor(o,1)}</div>
 </article>
 <div class="local">${jumps?'<h4>本文目录</h4>'+jumps:''}<h4>${o.n?'同章模式':'附录'}</h4>${local}${c?`<a class="jumpLink" href="${o.s?article(o.s):chapter(c)}">${o.s?'阅读本节全文':'查看本章内容'} →</a>`:''}</div>
 </div>`
}
function comparePage(){
 const items=compare.map(id=>byId[id])
 const slot=o=>o?`<div class="slot"><a href="${article(o)}">${svgCache[o.n]}<h3>${esc(o.title)}</h3></a>${icoBtn('drop','x','移除模式','','data-id="'+o.id+'"')}</div>`:`<button data-act="pick" class="slot">${icon('plus')}选择模式</button>`
 const fields=partLabels.filter(label=>items.some(o=>o.blocks.some(k=>k.label===label)))
 const idx=Math.min(Math.max(0,parseInt(route.field)||0),Math.max(0,fields.length-1))
 const cells=items.map(o=>{
  const k=o.blocks.find(b=>b.label===fields[idx])
  return `<article>${k?(idx===0?join(o.leadFigures||[],figure):'')+bodyContent(k):o.raw?.length?'<p>本篇为行为短文。</p>':'<p>本篇没有这一小节。</p>'}</article>`
 })
 return `<div class="bar"><h1>模式对比</h1><button data-act="back" class="outline">${icon('back',17)}返回</button></div>
 <div class="pair">${slot(items[0])}${slot(items[1])}</div>
 ${items.length?fields.length?`<div class="scopes">${join(fields,(s,i)=>`<a href="${url('compare',{field:i})}" class="${idx===i?'sel':''}">${s}</a>`)}</div><div class="pair">${cells.join('')}</div>`:'':'<div class="empty"><h3>选择两个模式，逐项对照</h3><p>比较使用场景、设计理由、实现方法和示例。</p></div>'}`
}
function picker(){
 modal.className='picker'
 modal.innerHTML=`<div class="bar"><h3>选择对比模式</h3>${icoBtn('close','x','关闭')}</div><label>${icon('search')}<input autofocus placeholder="搜索模式名称或章节" aria-label="搜索对比模式"></label><div id="options"></div>`
 const options=q=>{
  const source=patterns.filter(p=>!compare.includes(p.id)&&(p.title+p.c.name+p.c.title).toLowerCase().includes(q.toLowerCase().trim()))
  $('#options').innerHTML=join(source,p=>`<button data-act="addCompare" data-id="${p.id}">${svgCache[p.n]}${esc(p.title)}<small>${p.c.name}</small></button>`)||'<p>未找到模式</p>'
 }
 options('');modal.querySelector('input').oninput=e=>options(e.target.value)
 modal.showModal()
}
function showPhoto(i){
 photo=(i+gallery.length)%gallery.length;scale=1
 const f=gallery[photo]
 modal.className='photos'
 modal.innerHTML=`<div class="photoBar">${gallery.length>1?icoBtn('prev','back','上一张')+(photo+1)+' / '+gallery.length+icoBtn('next','arrow','下一张'):''}${icoBtn('minus','minus','缩小')}${icoBtn('plus','plus','放大')}${icoBtn('close','x','关闭')}</div>
 <div class="stage"><img alt="${esc(f.caption)}" data-act="plus" src="${esc(asset(f.image))}"></div><p>${esc(f.caption)}</p>`
 if(!modal.open)modal.showModal()
}
function applyCrossReferences(){
 if(page==='read'&&byId[route.id]?.t==='pattern')crossReferences(byId[route.id],$('.patSingle'))
 $$('.patDoc').forEach(el=>crossReferences(byId[el.dataset.patternId],el))
}
function render(){
 let [path,q]=location.hash.slice(1).split('?')
 if(!/^[a-z]+(\/[a-z0-9.-]+)?$/.test(path))path='all'
 if(!path)path='all'
 page=path.split('/')[0]
 route={...Object.fromEntries(new URLSearchParams(q)),path,id:path.split('/')[1]}
 if(page==='chapter'&&!chapters[Number(route.id)-1])page='all'
 if(page==='read'&&!byId[route.id])page='all'
 gallery=[]
 expandRoute()
 sidebar()
 if(page==='chapter')main.innerHTML=chapterView(chapters[Number(route.id)-1])
 else if(page==='read'){
  const o=byId[route.id]
  main.innerHTML=o.t==='section'?sectionView(o):reader(o)
 }else if(page==='compare')main.innerHTML=comparePage()
 else{page='all';main.innerHTML=home()}
 const heading=($('h1')?.textContent||'').trim()||meta.title
 document.title=heading===meta.title?meta.title:heading+' · '+meta.title
 document.body.classList.toggle('reading',!!$('.readbar'))
 applyCrossReferences()
 requestAnimationFrame(revealSide)
}
history.scrollRestoration='manual'
function remember(){
 history.replaceState({...history.state,y:scrollY},'')
}
function move(hash,replace=false){
 if(!replace)remember()
 const from=replace||hash===location.hash?history.state?.from:location.hash||'#all'
 if(hash!==location.hash&&!replace)history.pushState({from},'',hash)
 else history.replaceState({from},'',hash)
 resetPage()
}
function resetPage(){
 if(modal.open)modal.close()
 document.body.classList.remove('navOpen')
 render()
 window.scrollTo(0,history.state?.y||0)
 if(page==='read'&&route.b!=null&&history.state?.y==null)jump(route.b)
 track()
}
function jump(i){
 document.getElementById('block'+i)?.scrollIntoView({block:'start'})
}
function track(){
 $('#up').hidden=scrollY<540
 $('#top').classList.toggle('scrolled',scrollY>5)
 if(!$('.readbar'))return
 $('.readbar').classList.toggle('compact',scrollY>$('#top').offsetHeight)
 const links=$$('.local [data-target]')
 let current=links[0]||null
 for(const el of links){
  const target=document.getElementById(el.dataset.target)
  if(target&&target.getBoundingClientRect().top<170)current=el
 }
 for(const el of links)el.classList.toggle('here',el===current)
}
function syncDir(){
 dirClear.hidden=!dirInput.value
}
function renderDir(){
 dirQuery=dirInput.value
 syncDir()
 renderTree()
}
function focusDirSearch(){
 if(innerWidth<=870)document.body.classList.add('navOpen')
 dirInput.focus();dirInput.select()
}
dirInput.addEventListener('input',e=>{if(!e.isComposing)renderDir()})
dirInput.addEventListener('compositionend',renderDir)
dirInput.addEventListener('keydown',e=>{
 if(e.key==='Escape'){
  e.stopPropagation()
  if(dirInput.value){dirInput.value='';renderDir()}
  else dirInput.blur()
 }
})
function setSize(){
 document.documentElement.style.setProperty('--text',size+'px')
}
document.addEventListener('click',e=>{
 let link=e.target.closest('a[href^="#"]'),btn=e.target.closest('[data-act]')
 if(link&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey){e.preventDefault();dirInput.blur();move(link.getAttribute('href'),link.matches('.scopes a'));return}
 if(!btn)return
 const {act,id,target}=btn.dataset
 switch(act){
 case 'nav':document.body.classList.toggle('navOpen');break
 case 'fold':{
  const key=btn.dataset.fold
  if(!key)break
  collapsed=collapsed.includes(key)?collapsed.filter(k=>k!==key):[...collapsed,key]
  store('collapsed',collapsed)
  renderTree();revealSide()
  const again=$(`#sideTree [data-fold="${CSS.escape(key)}"]`)
  if(again)again.focus()
  break
 }
 case 'clearDirSearch':e.preventDefault();dirInput.value='';renderDir();dirInput.focus();break
 case 'theme':theme=theme==='dark'?'light':'dark';store('theme',theme);applyTheme();break
 case 'random':{
  const choices=patterns.filter(p=>p.id!==route.id)
  move(article(choices[Math.floor(Math.random()*choices.length)]));break
 }
 case 'back':{
  if(history.state?.from){history.back();break}
  const o=page==='read'?byId[route.id]:null
  if(o?.t==='pattern'&&o.s)move(article(o.s))
  else if(o?.c)move(chapter(o.c))
  else move('#all')
  break
 }
 case 'up':window.scrollTo({top:0,behavior:'smooth'});break
 case 'focusSearch':focusDirSearch();break
 case 'jump':
  history.replaceState({...history.state,y:null},'',url(route.path,{b:id}));jump(id);break
 case 'jumpTo':document.getElementById(target)?.scrollIntoView({block:'start'});break
 case 'copy':if(!navigator.clipboard){toast('请从地址栏复制链接');break}navigator.clipboard.writeText(location.href).then(()=>toast('已复制链接'),()=>toast('请从地址栏复制链接'));break
 case 'font':size=size>=21?15:size+2;store('size',size);setSize();toast('正文字号 '+size+' px');break
 case 'compare':move('#compare');break
 case 'addCompare':
  if(!compare.includes(id))compare=compare.length<2?[...compare,id]:[compare[0],id]
  store('compare',compare);move('#compare',page==='compare');break
 case 'drop':compare=compare.filter(k=>k!==id);store('compare',compare);move('#compare',true);break
 case 'pick':picker();break
 case 'close':modal.close();break
 case 'zoom':showPhoto(+id);break
 case 'prev':case 'next':showPhoto(photo+(act==='next'?1:-1));break
 case 'plus':case 'minus':{
  scale=act==='plus'?(scale>=3?1:scale+.5):Math.max(1,scale-.5)
  const img=$('.stage img')
  if(scale===1)img.removeAttribute('style')
  else{const width=img.width;img.style.maxHeight='none';img.style.maxWidth='none';img.style.width=(width*scale/(scale+(act==='plus'?-.5:.5)))+'px'}
  break
 }
 }
})
modal.addEventListener('click',e=>{if(e.target===modal)modal.close()})
window.addEventListener('keydown',e=>{
 if(modal.open){
  if(modal.classList.contains('photos')&&['ArrowLeft','ArrowRight'].includes(e.key))showPhoto(photo+(e.key==='ArrowRight'?1:-1))
  return
 }
 if(e.key==='Escape'){
  if(document.body.classList.contains('navOpen'))document.body.classList.remove('navOpen')
  else if(document.activeElement===dirInput)dirInput.blur()
  else if($('.readbar'))$('[data-act="back"]').click()
 }
 if(((e.metaKey||e.ctrlKey)&&e.key==='k')||(e.key==='/'&&document.activeElement!==dirInput)){e.preventDefault();focusDirSearch()}
})
window.addEventListener('popstate',()=>{dirInput.blur();resetPage()})
window.addEventListener('scroll',track,{passive:true})
$$('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon))
initSidebar()
applyTheme();setSize();resetPage()
