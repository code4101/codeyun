import React, { type ComponentProps } from 'react'
import { createRoot } from 'react-dom/client'
import { StandardPagination } from '@/components/StandardPagination'

type PaginationProps = Omit<ComponentProps<typeof StandardPagination>, 'showPageSize'>

export function mountSheetPagination(host: HTMLElement) {
  const root = createRoot(host)
  return {
    render(props: PaginationProps) { root.render(<StandardPagination {...props} showPageSize={false} />) },
    dispose() { root.unmount() },
  }
}
