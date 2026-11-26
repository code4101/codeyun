import React, { Fragment } from 'react'
import { RouteLink } from '@/router/RouteLink'
import type { RouteNavigation } from '@/router/reactRoute'
import { paperAppearance } from './paperAppearance'
import PaperBadgesView from './PaperBadgesView'
import type { PaperMeta } from './paperMeta'
import './paperHead.css'

export interface PaperMetaHeaderProps {
  meta?: PaperMeta | null
  affiliations?: string[]
  authorGroups?: string[]
  url?: string
  lang?: 'en' | 'zh' | 'both'
  navigation: Pick<RouteNavigation, 'resolve' | 'push'>
}

export function PaperMetaHeader({ meta, navigation, affiliations = [], authorGroups, url, lang = 'zh' }: PaperMetaHeaderProps) {
  // Ignore punctuation-only author tokens from arXiv.
  const authors = (meta?.authors ?? []).filter(author => /\w/.test(author))
  const appearance = paperAppearance(meta?.metrics, meta?.venue, meta?.published)
  function bilingual(english: string, chinese?: string | null) {
    const other = chinese && chinese !== english ? (lang === 'en' ? chinese : english) : undefined
    return <><span title={other}>{lang === 'en' ? english : chinese || english}</span>
      {lang === 'both' && other && <span className="en" title={chinese!}> {english}</span>}</>
  }
  return <div className="paper-metadata">
    {!!authorGroups?.length && <p className="author-groups">{authorGroups.join(' · ')}</p>}
    {authors.length > 0 && <p className="authors">{authors.map((author, index) => {
      const person = meta?.people?.authors?.[author]
      const name = bilingual(author, person?.zh)
      return <Fragment key={`${author}:${index}`}>
        {index > 0 && ', '}
        {person?.id ? <RouteLink navigation={navigation} className="author-link"
          to={`/paper-research/authors/${encodeURIComponent(person.id)}`}>{name}</RouteLink> : <span>{name}</span>}
      </Fragment>
    })}</p>}
    {affiliations.length > 0 && <p className="affs">{affiliations.map((name, index) => <Fragment key={`${name}:${index}`}>
      {index > 0 && ' · '}{bilingual(name, meta?.people?.affiliations?.[name])}
    </Fragment>)}</p>}
    {meta && <p className="pub">
      <a href={url || `https://arxiv.org/abs/${meta.arxiv}`} target="_blank" rel="noopener">arXiv:{meta.arxiv}</a>
      <span>{meta.published} 首发{meta.version > 1 && `，v${meta.version} 更新于 ${meta.updated}`}</span>
    </p>}
    <div className="publication">
      {meta?.venue && <a className="venue" href={meta.venue.url} target="_blank" rel="noopener"
        style={appearance.style} title={appearance.title}>{meta.venue.name}
        {meta.venue.workshop && !/workshop/i.test(meta.venue.name) && <span className="tag">Workshop</span>}
      </a>}
      {meta?.metrics && <PaperBadgesView metrics={meta.metrics} venue={meta.venue} hideVenueBadges />}
    </div>
    {!meta?.venue && meta?.venue_checked && <p className="venue none">未查到正式发表，目前是 arXiv 预印本（{meta.venue_checked} 查）</p>}
  </div>
}
