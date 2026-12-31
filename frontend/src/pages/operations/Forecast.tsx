import { useApi } from '../../api/useApi'
import { ForecastChart } from '../../charts/ForecastChart'
import { DataCard } from '../../components/DataCard'
import { useScope } from '../../filters/useFilters'
import { forecastPlace } from '../../lib/forecasts'
import { count, percent } from '../../lib/format'
import type { Forecasts } from '../../types/api'

const SHOWN_DAYS = 14

function daysOf({ series }: Forecasts) {
  const it = series[0]
  return it ? [...it.past.slice(-SHOWN_DAYS), ...it.forecast] : []
}

export function Forecast({ className }: { className?: string }) {
  const { place, options } = useScope()
  const where = forecastPlace(place, options)
  const query = useApi('/api/v1/forecasts', where && { measure: 'tests', ...where })
  const next = query.data?.series[0]?.forecast ?? []
  const total = next.reduce((sum, d) => sum + d.predicted, 0)
  return (
    <DataCard
      title="Expected workload"
      note={
        where && next.length > 0
          ? `About ${count(Math.round(total))} tests in the ${String(next.length)} days after the data ends`
          : 'Tests per day'
      }
      query={query}
      unavailable={where ? null : 'There is no forecast for this combination of filters'}
      className={className}
      empty={(data) =>
        !data.run
          ? 'Nothing was forecast yet. Run make forecast.'
          : data.series[0]?.status !== 'ready' &&
            `A forecast needs ${String(data.run.required_history_days)} days of data for this place`
      }
      file="expected-workload"
      table={(data) => ({
        columns: ['Day', 'Actual', 'Forecast', 'At least', 'At most'],
        rows: daysOf(data).map((d) => [d.date, d.actual, d.predicted, d.lower, d.upper]),
      })}
    >
      {(data) => (
        <ForecastChart days={daysOf(data)} coverage={percent(data.run?.coverage ?? null, 0)} />
      )}
    </DataCard>
  )
}
