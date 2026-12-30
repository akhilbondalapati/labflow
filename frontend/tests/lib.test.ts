import { expect, test } from 'vitest'

import { urlOf } from '../src/api/useApi'
import { weekOf } from '../src/charts/heat'
import { changeOf } from '../src/components/StatTile'
import { addDays, daysBetween, isDay } from '../src/lib/days'
import { count, day, dayAndTime, duration, fullDay, percent } from '../src/lib/format'
import { toCsv } from '../src/lib/table'

test('numbers that are not known are not shown as zero', () => {
  expect([count(null), duration(null), percent(null)]).toEqual(['–', '–', '–'])
  expect([count(0), duration(0), percent(0)]).toEqual(['0', '0.0 min', '0.0%'])
})

test('times are shown in UTC wherever the reader is', () => {
  expect(day('2026-06-29T00:00:00Z')).toBe('Jun 29')
  expect(fullDay('2026-06-29')).toBe('Mon, Jun 29, 2026')
  expect(dayAndTime('2026-06-29T23:59:00Z')).toBe('Jun 29, 23:59')
  expect(dayAndTime('2026-06-30T00:00:00Z')).toBe('Jun 30, 00:00')
})

test('long durations are shown in hours', () => {
  expect(duration(147.78)).toBe('147.8 min')
  expect(duration(750)).toBe('12.5 h')
})

test('calendar days', () => {
  expect(addDays('2026-02-28', 1)).toBe('2026-03-01')
  expect(addDays('2026-01-01', -1)).toBe('2025-12-31')
  expect(daysBetween('2026-06-01', '2026-06-30')).toBe(30)
  expect(['2026-02-28', '2026-02-30', '2026-2-3', '', null].map(isDay)).toEqual([
    true, false, false, false, false,
  ])
})

test('CSV keeps commas and quotes, and never contains a formula', () => {
  const rows = [['a,b', 1.5], ['say "hi"', null], ['=1+1', -2]]
  expect(toCsv({ columns: ['Name', 'Value'], rows })).toBe(
    'Name,Value\r\n"a,b",1.5\r\n"say ""hi""",\r\n\'=1+1,-2\r\n',
  )
})

test('addresses leave out what was not chosen', () => {
  expect(urlOf('/x', { a: undefined, b: null, c: false, d: 'two words' })).toBe('/x?c=false&d=two+words')
  expect(urlOf('/x')).toBe('/x')
})

test('changes say whether they are good, but only if that is known', () => {
  expect(changeOf(110, 100, 'before')).toMatchObject({ text: '+10.0%', good: null })
  expect(changeOf(110, 100, 'before', { better: 'less' })).toMatchObject({ good: false })
  expect(changeOf(90, 100, 'before', { better: 'less' })).toMatchObject({ text: '−10.0%', good: true })
  expect(changeOf(0.98, 0.96, 'before', { share: true, better: 'more' })).toMatchObject({
    text: '+2.0 points', good: true,
  })
  expect(changeOf(100.01, 100, 'before', { better: 'less' })).toMatchObject({ text: '±0.0%', good: null })
})

test('nothing is compared with zero or with the unknown', () => {
  expect(changeOf(5, 0, 'before')).toBeNull()
  expect(changeOf(null, 5, 'before')).toBeNull()
  expect(changeOf(5, null, 'before')).toBeNull()
  // A share can go up from zero.
  expect(changeOf(0.01, 0, 'before', { share: true })).toMatchObject({ text: '+1.0 points' })
})

test('the week shows averages, so weekdays that occur twice do not look busier', () => {
  const point = (start: string, arrived: number) => ({ start, arrived, completed: 0, failed: 0, backlog: 0 })
  const week = weekOf([
    point('2026-06-01T09:00:00Z', 10), // a Monday
    point('2026-06-08T09:00:00Z', 20), // the next one
    point('2026-06-07T23:00:00Z', 7), // a Sunday
  ])
  expect(week[0]?.[9]).toBe(15)
  expect(week[6]?.[23]).toBe(7)
  expect(week[1]?.[9]).toBeNull()
})
