import { useSearchParams } from 'react-router'

import { useApi } from '../../api/useApi'
import { colorOf, type Series } from '../../charts/chart'
import { TimeChart } from '../../charts/TimeChart'
import { DataCard } from '../../components/DataCard'
import { Segmented } from '../../components/Segmented'
import { useScope } from '../../filters/useFilters'
import { capitalized, count, percent } from '../../lib/format'
import type { Table } from '../../lib/table'
import type { Throughput } from '../../types/api'

const SPLITS = [
  { value: 'none', label: 'Together' },
  { value: 'laboratory', label: 'By laboratory' },
  { value: 'department', label: 'By department' },
] as const
type Split = (typeof SPLITS)[number]['value']

const MEASURES = [
  { value: 'completed', label: 'Completed' },
  { value: 'arrived', label: 'Arrived' },
  { value: 'failed', label: 'Failed' },
] as const
type Measure = (typeof MEASURES)[number]['value']

type Point = Throughput['series'][number]['points'][number]

function failedShare({ completed, failed }: Point): number | null {
  return completed + failed > 0 ? failed / (completed + failed) : null
}

/** One row per day, and one column per group. */
function pivot({ series }: Throughput, pick: (point: Point) => number | null) {
  return (series[0]?.points ?? []).map((point, i) => {
    const row: Record<string, string | number | null> = { time: point.start }
    for (const { group, points } of series) {
      const own = points[i]
      row[group ?? 'all'] = own ? pick(own) : null
    }
    return row
  })
}

function tableOf(answer: Throughput, pick: (point: Point) => number | null): Table {
  const names = answer.series.map(({ group }) => group ?? 'all')
  return {
    columns: ['Day', ...names.map(capitalized)],
    rows: pivot(answer, pick).map((row) => [
      String(row.time).slice(0, 10),
      ...names.map((name) => row[name] ?? null),
    ]),
  }
}

const nothing = ({ series }: Throughput) =>
  !series.some(({ points }) => points.some((p) => p.arrived + p.completed + p.failed > 0)) &&
  'No tests match these filters'

export function OverTime() {
  const { period, place, options } = useScope()
  const [search, setSearch] = useSearchParams()
  const split: Split = SPLITS.find(({ value }) => value === search.get('split'))?.value ?? 'none'
  const measure: Measure =
    MEASURES.find(({ value }) => value === search.get('measure'))?.value ?? 'completed'
  const query = useApi('/api/v1/analytics/throughput', {
    ...period,
    ...place,
    ...(split === 'none' ? {} : { group_by: split }),
  })

  const choose = (name: string, value: string, usual: string) => {
    const next = new URLSearchParams(search)
    if (value === usual) next.delete(name)
    else next.set(name, value)
    setSearch(next)
  }
  // The answer names its groups, so old data keeps its own names while new data loads.
  const seriesOf = (answer: Throughput, all: string): Series[] =>
    answer.series.map(({ group }) => {
      const known = [options.laboratories, options.departments].find((l) => l.includes(group ?? ''))
      return {
        key: group ?? 'all',
        name: group ? capitalized(group) : all,
        color: known ? colorOf(group ?? '', known) : 'var(--color-series-1)',
      }
    })
  const overall = ({ series }: Throughput) => {
    const points = series.flatMap((s) => s.points)
    const failed = points.reduce((sum, p) => sum + p.failed, 0)
    const ended = points.reduce((sum, p) => sum + p.failed + p.completed, 0)
    return ended > 0 ? failed / ended : null
  }

  return (
    <>
      <DataCard
        title="Tests per day"
        query={query}
        empty={nothing}
        file={`tests-per-day-${measure}`}
        table={(data) => tableOf(data, (p) => p[measure])}
        controls={
          <>
            <Segmented
              label="What to count"
              options={MEASURES}
              value={measure}
              onChange={(value) => {
                choose('measure', value, 'completed')
              }}
            />
            <Segmented
              label="Split the lines"
              options={SPLITS}
              value={split}
              onChange={(value) => {
                choose('split', value, 'none')
              }}
            />
          </>
        }
      >
        {(data) => (
          <TimeChart
            title={`Tests per day, ${measure}`}
            data={pivot(data, (p) => p[measure])}
            series={seriesOf(data, capitalized(measure))}
            format={count}
            height={300}
          />
        )}
      </DataCard>
      <DataCard
        title="Error rate per day"
        note="Failed tests, as a share of all that ended that day. Split like the chart above"
        query={query}
        empty={nothing}
        file="error-rate-per-day"
        table={(data) => tableOf(data, failedShare)}
      >
        {(data) => {
          const rate = overall(data)
          return (
            <TimeChart
              title="Error rate per day"
              data={pivot(data, failedShare)}
              series={seriesOf(data, 'Failed')}
              format={percent}
              fractions
              formatTick={(value) => percent(value, 0)}
              reference={rate === null ? null : { value: rate, label: `Whole period ${percent(rate)}` }}
            />
          )
        }}
      </DataCard>
    </>
  )
}
