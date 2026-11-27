/**
 * Tool Panel 框架（工具面板框架）——通用 UI 术语与代码入口。
 *
 * 名称约定：用户在 CodeYun / PGraph 界面语境中说“Tool Panel”，默认指这整套框架，
 * 包括工具面板、主内容视图、Tab、菜单命令与布局交互；明确说“某个工具面板”时才指局部组件。
 * 这是项目约定名称，现有“工作台（Workbench）”沿用为同一框架的称呼。
 *
 * 核心元素：Tool 是辅助任务的功能单元；Tab 是视图切换入口；Panel 是内容承载与布局单元。
 * 工具面板（Tool Panel）承载目录、搜索、对话等工具视图，可在周边停靠区组织。
 * 主内容区承载主要任务，可以采用单视图、标签式多视图或分栏；Tab panel 指标签对应的内容面板。
 * 菜单栏、标签栏、工具区按场景选用；单视图、无菜单栏等都是同一框架的配置。
 * 停靠、分栏、浮层和窄屏适配是呈现方式，具体能力以共享组件及业务装配实现为准。
 *
 * 工作区（Workspace）：按浏览器、账号在本地保存打开资源、活动标签、排列及布局状态；内容数据由服务端保存。
 * 视图（View）：一个内容或功能展示单元；中央标签可承载正文、PG 画布、书架、设置等，
 * 不要求绑定文件。工具视图（Tool View）放在周边停靠区，辅助导航或处理当前内容。
 *
 * 当前框架由以下组件组合，尚无单一 Workbench.vue：
 * - 本目录 WorkspaceMenuView.tsx / EditorTabsView.tsx：顶层菜单与中央标签。
 * - ../docking/WorkbenchDock.tsx / workbenchDockState.ts：活动栏、工具停靠与分栏布局。
 * - ../resource-explorer/ResourceExplorerView.tsx：可复用资源目录树。
 * - 布局模型与几何计算来自 ../lingnet/lingnet/web/workbench/ 的共享实现
 *   （路径相对 CodeYun 仓库根目录）。独立灵网的 Vue 停靠视图保存在其 standalone/workbench。
 * - ../../standard/library/library/ReaderWorkspace.tsx：图书馆的业务装配入口。
 * - ../../plugins/modules/project-graph/GraphWorkspace.tsx：PG 的业务装配入口。
 *
 * 修改框架交互时先定位共享组件，再检查受影响的业务入口；格式解析、保存与权限归业务层。
 * 现有 Editor/Reader/Workspace 命名兼容保留，不代表另有一套 UI；工作台也不是仓库/目录工作区。
 */
import { dockSides, dockSideLabels, type DockLayout } from '@/components/docking/dockLayout'
import type { WorkbenchDockState } from '@lingnet/workbench/dockStore'

/** 工作台菜单描述；命令由业务装配层或当前内容视图执行。 */
export interface WorkspaceMenuItem {
  id: string
  label: string
  disabled?: boolean
  disabledReason?: string
  separator?: boolean
  children?: WorkspaceMenuItem[]
}

/** 工作区布局命令统一由“窗口”菜单提供。 */
export function dockWindowLayoutItems(layout: DockLayout): WorkspaceMenuItem[] {
  return [
    { id: 'layout-regions', label: '区域', children: dockSides.map(side => ({
      id: `layout:region:${side}`,
      label: `${layout.regions[side].visible ? '✓ ' : ''}${dockSideLabels[side]}`,
    })) },
    { id: 'layout:reset', label: '恢复默认布局' },
  ]
}

export function dockWindowMenuItems(dock: Pick<WorkbenchDockState, 'getSnapshot'>): WorkspaceMenuItem[] {
  return dockWindowLayoutItems(dock.getSnapshot().layout)
}

export function executeDockWindowCommand(dock: Pick<WorkbenchDockState, 'reset' | 'toggleRegion'>, id: string): boolean {
  if (id === 'layout:reset') { dock.reset(); return true }
  const side = dockSides.find(side => id === `layout:region:${side}`)
  if (side) { dock.toggleRegion(side); return true }
  return false
}
