export const PAGES = [
  { path: '/', name: 'Operations' },
  { path: '/analytics', name: 'Analytics' },
  { path: '/anomalies', name: 'Anomalies' },
  { path: '/forecasts', name: 'Forecasts' },
  { path: '/ingestion', name: 'Ingestion' },
  { path: '/performance', name: 'Performance' },
  { path: '/system', name: 'System status' },
] as const

const FILTERED: readonly string[] = ['/', '/analytics', '/anomalies', '/forecasts']

/** Pages that share the filters. Those of one alert keep them for the way back. */
export function hasFilters(path: string): boolean {
  return FILTERED.includes(path) || path.startsWith('/anomalies/')
}

/** A forecast always starts where the data ends, so a period cannot be chosen. */
export function hasPeriod(path: string): boolean {
  return path !== '/forecasts'
}
