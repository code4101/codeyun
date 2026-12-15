import { Component, Suspense, lazy, type ComponentType, type LazyExoticComponent, type ReactNode } from 'react'
import { CodeBlockPlugin, CodeLinePlugin, CodeSyntaxPlugin } from '@platejs/code-block/react'
import { all, createLowlight } from 'lowlight'
import type { TCodeBlockElement } from 'platejs'
import type { PlateElementProps } from 'platejs/react'
import { CodeBlockElement, CodeLineElement, CodeSyntaxLeaf } from '@/components/ui/code-block-node'
import { resolveCodeBlockPlugin, type CodeBlockPlugin as MarkdownCodeBlockPlugin } from './plateCodeBlockPlugins'

const lowlight = createLowlight(all)
const lazyPlugins = new Map<string, LazyExoticComponent<ComponentType<PlateElementProps<TCodeBlockElement>>>>()

function lazyPlugin(plugin: MarkdownCodeBlockPlugin) {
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

/** Keep a broken diagram plugin from taking down the whole Markdown editor. */
class CodeBlockPluginBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

/** Render registered language plugins and keep ordinary code blocks on upstream's component. */
function MarkdownCodeBlockElement(props: PlateElementProps<TCodeBlockElement>) {
  const plugin = resolveCodeBlockPlugin(props.element.lang)
  if (!plugin) return <CodeBlockElement {...props} />
  const PluginComponent = lazyPlugin(plugin)
  const fallback = <CodeBlockElement {...props} />
  return <CodeBlockPluginBoundary fallback={fallback}>
    <Suspense fallback={fallback}>
      <PluginComponent {...props} />
    </Suspense>
  </CodeBlockPluginBoundary>
}

export const CodeYunMarkdownCodeBlockKit = [
  CodeBlockPlugin.configure({
    node: { component: MarkdownCodeBlockElement },
    options: { lowlight },
    shortcuts: { toggle: { keys: 'mod+alt+8' } },
  }),
  CodeLinePlugin.withComponent(CodeLineElement),
  CodeSyntaxPlugin.withComponent(CodeSyntaxLeaf),
]
