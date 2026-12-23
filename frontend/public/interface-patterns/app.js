'use strict'
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)]
const {meta,chapters,appendices}=window.BOOK_DATA, main=$('main'), input=$('#search input'), modal=$('dialog')
const names=['用户行为','信息架构','导航与路标','页面布局','列表','动作与命令','复杂数据','表单与控件','社交媒体','移动设计','视觉风格']
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const pad=n=>String(n).padStart(2,'0'), join=(items,fn)=>items.map(fn).join('')
const byId=Object.create(null),patterns=[],sections=[],linear=[],refs=[],partLabels=['它是什么','什么时候使用','为什么使用','如何使用','示例']
const store=(key,val)=>{try{localStorage.setItem('tidwell.'+key,JSON.stringify(val))}catch{}}
const read=(key,d)=>{try{return JSON.parse(localStorage.getItem('tidwell.'+key))??d}catch{return d}}
let recent=read('recent',[]),view=read('view','grid'),theme=read('theme','light'),size=read('size',17)
let compare=read('compare',[]),filters={type:'all',pics:false},route={},page,terms=[],gallery=[],photo=0,scale=1,toastTimer
const svgCache={}
function register(o,c,t,blocks){
 Object.assign(o,{c,t,blocks,figs:[...(o.leadFigures||[]),...blocks.flatMap(k=>k.figures||[])]})
 o.hasPics=o.figs.some(f=>f.image); o.index=linear.length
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
recent=recent.filter(id=>byId[id]);compare=compare.filter(id=>byId[id])
const url=(path,opts={})=>'#'+path+(Object.keys(opts).length?'?'+new URLSearchParams(opts):'')
const article=(o,block)=>url('read/'+o.id, { ...(page==='search'&&route.q?{q:route.q}:{}),...(block!=null?{b:block}:{})})
const chapter=c=>'#chapter/'+c.n
function icoBtn(act,i,title,cls='',data=''){return `<button class="icon ${cls}" title="${title}" aria-label="${title}" data-act="${act}" ${data}>${icon(i)}</button>`}
function toast(msg){$('#toast').textContent=msg;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),1700)}
function applyTheme(){
 document.documentElement.classList.toggle('dark',theme==='dark')
 const btn=$('[data-act="theme"]');btn.innerHTML=icon(theme==='dark'?'sun':'moon',21);btn.title=theme==='dark'?'浅色模式':'深色模式'
}
function sidebar(){
 const active=page==='read'?(byId[route.id]?.c?'chapter/'+byId[route.id].c.n:'contents'):route.path
 const link=(path,text,i,count)=>`<a class="row ${active===path?'active':''}" href="#${path}">${icon(i)}${text}<em>${count||''}</em></a>`
 $('#sidebar').innerHTML=`<a href="#all" class="brand">${logo}<div><strong>${meta.title}</strong><small>${meta.subtitle}</small></div></a>
 <nav>${link('all','全部模式','grid',patterns.length)}${link('recent','最近浏览','clock')}
 <div class="navTitle">章节目录</div>
 ${join(chapters,c=>`<a class="row chapter ${active==='chapter/'+c.n?'active':''}" href="${chapter(c)}" title="${c.title}"><span class="num">${pad(c.n)}</span>${c.name}<em>${c.pats.length}</em></a>`)}</nav>
 <div class="sideFoot"><a class="row ${active==='contents'?'active':''}" href="#contents">${icon('book')}全书目录与附录 ${icon('right',15)}</a></div>`
}
function banner(c){
 return `<section class="banner"><div class="intro"><div class="eyebrow">CHAPTER ${pad(c.n)}</div>
 <h2 class="${c.full.length>11?'long':''}"><a href="${chapter(c)}">${c.full}</a></h2>
 <div class="info"><span>${c.pats.length} 个模式</span><i></i><a href="${article(c.sections[0])}">${icon('book',17)}章节导读 ${icon('arrow',16)}</a></div></div>${plate(c.n)}</section>`
}

function highlight(s){
 if(!terms.length)return esc(s)
 let pieces=[],start=0,lower=s.toLowerCase()
 while(start<s.length){
  let best=s.length,word=''
  terms.forEach(w=>{let pos=lower.indexOf(w,start);if(pos!==-1&&pos<best){best=pos;word=w}})
  pieces.push(esc(s.slice(start,best)))
  if(!word)break
  start=best+word.length;pieces.push('<mark>'+esc(s.slice(best,start))+'</mark>')
 }
 return pieces.join('')
}
function snippet(s){
 let i=terms.length?Math.min(...terms.map(t=>s.toLowerCase().indexOf(t)).filter(x=>x>=0)):0
 let from=Number.isFinite(i)?Math.max(0,i-10):0
 return (from?'…':'')+highlight(s.slice(from,from+128))+(s.length>from+128?'…':'')
}
function card(o,meta=false,hit=null){
 let where=o.t==='pattern'?o.c.name:o.t==='section'?'章节导读':'附录'
 const summary=hit?.text||o.summary||o.blocks[0].paras[0]||'本节暂无正文'
 return `<div class="card"><a href="${article(o,hit?.block)}"><div class="cardArt">${o.n?svgCache[o.n]:icon('book',34)}</div><div class="cardCopy"><h3>${highlight(o.title)}</h3><p>${snippet(summary)}</p>${meta?`<div class="tag">${o.c?pad(o.c.n)+' · ':''}${where}${hit?.label?' · '+hit.label:''}</div>`:''}</div></a></div>`
}
const empty=(title,msg,link='#all',action='浏览全部模式')=>`<div class="empty">${drawing(1)}<h3>${title}</h3><p>${msg}</p><a href="${link}" class="btn yellow">${action}${icon('arrow',16)}</a></div>`
const filtered=()=>filters.type!=='all'||filters.pics
const fits=p=>(filters.type==='all'||(filters.type==='raw')===!!p.raw.length)&&(!filters.pics||p.hasPics)
function toolbar(title,count,filter=false,extra=''){
 const choice=(k,t,on)=>`<button data-act="filter" data-id="${k}">${t}${on?icon('check',16):''}</button>`
 return `<div class="bar"><h1>${title}${count!=null?`<small>${count}</small>`:''}</h1><div class="tools">${extra}
 ${filter?`<button data-act="pop" aria-expanded="false" class="${filtered()?'yellow':''}">${icon('filter',17)}筛选 ${icon('down',14)}</button>
 <div class="pop" hidden>${choice('all','全部类型',filters.type==='all')}${choice('raw','行为短文',filters.type==='raw')}${choice('structured','分段模式',filters.type==='structured')}<hr>${choice('pics','仅看有插图的模式',filters.pics)}</div><i></i>`:''}
 <div class="view">${icoBtn('grid','grid','卡片视图',view==='grid'?'chosen':'')}${icoBtn('list','list','列表视图',view==='list'?'chosen':'')}</div></div></div>`
}
const cards=(items,fn)=>`<div class="grid ${view==='list'?'list':''}">${join(items,fn)}</div>`
function library(){
 let ch=chapters[Number(route.id)-1],one=page==='chapter'&&ch,group=one?[ch]:chapters
 let shown=group.flatMap(c=>c.pats).filter(fits)
 return toolbar(one?'第 '+pad(ch.n)+' 章':'全部模式',shown.length,true)+
 (filtered()?`<div class="scopes"><button data-act="reset">${[filters.type==='raw'?'行为短文':filters.type==='structured'?'分段模式':'',filters.pics?'有插图':''].filter(Boolean).join(' · ')} ${icon('x',15)}</button></div>`:'')+
 join(group,c=>{
  const items=c.pats.filter(fits)
  return items.length?banner(c)+cards(items,p=>card(p)):''
 })+(!shown.length?empty('没有符合条件的模式','请调整筛选条件。','#'+route.path,'重置筛选'):'')+
 (one?chapterLinks(ch):'')
}
function chapterLinks(c){
 return `<div class="foot">${[chapters[c.n-2],chapters[c.n]].map((k,i)=>k?`<a href="${chapter(k)}"><small>${i?'下一章 →':'← 上一章'}</small>${k.name}</a>`:'<span></span>').join('')}</div>`
}
function collection(){
 let items=recent.map(id=>byId[id])
 return toolbar('最近浏览',items.length,false,items.length?'<button data-act="clearRecent">清空记录</button>':'')+
 (items.length?cards(items,o=>card(o,true)):empty('还没有浏览记录','读过的模式、导读和附录会出现在这里。'))
}
const scopes=['全部','模式名称','什么时候使用','如何使用','示例','章节与附录']
function result(o,scope){
 if(scope===5&&o.n||scope>0&&scope<5&&!o.n)return
 const rows=[{text:o.title,label:'',val:8}]
 if(scope!==1){
  if(scope>=2&&scope<=4)rows.length=0
  else{
   if(o.c)rows.push({text:o.c.title+' '+o.c.name,val:0})
   for(const f of o.leadFigures||[])rows.push({text:f.caption,val:1,label:'插图'})
  }
  o.blocks.forEach((k,i)=>{
   if(scope>=2&&scope<=4&&scopes[scope]!==k.label)return
   for(let text of [...k.paras,...k.figures.map(f=>f.caption)])rows.push({text,label:k.label,val:k.label==='它是什么'?4:k.label==='什么时候使用'?3:1,block:i})
  })
 }
 let found=new Set(),best,score=-1
 for(const row of rows){
  const str=row.text.toLowerCase(),matches=terms.filter(w=>str.includes(w))
  if(!matches.length)continue
  matches.forEach(w=>found.add(w))
  const rank=row.val+matches.length*3+(str===route.q.toLowerCase()?8:0)
  if(rank>score){score=rank;best=row}
 }
 if(found.size===terms.length&&best)return {o,score,...(best.val>0&&best.val<8?best:{})}
}
function searchResults(){
 const scope=scopes[route.scope]?Number(route.scope):0
 const choices=scopes.map((s,i)=>linear.map(o=>result(o,i)).filter(Boolean))
 const hits=choices[scope].sort((a,b)=>b.score-a.score)
 return toolbar('搜索结果',hits.length)+`<div class="scopes">${join(scopes,(s,i)=>`<a class="${i===scope?'sel':''}" href="${url('search',{q:route.q,scope:i})}">${s}<small>${choices[i].length}</small></a>`)}</div>`+
 (hits.length?cards(hits,h=>card(h.o,true,h)):empty('没有找到匹配内容','试试更短的关键词，或更换搜索范围。',scope?url('search',{q:route.q}):'#all',scope?'搜索全部内容':'浏览全部模式'))
}
function contents(){
 const line=o=>`<a class="tocLine" href="${article(o)}">${esc(o.title)}${icon('right',16)}</a>`
 return `<div class="bar"><h1>全书目录与附录</h1></div><div class="cover">${logo}<div><h2>${meta.title} · ${meta.edition}</h2><p>${meta.subtitle}　/　${meta.author} 著　 ${meta.translator} 译</p></div></div>
 <div class="toc"><h3>前言与致谢</h3>${join(refs.slice(0,-1),line)}
 ${join(chapters,c=>`<h3><a href="${chapter(c)}">${c.title}${icon('arrow',18)}</a></h3>${join(c.sections,line)}<div class="links">${join(c.pats,p=>`<a href="${article(p)}">${esc(p.title)}</a>`)}</div>`)}
 <h3>附录</h3>${line(refs.at(-1))}</div>`
}


function figure(f){
 let body=''
 if(f.image){
  const [w,h]=dims[f.image],i=gallery.push(f)-1
  body=`<button data-act="zoom" data-id="${i}" aria-label="放大查看 ${esc(f.caption)}"><img src="materials/${f.image}" loading="lazy" width="${w}" height="${h}" alt="${esc(f.caption)}"></button>`
 }
 return `<figure class="${body?'':'missing'}">${body}<figcaption>${highlight(f.caption)}${body?'':' · 仅有图注'}</figcaption></figure>`
}
// Link the first mention of another pattern while preserving search highlighting.
function crossReferences(o){
 if(!o)return
 const targets=patterns.filter(p=>p!==o&&p.title.length>2).sort((a,b)=>b.title.length-a.title.length)
 const used=new Set()
 for(const para of $$('article section p')){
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
 return join(groups,t=>`<p class="${/^[·•]/.test(t)?'bullet':''}">${highlight(t)}</p>`)
}
function bodyContent(k,raw=false){
 const rest=k.figures.slice()
 return join(k.paras,(s,i)=>{
  const n=s.replace(/\s/g,'')
  const html=raw&&!i?`<blockquote>${highlight(s)}</blockquote>`:paragraph(s)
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
 const jumps=struct?join(o.blocks,(k,i)=>`<button data-act="jump" data-id="${i}">${k.label}</button>`):''
 const related=patterns.filter(p=>p!==o&&p.title.length>2&&o.blocks.some(k=>k.paras.some(t=>t.includes(p.title)))).slice(0,8)
 const neighbors=o.n?c.pats:c?c.sections:refs
 const local=join(neighbors,k=>`<a class="${k===o?'current':''}" href="${article(k)}">${esc(k.title)}</a>`)
 return `<div class="bar readbar">
 <div class="crumb"><button data-act="back">${icon('back',17)}返回</button>${icon('right',13)}<a href="${c?chapter(c):'#contents'}">${c?'第 '+c.n+' 章 · '+c.name:'全书目录与附录'}</a><strong>${esc(o.title)}</strong></div>
 <div class="group">${icoBtn('focusSearch','search','搜索全书','focusSearch')}${icoBtn('copy','link','复制链接')}<button class="icon" data-act="font" title="切换字号" aria-label="切换字号">Aa</button>
 ${o.n?`<button class="outline" data-act="addCompare" aria-label="加入模式对比" data-id="${o.id}">${icon('compare',17)}<span>对比</span></button>`:''}</div></div>
 <div class="reader">
 <article><div class="sectionHead">${o.n?svgCache[o.n]:''}<h1>${highlight(o.title)}</h1></div>
 ${jumps?`<div class="quick">${jumps}</div>`:''}
 ${join(o.leadFigures||[],figure)}
 ${join(o.blocks,(k,i)=>`<section id="block${i}">${k.label?`<h2>${k.label}</h2>`:''}${bodyContent(k,raw)}</section>`)}
 ${!o.blocks[0].paras.length?'<p>本节未收录正文。</p>':''}
 ${o.patterns?.length?`<h2>本章模式</h2><div class="links">${join(o.patterns,p=>`<a href="${article(p)}">${esc(p.title)}</a>`)}</div>`:''}
 ${related.length&&o.n?`<h2>文中提到的模式</h2><div class="links">${join(related,p=>`<a href="${article(p)}">${esc(p.title)}</a>`)}</div>`:''}
 <div class="foot">${neighbor(o,-1)}${neighbor(o,1)}</div>
 </article>
 <div class="local">${jumps?'<h4>本文目录</h4>'+jumps:''}<h4>${o.n?'同章模式':c?'章节导读':'前言与附录'}</h4>${local}${c?`<a class="jumpLink" href="${o.n?article(c.sections[0]):chapter(c)}">${o.n?'阅读章节导读':'查看本章模式'} →</a>`:''}</div>
 </div>`
}
function comparePage(){
 const items=compare.map(id=>byId[id])
 const slot=o=>o?`<div class="slot"><a href="${article(o)}">${svgCache[o.n]}<h3>${esc(o.title)}</h3></a>${icoBtn('drop','x','移除模式','','data-id="'+o.id+'"')}</div>`:`<button data-act="pick" class="slot">${icon('plus')}选择模式</button>`
 const fields=partLabels.filter(label=>items.some(o=>o.blocks.some(k=>k.label===label)))
 if(items.some(o=>o.raw.length))fields.push('行为短文')
 const idx=Math.min(Math.max(0,parseInt(route.field)||0),Math.max(0,fields.length-1))
 const cells=items.map(o=>{
  const k=o.blocks.find(b=>b.label===fields[idx]||(!b.label&&fields[idx]==='行为短文'))
  return `<article>${k?(idx===0?join(o.leadFigures||[],figure):'')+bodyContent(k,!!o.raw.length):o.raw.length?'<p>本篇为行为短文。</p>'+bodyContent(o.blocks[0],true):'<p>本篇没有这一小节。</p>'}</article>`
 })
 return `<div class="bar"><h1>模式对比</h1><button data-act="back" class="outline">${icon('back',17)}返回</button></div>
 <div class="pair">${slot(items[0])}${slot(items[1])}</div>
 ${items.length?`<div class="scopes">${join(fields,(s,i)=>`<a href="${url('compare',{field:i})}" class="${idx===i?'sel':''}">${s}</a>`)}</div><div class="pair">${cells.join('')}</div>`:'<div class="empty"><h3>选择两个模式，逐项对照</h3><p>比较使用场景、设计理由、实现方法和示例。</p></div>'}`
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
 <div class="stage"><img alt="${esc(f.caption)}" data-act="plus" src="materials/${f.image}"></div><p>${esc(f.caption)}</p>`
 if(!modal.open)modal.showModal()
}
function render(){
 let [path,q]=location.hash.slice(1).split('?')
 if(!/^[a-z]+(\/[a-z0-9.-]+)?$/.test(path))path='all'
 if(!path)path='all'
 page=path.split('/')[0]
 route={...Object.fromEntries(new URLSearchParams(q)),path,id:path.split('/')[1]}
 terms=[...new Set((route.q||'').trim().toLowerCase().split(/\s+/).filter(Boolean))]
 gallery=[]
 if(page==='read'&&byId[route.id]){
  recent=[route.id,...recent.filter(k=>k!==route.id)].slice(0,50);store('recent',recent)
 }
 sidebar()
 if(document.activeElement!==input||page!=='search')input.value=page==='search'?route.q||'':''
 $('#search kbd').hidden=!!input.value;$('#search button').hidden=!input.value
 main.innerHTML=page==='read'&&byId[route.id]?reader(byId[route.id]):
 page==='compare'?comparePage():page==='contents'?contents():
 page==='search'&&terms.length?searchResults():page==='recent'?collection():library()
 document.title=(page==='read'?byId[route.id]?.title:$('h1')?.firstChild?.textContent)+' · '+meta.title
 document.body.classList.toggle('reading',!!$('.readbar'))
 if(page==='read')crossReferences(byId[route.id])
}
history.scrollRestoration='manual'
function remember(){
 history.replaceState({...history.state,y:scrollY,filters},'')
}
function move(hash,replace=false){
 if(!replace)remember()
 const from=replace||hash===location.hash?history.state?.from:location.hash||'#all'
 if(hash!==location.hash&&!replace)history.pushState({from},'',hash)
 else history.replaceState({from},'',hash)
 if(!hash.startsWith('#read'))filters={type:'all',pics:false}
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
 if(page!=='read'||!$('.readbar'))return
 $('.readbar').classList.toggle('compact',scrollY>$('#top').offsetHeight)
 let current=0
 $$('article section').forEach((s,i)=>{if(s.getBoundingClientRect().top<160)current=i})
 $$('.local button').forEach((el,i)=>el.classList.toggle('here',i===current))
}
function closeSearch(){
 input.blur()
 if(page==='search'&&history.state?.from)history.back()
 else move('#all',true)
}
function doSearch(){
 let q=input.value.trim()
 if(q)move(url('search',{q,...(page==='search'&&route.scope?{scope:route.scope}:{})}),page==='search')
 else if(page==='search')closeSearch()
}
function hint(){
 input.placeholder=innerWidth<440?'搜索全书…':'搜索模式、使用场景或关键词…'
}
hint()
window.addEventListener('resize',hint)
input.addEventListener('input',e=>{if(!e.isComposing)doSearch()})
input.addEventListener('compositionend',doSearch)
input.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){doSearch();input.blur()}})
function setSize(){
 document.documentElement.style.setProperty('--text',size+'px')
}
document.addEventListener('click',e=>{
 let link=e.target.closest('a[href^="#"]'),btn=e.target.closest('[data-act]')
 if(!e.target.closest('.tools')){const pop=$('.pop');if(pop){pop.hidden=true;pop.previousElementSibling.setAttribute('aria-expanded','false')}}
 if(link&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey){e.preventDefault();input.blur();move(link.getAttribute('href'),link.matches('.scopes a'));return}
 if(!btn)return
 const {act,id}=btn.dataset
 switch(act){
 case 'nav':document.body.classList.toggle('navOpen');break
 case 'clear':e.preventDefault();closeSearch();break
 case 'theme':theme=theme==='dark'?'light':'dark';store('theme',theme);applyTheme();break
 case 'random':{
  const choices=patterns.filter(p=>p.id!==route.id)
  move(article(choices[Math.floor(Math.random()*choices.length)]));break
 }
 case 'back':history.state?.from?history.back():move(byId[route.id]?.c?chapter(byId[route.id].c):'#all');break
 case 'up':window.scrollTo({top:0,behavior:'smooth'});break
 case 'pop':{
  let pop=$('.pop');pop.hidden=!pop.hidden;btn.setAttribute('aria-expanded',!pop.hidden);break
 }
 case 'reset':filters={type:'all',pics:false};render();break
 case 'filter':if(id==='pics')filters.pics=!filters.pics;else filters.type=id;render();break
 case 'grid':case 'list':view=act;store('view',view);render();break
 case 'clearRecent':recent=[];store('recent',recent);render();break
 case 'focusSearch':scrollTo(0,0);input.focus();input.select();break
 case 'jump':
  history.replaceState({...history.state,y:null},'',url(route.path,{...(route.q?{q:route.q}:{}),b:id}));jump(id);break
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
  if($('.pop')&&!$('.pop').hidden)$('[data-act="pop"]').click()
  else if(document.body.classList.contains('navOpen'))document.body.classList.remove('navOpen')
  else if(page==='search')closeSearch()
  else if(document.activeElement===input)input.blur()
  else if(page==='read')$('[data-act="back"]').click()
 }
 if(((e.metaKey||e.ctrlKey)&&e.key==='k')||(e.key==='/'&&document.activeElement!==input)){e.preventDefault();input.focus();input.select()}
})
window.addEventListener('popstate',()=>{filters=history.state?.filters||{type:'all',pics:false};input.blur();resetPage()})
window.addEventListener('scroll',track,{passive:true})
$$('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon))
applyTheme();setSize();resetPage()
