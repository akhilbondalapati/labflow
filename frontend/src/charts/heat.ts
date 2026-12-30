import type { Throughput } from '../types/api'

export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const HOURS = Array.from({ length: 24 }, (_, hour) => hour)
/** An answer has at most 5,000 points, which is what the API allows. */
export const MAX_HOURLY_DAYS = Math.floor(5000 / 24)

/**
 * Tests that arrive per hour of the week, on average. A period of ten days has some weekdays
 * twice, so sums would be misleading. Null means that the period has no such weekday.
 */
export function weekOf(points: Throughput['series'][number]['points']): (number | null)[][] {
  const sums = WEEKDAYS.map(() => HOURS.map(() => ({ tests: 0, days: 0 })))
  for (const { start, arrived } of points) {
    const time = new Date(start)
    const cell = sums[(time.getUTCDay() + 6) % 7]?.[time.getUTCHours()]
    if (!cell) continue
    cell.tests += arrived
    cell.days += 1
  }
  return sums.map((hours) => hours.map(({ tests, days }) => (days ? tests / days : null)))
}
