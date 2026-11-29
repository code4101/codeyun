/// <reference types="vite/client" />

declare module 'lunar-javascript' {
  export const Solar: any;
  export const HolidayUtil: any;
}

declare module 'turndown' {
  export default class TurndownService {
    constructor(options?: {
      headingStyle?: 'atx' | 'setext'
      codeBlockStyle?: 'fenced' | 'indented'
      br?: string
    })
    addRule(name: string, rule: {
      filter: string | string[] | ((node: HTMLElement) => boolean)
      replacement: (content: string, node: HTMLElement) => string
    }): this
    turndown(html: string | HTMLElement): string
  }
}
declare module '*.vue' {
  import type { Component } from 'vue'
  const component: Component
  export default component
}
