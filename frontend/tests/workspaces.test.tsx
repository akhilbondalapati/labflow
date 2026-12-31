import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'

import { address, alertDetail, job, open, type Replies, serve, working } from './api'

const JOBS = '/api/v1/ingestion/jobs'
const ALERTS = '/api/v1/anomalies'
const FORECASTS = '/api/v1/forecasts'

const card = (name: string) => screen.findByRole('region', { name })
const last = (asked: URL[], path: string) => asked.filter((url) => url.pathname === path).at(-1)?.searchParams
const figure = (label: string) => screen.getByText(label, { selector: 'dt' }).closest('div')
const file = (name: string, content = 'x') => new File([content], name)
const refusal = (message: string) => ({
  error: { code: 'invalid', message, details: [], request_id: 'req-9' },
})
const choose = () => screen.findByLabelText('Choose files')

function rows(region: HTMLElement): (string | null)[][] {
  return within(region)
    .getAllByRole('row')
    .map((row) => [...row.children].map((cell) => cell.textContent))
}

async function table(name: string) {
  const region = await card(name)
  await userEvent.click(await within(region).findByRole('button', { name: `${name} as a table` }))
  return rows(region)
}

// Ingestion

test('files are sent one after another, as they are, in the order of their names', async () => {
  const release: (() => void)[] = []
  const sent: string[] = []
  serve({
    ...working,
    [`POST ${JOBS}`]: async (query) => {
      sent.push(query.get('name') ?? '')
      await new Promise<void>((resolve) => release.push(resolve))
      return [202, { ...job, id: 10 + sent.length, status: 'pending' }]
    },
  })
  open('/ingestion')
  await userEvent.upload(await choose(), [file('b & c.csv'), file('a.jsonl')], { applyAccept: false })
  await waitFor(() => { expect(sent).toEqual(['a.jsonl']) })
  const list = screen.getByRole('list', { name: 'Uploaded files' })
  expect(list).toHaveTextContent('a.jsonl 1 bytesSending')
  expect(list).toHaveTextContent('b & c.csv 1 bytesNext in line')
  release[0]?.()
  await waitFor(() => { expect(sent).toEqual(['a.jsonl', 'b & c.csv']) })
  release[1]?.()
  expect(await within(list).findByRole('link', { name: 'job 12' })).toHaveAttribute('href', '/ingestion/12')
  expect(within(list).getByRole('link', { name: 'job 11' })).toBeVisible()
  const [, init] = vi.mocked(fetch).mock.calls.find(([, options]) => options?.method === 'POST') ?? []
  expect(init?.headers).toMatchObject({ 'Content-Type': 'application/octet-stream' })
  expect((init?.body as File).name).toBe('a.jsonl')
})

test('a known file, a refused file and an outage say what happened, and the rest goes on', async () => {
  serve({
    ...working,
    [`POST ${JOBS}`]: (query) => {
      const name = query.get('name')
      if (name === '1.csv') return [200, job]
      if (name === '2.csv') return [413, refusal('The file is larger than 250 MB.')]
      if (name === '3.csv') throw new TypeError('Failed to fetch')
      return [202, { ...job, id: 4, status: 'pending' }]
    },
  })
  open('/ingestion')
  await userEvent.upload(await choose(), ['1.csv', '2.csv', '3.csv', '4.csv'].map((name) => file(name)))
  const list = screen.getByRole('list', { name: 'Uploaded files' })
  expect(await within(list).findByText(/Received as/)).toHaveTextContent('Received as job 4')
  expect(list).toHaveTextContent('Already ingested as job 3, so nothing changes')
  expect(list).toHaveTextContent('Not accepted. The file is larger than 250 MB.')
  expect(list).toHaveTextContent('Not accepted. The file could not be sent.')
})

test('a refusal gives the reason, not only that there is one', async () => {
  const details = [{ field: 'query.name', message: 'a.pdf: expected one of .csv, .json', type: 'invalid_value' }]
  const { error } = refusal('The request is invalid.')
  serve({ ...working, [`POST ${JOBS}`]: [422, { error: { ...error, details } }] })
  open('/ingestion')
  await userEvent.upload(await choose(), file('a.pdf'), { applyAccept: false })
  expect(await screen.findByText('Not accepted. a.pdf: expected one of .csv, .json')).toBeVisible()
})

test('files can be dropped', async () => {
  const asked = serve({ ...working, [`POST ${JOBS}`]: [202, { ...job, id: 4, status: 'pending' }] })
  open('/ingestion')
  const area = (await choose()).closest('div')
  if (area) fireEvent.drop(area, { dataTransfer: { files: [file('dropped.csv')] } })
  await waitFor(() => { expect(asked.some((url) => url.searchParams.get('name') === 'dropped.csv')).toBe(true) })
})

test('the history shows every job, and more on request', async () => {
  const asked = serve({
    ...working,
    [JOBS]: (query) =>
      query.get('after') === '3'
        ? [200, { items: [{ ...job, id: 2, source_name: 'older.csv', status: 'failed', records_per_second: null }], next_after: null }]
        : [200, { items: [job], next_after: 3 }],
  })
  open('/ingestion')
  const region = await card('Ingestion jobs')
  expect(await within(region).findByRole('link', { name: 'monday.csv' })).toHaveAttribute('href', '/ingestion/3')
  await userEvent.click(within(region).getByRole('button', { name: 'Show more' }))
  expect(await within(region).findByText('older.csv')).toBeVisible()
  expect(rows(region)).toEqual([
    ['File', 'Status', 'Received', 'Accepted', 'Rejected', 'Duplicates', 'Records/s', 'Started'],
    ['monday.csv', '✓ Finished', '1,000', '950', '40', '10', '500', 'Jun 30, 08:00'],
    ['older.csv', '✕ Failed', '1,000', '950', '40', '10', '–', 'Jun 30, 08:00'],
  ])
  expect(within(region).queryByRole('button', { name: 'Show more' })).not.toBeInTheDocument()
  expect(last(asked, JOBS)?.get('limit')).toBe('20')
})

test('a finished job makes everything else be asked again', async () => {
  let status = 'running'
  const asked = serve({ ...working, [JOBS]: () => [200, { items: [{ ...job, status }], next_after: null }] })
  open('/ingestion')
  expect(await screen.findByText('Running')).toBeVisible()
  await card('Rejected records per day')
  const quality = () => asked.filter((url) => url.pathname.endsWith('/data-quality')).length
  await waitFor(() => { expect(quality()).toBe(1) })
  status = 'succeeded'
  expect(await screen.findByText('Finished', {}, { timeout: 3000 })).toBeVisible()
  await waitFor(() => { expect(quality()).toBe(2) })
})

test('a job that nobody works on points to the worker', async () => {
  const waiting = { ...job, status: 'pending', started_at: null }
  serve({ ...working, [JOBS]: [200, { items: [waiting], next_after: null }] })
  open('/ingestion')
  expect(await screen.findByText(/The worker may not be running/)).toBeVisible()
})

test('a job that waits for another one is normal', async () => {
  const waiting = { ...job, id: 4, status: 'pending' }
  serve({ ...working, [JOBS]: [200, { items: [waiting, { ...job, status: 'running' }], next_after: null }] })
  open('/ingestion')
  await screen.findByText('Running')
  expect(screen.queryByText(/The worker may not be running/)).not.toBeInTheDocument()
})

test('files can be uploaded into an empty database', async () => {
  const asked = serve({
    ...working,
    '/api/v1/analytics/filters': [200, { laboratories: [], departments: [], test_categories: [], data: null }],
    [JOBS]: [200, { items: [], next_after: null }],
  })
  open('/ingestion')
  expect(await choose()).toBeEnabled()
  expect(await screen.findByText('No file was ingested yet')).toBeVisible()
  await waitFor(() => { expect(screen.getAllByText('There are no records yet')).toHaveLength(2) })
  expect(last(asked, '/api/v1/analytics/data-quality')).toBeUndefined()
})

test('data quality has the reported numbers and the chosen days', async () => {
  const asked = serve(working)
  open('/ingestion')
  expect(await screen.findByText('98.0% of 1,000 records were accepted')).toBeVisible()
  expect(screen.getByText(/5 more rows are too damaged to have a date/)).toBeVisible()
  const reasons = await card('Reasons for rejection')
  expect(reasons).toHaveTextContent('Missing field15 (75%)Empty, although the status needs it')
  expect(await table('Rejected records per day')).toEqual([
    ['Day', 'Accepted', 'Rejected', 'Share rejected'],
    ['2026-06-28', '980', '20', '0.02'],
    ['2026-06-29', '0', '0', '–'],
  ])
  expect(last(asked, '/api/v1/analytics/data-quality')?.toString()).toBe('start_date=2026-05-31&end_date=2026-06-29')
  await userEvent.click(screen.getByRole('radio', { name: '90 days' }))
  expect(address.current).toBe('/ingestion?days=90')
  await waitFor(() => { expect(last(asked, '/api/v1/analytics/data-quality')?.get('start_date')).toBe('2026-04-01') })
})

test('a job shows its counts, its reasons and the rows as they were received', async () => {
  const asked = serve(working)
  open('/ingestion/3')
  expect(await screen.findByRole('heading', { name: 'monday.csv' })).toBeVisible()
  expect(figure('Received')).toHaveTextContent('1,000')
  expect(figure('Accepted')).toHaveTextContent('95095.0% of all rows')
  expect(figure('Rejected')).toHaveTextContent('404.0% of all rows')
  expect(figure('Duplicates')).toHaveTextContent('101.0% of all rows')
  expect(figure('Throughput')).toHaveTextContent('500/s2.0 s of work')
  expect(await card('Why rows were rejected')).toHaveTextContent('Missing field30 (75%)')
  const rejected = await card('Rejected rows')
  expect(await within(rejected).findByText('REC-1,SMP-1')).toBeVisible()
  expect(rejected).toHaveTextContent('Missing field in unit')
  await userEvent.selectOptions(within(rejected).getByLabelText('Reason'), 'invalid_number')
  expect(address.current).toBe('/ingestion/3?reason=invalid_number')
  await waitFor(() => { expect(last(asked, `${JOBS}/3/errors`)?.get('reason')).toBe('invalid_number') })
})

test('a running job is followed until it ends', async () => {
  const states: Replies[string][] = [
    [200, { ...job, status: 'running', received: 500, finished_at: null }],
    [200, { ...job, status: 'failed', error: 'the file ended in the middle of a row' }],
  ]
  let asks = 0
  serve({
    ...working,
    [`${JOBS}/3`]: () => {
      const state = states[Math.min(asks++, 1)]
      return state as [number, unknown]
    },
  })
  open('/ingestion/3')
  await waitFor(() => { expect(figure('Received')).toHaveTextContent('500rows so far') })
  expect(await screen.findByText(/This job stopped: the file ended/, {}, { timeout: 3000 })).toBeVisible()
  expect(figure('Received')).toHaveTextContent('1,000rows')
})

test('a job that does not exist says so, without a second attempt', async () => {
  const asked = serve({ ...working, [`${JOBS}/99`]: [404, refusal('There is no job 99.')] })
  open('/ingestion/99')
  expect(await screen.findByText(/There is no job 99/)).toBeVisible()
  expect(asked.filter((url) => url.pathname === `${JOBS}/99`)).toHaveLength(1)
})

// Anomalies

test('alerts are listed with what was seen and what was expected', async () => {
  serve(working)
  open('/anomalies?laboratory=LAB-01')
  const region = await card('Alerts')
  const link = await within(region).findByRole('link', { name: 'Queue length' })
  expect(link).toHaveAttribute('href', '/anomalies/7?laboratory=LAB-01')
  expect(rows(region)[1]).toEqual([
    'Queue lengthLAB-01 hematology', '● High', 'Jun 29, 10:00', 'Still active', '24', '1.0', '9.0',
  ])
  expect(region).toHaveTextContent('The data was checked until Jun 29, 23:00.')
})

test('kind, severity, state, place and days reach the question', async () => {
  const asked = serve(working)
  open('/anomalies?department=hematology')
  const region = await card('Alerts')
  await userEvent.selectOptions(within(region).getByLabelText('Kind'), 'Failure rate')
  await userEvent.selectOptions(within(region).getByLabelText('Severity'), 'Medium')
  await userEvent.selectOptions(within(region).getByLabelText('State'), 'Over')
  await waitFor(() => {
    expect(Object.fromEntries(last(asked, ALERTS) ?? [])).toEqual({
      start_date: '2026-05-31', end_date: '2026-06-29', department: 'hematology',
      category: 'failure_rate', severity: 'medium', active: 'false', limit: '25',
    })
  })
  await userEvent.selectOptions(within(region).getByLabelText('State'), 'All')
  // Asked before, so it comes from memory. Only the address says that it changed.
  expect(address.current).toBe('/anomalies?department=hematology&category=failure_rate&severity=medium')
})

test('no alerts and never checked are different answers', async () => {
  const detector = { name: 'statistical', version: '1', checked_until: '2026-06-29T23:00:00Z' }
  serve({ ...working, [ALERTS]: [200, { items: [], next_after: null, detector }] })
  open('/anomalies')
  expect(await screen.findByText('No alerts match these filters')).toBeVisible()
})

test('without detection, the list does not claim that all is well', async () => {
  serve({ ...working, [ALERTS]: [200, { items: [], next_after: null, detector: null }] })
  open('/anomalies')
  expect(await screen.findByText('Nothing was checked yet. Run make detect.')).toBeVisible()
})

test('an alert shows the evidence and the rule', async () => {
  serve({ ...working, [`${ALERTS}/7`]: [200, { ...alertDetail, related: [{ ...alertDetail, id: 8, category: 'workload' }] }] })
  open('/anomalies/7?days=90')
  expect(await screen.findByRole('heading', { name: 'Queue length: LAB-01 hematology' })).toBeVisible()
  expect(screen.getByText('24 tests were waiting.')).toBeVisible()
  expect(figure('Observed')).toHaveTextContent('24tests waiting, in 3 hours')
  expect(figure('Expected')).toHaveTextContent('1.0')
  expect(figure('Score')).toHaveTextContent('9.020.0 raises an alert')
  expect(figure('Lasted')).toHaveTextContent('3 hstrongest Jun 29, 11:00: 30')
  expect(await table('Observed and expected')).toEqual([
    ['Time (UTC)', 'Observed', 'Expected', 'Score'],
    ['2026-06-29 09:00', '2', '1', '–'],
    ['2026-06-29 10:00', '24', '1', '9'],
  ])
  const method = await card('How it was detected')
  expect(method).toHaveTextContent('the score reaches 20.0 and the value is at least 3 times the expected one')
  expect(method).toHaveTextContent('below half of that for 6 hours')
  const others = await card('At the same time')
  expect(within(others).getByRole('link', { name: 'Workload' })).toHaveAttribute('href', '/anomalies/8?days=90')
  expect(screen.getByRole('link', { name: 'All alerts' })).toHaveAttribute('href', '/anomalies?days=90')
  expect(screen.getByRole('link', { name: 'See this place and time in analytics' })).toHaveAttribute(
    'href', '/analytics?start_date=2026-06-22&end_date=2026-06-29&laboratory=LAB-01&department=hematology',
  )
})

test('an alert without stored numbers says how to get them', async () => {
  serve({ ...working, [`${ALERTS}/7`]: [200, { ...alertDetail, series: null }] })
  open('/anomalies/7')
  expect(await screen.findAllByText(/Run make detect to add them/)).toHaveLength(2)
  expect(figure('Observed')).toHaveTextContent('24')
})

test('an alert that does not exist says so', async () => {
  serve({ ...working, [`${ALERTS}/99`]: [404, refusal('There is no anomaly 99.')] })
  open('/anomalies/99')
  expect(await screen.findByText(/There is no anomaly 99/)).toBeVisible()
})

test('operations leads to the alert', async () => {
  serve(working)
  open('/?laboratory=LAB-01')
  await userEvent.click(await screen.findByRole('link', { name: 'Queue length' }))
  expect(await screen.findByRole('heading', { name: 'Queue length: LAB-01 hematology' })).toBeVisible()
  expect(address.current).toBe('/anomalies/7?laboratory=LAB-01')
})

// Forecasts

const day = (date: string, predicted: number, actual: number | null = null) => ({
  date, predicted, lower: predicted - 10, upper: predicted + 10, actual,
})
const past = Array.from({ length: 7 }, (_, i) => day(`2026-06-${String(23 + i)}`, 100, 100))
const accuracy = {
  forecasts: 28, zero_days: 0, mae: 6, rmse: 8, mape: 0.07, wape: 0.06, interval_coverage: 0.9, seasonal_naive_mae: 8,
}
const run = {
  model: 'm', version: '1', generated_at: '2026-06-30T00:00:00Z', trained_from: '2026-01-01',
  trained_to: '2026-06-29', coverage: 0.9, required_history_days: 56,
}
function forecasts(query: URLSearchParams): [number, unknown] {
  const measure = query.get('measure')
  const ready = { status: 'ready', history_days: 180, accuracy, past, forecast: [day('2026-06-30', 440), day('2026-07-01', 400)] }
  const series =
    query.get('group_by') === 'department'
      ? [{ ...ready, group: 'hematology' }, { ...ready, group: 'immunology', status: 'insufficient_history', history_days: 9, past: [], forecast: [], accuracy: null }]
      : [{ ...ready, group: query.get('group_by') && 'LAB-01' }]
  return [200, { measure, run, series }]
}
const arrivals = {
  period: { start_date: '2026-06-02', end_date: '2026-06-29' },
  series: [{
    group: null,
    points: [['08', 10], ['09', 50], ['10', 30], ['11', 10], ['20', 0]].map(([hour, arrived]) => ({
      start: `2026-06-02T${String(hour)}:00:00Z`, arrived, completed: 0, failed: 0, backlog: 0,
    })),
  }],
}
const predicting: Replies = {
  ...working, [FORECASTS]: forecasts, '/api/v1/analytics/throughput': [200, arrivals],
}

test('forecasts show the week, its peak and how good they usually are', async () => {
  const asked = serve(predicting)
  open('/forecasts')
  await waitFor(() => { expect(figure('Tests in the next 7 days')).toHaveTextContent('840700 in the 7 days before') })
  expect(figure('Busiest day')).toHaveTextContent('Tue, Jun 30440, or 430 to 450')
  await waitFor(() => { expect(figure('Busiest hours (UTC)')).toHaveTextContent('08:00 to 11:0090%') })
  expect(figure('Usual error')).toHaveTextContent('6.0%per day, 25% less than repeating last week')
  expect(last(asked, '/api/v1/analytics/throughput')?.toString()).toBe(
    'interval=hour&start_date=2026-06-02&end_date=2026-06-29',
  )
  const parts = rows(await card('Departments by day'))
  expect(parts[0]).toEqual(['Department', 'TueJun 30', 'WedJul 1', '7 days', 'vs. last week'])
  expect(parts[1]).toEqual(['Hematology', '440 (busiest day)', '400', '840', '+20%'])
  expect(parts[2]).toEqual(['Immunology', 'Too little history for a forecast (9 days)'])
})

test('the chart of the forecast is also a table', async () => {
  serve(predicting)
  open('/forecasts')
  const lines = await table('Tests per day')
  expect(lines[0]).toEqual(['Day', 'Actual', 'Forecast', 'At least', 'At most'])
  expect(lines.at(-2)).toEqual(['2026-06-30', '–', '440', '430', '450'])
  expect(lines[1]).toEqual(['2026-06-23', '100', '100', '90', '110'])
})

test('the forecast is compared with the simplest one at every level', async () => {
  serve(predicting)
  open('/forecasts')
  const region = await card('How good the forecasts are')
  await within(region).findByText('All together')
  expect(rows(region)).toEqual([
    ['Forecast for each', 'Series', 'Error', 'Repeating last week', 'Difference', 'Inside the interval'],
    ['All together', '1', '6.0%', '8.0%', '25% better', '90.0%'],
    ['Laboratory and department', '12', '6.0%', '4.8%', '25% worse', '90.0%'],
  ])
  await userEvent.click(screen.getByRole('radio', { name: 'Samples' }))
  await waitFor(() => { expect(rows(region)).toHaveLength(2) })
  expect(address.current).toBe('/forecasts?count=samples')
})

test('the parts depend on the selected place', async () => {
  const asked = serve(predicting)
  open('/forecasts')
  await userEvent.click(await screen.findByRole('radio', { name: 'Laboratories' }))
  expect(await card('Laboratories by day')).toBeVisible()
  await userEvent.selectOptions(screen.getByLabelText('Laboratory'), 'LAB-01')
  expect(await card('Departments by day')).toBeVisible()
  await userEvent.selectOptions(screen.getByLabelText('Department'), 'hematology')
  expect(await card('Instruments by day')).toBeVisible()
  const parts = asked.filter((url) => url.searchParams.get('group_by') === 'instrument').at(-1)
  expect(Object.fromEntries(parts?.searchParams ?? [])).toEqual({
    laboratory: 'LAB-01', department: 'hematology', measure: 'tests', group_by: 'instrument',
  })
  await userEvent.click(screen.getByRole('radio', { name: 'Samples' }))
  expect(await screen.findByText('There are no forecasts for smaller parts of this selection')).toBeVisible()
  await userEvent.click(screen.getByRole('radio', { name: 'Tests' }))
  expect(await card('Instruments by day')).toBeVisible()
  await userEvent.selectOptions(screen.getByLabelText('Instrument'), 'LAB-01-HEM-01')
  expect(await screen.findByText('There are no forecasts for smaller parts of this selection')).toBeVisible()
  expect(screen.queryByRole('radio', { name: 'Samples' })).not.toBeInTheDocument()
})

test('a period is not offered, but kept for the other pages', async () => {
  serve(predicting)
  open('/forecasts?days=90&laboratory=LAB-01')
  await card('Departments by day')
  expect(screen.queryByLabelText('From')).not.toBeInTheDocument()
  expect(screen.queryByRole('radio', { name: '90 days' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Anomalies' })).toHaveAttribute('href', '/anomalies?days=90&laboratory=LAB-01')
})

test('a missing forecast is explained', async () => {
  serve({
    ...working,
    [FORECASTS]: [200, { measure: 'tests', run: null, series: [] }],
    '/api/v1/forecasts/evaluation': [200, { run: null, levels: [] }],
  })
  open('/forecasts')
  await waitFor(() => {
    expect(screen.getAllByText('Nothing was forecast yet. Run make forecast.')).toHaveLength(2)
  })
  expect(screen.queryByText('Busiest day')).not.toBeInTheDocument()
})

test('a combination without a forecast is explained instead of asked', async () => {
  const asked = serve(predicting)
  open('/forecasts?instrument=LAB-01-HEM-01&test_category=Blood%20count')
  expect(await screen.findByText('There is no forecast for this combination of filters')).toBeVisible()
  expect(last(asked, FORECASTS)).toBeUndefined()
})

test.each([
  ['/ingestion', 'Ingestion jobs'],
  ['/anomalies', 'Alerts'],
  ['/forecasts', 'How good the forecasts are'],
])('%s reports an outage in each part', async (path, name) => {
  serve({
    '/api/v1/analytics/filters': working['/api/v1/analytics/filters'],
    '/api/v1/instruments': working['/api/v1/instruments'],
  })
  open(path)
  expect(await within(await card(name)).findByRole('button', { name: /again/ })).toBeVisible()
})
