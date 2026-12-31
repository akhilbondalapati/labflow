import type { Place } from '../filters/filters'
import type { FilterOptions, Forecasts, Throughput } from '../types/api'

export type Measure = Forecasts['measure']
export type Group = 'laboratory' | 'department' | 'instrument'
type Series = Forecasts['series'][number]

/** The same place as the forecasts know it, or null if none was made for it. */
export function forecastPlace(place: Place, options: FilterOptions): Place | null {
  const { instrument, test_category: category, department, ...laboratory } = place
  if (instrument) return category ? null : { instrument }
  if (!category) return place
  const offering = options.test_categories.find((c) => c.name === category)?.departments
  // The department adds nothing if no other one offers these tests.
  const same = !department || (offering?.length === 1 && offering[0] === department)
  return same ? { ...laboratory, test_category: category } : null
}

/** Samples are not forecast for a part of a department, because one sample can need several. */
export function measuresFor(where: Place): Measure[] {
  return where.instrument || where.test_category ? ['tests'] : ['tests', 'samples']
}

/** The parts of a place that have forecasts of their own, the usual choice first. */
export function groupsFor(where: Place, measure: Measure): Group[] {
  if (where.instrument) return []
  if (where.test_category) return where.laboratory ? [] : ['laboratory']
  if (where.laboratory && where.department) return measure === 'tests' ? ['instrument'] : []
  if (where.laboratory) return ['department']
  return where.department ? ['laboratory'] : ['department', 'laboratory']
}

export function expected({ forecast }: Series): number {
  return forecast.reduce((sum, day) => sum + day.predicted, 0)
}

/** What really happened in the seven days before the forecast. Null if a day is not known. */
export function lastWeek({ past }: Series): number | null {
  const days = past.slice(-7).map((day) => day.actual)
  return days.length < 7 || days.includes(null) ? null : days.reduce<number>((sum, n) => sum + (n ?? 0), 0)
}

export function busiestDay({ forecast }: Series) {
  return forecast.length === 0
    ? null
    : forecast.reduce((most, day) => (day.predicted > most.predicted ? day : most))
}

const HOURS = 24
const LENGTH = 3

/** The three hours of the day in which most tests arrive, and their share of all of them. */
export function busiestHours(
  points: Throughput['series'][number]['points'],
): { from: number; to: number; share: number } | null {
  const hours = new Array<number>(HOURS).fill(0)
  for (const { start, arrived } of points) {
    const hour = new Date(start).getUTCHours()
    hours[hour] = (hours[hour] ?? 0) + arrived
  }
  const total = hours.reduce((sum, n) => sum + n, 0)
  if (total === 0) return null
  const sums = hours.map((_, from) =>
    Array.from({ length: LENGTH }, (__, i) => hours[(from + i) % HOURS] ?? 0).reduce((a, b) => a + b),
  )
  const most = Math.max(...sums)
  const from = sums.indexOf(most)
  return { from, to: (from + LENGTH) % HOURS, share: most / total }
}
