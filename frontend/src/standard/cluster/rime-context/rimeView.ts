export type CorpusView = 'articles' | 'index' | 'weight'
export type RimeView = CorpusView | 'config' | 'perf'

export function rimeView(value: unknown): RimeView {
  if (value === 'index' || value === 'weight' || value === 'config' || value === 'perf') return value
  return 'articles'
}
