import asyncio,re,urllib.request,time,statistics
from playwright.async_api import async_playwright,expect
async def main():
 source=urllib.request.urlopen('http://localhost:5173/src/components/VuePlateEditorHost.ts').read().decode()
 vue=re.search(r'"([^" ]*/deps/vue.js[^" ]*)"',source).group(1)
 html='''<style>html,body,#app{height:100%;margin:0}.host{height:100%;display:flex;flex-direction:column}</style><div id="app"></div><script type="module">
 import {createApp,h,ref} from 'VUE';import Tool from '/src/plugins/modules/project-graph/NodeDetailsTool.vue';
 window.created=0;window.saved=[];window.release=null;
 createApp({setup(){const node=ref({id:'n0',title:'New',value:[]}),tool=ref();
 window.select=i=>node.value={id:'n'+i,title:'New',value:[]};window.enter=()=>tool.value.toggleMode();
 const host={graphId:'latency-'+crypto.randomUUID(),create:async()=>{window.created++;return await new Promise(resolve=>window.release=resolve)},save:async(id,value)=>window.saved.push(value)};
 return()=>h('div',{class:'host'},[h(Tool,{ref:tool,node:node.value,pendingHost:host,warmEditor:true})]);}}).mount('#app');</script>'''.replace('VUE',vue)
 async with async_playwright() as p:
  browser=await p.chromium.launch(channel='chrome',headless=True,args=['--no-proxy-server'])
  try:
   page=await browser.new_page();await page.route('**/__first-edit-test',lambda r:r.fulfill(content_type='text/html',body=html));await page.goto('http://localhost:5173/__first-edit-test')
   frame=page.frame_locator('iframe');await frame.locator('[data-slate-editor][contenteditable=false]').wait_for(state='attached',timeout=60000)
   assert await page.evaluate('window.created')==0
   original=await page.locator('iframe').get_attribute('src');times=[]
   for i in range(3):
    await page.evaluate('i=>window.select(i)',i);start=time.perf_counter();await page.evaluate('window.enter()')
    await expect(frame.locator('[data-slate-editor][contenteditable=true]')).to_be_visible(timeout=2000);times.append((time.perf_counter()-start)*1000)
    assert await page.locator('iframe').get_attribute('src')==original
    if i<2:await page.evaluate('window.enter()')
   body=frame.locator('[data-slate-editor]');await body.click();await page.keyboard.type('local first');await page.wait_for_function('window.created===1');await page.keyboard.type(' while creating')
   assert await body.inner_text()=='local first while creating'
   assert not await page.evaluate('window.saved.length')
   print('PASS: warmed iframe reused, editable before allocation, typing during stalled creation; edit latency ms %.1f +/- %.1f'% (statistics.mean(times),statistics.stdev(times)))
  finally:await browser.close()
asyncio.run(main())
