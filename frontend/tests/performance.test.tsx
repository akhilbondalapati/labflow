import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'

import { Measures } from '../src/components/Measures'
import { cores, millis, speedup } from '../src/lib/performance'
import { benchmarks, open, serve, working } from './api'

const PATH = '/api/v1/performance/benchmarks'
const card = (name: string) => screen.findByRole('region', { name })

function rows(region: HTMLElement): (string | null)[][] {
  return within(region)
    .getAllByRole('row')
    .map((row) => [...row.children].map((cell) => cell.textContent))
}
/** Each measurement as it reads, "name value (from to)". */
const measures = (region: HTMLElement) =>
  within(region)
    .getAllByRole('listitem')
    .map((item) => item.textContent)

test('milliseconds keep only digits that mean something', () => {
  expect([0.012, 0.44, 7.54, 83.6, 254.3, 1400].map(millis)).toEqual([
    '0.01 ms', '0.44 ms', '7.5 ms', '83.6 ms', '254 ms', '1.40 s',
  ])
  expect(millis(null)).toBe('–')
})

test('two times are compared as a factor, in both directions', () => {
  expect(speedup(30, 7.5)).toBe('4.0× as fast')
  expect(speedup(30.64, 0.02)).toBe('1,500× as fast')
  expect(speedup(10, 10.2)).toBe('the same')
  expect(speedup(10, 20)).toBe('2.0× slower')
  expect(speedup(10, 0)).toBe('–')
})

test('processor time is a share of one core, and unknown stays unknown', () => {
  expect(cores(40, 100)).toBe('40%')
  expect(cores(150, 100)).toBe('150%')
  expect(cores(null, 100)).toBe('–')
})

test('bars, spreads and targets share a scale that fits all of them', () => {
  const { container } = render(
    <Measures
      measures={[
        { key: 'a', label: 'A', value: 100, low: 50, high: 200 },
        { key: 'b', label: 'B', value: 40 },
      ]}
      format={String}
      target={{ value: 150, label: 'Target' }}
    />,
  )
  const styles = [...container.querySelectorAll('[style]')].map((mark) => mark.getAttribute('style'))
  expect(styles).toEqual([
    'width: 50%;', 'left: 25%; width: 75%;', 'left: 75%;', 'width: 20%;', 'left: 75%;',
  ])
})

test('goals show what was measured, and a missed one says so', async () => {
  serve(working)
  open('/performance')
  const region = await card('Goals')
  await within(region).findByRole('table')
  expect(rows(region).slice(1)).toEqual([
    ['Records ingestedin one file', '✓ Met', '1,047,403', 'at least 100,000'],
    ['Ingestion speedfor the largest file, median run', '✓ Met', '13,857 per second', 'at least 1,000 per second'],
    ['Response time95% of the answers, slowest endpoint, one month, 10 clients', '✓ Met', '84 ms', 'below 200 ms'],
    ['Anomaly detection, F1on datasets that were kept aside', '✕ Missed', '0.79', 'at least 0.90'],
    ['Seven-day forecast, MAPEall samples per day, on datasets that were kept aside', '✓ Met', '5.4%', 'below 15.0%'],
  ])
  expect(screen.getByRole('link', { name: 'Performance' })).toHaveAttribute('aria-current', 'page')
})

test('this installation reports its own rows, speed and response times', async () => {
  serve(working)
  open('/performance')
  const stored = await card('Stored records')
  await within(stored).findByRole('table')
  expect(rows(stored)[1]).toEqual(['Test results', '184,000', '24.0 MB', '11.0 MB'])
  expect(stored).toHaveTextContent('2 files with 189,202 records were ingested in 12.5 s, or 15,136 records per second.')
  const times = await card('Latest response times')
  expect(rows(times).slice(1)).toEqual([
    ['GET /samples/{code}', '12', '0.44 ms', '80.2 ms', '1.20 s', '2'],
    ['GET /analytics/overview', '3', '4.0 ms', '5.0 ms', '6.0 ms', '–'],
  ])
  expect(times).toHaveTextContent('since Jun 30, 08:00 UTC, up to 1,000 of the latest requests')
})

test('an empty installation has no speed instead of a wrong one', async () => {
  serve({
    ...working,
    '/api/v1/performance/database': [200, {
      database_bytes: 8_000_000,
      tables: [{ name: 'test_results', rows: 0, table_bytes: 0, index_bytes: 8192 }],
      ingestion: { files: 0, records: 0, active_seconds: 0, records_per_second: null },
    }],
  })
  open('/performance')
  expect(await screen.findByText(/No file with records was ingested yet/)).toBeVisible()
})

test('ingestion is shown with the spread of its runs, in three comparisons', async () => {
  serve(working)
  open('/performance')
  const region = await card('Ingestion speed')
  await within(region).findByText('10,000 records')
  expect(measures(region)).toEqual([
    'Slowest to fastest run', '10,000 records13,000 (12,900 to 13,050)', '1,000,000 records10,000 (9,900 to 10,050)',
  ])
  // 1,000,000 records at 10,000 per second take 100 seconds.
  expect(region).toHaveTextContent(
    'The largest file took 100.0 s. The ingesting process used 25% of a processor core, PostgreSQL 40%, and the process needed at most 102 MB of memory. The database grew to 290 MB.',
  )
  await userEvent.click(within(region).getByRole('radio', { name: 'Way of writing' }))
  expect(measures(region).slice(1)).toEqual(['Single inserts398 (298 to 448)', 'COPY14,696 (14,596 to 14,746)'])
  expect(region).not.toHaveTextContent('The largest file took')
})

test('response times follow the period and the clients, and name what is too slow', async () => {
  serve(working)
  open('/performance')
  const region = await card('Response times of the API')
  await within(region).findByText('Turnaround times')
  expect(measures(region)).toEqual(['Target: 200 ms', 'Turnaround times83.6 ms', 'Overview76.6 ms'])
  expect(region).toHaveTextContent('363 requests per second, all together. Every question stayed below the target.')
  const first = await card('The first answer after a restart')
  expect(rows(first)).toEqual([['Question', 'Nothing in memory', 'In PostgreSQL\'s memory'], ['Overview', '90.0 ms', '15.5 ms']])

  // The target is "below 200", and nobody measured a year with 10 clients here.
  await userEvent.click(within(region).getByRole('radio', { name: 'A year' }))
  expect(within(region).getByRole('radio', { name: '1 client' })).toBeChecked()
  expect(within(region).queryByRole('radio', { name: '10 clients' })).toBeNull()
  expect(measures(region).slice(1)).toEqual(['Turnaround timesToo slow254 ms', 'OverviewToo slow200 ms'])
  expect(region).toHaveTextContent('2 of 2 questions missed the target.')
  expect(rows(first)[1]).toEqual(['Overview', '1.40 s', '210 ms'])

  await userEvent.click(within(region).getByRole('button', { name: 'Response times of the API as a table' }))
  expect(rows(region)[1]).toEqual(['Turnaround times', '180', '0', '12', '254.3', '300'])
})

test('queries are compared with and without what makes them fast', async () => {
  serve(working)
  open('/performance')
  const indexes = await card('Queries with and without an index')
  await within(indexes).findByRole('table')
  expect(rows(indexes).slice(1)).toEqual([
    ['Daily workload', '30.0 ms', '7.5 ms', '4.0× as fast', '0.04 MB'],
    ['Yearly workload', '222 ms', '–', '–', '–'],
  ])
  expect(rows(await card('Queries with less to calculate'))[1]).toEqual([
    'Tests per day, month', '22.0 ms', '1.1 ms', '20× as fast',
  ])
})

test('models are shown next to their alternatives, also where demand drops', async () => {
  serve(working)
  open('/performance')
  const detection = await card('Anomaly detection')
  await within(detection).findByText('LabFlow')
  expect(measures(detection)).toEqual([
    '95% interval',
    'Target: 0.90', 'LabFlow0.79 (0.74 to 0.82)', 'Z-score0.52 (0.47 to 0.56)',
  ])
  const forecasts = await card('Forecasts')
  expect(measures(forecasts).at(-1)).toBe('Weekday smoothing (LabFlow)5.4% (5.2% to 5.7%)')
  await userEvent.click(within(forecasts).getByRole('radio', { name: 'Demand drops by 30%' }))
  expect(measures(forecasts).at(-1)).toBe('Weekday smoothing (LabFlow)8.4% (8.1% to 8.7%)')
})

test('the computer, the versions and the code belong to every speed', async () => {
  serve(working)
  open('/performance')
  const region = await card('How it was measured')
  await within(region).findByRole('table')
  expect(rows(region)).toHaveLength(4)
  expect(region).toHaveTextContent('Apple M3 Pro, 11 cores, 18 GB')
  expect(region).toHaveTextContent('f882947abc')
  expect(region).toHaveTextContent('on battery')
})

test('what was never measured says how to measure it, and the rest is shown', async () => {
  serve({ ...working, [PATH]: [200, { ...benchmarks, ingestion: null, forecasts: null }] })
  open('/performance')
  expect(await screen.findByText('Not measured yet. Run make benchmark-ingestion.')).toBeVisible()
  expect(screen.getByText('Not measured yet. Run make benchmark-forecasts.')).toBeVisible()
  expect(await within(await card('Anomaly detection')).findByText('LabFlow')).toBeVisible()
  expect(rows(await card('How it was measured'))).toHaveLength(3)
})

test('without any results, or when they cannot be loaded, this installation is still shown', async () => {
  serve({ ...working, [PATH]: undefined })
  open('/performance')
  expect(await within(await card('Goals')).findByRole('alert')).toBeVisible()
  expect(rows(await card('Stored records'))[1]?.[0]).toBe('Test results')
})
