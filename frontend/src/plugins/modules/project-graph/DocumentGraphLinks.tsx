export interface DocumentGraphLinksProps {
  graphs: { id: string; title: string }[]
  href?: (id: string) => string
}

function graphHref(id: string, href: DocumentGraphLinksProps['href']) {
  const fallback = `/notes/project-graph?doc=${encodeURIComponent(id)}`
  try { return href?.(id) || fallback } catch { return fallback }
}

/** A broken link resolver falls back to the canonical graph URL. */
export function DocumentGraphLinks({ graphs, href }: DocumentGraphLinksProps) {
  if (!graphs.length) return null
  return <div className="share-graphs">
    <span>引用它的图</span>
    {graphs.map(graph => <a key={graph.id} href={graphHref(graph.id, href)} target="_blank" rel="noopener">{graph.title}</a>)}
  </div>
}
