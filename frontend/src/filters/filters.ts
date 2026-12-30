import type { FilterOptions, InstrumentItem } from '../types/api'
import { addDays, daysBetween, isDay } from '../lib/days'

/** What the user chose. It is kept in the address, so a view can be shared and gone back to. */
export interface Filters {
  /** The last days with data, or 'custom' with `start` and `end`. */
  range: Range
  start?: string
  end?: string
  laboratory?: string
  department?: string
  instrument?: string
  test_category?: string
}

export type Range = '7' | '30' | '90' | 'all' | 'custom'
export type Place = Pick<Filters, 'laboratory' | 'department' | 'instrument' | 'test_category'>
export interface Period {
  start_date: string
  end_date: string
}

const PLACES = ['laboratory', 'department', 'instrument', 'test_category'] as const
const NAMES = ['days', 'start_date', 'end_date', ...PLACES]
/** The API answers for at most a year. */
export const MAX_DAYS = 366

export function readFilters(search: URLSearchParams): Filters {
  const filters: Filters = { range: '30' }
  const days = search.get('days')
  if (days === '7' || days === '90' || days === 'all') filters.range = days
  const start = search.get('start_date')
  const end = search.get('end_date')
  if (isDay(start) && isDay(end)) Object.assign(filters, { range: 'custom', start, end })
  for (const name of PLACES) {
    const value = search.get(name)
    if (value) filters[name] = value
  }
  return filters
}

/** Keeps parameters that are not filters, and leaves out what is the default anyway. */
export function writeFilters(search: URLSearchParams, filters: Filters): URLSearchParams {
  const next = new URLSearchParams(search)
  for (const name of NAMES) next.delete(name)
  if (filters.range === 'custom' && filters.start && filters.end) {
    next.set('start_date', filters.start)
    next.set('end_date', filters.end)
  } else if (filters.range !== '30' && filters.range !== 'custom') next.set('days', filters.range)
  for (const name of PLACES) {
    const value = filters[name]
    if (value) next.set(name, value)
  }
  return next
}

export function placeOf(filters: Filters): Place {
  return Object.fromEntries(
    PLACES.flatMap((name) => (filters[name] ? [[name, filters[name]]] : [])),
  )
}

/** The days a choice means. "Last 30 days" ends with the data, which may not be today. */
export function periodOf(filters: Filters, data: Period): Period {
  if (filters.range === 'custom' && filters.start && filters.end) {
    return { start_date: filters.start, end_date: filters.end }
  }
  const days = filters.range === 'all' ? MAX_DAYS : Number(filters.range)
  const start = addDays(data.end_date, 1 - days)
  return {
    start_date: start < data.start_date ? data.start_date : start,
    end_date: data.end_date,
  }
}

/** The equally long period just before, or null if there is no data for all of it. */
export function previousPeriod(period: Period, data: Period): Period | null {
  const days = daysBetween(period.start_date, period.end_date)
  const start = addDays(period.start_date, -days)
  return start < data.start_date
    ? null
    : { start_date: start, end_date: addDays(period.start_date, -1) }
}

function departmentsOf(category: string | undefined, options: FilterOptions): string[] | null {
  return options.test_categories.find((c) => c.name === category)?.departments ?? null
}

/** What can still be chosen, given the other choices. */
export function choices(filters: Filters, options: FilterOptions, instruments: InstrumentItem[]) {
  const instrument = instruments.find((i) => i.code === filters.instrument)
  const department = filters.department ?? instrument?.department
  const offering = departmentsOf(filters.test_category, options)
  return {
    laboratories: options.laboratories,
    departments: options.departments,
    instruments: instruments.filter(
      (i) =>
        (!filters.laboratory || i.laboratory === filters.laboratory) &&
        (!filters.department || i.department === filters.department) &&
        (!offering || offering.includes(i.department)),
    ),
    categories: options.test_categories.filter(
      (c) => !department || c.departments.includes(department),
    ),
  }
}

/** Apply a change, and drop earlier choices that would contradict it. */
export function change(
  filters: Filters,
  changed: Partial<Filters>,
  options: FilterOptions,
  instruments: InstrumentItem[],
): Filters {
  const next = { ...filters, ...changed }
  const instrument = instruments.find((i) => i.code === next.instrument)
  if (
    instrument &&
    ((next.laboratory && instrument.laboratory !== next.laboratory) ||
      (next.department && instrument.department !== next.department))
  ) {
    delete next.instrument
  }
  const offering = departmentsOf(next.test_category, options)
  const department = next.department ?? (next.instrument ? instrument?.department : undefined)
  if (offering && department && !offering.includes(department)) delete next.test_category
  return next
}
