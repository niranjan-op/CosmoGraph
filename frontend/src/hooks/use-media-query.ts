import { useSyncExternalStore } from 'react'

/**
 * SSR-safe media query subscription hook using useSyncExternalStore
 * for adapting component structure (e.g. inline sidebars vs. slide-over Sheets)
 * across form factors without cascading effect renders.
 */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onStoreChange) => {
      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        return () => {}
      }
      const mql = window.matchMedia(query)
      mql.addEventListener('change', onStoreChange)
      return () => {
        mql.removeEventListener('change', onStoreChange)
      }
    },
    () => {
      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        return false
      }
      return window.matchMedia(query).matches
    },
    () => false,
  )
}
