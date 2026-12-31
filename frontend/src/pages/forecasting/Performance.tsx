import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import type { Measure } from '../../lib/forecasts'
import { count, decimal, NONE, percent, spoken } from '../../lib/format'
import type { ForecastEvaluation } from '../../types/api'

type Level = ForecastEvaluation['levels'][number]

const COLUMNS = [
  { name: 'Forecast for each' },
  { name: 'Series', numeric: true },
  { name: 'Error', numeric: true },
  { name: 'Repeating last week', numeric: true },
  { name: 'Difference', numeric: true },
  { name: 'Inside the interval', numeric: true },
]

const levelName = ({ level }: Level) =>
  level === 'total' ? 'All together' : spoken(level).replace('Laboratory ', 'Laboratory and ')

/** Both errors as a share of the actual workload. WAPE is defined for days without any work. */
function errorsOf(level: Level) {
  const { wape, mae, seasonal_naive_mae: naive } = level
  const naiveShare = wape === null || mae === 0 ? null : (wape * naive) / mae
  return { own: wape, naive: naiveShare, change: naive === 0 ? null : mae / naive - 1 }
}

/** How well the method did on past days, compared with the simplest one that could be used. */
export function Performance({ measure }: { measure: Measure }) {
  const query = useApi('/api/v1/forecasts/evaluation', {})
  const levels = (data: ForecastEvaluation) => data.levels.filter((level) => level.measure === measure)
  const coverage = query.data?.run?.coverage
  return (
    <DataCard
      title="How good the forecasts are"
      note={
        <>
          Measured on past days, each forecast only from the days before it. The error is the average
          distance as a share of the actual {measure}. The interval should contain{' '}
          {percent(coverage ?? null, 0)}.
        </>
      }
      query={query}
      empty={(data) =>
        !data.run
          ? 'Nothing was forecast yet. Run make forecast.'
          : levels(data).length === 0 && 'There are too few past days to measure this'
      }
      file="forecast-accuracy"
      table={(data) => ({
        columns: ['Measure', 'Level', 'Series', 'Days', 'MAE', 'RMSE', 'MAPE', 'WAPE', 'MAE of last week', 'Interval coverage'],
        rows: levels(data).map((l) => [
          l.measure, l.level, l.series, l.forecasts, l.mae, l.rmse, l.mape, l.wape, l.seasonal_naive_mae, l.interval_coverage,
        ]),
      })}
    >
      {(data) => (
        <Listing
          caption="Accuracy of the forecasts"
          columns={COLUMNS}
          rows={levels(data).map((level) => {
            const { own, naive, change } = errorsOf(level)
            return {
              key: level.level,
              cells: [
                levelName(level),
                count(level.series),
                percent(own),
                percent(naive),
                change === null ? (
                  NONE
                ) : (
                  <span key="change" className={change < 0 ? 'text-ok' : change > 0 ? 'text-bad' : ''}>
                    {decimal(Math.abs(change) * 100, 0)}% {change <= 0 ? 'better' : 'worse'}
                  </span>
                ),
                percent(level.interval_coverage),
              ],
            }
          })}
        />
      )}
    </DataCard>
  )
}
