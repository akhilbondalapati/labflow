import { useSearchParams } from 'react-router'

import { useApi } from '../api/useApi'
import { ForecastChart } from '../charts/ForecastChart'
import { DataCard } from '../components/DataCard'
import { Notice } from '../components/Notice'
import { Segmented } from '../components/Segmented'
import { StatTile } from '../components/StatTile'
import type { Place } from '../filters/filters'
import { useScope } from '../filters/useFilters'
import { addDays } from '../lib/days'
import {
  busiestDay,
  busiestHours,
  expected,
  forecastPlace,
  lastWeek,
  type Measure,
  measuresFor,
} from '../lib/forecasts'
import { capitalized, count, day, dayAndTime, decimal, fullDay, NONE, percent } from '../lib/format'
import type { Forecasts } from '../types/api'
import { ByPart } from './forecasting/ByPart'
import { Performance } from './forecasting/Performance'

const clock = (hour: number) => `${String(hour).padStart(2, '0')}:00`

function Figures({ data, where }: { data: Forecasts; where: Place }) {
  const until = data.run?.trained_to
  const hourly = useApi(
    '/api/v1/analytics/throughput',
    until ? { ...where, interval: 'hour', start_date: addDays(until, -27), end_date: until } : null,
  )
  const [series] = data.series
  if (series?.status !== 'ready') return null
  const total = expected(series)
  const before = lastWeek(series)
  const peak = busiestDay(series)
  const hours = busiestHours(hourly.data?.series[0]?.points ?? [])
  const { accuracy } = series
  const naive = accuracy?.seasonal_naive_mae
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
      <StatTile
        label={`${capitalized(data.measure)} in the next 7 days`}
        value={count(Math.round(total))}
        detail={before === null ? 'the week before is not known' : `${count(before)} in the 7 days before`}
      />
      <StatTile
        label="Busiest day"
        value={peak ? fullDay(peak.date).slice(0, -6) : NONE}
        detail={
          peak
            ? `${count(Math.round(peak.predicted))}, or ${count(Math.round(peak.lower))} to ${count(Math.round(peak.upper))}`
            : ''
        }
      />
      <StatTile
        label="Busiest hours (UTC)"
        value={hours ? `${clock(hours.from)} to ${clock(hours.to)}` : NONE}
        detail={hours ? `${percent(hours.share, 0)} of all tests arrived then in the last 4 weeks` : 'not known'}
      />
      <StatTile
        label="Usual error"
        value={percent(accuracy?.wape ?? null)}
        detail={
          accuracy && naive
            ? `per day, ${decimal(Math.abs(1 - accuracy.mae / naive) * 100, 0)}% ${accuracy.mae <= naive ? 'less' : 'more'} than repeating last week`
            : 'too few past days to measure it'
        }
      />
    </dl>
  )
}

export function Forecasting() {
  const { place, options } = useScope()
  const where = forecastPlace(place, options)
  if (!where) {
    return (
      <div className="rounded-lg border border-line bg-surface">
        <Notice title="There is no forecast for this combination of filters">
          Choose either an instrument or a test category, or neither.
        </Notice>
      </div>
    )
  }
  return <Workspace where={where} />
}

function Workspace({ where }: { where: Place }) {
  const [search, setSearch] = useSearchParams()
  const possible = measuresFor(where)
  const measure: Measure = possible.find((m) => m === search.get('count')) ?? 'tests'
  const query = useApi('/api/v1/forecasts', { ...where, measure })
  const daysOf = ({ series: [it] }: Forecasts) => (it ? [...it.past, ...it.forecast] : [])
  const run = query.data?.run
  return (
    <>
      {query.data && !query.error && <Figures data={query.data} where={where} />}
      <DataCard
        title={`${capitalized(measure)} per day`}
        note={
          run
            ? `Calculated ${dayAndTime(run.generated_at)} UTC from the data of ${day(run.trained_from)} to ${day(run.trained_to)}. Past forecasts were made each week from the days before`
            : 'What happened, and what was and is expected'
        }
        query={query}
        empty={(data) =>
          !data.run
            ? 'Nothing was forecast yet. Run make forecast.'
            : data.series[0]?.status !== 'ready' &&
              `A forecast needs ${String(data.run.required_history_days)} days of data for this place`
        }
        controls={
          possible.length > 1 ? (
            <Segmented
              label="Count"
              options={possible.map((value) => ({ value, label: capitalized(value) }))}
              value={measure}
              onChange={(value) => {
                const next = new URLSearchParams(search)
                if (value === 'tests') next.delete('count')
                else next.set('count', value)
                setSearch(next)
              }}
            />
          ) : null
        }
        file={`forecast-${measure}`}
        table={(data) => ({
          columns: ['Day', 'Actual', 'Forecast', 'At least', 'At most'],
          rows: daysOf(data).map((d) => [d.date, d.actual, d.predicted, d.lower, d.upper]),
        })}
      >
        {(data) => (
          <ForecastChart
            title={`${capitalized(measure)} per day, actual and forecast`}
            days={daysOf(data)}
            coverage={percent(data.run?.coverage ?? null, 0)}
            knownUntil={data.run?.trained_to}
            height={320}
          />
        )}
      </DataCard>
      <ByPart where={where} measure={measure} />
      <Performance measure={measure} />
    </>
  )
}
