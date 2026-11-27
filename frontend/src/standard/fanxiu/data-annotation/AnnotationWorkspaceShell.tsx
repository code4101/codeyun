import React, { useMemo } from 'react'
import type { AnnotationShellState, AnnotationShellTarget } from './annotationShell'
import './annotationWorkspaceShell.css'

const contents = { display: 'contents' } as const

export function AnnotationWorkspaceShell({ state, bindTarget }: {
  state: AnnotationShellState
  bindTarget: (slot: AnnotationShellTarget, node: HTMLDivElement | null) => void
}) {
  const refs = useMemo(() => {
    const bind = (slot: AnnotationShellTarget) => (node: HTMLDivElement | null) => bindTarget(slot, node)
    return {
      live: bind('live'), toolbar: bind('toolbar'), assetTree: bind('assetTree'), recognitionTree: bind('recognitionTree'),
      details: bind('details'), screenshot: bind('screenshot'), shapeTree: bind('shapeTree'), inspector: bind('inspector'),
      sceneGraph: bind('sceneGraph'),
    }
  }, [bindTarget])
  const { recognition, menu } = state

  return <div className="game-window-page">
    <section className="stage-pane">
      <div className="workspace">
        <div className="viewer-pane">
          <div className="live-workspace">
            <div ref={refs.live} style={contents} />
            <aside className="annotation-panel" style={state.panelStyle}>
              <div ref={refs.toolbar} style={contents} />
              {recognition ? <div className="recognition-ops-panel">
                {recognition.status === 'error' ? <div className="recognition-ops-error" role="alert">{recognition.error}</div>
                  : recognition.status === 'loading' ? <div className="recognition-ops-empty" role="status">计算中</div>
                    : recognition.status === 'missing' ? <div className="recognition-ops-empty">
                      全量匹配矩阵未生成，当前无法判断 match 异常
                    </div> : <>
                      {recognition.missing && <div className="recognition-ops-cache-note">
                        识别矩阵未生成；下方仍显示运行中已留存的问题
                      </div>}
                      <div className="recognition-ops-tree-wrap">
                        <div ref={refs.recognitionTree} style={contents} />
                        {!recognition.hasIssues && <div className="recognition-ops-empty">暂无异常</div>}
                      </div>
                    </>}
              </div> : <div key="asset-tree" ref={refs.assetTree} className="asset-tree-scroll" />}
              {menu && <div className="asset-context-menu" style={{ left: menu.x, top: menu.y }}
                onClick={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
                {menu.reset && <button type="button" onClick={menu.reset}>重置帧</button>}
                {menu.remove && <button type="button" className="is-danger" onClick={menu.remove}>删除</button>}
              </div>}
            </aside>
          </div>
          <section className="annotation-workbench">
            <div ref={refs.details} style={contents} />
            {state.editor === 'image' ? <div className="annotation-editor">
              <div className="annotation-main-row">
                <div ref={refs.screenshot} style={contents} />
                <div ref={refs.shapeTree} className="shape-tree-scroll" style={state.panelStyle} />
              </div>
              {state.showInspector && <div ref={refs.inspector} style={contents} />}
            </div> : state.editor === 'empty' && <div className="annotation-empty">选择一个图片节点后编辑标注</div>}
            {state.showSceneGraph && <div ref={refs.sceneGraph} className="scene-relation-host" />}
          </section>
        </div>
      </div>
    </section>
  </div>
}
