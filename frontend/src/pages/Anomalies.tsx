import { useSearchParams } from 'react-router'

import { usePages } from '../api/useApi'
import { AlertList } from '../components/AlertList'
import { DataCard } from '../components/DataCard'
import { Select } from '../filters/FilterBar'
import { useScope } from '../filters/useFilters'
import { METHODS, measured, placeName } from '../lib/anomalies'
import { capitalized, dayAndTime } from '../lib/format'
import type { Category, Severity } from '../types/api'

const CATEGORIES = Object.entries(METHODS).map(([value, { name }]) => ({ value, label: name }))
const SEVERITIES = ['high', 'medium', 'low'].map((value) => ({ value, label: capitalized(value) }))
const STATES = [
  { value: 'true', label: 'Still active' },
  { value: 'false', label: 'Over' },
]

export function Anomalies() {
  const [search, setSearch] = useSearchParams()
  const { period, place } = useScope()
  const { test_category: tests, ...where } = place
  // Whatever stands in the address is sent. The API refuses what it does not know.
  const own = {
    category: search.get('category') ?? undefined,
    severity: search.get('severity') ?? undefined,
    active: search.get('active') ?? undefined,
  }
  const { query, more } = usePages('/api/v1/anomalies', {
    ...period,
    ...where,
    category: own.category as Category | undefined,
    severity: own.severity as Severity | undefined,
    active: own.active as unknown as boolean | undefined,
    limit: 25,
  })
  const set = (name: keyof typeof own) => (value: string | undefined) => {
    const next = new URLSearchParams(search)
    if (value) next.set(name, value)
    else next.delete(name)
    setSearch(next)
  }
  const checked = query.data?.detector?.checked_until

  return (
    <DataCard
      title="Alerts"
      note={
        <>
          Detected in this period, the latest first.
          {checked && ` The data was checked until ${dayAndTime(checked)}.`}
          {tests && ' Alerts are not split by test category.'}
        </>
      }
      query={query}
      empty={(data) =>
        !data.detector
          ? 'Nothing was checked yet. Run make detect.'
          : data.items.length === 0 && 'No alerts match these filters'
      }
      controls={
        <div className="grid w-full grid-cols-3 gap-2 sm:w-auto">
          <Select label="Kind" all="All kinds" value={own.category} options={CATEGORIES} onChange={set('category')} />
          <Select label="Severity" all="All" value={own.severity} options={SEVERITIES} onChange={set('severity')} />
          <Select label="State" all="All" value={own.active} options={STATES} onChange={set('active')} />
        </div>
      }
      file="alerts"
      table={(data) => ({
        columns: ['Kind', 'Place', 'Severity', 'Detected (UTC)', 'Over (UTC)', 'Observed', 'Expected', 'Unit', 'Score'],
        rows: data.items.map((a) => [
          METHODS[a.category].name,
          placeName(a),
          a.severity,
          a.detected_at,
          a.resolved_at,
          measured(a.observed, a.unit),
          measured(a.expected, a.unit),
          a.unit,
          a.score,
        ]),
      })}
    >
      {(data) => <AlertList caption="Alerts, the latest first" alerts={data.items} more={more} />}
    </DataCard>
  )
}
