import {
  createDefaultGallerySortProgram, migrateLegacySortMode, normalizeGallerySortProgram,
  type GallerySortProgram, type GalleryViewMode,
} from '@/features/media/imageGalleryModel'

const prefix = 'image_browser_local_'

export interface GalleryPreferences {
  showSidebar: boolean
  thumbnailScale: number
  sortProgram: GallerySortProgram
  viewMode: GalleryViewMode
}

export function restoreGalleryPreferences(): GalleryPreferences {
  const defaults: GalleryPreferences = {
    showSidebar: true, thumbnailScale: 30,
    sortProgram: createDefaultGallerySortProgram(), viewMode: 'masonry',
  }
  try {
    const savedSidebar = localStorage.getItem(prefix + 'show_sidebar')
    const scale = Number(localStorage.getItem(prefix + 'thumbnail_scale'))
    const savedProgram = localStorage.getItem(prefix + 'sort_program')
    const mode = localStorage.getItem(prefix + 'view_mode')
    const legacySort = localStorage.getItem(prefix + 'sort_mode')
    let sortProgram = migrateLegacySortMode(legacySort)
    if (savedProgram) {
      try { sortProgram = normalizeGallerySortProgram(JSON.parse(savedProgram)) } catch { /* Use the previous default. */ }
    }
    return {
      showSidebar: savedSidebar === null ? defaults.showSidebar : savedSidebar === '1',
      thumbnailScale: scale >= 10 && scale <= 100 ? scale : defaults.thumbnailScale,
      sortProgram,
      viewMode: mode === 'grid' ? 'grid' : defaults.viewMode,
    }
  } catch {
    return defaults
  }
}

export function saveGalleryPreferences(preferences: GalleryPreferences) {
  try {
    localStorage.setItem(prefix + 'show_sidebar', preferences.showSidebar ? '1' : '0')
    localStorage.setItem(prefix + 'thumbnail_scale', String(preferences.thumbnailScale))
    localStorage.setItem(prefix + 'sort_program', JSON.stringify(normalizeGallerySortProgram(preferences.sortProgram)))
    localStorage.setItem(prefix + 'view_mode', preferences.viewMode)
  } catch { /* The browser may block persistent storage. */ }
}
