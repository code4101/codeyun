"""Real-browser docking regression (isolated Chrome, no login or saved user data).
Run against the local Vite server: uv run --with playwright python frontend/tests/dockResize.browser.py
"""
import asyncio,re,urllib.request
from playwright.async_api import async_playwright, expect
async def main():
    source=urllib.request.urlopen('http://localhost:5173/src/startReactNavigation.ts').read().decode()
    react=re.search(r'"([^" ]*/deps/react\.js[^" ]*)"',source).group(1)
    react_dom=re.search(r'"([^" ]*/deps/react-dom_client\.js[^" ]*)"',source).group(1)
    html=f'''<style>html,body,#app{{height:100%;margin:0}}iframe{{border:0;width:100%;height:100%;flex:1}}</style><div id="app"></div><script type="module">
    import React from '{react}'; import ReactDOM from '{react_dom}';
    import {{WorkbenchDock}} from '/src/components/docking/WorkbenchDock.tsx';
    import {{createWorkbenchDockState}} from '/src/components/docking/workbenchDockState.ts';
    const tools = [['left1','L1','left'],['left2','L2','left'],['right','R','right'],['bottom','B','bottom']]
      .map(([id,title,position]) => ({{id,title,position,icon:'document',open:true}}));
    const dock = createWorkbenchDockState(null, tools);
    const frame = () => React.createElement('iframe', {{srcDoc:'<body style="background:#ddd">iframe</body>'}});
    function App() {{
      const {{layout,request}} = React.useSyncExternalStore(dock.subscribe,dock.getSnapshot);
      return React.createElement(WorkbenchDock, {{layout,request,tools,actions:dock,renderTool:frame,renderTitle:()=>null,renderActions:()=>null}}, frame());
    }}
    ReactDOM.createRoot(document.getElementById('app')).render(React.createElement(App));</script>'''
    async with async_playwright() as p:
      browser=await p.chromium.launch(channel='chrome',headless=True)
      try:
        page=await browser.new_page(viewport={'width':1400,'height':900})
        page.on('pageerror',lambda error: print('Browser error:',error))
        await page.route('**/__dock-resize-test',lambda r:r.fulfill(content_type='text/html',body=html))
        await page.goto('http://localhost:5173/__dock-resize-test')
        def resize_edge(side):
          label={'left':'左侧','right':'右侧','bottom':'底部'}[side]
          return page.get_by_role('separator',name=f'调整{label}区域大小',exact=True)
        left_edge=resize_edge('left')
        await left_edge.wait_for()
        await page.wait_for_timeout(500)
        await page.evaluate("document.addEventListener('pointerdown',e=>window.testPointerId=e.pointerId)")
        failures=[]
        for side,dx,dy in [('left',90,0),('right',-80,0),('bottom',0,-60)]:
          region=page.locator('.dock-region.'+side)
          before=await region.bounding_box()
          edge=await resize_edge(side).bounding_box()
          x=edge['x']+edge['width']/2;y=edge['y']+edge['height']/2
          await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+dx,y+dy);await page.mouse.up();await page.wait_for_timeout(100)
          after=await region.bounding_box()
          actual=after['height' if side=='bottom' else 'width']-before['height' if side=='bottom' else 'width']
          expected=abs(dx or dy)
          print(side,actual,'expected',expected)
          if abs(actual-expected)>2:failures.append(side)
          # No mouse button held: moving back must not continue a lost drag.
          await page.mouse.move(x,y);await page.wait_for_timeout(50)
          assert await page.locator('.is-resizing').count()==0,'stuck drag'
        assert not failures,failures
        left=page.locator('.dock-region.left')
        for dx in (25,-25,35,-35):
          before=await left.bounding_box()
          edge=await left_edge.bounding_box()
          x=edge['x']+edge['width']/2;y=edge['y']+edge['height']/2
          await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+dx,y);await page.mouse.up()
          await page.wait_for_timeout(60)
          after=await left.bounding_box()
          assert abs(after['width']-before['width']-dx)<2, 'each press starts a fresh drag'
          await page.mouse.move(x-100,y)
          await page.wait_for_timeout(30)
          assert (await left.bounding_box())['width']==after['width'], 'movement after release must do nothing'
        for end in ('blur','lostpointercapture','missing-up'):
          edge=await left_edge.bounding_box()
          x=edge['x']+edge['width']/2;y=edge['y']+edge['height']/2
          await page.mouse.move(x,y);await page.mouse.down()
          await page.wait_for_timeout(20)
          if end=='blur': await page.evaluate("window.dispatchEvent(new Event('blur'))")
          elif end=='lostpointercapture':
            await page.mouse.move(x+1,y)
            await left_edge.evaluate("handle => handle.releasePointerCapture(window.testPointerId)")
          else: await left_edge.evaluate("handle => handle.dispatchEvent(new PointerEvent('pointermove',{pointerId:window.testPointerId,buttons:0}))")
          await page.wait_for_timeout(60)
          # For lost capture, the browser delivers its notification on the next pointer event.
          await page.mouse.move(x+15,y)
          await page.wait_for_timeout(60)
          assert await page.locator('.is-resizing').count()==0,end
          width=(await left.bounding_box())['width']
          await page.mouse.move(x+50,y);await page.mouse.up();await page.wait_for_timeout(30)
          assert (await left.bounding_box())['width']==width,end
        edge=await left_edge.bounding_box()
        touch=await page.context.new_cdp_session(page)
        try:
          await touch.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':edge['x']+edge['width']/2,'y':edge['y']+edge['height']/2}]})
          await expect(page.locator('.dock-workspace')).to_have_class(re.compile(r'\bis-resizing\b'))
          await touch.send('Input.dispatchTouchEvent',{'type':'touchCancel','touchPoints':[]})
          await expect(page.locator('.dock-workspace')).not_to_have_class(re.compile(r'\bis-resizing\b'))
        finally:
          await touch.detach()
        splitter=page.get_by_role('separator',name='调整L1与L2比例',exact=True)
        edge=await splitter.bounding_box()
        before=await page.locator('[data-dock-tool=left1]').bounding_box()
        x=edge['x']+edge['width']/2;y=edge['y']+edge['height']/2
        await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x,y+45);await page.mouse.up();await page.wait_for_timeout(60)
        after=await page.locator('[data-dock-tool=left1]').bounding_box()
        assert abs(after['height']-before['height']-45)<2, 'internal splitter over iframe'
        print('PASS: repeated drag, release, cancel, lost capture, blur and internal splitter')
        # The default workspace adapts to its container, including device rotation.
        for width in (390, 600, 320):
          await page.set_viewport_size({'width':width,'height':844})
          await page.locator('.mobile-tools-bar').wait_for(state='visible')
          buttons=page.locator('[data-mobile-tool]')
          assert await buttons.count()==4
          assert not await page.locator('.mobile-tool-overlay').is_visible()
          await buttons.nth(0).click()
          panel=page.locator('.mobile-tool-panel')
          await panel.wait_for(state='visible')
          bounds=await panel.bounding_box()
          assert bounds['width']<=width and bounds['x']>=0
          assert await page.locator('.reader-content > section').get_attribute('inert') is not None
          await buttons.nth(1).click()
          assert await panel.get_attribute('aria-label')=='L2'
          await page.get_by_role('button',name='关闭工具',exact=True).click()
          assert not await panel.is_visible()
          assert await buttons.nth(1).evaluate('(el)=>el===document.activeElement')
          await buttons.nth(0).click()
          await page.keyboard.press('Escape')
          assert not await panel.is_visible()
          assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
          await page.set_viewport_size({'width':1400,'height':900})
          await page.locator('.mobile-tools-bar').wait_for(state='detached')
          assert await page.locator('.dock-region.left').is_visible()
        print('PASS: default mobile tools at 320/390/600px, switching, close, Escape, focus and rotation')
      finally:await browser.close()
asyncio.run(main())
