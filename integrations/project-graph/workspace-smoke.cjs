/** Actual React workspace + real isolated API. No production app or credentials.
 * node workspace-smoke.cjs <server-manifest> <playwright-module> <temp-output>
 */
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),path=require('node:path');
const {startWorkspaceFixture,waitForGraphCollaboration}=require('./workspace-fixture.cjs');
const [manifest,playwrightModule,output]=process.argv.slice(2);
async function main(){
 const fixture=await startWorkspaceFixture(manifest,output);
 const {url,tokens,origin}=fixture;
 const {chromium}=require(playwrightModule),browser=await chromium.launch({channel:'chrome',headless:true}),pages=[],errors=[];
 const title='宿主分享验收-'+Date.now();
 const response=await fetch(url+'/api/project-graph/files',{method:'POST',headers:{Authorization:'Bearer '+tokens['1'],'Content-Type':'application/json'},body:JSON.stringify({title})});
 assert.ok(response.ok);const rid=(await response.json()).id;
 const frame=p=>p.frames().find(f=>f.url().includes('embed.html'));
 async function open(user){const context=await browser.newContext({viewport:{width:1500,height:1000}}),page=await context.newPage();pages.push(page);page.on('pageerror',e=>{errors.push(String(e));console.error('Browser error:',String(e))});page.on('console',m=>{if(m.type()==='error')console.error('Console:',m.text())});await page.goto(`${origin}/fixture-workspace?user=${user}&doc=${rid}`);await page.getByTitle('ProjectGraph 编辑器').waitFor();await page.frameLocator('iframe[title="ProjectGraph 编辑器"]').locator('canvas').waitFor({timeout:60000});return page;}
 async function menu(page,label){await page.getByRole('treeitem').filter({hasText:title}).click({button:'right'});await page.getByRole('menuitem',{name:label,exact:true}).click();}
 try{
  const owner=await open(1);
  await frame(owner).locator('canvas').dblclick({position:{x:420,y:320}});await frame(owner).locator('textarea').fill('宿主节点');await owner.keyboard.press('Escape');await owner.waitForTimeout(1200);
  await owner.locator('[data-dock-rail] [aria-label="正文"]').click();
  const noteFrame=page=>page.frameLocator('[data-dock-tool="details"] iframe[title="Plate 正文编辑器"]:visible');
  const bodyEditor=(editable)=>noteFrame(owner).locator(`[data-slate-editor][contenteditable="${editable}"]`);
  await owner.getByRole('button',{name:'阅读模式',exact:true}).waitFor();
  assert.equal(await owner.locator('.details-times').count(),0,'reading hides edit metadata');
  assert.equal(await noteFrame(owner).getByRole('button',{name:'插入图片',exact:true}).count(),0,'reading hides editing tools');
  await owner.getByRole('button',{name:'阅读模式',exact:true}).click();
  await bodyEditor(true).waitFor();
  const nodeTimes=owner.locator('.details-times');await nodeTimes.waitFor();
  assert.equal(await nodeTimes.locator('time').count(),2,'node audit dates reach the actual React sidebar');
  assert.ok((await nodeTimes.innerText()).includes('编辑'));
  const bodyText='阅读模式切换保留正文';
  const attachBody=owner.waitForResponse(r=>r.request().method()==='POST' && /\/nodes\/[^/]+\/document$/.test(r.url()));
  const persistBody=owner.waitForResponse(r=>r.request().method()==='PUT' && r.url().includes('/api/note-docs/')
    && r.request().postData()?.includes(bodyText));
  await bodyEditor(true).pressSequentially(bodyText);
  const attached=await attachBody;
  assert.ok(attached.ok(),await attached.text());
  const {documentId}=await attached.json();
  const saved=await persistBody;
  assert.ok(saved.ok(),await saved.text());
  await owner.locator('.details-ref').filter({hasText:`#${documentId}`}).waitFor();
  await owner.getByRole('button',{name:'编辑模式',exact:true}).click();
  await bodyEditor(false).waitFor();
  const persisted=await fetch(url+`/api/note-docs/${documentId}`,{headers:{Authorization:'Bearer '+tokens['1']}}).then(r=>r.json());
  assert.match(persisted.content,/阅读模式切换保留正文/,'switching back to reading saves the linked document');
  await owner.reload();await owner.frameLocator('iframe[title="ProjectGraph 编辑器"]').locator('canvas').waitFor({timeout:60000});
  await frame(owner).locator('canvas').click({position:{x:420,y:320}});
  await noteFrame(owner).getByText('阅读模式切换保留正文',{exact:true}).waitFor();
  await owner.screenshot({path:path.join(output,'reading-mode.png')});
  await menu(owner,'分享权限…');const dialog=owner.getByRole('dialog');
  async function grant(section) {
    await dialog.getByRole('region',{name:section,exact:true}).getByRole('combobox').fill('test2');
    await owner.getByRole('option',{name:'测试用户2（test2）',exact:true}).click();
    await dialog.getByRole('region',{name:section,exact:true}).getByRole('button',{name:new RegExp('移除'+section+'权限.*测试用户2')}).waitFor();
  }
  await grant('查看');
  await dialog.getByRole('button',{name:'关闭',exact:true}).click();
  const viewer=await open(2);assert.equal(await frame(viewer).locator('html.codeyun-readonly').count(),1,'share defaults to viewer');
  const forbidden=await fetch(url+`/api/note-docs/${documentId}`,{
    method:'PUT',headers:{Authorization:'Bearer '+tokens['2'],'Content-Type':'application/json'},
    body:JSON.stringify({content:persisted.content}),
  });
  assert.equal(forbidden.status,403,'viewer document writes are rejected by the fixture API');
  const viewerCanvas=frame(viewer).locator('canvas'),viewerBox=await viewerCanvas.boundingBox();
  await viewerCanvas.click({position:{x:viewerBox.width/2,y:viewerBox.height/2}});
  await viewer.locator('[data-dock-rail] [aria-label="正文"]').click();
  await noteFrame(viewer).getByText('阅读模式切换保留正文',{exact:true}).waitFor();
  assert.equal(await viewer.getByRole('button',{name:'阅读模式',exact:true}).count(),0,'viewer cannot enter edit mode');
  await menu(owner,'分享权限…');await grant('编辑');
  await dialog.getByRole('button',{name:'关闭',exact:true}).click();
  await viewer.reload();await viewer.frameLocator('iframe[title="ProjectGraph 编辑器"]').locator('canvas').waitFor({timeout:60000});
  assert.equal(await frame(viewer).locator('html.codeyun-readonly').count(),0,'editor grant reaches iframe');
  await menu(owner,'启用多人协作');await waitForGraphCollaboration(owner);
  await viewer.reload();await waitForGraphCollaboration(viewer,'visible');
  await owner.screenshot({path:path.join(output,'workspace-sharing.png')});
  await viewer.close();await owner.waitForTimeout(300);
  const disabledResponse=owner.waitForResponse(r=>r.url().endsWith(`/${rid}/collaboration`)&&r.request().method()==='DELETE');
  await menu(owner,'结束协作并保存为普通文件');
  const disabled=await disabledResponse;assert.equal(disabled.status(),200,await disabled.text());
  await owner.locator('main.graph-workspace[aria-busy="false"]').waitFor();
  await owner.frameLocator('iframe[title="ProjectGraph 编辑器"]').locator('canvas').waitFor({timeout:60000});
  assert.equal(await frame(owner).locator('.codeyun-collaboration:visible').count(),0,'a lone owner sees the ordinary editor');
  assert.deepEqual(errors,[]);
  await fs.writeFile(path.join(output,'result.json'),JSON.stringify({passed:true,resourceId:rid,checks:['actual GraphWorkspace','default reading hides metadata and toolbar','editing then reading preserves body after reload','viewer cannot enter editing','share dialog','viewer/editor role','enable collaboration','disable collaboration preserves ordinary file']},null,2));
  console.log('PASS: real React workspace share dialog, viewer/editor roles, collaboration enable/disable and iframe bridge');
 }catch(error){for(let i=0;i<pages.length;i++)if(!pages[i].isClosed()){await pages[i].screenshot({path:path.join(output,`failure-${i}.png`)});console.error('PAGE',i,await pages[i].locator('body').innerText());}throw error;}
 finally{await browser.close();await fixture.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1});
