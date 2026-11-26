import type { PaperMetrics } from './paperBadges'

export interface PaperVenue { name: string; url?: string; source: string; workshop?: boolean }
export interface PaperAuthorLink { id?: string; zh?: string | null; url?: string | null; role?: string | null; checked?: string }
export interface PaperPeople { affiliations?: Record<string, string>; authors?: Record<string, PaperAuthorLink> }
export interface PaperMeta {
  arxiv: string
  version: number
  published: string
  updated: string
  title?: string
  authors?: string[]
  venue?: PaperVenue | null
  venue_checked?: string
  metrics?: PaperMetrics | null
  people?: PaperPeople | null
}
