import { useSearchParams } from 'react-router'

import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { Segmented } from '../../components/Segmented'
import type { Place } from '../../filters/filters'
import { busiestDay, expected, type Group, groupsFor, lastWeek, type Measure } from '../../lib/forecasts'
import { capitalized, count, day, fullDay, NONE, percent } from '../../lib/format'
import type { Forecasts } from '../../types/api'

const NAMES: Record<Group, string> = {
  department: 'Departments',
  laboratory: 'Laboratories',
  instrument: 'Instruments',
}
const STEPS = 4 // only the pale ones, on which dark text stays readable

function change(now: number, before: number | null): string {
  if (!before) return NONE
  const share = now / before - 1
  return `${share < 0 ? '−' : '+'}${percent(Math.abs(share), 0)}`
}

function Week({ data, group }: { data: Forecasts; group: Group }) {
  const dates = data.series.find((s) => s.forecast.length > 0)?.forecast.map((d) => d.date) ?? []
  const cell = 'px-2 py-2 text-right tabular-nums'
  return (
    <>
      <div
        tabIndex={0}
        role="region"
        aria-label={`Forecast by ${group} and day`}
        className="relative overflow-x-auto"
      >
        <table className="w-full border-separate border-spacing-0.5 text-sm">
          <caption className="sr-only">Forecast by {group} and day</caption>
          <thead className="text-muted">
            <tr>
              <th scope="col" className="py-1.5 text-left font-medium">
                {capitalized(group)}
              </th>
              {dates.map((date) => (
                <th key={date} scope="col" className="px-2 py-1.5 text-right font-medium whitespace-nowrap">
                  <span className="block">{fullDay(date).slice(0, 3)}</span>
                  {day(date)}
                </th>
              ))}
              <th scope="col" className="px-2 py-1.5 text-right font-medium">
                7 days
              </th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">
                vs. last week
              </th>
            </tr>
          </thead>
          <tbody>
            {data.series.map((series) => {
              const peak = busiestDay(series)
              const total = expected(series)
              return (
                <tr key={series.group}>
                  <th scope="row" className="pr-3 text-left font-normal whitespace-nowrap">
                    {capitalized(series.group ?? '')}
                  </th>
                  {series.forecast.length === 0 ? (
                    <td colSpan={dates.length + 2} className="px-2 py-2 text-muted">
                      Too little history for a forecast ({series.history_days} days)
                    </td>
                  ) : (
                    <>
                      {series.forecast.map((d) => {
                        const step = peak?.predicted
                          ? Math.min(STEPS - 1, Math.floor((d.predicted / peak.predicted) * STEPS))
                          : 0
                        const busiest = d.date === peak?.date
                        return (
                          <td
                            key={d.date}
                            title={`${count(Math.round(d.lower))} to ${count(Math.round(d.upper))}`}
                            className={`rounded-xs ${cell} ${busiest ? 'font-semibold' : ''}`}
                            style={{ backgroundColor: `var(--color-heat-${String(step)})` }}
                          >
                            {count(Math.round(d.predicted))}
                            {busiest && <span className="sr-only"> (busiest day)</span>}
                          </td>
                        )
                      })}
                      <td className={`${cell} font-medium`}>{count(Math.round(total))}</td>
                      <td className={`${cell} text-muted`}>{change(total, lastWeek(series))}</td>
                    </>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-sm text-muted">
        The darker, the closer to the busiest day of the same row, which is in bold.
      </p>
    </>
  )
}

export function ByPart({ where, measure }: { where: Place; measure: Measure }) {
  const [search, setSearch] = useSearchParams()
  const groups = groupsFor(where, measure)
  const group = groups.find((g) => g === search.get('by')) ?? groups[0]
  const query = useApi('/api/v1/forecasts', group ? { ...where, measure, group_by: group } : null)
  return (
    <DataCard
      title={group ? `${NAMES[group]} by day` : 'Parts by day'}
      note={`Expected ${measure} on each of the next seven days`}
      query={query}
      unavailable={group ? null : 'There are no forecasts for smaller parts of this selection'}
      empty={(data) => data.series.length === 0 && 'There are no forecasts here'}
      controls={
        group && groups.length > 1 ? (
          <Segmented
            label="Split by"
            options={groups.map((value) => ({ value, label: NAMES[value] }))}
            value={group}
            onChange={(value) => {
              const next = new URLSearchParams(search)
              if (value === groups[0]) next.delete('by')
              else next.set('by', value)
              setSearch(next)
            }}
          />
        ) : null
      }
      file="forecast-by-day"
      table={(data) => ({
        columns: [capitalized(group ?? ''), 'Day', 'Forecast', 'At least', 'At most'],
        rows: data.series.flatMap((s) =>
          s.forecast.map((d) => [capitalized(s.group ?? ''), d.date, d.predicted, d.lower, d.upper]),
        ),
      })}
    >
      {(data) => group && <Week data={data} group={group} />}
    </DataCard>
  )
}
