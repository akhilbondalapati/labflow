import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'

import { address, open, options, overview, type Reply, serve, working } from './api'

const OVERVIEW = '/api/v1/analytics/overview'
const refused: Reply = [
  422,
  { error: { code: 'validation_error', message: 'Invalid request.', details: [], request_id: 'req-1' } },
]

const card = (name: string) => screen.findByRole('region', { name })
const last = (asked: URL[], path: string) => asked.filter((url) => url.pathname === path).at(-1)?.searchParams
const figure = (label: string) => screen.getByText(label).closest('div')

async function table(name: string) {
  const region = await card(name)
  await userEvent.click(await within(region).findByRole('button', { name: `${name} as a table` }))
  return within(region)
    .getAllByRole('row')
    .map((row) => [...row.children].map((cell) => cell.textContent))
}

test('operations shows the figures the API reported', async () => {
  serve(working)
  open('/')
  await card('Main figures')
  expect(figure('Samples processed')).toHaveTextContent('400990 tests completed')
  expect(figure('Median turnaround')).toHaveTextContent('8.8 min20.0 min on average')
  expect(figure('95th percentile turnaround')).toHaveTextContent('80.0 min')
  expect(figure('Open tests')).toHaveTextContent('83 waiting, 5 running at Jun 30, 00:00')
  expect(figure('Instrument utilization')).toHaveTextContent('27.3%')
  expect(figure('Failed tests')).toHaveTextContent('1.0%10 tests')
  expect(figure('Accepted records')).toHaveTextContent('98.0%20 records rejected')
  expect(await within(await card('Active alerts')).findByText('24 tests were waiting.')).toBeVisible()
  expect(await within(await card('Expected workload')).findByText(/About 201 tests in the 2 days/)).toBeVisible()
  expect(document.title).toBe('Operations · LabFlow')
})

test('figures are compared with the equally long period before', async () => {
  serve({
    ...working,
    [OVERVIEW]: (query) => [
      200,
      query.get('end_date') === '2026-06-29' ? overview : { ...overview, samples_processed: 200, turnaround_minutes: { mean: 1, median: 7, p95: 100 } },
    ],
  })
  open('/')
  await waitFor(() => { expect(figure('Samples processed')).toHaveTextContent('+100.0% vs. the 30 days before') })
  expect(figure('Median turnaround')).toHaveTextContent('+25.0% (worse)')
  expect(figure('95th percentile turnaround')).toHaveTextContent('−20.0% (better)')
})

test('without earlier data there is no comparison', async () => {
  const asked = serve(working)
  open('/?days=all')
  await card('Main figures')
  expect(screen.queryByText(/vs\. the/)).not.toBeInTheDocument()
  expect(asked.filter((url) => url.pathname === OVERVIEW)).toHaveLength(1)
})

test('unknown figures are not shown as zero', async () => {
  serve({
    ...working,
    [OVERVIEW]: [200, {
      ...overview, completed: 0, failed: 0, utilization: null, rejected: null, acceptance_rate: null,
      backlog: { ...overview.backlog, waiting: null },
    }],
  })
  open('/')
  await card('Main figures')
  expect(figure('Failed tests')).toHaveTextContent('Failed tests–')
  expect(figure('Accepted records')).toHaveTextContent('–not known for one test category')
  expect(figure('Open tests')).toHaveTextContent('5running at')
})

test('a filter reaches the address and every question', async () => {
  const asked = serve(working)
  open('/')
  await card('Main figures')
  await userEvent.selectOptions(screen.getByLabelText('Laboratory'), 'LAB-02')
  await userEvent.click(screen.getByRole('radio', { name: '7 days' }))
  expect(address.current).toBe('/?days=7&laboratory=LAB-02')
  await waitFor(() => {
    for (const path of [OVERVIEW, '/api/v1/analytics/throughput', '/api/v1/anomalies', '/api/v1/forecasts']) {
      expect(last(asked, path)?.get('laboratory')).toBe('LAB-02')
    }
  })
  expect(asked.some((url) => url.pathname === OVERVIEW && url.searchParams.get('start_date') === '2026-06-23' && url.searchParams.get('laboratory') === 'LAB-02')).toBe(true)

  await userEvent.click(screen.getByRole('link', { name: 'Analytics' }))
  await waitFor(() => { expect(address.current).toBe('/analytics?days=7&laboratory=LAB-02') })
  await userEvent.click(screen.getByRole('button', { name: 'Reset' }))
  expect(address.current).toBe('/analytics')
})

test('dates are only applied once they are usable, and never cross', async () => {
  serve(working)
  open('/')
  const from = await screen.findByLabelText('From')
  await userEvent.clear(from)
  expect(address.current).toBe('/')
  await userEvent.type(from, '2025-12-31') // before the first day with data
  expect(address.current).toBe('/')
  await userEvent.clear(from)
  await userEvent.type(from, '2026-02-01')
  expect(address.current).toBe('/?start_date=2026-02-01&end_date=2026-06-29')
  const to = screen.getByLabelText('To')
  await userEvent.clear(to)
  await userEvent.type(to, '2026-01-15')
  expect(address.current).toBe('/?start_date=2026-01-15&end_date=2026-01-15')
})

test('an unknown place in the address stays visible', async () => {
  serve({ ...working, [OVERVIEW]: refused })
  open('/?laboratory=LAB-99')
  expect(await screen.findByLabelText('Laboratory')).toHaveValue('LAB-99')
  expect(await screen.findByText('Invalid request.')).toBeVisible()
  expect(screen.getByText('Request req-1')).toBeVisible()
})

test('one part can fail without the others, and be tried again', async () => {
  const replies = { ...working, [OVERVIEW]: undefined as Reply | undefined }
  const asked = serve(replies)
  open('/?days=all')
  expect(await screen.findByText('The API could not be reached.')).toBeVisible()
  expect(asked.filter((url) => url.pathname === OVERVIEW)).toHaveLength(2) // tried twice
  expect(await within(await card('Active alerts')).findByText('Queue length')).toBeVisible()
  replies[OVERVIEW] = [200, overview]
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await card('Main figures')).toBeVisible()
})

test('a failed refresh hides only the part it belongs to', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const replies = { ...working }
  serve(replies)
  open('/')
  await card('Main figures')
  replies['/api/v1/analytics/filters'] = undefined
  replies['/api/v1/analytics/throughput'] = undefined
  await vi.advanceTimersByTimeAsync(130_000)
  expect(screen.getByLabelText('Laboratory')).toBeVisible()
  expect(await card('Main figures')).toBeVisible()
  // Old numbers without a warning would look current.
  expect(within(await card('Completed tests per day')).getByRole('alert')).toBeVisible()
  vi.useRealTimers()
})

test('a refused question is not asked again', async () => {
  const asked = serve({ ...working, [OVERVIEW]: refused })
  open('/?days=all')
  await screen.findByText('Invalid request.')
  expect(asked.filter((url) => url.pathname === OVERVIEW)).toHaveLength(1)
})

test('old numbers are marked while new ones load', async () => {
  const gate: { open?: () => void } = {}
  serve({
    ...working,
    [OVERVIEW]: async (query) => {
      if (query.get('laboratory')) await new Promise<void>((resolve) => { gate.open = resolve })
      return [200, query.get('laboratory') ? { ...overview, samples_processed: 123 } : overview]
    },
  })
  open('/?days=all')
  const figures = await card('Main figures')
  await userEvent.selectOptions(screen.getByLabelText('Laboratory'), 'LAB-01')
  expect(figures).toHaveAttribute('aria-busy', 'true')
  expect(figure('Samples processed')).toHaveTextContent('400')
  gate.open?.()
  await waitFor(() => { expect(figure('Samples processed')).toHaveTextContent('123') })
  expect(figures).toHaveAttribute('aria-busy', 'false')
})

test('an empty database explains what to do', async () => {
  const asked = serve({ ...working, '/api/v1/analytics/filters': [200, { ...options, data: null }] })
  open('/')
  expect(await screen.findByText('There are no results yet')).toBeVisible()
  expect(asked.some((url) => url.pathname === OVERVIEW)).toBe(false)
})

test('missing detection and forecasts are not shown as good news', async () => {
  serve({
    ...working,
    '/api/v1/anomalies': [200, { items: [], next_after: null, detector: null }],
    '/api/v1/forecasts': [200, { measure: 'tests', run: null, series: [] }],
  })
  open('/')
  expect(await screen.findByText('Nothing was checked yet. Run make detect.')).toBeVisible()
  expect(await screen.findByText('Nothing was forecast yet. Run make forecast.')).toBeVisible()
  expect(screen.queryByText('No active alerts here')).not.toBeInTheDocument()
})

test('questions without an answer are explained instead of asked', async () => {
  const asked = serve(working)
  open('/?instrument=LAB-01-HEM-01&test_category=Blood+count')
  expect(await screen.findByText('There is no forecast for this combination of filters')).toBeVisible()
  expect(screen.getByText('Waiting tests are not assigned to an instrument yet')).toBeVisible()
  expect(asked.some((url) => url.pathname === '/api/v1/forecasts')).toBe(false)
})

test('charts have the same numbers as a table', async () => {
  serve(working)
  open('/analytics?split=laboratory')
  expect(await table('Tests per day')).toEqual([
    ['Day', 'LAB-01', 'LAB-02'],
    ['2026-06-28', '90', '90'],
    ['2026-06-29', '0', '0'],
  ])
  // A day without tests has no error rate. That is not the same as no errors.
  expect(await table('Error rate per day')).toEqual([
    ['Day', 'LAB-01', 'LAB-02'],
    ['2026-06-28', '0.1', '0.1'],
    ['2026-06-29', '–', '–'],
  ])
  expect((await table('Turnaround times')).slice(1)).toEqual([
    ['0–5', '10', '20.0%'],
    ['5+', '40', '80.0%'],
  ])
})

test('a table can be downloaded', async () => {
  serve(working)
  const saved: Blob[] = []
  vi.stubGlobal('URL', class extends URL {
    static override createObjectURL = (blob: Blob) => { saved.push(blob); return 'blob:x' }
    static override revokeObjectURL = () => undefined
  })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockReturnValue()
  open('/analytics')
  await table('Tests per day')
  await userEvent.click(screen.getByRole('button', { name: 'Download CSV' }))
  expect(click.mock.contexts[0]).toHaveProperty('download', 'tests-per-day-completed.csv')
  expect(await saved[0]?.text()).toBe('Day,All\r\n2026-06-28,90\r\n2026-06-29,0\r\n')
})

test('the split and the measure are part of the address', async () => {
  const asked = serve(working)
  open('/analytics')
  await userEvent.click(await screen.findByRole('radio', { name: 'By department' }))
  await userEvent.click(screen.getByRole('radio', { name: 'Failed' }))
  expect(address.current).toBe('/analytics?split=department&measure=failed')
  await waitFor(() => {
    expect(asked.some((url) => url.searchParams.get('group_by') === 'department' && url.pathname.endsWith('throughput'))).toBe(true)
  })
  expect(within(await card('Tests per day')).getByText('Immunology')).toBeVisible()
})

test('with one department selected, laboratories are compared', async () => {
  serve(working)
  open('/analytics?department=hematology')
  const region = await card('Laboratories compared')
  expect(await within(region).findByText('LAB-02')).toBeVisible()
  await userEvent.click(within(region).getByRole('radio', { name: 'Departments' }))
  expect(await within(await card('Departments compared')).findByText('Immunology')).toBeVisible()
})

test('instruments can be put in order', async () => {
  serve(working)
  open('/analytics')
  const region = await card('Instruments')
  const order = () => within(region).getAllByRole('listitem').map((item) => item.textContent.slice(0, 13))
  await within(region).findByText('LAB-01-HEM-01')
  expect(order()).toEqual(['LAB-01-IMM-01', 'LAB-01-HEM-01'])
  await userEvent.click(within(region).getByRole('radio', { name: 'Most errors first' }))
  expect(order()).toEqual(['LAB-01-HEM-01', 'LAB-01-IMM-01'])
})

test('the heatmap is read with the arrow keys', async () => {
  serve(working)
  open('/analytics')
  const map = await screen.findByRole('application', { name: /hour of the week/ })
  expect(screen.getByText(/Sunday, 00:00 to 01:00: 100\.0 tests/)).toBeVisible()
  map.focus()
  await userEvent.keyboard('{ArrowDown}')
  expect(screen.getByText(/Monday, 00:00 to 01:00: 0\.0 tests/)).toBeVisible()
  await userEvent.keyboard('{ArrowLeft}')
  expect(screen.getByText(/Monday, 23:00 to 00:00: not in this period/)).toBeVisible()
})

test('hours are not asked for when the period is too long for the API', async () => {
  const asked = serve({
    ...working,
    '/api/v1/analytics/filters': [200, { ...options, data: { start_date: '2025-07-01', end_date: '2026-06-29' } }],
  })
  open('/analytics?days=all')
  expect(await screen.findByText('Choose at most 208 days to see the hours of the week')).toBeVisible()
  expect(asked.some((url) => url.searchParams.get('interval') === 'hour')).toBe(false)
})

test('an unknown address says so', () => {
  serve(working)
  open('/nowhere')
  expect(screen.getByRole('heading', { name: 'Page not found' })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Go to operations' })).toHaveAttribute('href', '/')
})
