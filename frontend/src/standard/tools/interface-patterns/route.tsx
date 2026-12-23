import React from 'react'
import './interfacePatterns.css'

export default function InterfacePatternsPage() {
  return <main className="interface-patterns-tool">
    <iframe
      className="interface-patterns-frame"
      src="/interface-patterns/index.html"
      title="界面设计模式"
      allow="clipboard-write"
    />
  </main>
}
