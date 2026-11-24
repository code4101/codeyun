import { openAuthorContact } from '@/features/author-contact/useAuthorContact'
import { reactPage } from '@/router/reactPage'
import HomeScreen from './HomeScreen'

export default reactPage(HomeScreen, () => ({ openContact: openAuthorContact }), { fill: true })
