import type { AnomalyItem, Category } from '../types/api'
import { addDays } from './days'
import { decimal, lasted, percent } from './format'

/** How each kind of anomaly is found. docs/ANOMALY_DETECTION.md has the details. */
export const METHODS: Record<Category, { name: string; method: string }> = {
  workload: {
    name: 'Workload',
    method:
      'Counts the samples that arrived and compares them with the same weekday and hours of the last four weeks.',
  },
  queue_length: {
    name: 'Queue length',
    method:
      'Compares the number of waiting tests with the middle half of the values at the same time of day in the last four weeks.',
  },
  turnaround_time: {
    name: 'Turnaround time',
    method:
      'Compares how long each test ran with the median of the same test on the same instrument, and with the level of the day before.',
  },
  performance_degradation: {
    name: 'Performance degradation',
    method:
      'Looks for an instrument that was slower than its own median on each of the last two full days.',
  },
  failure_rate: {
    name: 'Failure rate',
    method:
      'Asks how likely this many failed tests would be at the usual rate of the last four weeks (binomial probability).',
  },
  rejection_rate: {
    name: 'Rejection rate',
    method:
      'Asks how likely this many rejected rows would be at the usual rate of the last four weeks (binomial probability).',
  },
  measurement_shift: {
    name: 'Measurement shift',
    method:
      'Asks how likely this many quality control warnings would be at the usual rate of the last four weeks (binomial probability).',
  },
  instrument_outage: {
    name: 'Instrument outage',
    method:
      'Counts the tests that started on the other instruments of the department since this one last started one.',
  },
}

/** A number in the unit of its alert. */
export function measured(value: number | null, unit: string): string {
  if (unit.startsWith('share of')) return percent(value)
  return decimal(value, unit.startsWith('minutes') || (value !== null && Math.abs(value) < 10) ? 1 : 0)
}

export function duration({ detected_at: from, resolved_at: to }: AnomalyItem): string {
  return to === null ? 'Still active' : lasted(from, to)
}

export function placeName(alert: AnomalyItem): string {
  return alert.instrument ?? `${alert.laboratory} ${alert.department}`
}

/** The place and the days around an alert, as filters for the analytics page. */
export function around(alert: AnomalyItem, lastDay: string): string {
  const search = new URLSearchParams({
    start_date: addDays(alert.detected_at.slice(0, 10), -7),
    end_date: lastDay,
    laboratory: alert.laboratory,
    department: alert.department,
  })
  if (alert.instrument) search.set('instrument', alert.instrument)
  return search.toString()
}
