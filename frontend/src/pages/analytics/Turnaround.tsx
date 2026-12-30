import { useState } from 'react'

import { useApi } from '../../api/useApi'
import { binName, Histogram } from '../../charts/Histogram'
import { DataCard } from '../../components/DataCard'
import { Segmented } from '../../components/Segmented'
import { useScope } from '../../filters/useFilters'
import { capitalized, count, duration, percent } from '../../lib/format'
import type { TurnaroundTimes } from '../../types/api'

const GROUPS = [
  { value: 'department', label: 'Departments' },
  { value: 'laboratory', label: 'Laboratories' },
] as const
type Group = (typeof GROUPS)[number]['value']

const nothing = (data: TurnaroundTimes) =>
  data.overall.tests === 0 && 'No completed tests match these filters'

function Bar({ name, minutes, most }: { name: string; minutes: number | null; most: number }) {
  return (
    <div className="grid grid-cols-[6.5rem_minmax(0,1fr)_4.5rem] items-center gap-2 text-sm">
      <span className="text-muted">{name}</span>
      <span aria-hidden className="h-2">
        <span
          className="block h-2 rounded-r bg-series-1"
          style={{ width: `${String(((minutes ?? 0) / most) * 100)}%` }}
        />
      </span>
      <span className="text-right tabular-nums">{duration(minutes)}</span>
    </div>
  )
}

export function Turnaround() {
  const { period, place } = useScope()
  const [chosen, setChosen] = useState<Group | null>(null)
  // Comparing departments says nothing once one of them is selected.
  const group = chosen ?? (place.department ? 'laboratory' : 'department')
  const query = useApi('/api/v1/analytics/turnaround-times', {
    ...period,
    ...place,
    group_by: group,
  })
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <DataCard
        title="Turnaround times"
        note="Completed tests, by minutes from arrival to result. The steps get wider to the right"
        query={query}
        empty={nothing}
        file="turnaround-times"
        table={(data) => ({
          columns: ['Minutes', 'Tests', 'Share'],
          rows: data.histogram.map((bin) => [
            binName(bin),
            bin.tests,
            percent(bin.tests / data.overall.tests),
          ]),
        })}
      >
        {(data) => <Histogram bins={data.histogram} />}
      </DataCard>
      <DataCard
        title={group === 'department' ? 'Departments compared' : 'Laboratories compared'}
        note="Turnaround time from arrival to result, and how much of it was waiting"
        query={query}
        empty={nothing}
        file={`${group}-comparison`}
        controls={<Segmented label="Compare" options={GROUPS} value={group} onChange={setChosen} />}
        table={(data) => ({
          columns: ['Name', 'Tests', 'Median (min)', 'Mean (min)', '95th percentile (min)', 'Mean waiting (min)', 'Mean processing (min)'],
          rows: data.groups.map((g) => [
            capitalized(g.group ?? ''),
            g.tests,
            g.turnaround_minutes.median,
            g.turnaround_minutes.mean,
            g.turnaround_minutes.p95,
            g.waiting_minutes.mean,
            g.processing_minutes.mean,
          ]),
        })}
      >
        {(data) => {
          const most = Math.max(...data.groups.map((g) => g.turnaround_minutes.p95 ?? 0), 1)
          return (
            <ul className="space-y-4">
              {data.groups.map((g) => {
                const { mean } = g.turnaround_minutes
                const waiting = mean ? (g.waiting_minutes.mean ?? 0) / mean : null
                return (
                  <li key={g.group}>
                    <p className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                      <span className="font-medium">{capitalized(g.group ?? '')}</span>
                      <span className="text-muted">
                        {count(g.tests)} tests, {percent(waiting, 0)} waiting
                      </span>
                    </p>
                    <Bar name="Median" minutes={g.turnaround_minutes.median} most={most} />
                    <Bar name="95th percentile" minutes={g.turnaround_minutes.p95} most={most} />
                  </li>
                )
              })}
            </ul>
          )
        }}
      </DataCard>
    </div>
  )
}
