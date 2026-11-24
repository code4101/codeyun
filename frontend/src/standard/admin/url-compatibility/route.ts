import { createElement } from 'react'
import { collectHtmlCompatibility } from '@/router/htmlCompatibility'
import { collectUrlCompatibility } from '@/router/urlCompatibility'
import feedbackEntry from '../../../../attendance-feedback/index.html?raw'
import UrlCompatibility from './UrlCompatibility'

const rules = [
  ...collectUrlCompatibility(),
  ...collectHtmlCompatibility('/attendance-feedback/index.html', feedbackEntry),
]

export default function UrlCompatibilityPage() {
  return createElement(UrlCompatibility, { rules })
}
