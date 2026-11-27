import React from 'react'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import type { AnnotationSceneGraph, SceneRelationTab } from './annotationControls'
import { SceneRelationGraph } from './SceneRelationGraph'

const tabs: ReadonlyArray<{ value: SceneRelationTab; label: string }> = [
  { value: 'recognition', label: '识别结构' },
  { value: 'jump', label: '跳转流转' },
]

export default function SceneRelationPanel({ entryId, graph }: { entryId: string; graph: AnnotationSceneGraph }) {
  const { height, resizing, separator } = useCatalogPaneHeight({
    storageKey: `fanxiu.dataAnnotation.sceneRelationGraphHeight.v1:${entryId || 'default'}`,
    minimum: 128,
    adaptiveHeight: () => 224,
    maximumHeight: viewport => Math.max(180, Math.floor(viewport * 0.55)),
  })
  const resizingClass = resizing ? ' is-resizing' : ''

  return <>
    <section className={`scene-relation-graph${resizingClass}`} style={{ height, minHeight: height }}>
      <div className="scene-relation-tabs" role="tablist" aria-label="图结构类型">
        {tabs.map(({ value, label }) => <button key={value} type="button" role="tab"
          className={`scene-relation-tab${graph.tab === value ? ' is-active' : ''}`}
          aria-selected={graph.tab === value} onClick={() => graph.selectTab(value)}>{label}</button>)}
      </div>
      <div className="scene-relation-flow">
        <SceneRelationGraph key={graph.graphKey} nodes={graph.nodes} edges={graph.edges} layoutReady={graph.layoutReady}
          onSelectNode={node => { void graph.selectNode(node) }} onSelectEdge={graph.selectEdge} />
      </div>
      {!graph.edges.length && <div className="scene-relation-empty">{graph.emptyText}</div>}
    </section>
    <div className={`scene-relation-resizer${resizingClass}`} title="拖拽调整图结构高度"
      role="separator" aria-label="图结构高度" aria-orientation="horizontal" tabIndex={0}
      {...separator}
      onPointerDown={event => { event.preventDefault(); separator.onPointerDown(event) }}
      onKeyDown={event => { event.stopPropagation(); separator.onKeyDown(event) }} />
  </>
}
