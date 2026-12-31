import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { useEffect } from 'react'
import { MemoryRouter, useLocation } from 'react-router'
import { vi } from 'vitest'

import { createQueryClient } from '../src/api/queryClient'
import type { Answer } from '../src/api/useApi'
import { App } from '../src/App'

export type Reply = [status: number, body: unknown]
/** What a path answers, or "POST path". A missing one is a network failure. */
export type Replies = Record<string, Reply | ((query: URLSearchParams) => Reply | Promise<Reply>) | undefined>

export const options: Answer<'/api/v1/analytics/filters'> = {
  laboratories: ['LAB-01', 'LAB-02'],
  departments: ['hematology', 'immunology'],
  test_categories: [
    { name: 'Blood count', departments: ['hematology'] },
    { name: 'Shared', departments: ['hematology', 'immunology'] },
    { name: 'Thyroid', departments: ['immunology'] },
  ],
  data: { start_date: '2026-01-01', end_date: '2026-06-29' },
}
export const instruments = [
  { code: 'LAB-01-HEM-01', laboratory: 'LAB-01', department: 'hematology' },
  { code: 'LAB-01-IMM-01', laboratory: 'LAB-01', department: 'immunology' },
  { code: 'LAB-02-HEM-01', laboratory: 'LAB-02', department: 'hematology' },
]

const period = { start_date: '2026-05-31', end_date: '2026-06-29' }
const minutes = (mean: number, median: number, p95: number) => ({ mean, median, p95 })

export const overview: Answer<'/api/v1/analytics/overview'> = {
  period, arrived: 1010, completed: 990, failed: 10, samples_processed: 400,
  completed_per_hour: 1.4, turnaround_minutes: minutes(20, 8.75, 80),
  backlog: { as_of: '2026-06-30T00:00:00Z', waiting: 3, running: 5 },
  utilization: 0.273, rejected: 20, acceptance_rate: 0.98,
}
const point = (start: string, completed: number, failed: number) => ({
  start, arrived: completed + failed, completed, failed, backlog: 4,
})
function throughput(query: URLSearchParams): Reply {
  const groups =
    query.get('group_by') === 'laboratory' ? options.laboratories
    : query.get('group_by') === 'department' ? options.departments
    : [null]
  const series = groups.map((group) => ({
    group, points: [point('2026-06-28T00:00:00Z', 90, 10), point('2026-06-29T00:00:00Z', 0, 0)],
  }))
  return [200, { period, series } satisfies Answer<'/api/v1/analytics/throughput'>]
}
function turnaround(query: URLSearchParams): Reply {
  const names = query.get('group_by') === 'laboratory' ? options.laboratories : options.departments
  const group = (name: string | null) => ({
    group: name, tests: 50, turnaround_minutes: minutes(20, 8.75, 80),
    waiting_minutes: minutes(5, 1, 30), processing_minutes: minutes(15, 6, 60),
  })
  return [200, {
    period, overall: group(null), groups: names.map(group),
    histogram: [
      { from_minutes: 0, to_minutes: 5, tests: 10 },
      { from_minutes: 5, to_minutes: null, tests: 40 },
    ],
  } satisfies Answer<'/api/v1/analytics/turnaround-times'>]
}
const used = (instrument: string, utilization: number, error_rate: number) => ({
  instrument, laboratory: 'LAB-01', department: 'hematology',
  busy_minutes: 60, utilization, completed: 99, failed: 1, error_rate,
})
export const job: Answer<'/api/v1/ingestion/jobs/{job_id}'> = {
  id: 3, source_name: 'monday.csv', source_format: 'csv', source_sha256: 'ab'.repeat(32), status: 'succeeded',
  created_at: '2026-06-30T08:00:00Z', started_at: '2026-06-30T08:00:01Z', finished_at: '2026-06-30T08:00:03Z',
  received: 1000, accepted: 950, rejected: 40, duplicates: 10, attempts: 1, active_seconds: 2,
  records_per_second: 500, error: null, reasons: { missing_field: 30, invalid_number: 10 },
}
export const alertDetail: Answer<'/api/v1/anomalies/{anomaly_id}'> = {
  id: 7, category: 'queue_length', severity: 'high', laboratory: 'LAB-01', department: 'hematology',
  instrument: null, detected_at: '2026-06-29T10:00:00Z', resolved_at: '2026-06-29T13:00:00Z',
  summary: '24 tests were waiting.', score: 9, observed: 24, expected: 1, unit: 'tests waiting',
  window_start: '2026-06-29T07:00:00Z', window_end: '2026-06-29T10:00:00Z',
  details: { window_hours: 3 }, peak: { at: '2026-06-29T11:00:00Z', observed: 30, expected: 1, score: 12 },
  detector: { name: 'statistical', version: '1', checked_until: null },
  rule: { threshold: 20, least_effect: 3, quiet_hours: 6 }, related: [],
  series: [
    { at: '2026-06-29T09:00:00Z', observed: 2, expected: 1, score: null },
    { at: '2026-06-29T10:00:00Z', observed: 24, expected: 1, score: 9 },
  ],
}
const accuracy = {
  forecasts: 28, zero_days: 0, mae: 6, rmse: 8, mape: 0.07, wape: 0.06, interval_coverage: 0.9, seasonal_naive_mae: 8,
}
const forecastDay = (date: string, actual: number | null) => ({
  date, predicted: 100.4, lower: 80, upper: 120, actual,
})

const measuredOn = {
  date: '2026-12-31', where: 'local, PostgreSQL in Docker', settings: 'image defaults', cpu: 'Apple M3 Pro',
  cpu_cores: 11, memory_gb: 18, operating_system: 'macOS-26', docker: '4 CPUs', postgresql: '18.7',
  python: '3.12.4', commit: 'f882947abc', power: 'battery',
}
const ingestion = (name: string, records: number, records_per_second: number) => ({
  name, records, records_per_second, slowest: records_per_second - 100, fastest: records_per_second + 50,
  seconds: [1, 2, 3], python_cpu_seconds: 25, database_cpu_seconds: 40, peak_memory_mb: 102, stored_mb: 290.4,
})
const endpoint = (name: string, p95_ms: number) => ({ name, requests: 180, errors: 0, p50_ms: 12, p95_ms, p99_ms: 300 })
const way = (name: string, median_ms: number) => ({ name, median_ms, min_ms: median_ms, max_ms: median_ms })
export const benchmarks: Answer<'/api/v1/performance/benchmarks'> = {
  goals: [
    { name: 'records_ingested', target: 100_000, measured: 1_047_403, more_is_better: true, met: true },
    { name: 'ingestion_speed', target: 1000, measured: 13_857, more_is_better: true, met: true },
    { name: 'response_time', target: 200, measured: 83.6, more_is_better: false, met: true },
    { name: 'anomaly_f1', target: 0.9, measured: 0.786, more_is_better: true, met: false },
    { name: 'forecast_mape', target: 0.15, measured: 0.0541, more_is_better: false, met: true },
  ],
  ingestion: {
    measured_on: measuredOn,
    file_sizes: [ingestion('10,000 records', 10_000, 13_000), ingestion('1,000,000 records', 1_000_000, 10_000)],
    ways_of_writing: [ingestion('Single inserts', 20_000, 398), ingestion('COPY', 20_000, 14_696)],
    batch_sizes: [ingestion('5,000 rows', 100_000, 15_479)],
  },
  api: {
    measured_on: measuredOn, test_results: 1_015_144, target_p95_ms: 200,
    scenarios: [
      { name: 'month, 10 clients', days: 30, clients: 10, requests_per_second: 362.6, endpoints: [endpoint('turnaround times', 83.6), endpoint('overview', 76.6)] },
      { name: 'month, 1 client', days: 30, clients: 1, requests_per_second: 87.6, endpoints: [endpoint('overview', 21)] },
      { name: 'year, 1 client', days: 365, clients: 1, requests_per_second: 20, endpoints: [endpoint('turnaround times', 254.3), endpoint('overview', 200)] },
    ],
    first_answers: [
      { question: 'overview, month', ways: [way('Nothing in memory', 90), way('In PostgreSQL\'s memory', 15.5)] },
      { question: 'overview, year', ways: [way('Nothing in memory', 1400), way('In PostgreSQL\'s memory', 210)] },
    ],
    daily_totals: [{ question: 'tests per day, month', ways: [way('results', 22), way('daily_tests', 1.1)] }],
  },
  indexes: {
    measured_on: measuredOn, test_results: 1_031_367,
    queries: [
      { name: 'daily_workload', without_index_ms: 30, index: 'test_results USING brin', with_index_ms: 7.5, index_mb: 0.04 },
      { name: 'yearly_workload', without_index_ms: 222, index: null, with_index_ms: null, index_mb: null },
    ],
  },
  detection: {
    date: '2026-12-29', datasets: 10, target_f1: 0.9,
    methods: [
      { name: 'LabFlow', in_use: true, precision: 0.874, recall: 0.714, f1: 0.786, f1_low: 0.744, f1_high: 0.825 },
      { name: 'Z-score', in_use: false, precision: 0.88, recall: 0.37, f1: 0.518, f1_low: 0.47, f1_high: 0.562 },
    ],
  },
  forecasts: {
    date: '2026-12-30', datasets: 10, target_mape: 0.15,
    scenarios: [
      { name: 'Ordinary demand', methods: [{ name: 'Weekday smoothing', in_use: true, mape: 0.0541, mape_low: 0.052, mape_high: 0.0566, relative_error: 0.76 }] },
      { name: 'Demand drops by 30%', methods: [{ name: 'Weekday smoothing', in_use: true, mape: 0.0839, mape_low: 0.0812, mape_high: 0.087, relative_error: 0.87 }] },
    ],
  },
}

/** An API in which everything works. */
export const working: Replies = {
  '/api/v1/analytics/filters': [200, options],
  '/api/v1/instruments': [200, { items: instruments, next_after: null }],
  '/api/v1/analytics/overview': [200, overview],
  '/api/v1/analytics/throughput': throughput,
  '/api/v1/analytics/turnaround-times': turnaround,
  '/api/v1/analytics/utilization': [200, {
    period, next_after: null, items: [used('LAB-01-HEM-01', 0.2, 0.05), used('LAB-01-IMM-01', 0.4, 0.01)],
  } satisfies Answer<'/api/v1/analytics/utilization'>],
  '/api/v1/anomalies': [200, {
    items: [{
      id: 7, category: 'queue_length', severity: 'high', laboratory: 'LAB-01', department: 'hematology',
      instrument: null, detected_at: '2026-06-29T10:00:00Z', resolved_at: null,
      summary: '24 tests were waiting.', score: 9, observed: 24, expected: 1, unit: 'tests waiting',
    }],
    next_after: null,
    detector: { name: 'statistical', version: '1', checked_until: '2026-06-29T23:00:00Z' },
  } satisfies Answer<'/api/v1/anomalies'>],
  '/api/v1/forecasts': [200, {
    measure: 'tests',
    run: {
      model: 'm', version: '1', generated_at: '2026-06-30T00:00:00Z', trained_from: '2026-01-01',
      trained_to: '2026-06-29', coverage: 0.9, required_history_days: 56,
    },
    series: [{
      group: null, status: 'ready', history_days: 180, accuracy: null,
      past: [forecastDay('2026-06-29', 97)], forecast: [forecastDay('2026-06-30', null), forecastDay('2026-07-01', null)],
    }],
  } satisfies Answer<'/api/v1/forecasts'>],
  '/api/v1/forecasts/evaluation': [200, {
    run: {
      model: 'm', version: '1', generated_at: '2026-06-30T00:00:00Z', trained_from: '2026-01-01',
      trained_to: '2026-06-29', coverage: 0.9, required_history_days: 56,
    },
    levels: [
      { ...accuracy, measure: 'tests', level: 'total', series: 1 },
      { ...accuracy, measure: 'tests', level: 'laboratory_department', series: 12, mae: 10 },
      { ...accuracy, measure: 'samples', level: 'total', series: 1, wape: 0.05 },
    ],
  } satisfies Answer<'/api/v1/forecasts/evaluation'>],
  '/api/v1/ingestion/jobs': [200, { items: [job], next_after: null } satisfies Answer<'/api/v1/ingestion/jobs'>],
  '/api/v1/ingestion/jobs/3': [200, job],
  '/api/v1/ingestion/jobs/3/errors': [200, {
    items: [{
      source_line: 12, reason: 'missing_field', errors: [{ code: 'missing_field', field: 'unit' }], raw: 'REC-1,SMP-1', raw_truncated: false,
    }],
    next_after: null,
  } satisfies Answer<'/api/v1/ingestion/jobs/{job_id}/errors'>],
  '/api/v1/analytics/data-quality': [200, {
    period, accepted: 980, rejected: 20, acceptance_rate: 0.98, unattributed: 5,
    reasons: [{ reason: 'missing_field', rejected: 15 }, { reason: 'event_order', rejected: 5 }],
    daily: [{ day: '2026-06-28', accepted: 980, rejected: 20 }, { day: '2026-06-29', accepted: 0, rejected: 0 }],
  } satisfies Answer<'/api/v1/analytics/data-quality'>],
  '/api/v1/anomalies/7': [200, alertDetail],
  '/api/v1/performance/benchmarks': [200, benchmarks],
  '/api/v1/performance/database': [200, {
    database_bytes: 63_000_000,
    tables: [{ name: 'test_results', rows: 184_000, table_bytes: 24_000_000, index_bytes: 11_000_000 }],
    ingestion: { files: 2, records: 189_202, active_seconds: 12.5, records_per_second: 15_136.2 },
  } satisfies Answer<'/api/v1/performance/database'>],
  '/api/v1/performance/response-times': [200, {
    since: '2026-06-30T08:00:00Z', kept: 1000,
    routes: [
      { method: 'GET', route: '/samples/{code}', requests: 12, server_errors: 2, p50_ms: 0.44, p95_ms: 80.24, p99_ms: 1200 },
      { method: 'GET', route: '/analytics/overview', requests: 3, server_errors: 0, p50_ms: 4, p95_ms: 5, p99_ms: 6 },
    ],
  } satisfies Answer<'/api/v1/performance/response-times'>],
}

/** Answer like this until changed. Returns every address that was asked for. */
export function serve(replies: Replies): URL[] {
  const asked: URL[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const url = new URL(path, 'http://labflow.test')
    asked.push(url)
    const reply = replies[init?.method === 'POST' ? `POST ${url.pathname}` : url.pathname]
    if (!reply) throw new TypeError('Failed to fetch')
    const [status, body] = typeof reply === 'function' ? await reply(url.searchParams) : reply
    return new Response(JSON.stringify(body), { status })
  }))
  return asked
}

export const address = { current: '' }

function Address() {
  const { pathname, search } = useLocation()
  useEffect(() => {
    address.current = pathname + search
  })
  return null
}

export function open(path: string) {
  const client = createQueryClient()
  // The same rules as in the browser, without waiting between attempts.
  client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retryDelay: 0 } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
        <Address />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
