export const PAGES = [
  { path: '/', name: 'Operations' },
  { path: '/analytics', name: 'Analytics' },
  { path: '/system', name: 'System status' },
] as const

/** Pages that share the filters for days and places. */
export const PLACE_PAGES: readonly string[] = ['/', '/analytics']
