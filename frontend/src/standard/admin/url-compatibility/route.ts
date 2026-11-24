import { useRouter } from 'vue-router'
import { reactPage } from '@/router/reactPage'
import { collectHtmlCompatibility, collectUrlCompatibility } from '@/router/urlCompatibility'
import feedbackEntry from '../../../../attendance-feedback/index.html?raw'
import UrlCompatibility from './UrlCompatibility'

export default reactPage(UrlCompatibility, () => ({
  rules: [
    ...collectUrlCompatibility(useRouter()),
    ...collectHtmlCompatibility('/attendance-feedback/index.html', feedbackEntry),
  ],
}))
