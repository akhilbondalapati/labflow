import { useState } from 'react'

import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { Segmented } from '../../components/Segmented'
import { useScope } from '../../filters/useFilters'
import { percent } from '../../lib/format'
import type { InstrumentUtilization } from '../../types/api'

const ORDERS = [
  { value: 'busiest', label: 'Busiest first' },
  { value: 'errors', label: 'Most errors first' },
  { value: 'name', label: 'By name' },
] as const
type Order = (typeof ORDERS)[number]['value']

function sorted(items: InstrumentUtilization[], order: Order): InstrumentUtilization[] {
  if (order === 'name') return items.toSorted((a, b) => a.instrument.localeCompare(b.instrument))
  if (order === 'busiest') return items.toSorted((a, b) => b.utilization - a.utilization)
  return items.toSorted((a, b) => (b.error_rate ?? -1) - (a.error_rate ?? -1))
}

export function Instruments() {
  const { period, place } = useScope()
  const [order, setOrder] = useState<Order>('busiest')
  const query = useApi('/api/v1/analytics/utilization', { ...period, ...place, limit: 200 })
  return (
    <DataCard
      title="Instruments"
      note="Share of the time with at least one test running, and share of tests that failed"
      query={query}
      empty={(data) => data.items.length === 0 && 'No instruments match these filters'}
      file="instruments"
      controls={<Segmented label="Order" options={ORDERS} value={order} onChange={setOrder} />}
      table={(data) => ({
        columns: ['Instrument', 'Utilization', 'Busy hours', 'Completed', 'Failed', 'Error rate'],
        rows: sorted(data.items, order).map((i) => [
          i.instrument,
          i.utilization,
          Math.round(i.busy_minutes / 6) / 10,
          i.completed,
          i.failed,
          i.error_rate,
        ]),
      })}
    >
      {(data) => (
        <>
          <ul className="gap-x-10 md:columns-2">
            {sorted(data.items, order).map((i) => (
              <li
                key={i.instrument}
                className="grid break-inside-avoid grid-cols-[minmax(0,1fr)_3.5rem_5.5rem] items-center gap-2 py-1.5 text-sm sm:grid-cols-[7.5rem_minmax(0,1fr)_3.5rem_5.5rem]"
              >
                <span>{i.instrument}</span>
                <span aria-hidden className="order-last col-span-3 h-2 rounded bg-heat-1 sm:order-none sm:col-span-1">
                  <span
                    className="block h-2 rounded bg-series-1"
                    style={{ width: percent(i.utilization) }}
                  />
                </span>
                <span className="text-right font-medium tabular-nums">{percent(i.utilization)}</span>
                <span className="text-right text-muted tabular-nums">{percent(i.error_rate)} failed</span>
              </li>
            ))}
          </ul>
          {data.next_after !== null && (
            <p className="mt-3 text-sm text-muted">
              Only the first {data.items.length} instruments are included. Choose a laboratory to see
              the others.
            </p>
          )}
        </>
      )}
    </DataCard>
  )
}
