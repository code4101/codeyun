/** Packages resolved from CodeYun's frontend/node_modules at build time (see build.py). */
declare module 'mermaid' {
  const mermaid: unknown
  export default mermaid
}

declare module '@visimer/core' {
  export class MermaidWysiwygEditor {
    constructor(options?: { code?: string })
    readonly code: string
    setCode(code: string, origin?: string): void
    on(event: 'change', listener: (payload: { code: string; origin: string }) => void): () => void
  }
}

declare module '@visimer/dom' {
  export class MermaidCanvasView {
    constructor(options: {
      editor: import('@visimer/core').MermaidWysiwygEditor
      container: HTMLElement
      mermaid: unknown
      mermaidConfig?: Record<string, unknown>
      accentColor?: string
      readOnly?: boolean
      panZoom?: boolean
    })
    on(event: 'render', listener: (payload: { ok: boolean; error?: string }) => void): () => void
    setReadOnly(readOnly: boolean): void
    destroy(): void
  }
}
