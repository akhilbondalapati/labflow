import type { Benchmarks } from '../types/api'
import { count, decimal, percent } from './format'

type Goal = Benchmarks['goals'][number]

interface Described {
  name: string
  about: string
  show: (value: number) => string
}

const GOALS: Record<Goal['name'], Described> = {
  records_ingested: {
    name: 'Records ingested',
    about: 'in one file',
    show: count,
  },
  ingestion_speed: {
    name: 'Ingestion speed',
    about: 'for the largest file, median run',
    show: (value) => `${count(value)} per second`,
  },
  response_time: {
    name: 'Response time',
    about: '95% of the answers, slowest endpoint, one month, 10 clients',
    show: (value) => `${decimal(value, 0)} ms`,
  },
  anomaly_f1: {
    name: 'Anomaly detection, F1',
    about: 'on datasets that were kept aside',
    show: (value) => decimal(value, 2),
  },
  forecast_mape: {
    name: 'Seven-day forecast, MAPE',
    about: 'all samples per day, on datasets that were kept aside',
    show: percent,
  },
}

export function describeGoal(goal: Goal) {
  const { name, about, show } = GOALS[goal.name]
  return {
    name,
    about,
    target: `${goal.more_is_better ? 'at least' : 'below'} ${show(goal.target)}`,
    measured: show(goal.measured),
  }
}

/** Milliseconds with as many digits as still mean something. */
export function millis(value: number | null): string {
  if (value === null) return decimal(null)
  if (value >= 1000) return `${decimal(value / 1000, 2)} s`
  return `${decimal(value, value < 1 ? 2 : value < 100 ? 1 : 0)} ms`
}

/** How the second way compares with the first one, for example "4.2 times as fast". */
export function speedup(before: number, after: number): string {
  if (after <= 0 || before <= 0) return decimal(null)
  const factor = before / after
  // Two digits, because the times behind it are not more exact than that.
  if (factor >= 1.05) return `${factor < 10 ? decimal(factor) : count(Number(factor.toPrecision(2)))}× as fast`
  return factor > 0.95 ? 'the same' : `${decimal(1 / factor)}× slower`
}

/** Shares of one processor core. More than 100% means that more than one was busy. */
export function cores(cpuSeconds: number | null, seconds: number): string {
  return cpuSeconds === null || seconds <= 0 ? decimal(null) : percent(cpuSeconds / seconds, 0)
}
