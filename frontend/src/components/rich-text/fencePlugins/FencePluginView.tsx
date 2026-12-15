import React, { Component, Suspense, lazy, useMemo, type ComponentType, type LazyExoticComponent, type ReactNode } from 'react'
import type { FencePlugin, FencePluginProps } from './types'

const lazyPlugins = new Map<string, LazyExoticComponent<ComponentType<FencePluginProps>>>()

function lazyPlugin(plugin: FencePlugin) {
  let component = lazyPlugins.get(plugin.id)
  if (!component) {
    component = lazy(async () => {
      const loaded = await plugin.load()
      return { default: loaded.default }
    })
    lazyPlugins.set(plugin.id, component)
  }
  return component
}

/** Keep a broken or unavailable plugin from taking down the surrounding markdown document. */
class FencePluginBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

export default function FencePluginView({ plugin, source, language, live, onSourceChange }: {
  plugin: FencePlugin
  source: string
  language: string
  live?: boolean
  onSourceChange?: (source: string) => void
}) {
  const Component = useMemo(() => lazyPlugin(plugin), [plugin])
  const fallback = <pre><code>{source}</code></pre>
  if (live) return fallback
  return <FencePluginBoundary fallback={fallback}>
    <Suspense fallback={fallback}>
      <Component source={source} language={language} live={live} onSourceChange={onSourceChange} />
    </Suspense>
  </FencePluginBoundary>
}
