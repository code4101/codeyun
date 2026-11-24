import { createElement } from 'react'
import { openAuthorContact } from '@/features/author-contact/useAuthorContact'
import HomeScreen from './HomeScreen'

export default function HomePage() {
  return createElement(HomeScreen, { openContact: openAuthorContact })
}
