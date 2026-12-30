import { useApi } from '../../api/useApi'
import { HOURS, MAX_HOURLY_DAYS, WEEKDAYS, weekOf } from '../../charts/heat'
import { Heatmap } from '../../charts/Heatmap'
import { DataCard } from '../../components/DataCard'
import { useScope } from '../../filters/useFilters'
import { daysBetween } from '../../lib/days'

export function Week() {
  const { period, place } = useScope()
  const fits = daysBetween(period.start_date, period.end_date) <= MAX_HOURLY_DAYS
  const query = useApi(
    '/api/v1/analytics/throughput',
    fits ? { ...period, ...place, interval: 'hour' } : null,
  )
  return (
    <DataCard
      title="When work arrives"
      note="Tests that arrive per hour, averaged over the weeks of the period"
      query={query}
      unavailable={
        fits ? null : `Choose at most ${String(MAX_HOURLY_DAYS)} days to see the hours of the week`
      }
      empty={({ series }) =>
        !series[0]?.points.some((p) => p.arrived > 0) && 'No tests match these filters'
      }
      file="arrivals-by-hour-of-the-week"
      table={({ series }) => {
        const week = weekOf(series[0]?.points ?? [])
        return {
          columns: ['Hour (UTC)', ...WEEKDAYS],
          rows: HOURS.map((hour) => [
            `${String(hour).padStart(2, '0')}:00`,
            ...week.map((values) => {
              const value = values[hour] ?? null
              return value === null ? null : Math.round(value * 10) / 10
            }),
          ]),
        }
      }}
    >
      {({ series }) => <Heatmap week={weekOf(series[0]?.points ?? [])} />}
    </DataCard>
  )
}
