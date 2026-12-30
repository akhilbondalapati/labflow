import { expect, test } from 'vitest'

import { change, choices, type Filters, periodOf, previousPeriod, readFilters, writeFilters } from '../src/filters/filters'
import { forecastPlace } from '../src/pages/operations/Forecast'
import { instruments, options } from './api'

const data = { start_date: '2026-01-01', end_date: '2026-06-29' }
const read = (text: string) => readFilters(new URLSearchParams(text))
const write = (text: string, filters: Filters) => writeFilters(new URLSearchParams(text), filters).toString()

test.each([
  '',
  'days=7',
  'days=all&laboratory=LAB-01',
  'start_date=2026-02-01&end_date=2026-02-03&department=hematology&instrument=LAB-01-HEM-01&test_category=Blood+count',
])('an address survives reading and writing: %s', (text) => {
  expect(write('', read(text))).toBe(text)
})

test('writing keeps what is not a filter and drops the old filters', () => {
  expect(write('split=department&days=7&laboratory=LAB-01', { range: '30' })).toBe('split=department')
})

test.each(['days=12', 'days=x', 'start_date=2026-02-30&end_date=2026-03-05', 'start_date=2026-02-01'])(
  'nonsense in the address means the usual period: %s',
  (text) => {
    expect(read(text)).toEqual({ range: '30' })
  },
)

test('periods end with the data and never start before it', () => {
  expect(periodOf({ range: '7' }, data)).toEqual({ start_date: '2026-06-23', end_date: '2026-06-29' })
  expect(periodOf({ range: 'all' }, data)).toEqual(data)
  const young = { start_date: '2026-06-20', end_date: '2026-06-29' }
  expect(periodOf({ range: '30' }, young)).toEqual(young)
})

test('at most a year is asked for, because the API refuses more', () => {
  const old = { start_date: '2020-01-01', end_date: '2026-06-29' }
  expect(periodOf({ range: 'all' }, old).start_date).toBe('2025-06-29')
})

test('the period before is equally long, and missing if the data does not cover it', () => {
  expect(previousPeriod({ start_date: '2026-06-23', end_date: '2026-06-29' }, data)).toEqual({
    start_date: '2026-06-16', end_date: '2026-06-22',
  })
  expect(previousPeriod({ start_date: '2026-01-07', end_date: '2026-01-12' }, data)).toEqual({
    start_date: '2026-01-01', end_date: '2026-01-06',
  })
  expect(previousPeriod({ start_date: '2026-01-06', end_date: '2026-01-11' }, data)).toBeNull()
})

test('only combinations that exist can be chosen', () => {
  const codes = (filters: Omit<Filters, 'range'>) => {
    const found = choices({ range: '30', ...filters }, options, instruments)
    return [found.instruments.map((i) => i.code), found.categories.map((c) => c.name)]
  }
  expect(codes({ laboratory: 'LAB-02' })[0]).toEqual(['LAB-02-HEM-01'])
  expect(codes({ department: 'hematology' })[1]).toEqual(['Blood count', 'Shared'])
  expect(codes({ instrument: 'LAB-01-IMM-01' })[1]).toEqual(['Shared', 'Thyroid'])
  expect(codes({ test_category: 'Blood count' })[0]).toEqual(['LAB-01-HEM-01', 'LAB-02-HEM-01'])
})

test('a change drops earlier choices that contradict it, and nothing else', () => {
  const start: Filters = { range: '7', laboratory: 'LAB-01', instrument: 'LAB-01-HEM-01', test_category: 'Blood count' }
  const after = (changed: Partial<Filters>) => change(start, changed, options, instruments)
  expect(after({ laboratory: 'LAB-02' })).toEqual({ range: '7', laboratory: 'LAB-02', test_category: 'Blood count' })
  expect(after({ department: 'immunology' })).toEqual({ range: '7', laboratory: 'LAB-01', department: 'immunology' })
  expect(after({ department: 'hematology' })).toEqual({ ...start, department: 'hematology' })
  expect(after({ range: '90' })).toEqual({ ...start, range: '90' })
})

test('forecasts are only asked for places that have one', () => {
  const where = (place: Omit<Filters, 'range'>) => forecastPlace(place, options)
  expect(where({ laboratory: 'LAB-01', department: 'hematology' })).toEqual({ laboratory: 'LAB-01', department: 'hematology' })
  // An instrument says where it is, so the rest is not needed.
  expect(where({ laboratory: 'LAB-01', instrument: 'LAB-01-HEM-01' })).toEqual({ instrument: 'LAB-01-HEM-01' })
  expect(where({ instrument: 'LAB-01-HEM-01', test_category: 'Blood count' })).toBeNull()
  expect(where({ department: 'immunology', test_category: 'Thyroid' })).toEqual({ test_category: 'Thyroid' })
  // Two departments offer these, so the numbers for one of them are not known.
  expect(where({ department: 'immunology', test_category: 'Shared' })).toBeNull()
  expect(where({ department: 'hematology', test_category: 'Shared' })).toBeNull()
})
