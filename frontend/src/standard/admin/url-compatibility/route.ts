import { createElement, useMemo } from 'react'
import { collectHtmlCompatibility } from '@/router/htmlCompatibility'
import type { ReactRouteServices } from '@/router/reactRoute'
import feedbackEntry from '../../../../attendance-feedback/index.html?raw'
import UrlCompatibility from './UrlCompatibility'

export default function UrlCompatibilityPage({ getRegisteredRedirects }: ReactRouteServices) {
  const rules = useMemo(() => [
    ...getRegisteredRedirects(),
    ...collectHtmlCompatibility('/attendance-feedback/index.html', feedbackEntry),
  ], [getRegisteredRedirects])
  return createElement(UrlCompatibility, { rules })
}
