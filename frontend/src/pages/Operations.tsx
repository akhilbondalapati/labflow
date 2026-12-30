import { useApi } from '../api/useApi'
import { TimeChart } from '../charts/TimeChart'
import { DataCard } from '../components/DataCard'
import { useScope } from '../filters/useFilters'
import { addDays } from '../lib/days'
import { count, dayAndTime } from '../lib/format'
import { Alerts } from './operations/Alerts'
import { Figures } from './operations/Figures'
import { Forecast } from './operations/Forecast'

const PATH = '/api/v1/analytics/throughput'
const DONE = [{ key: 'completed', name: 'completed', color: 'var(--color-series-1)' }]
const OPEN = [{ key: 'backlog', name: 'open tests', color: 'var(--color-series-1)' }]

function DailyTests({ className }: { className?: string }) {
  const { period, place } = useScope()
  const query = useApi(PATH, { ...period, ...place })
  return (
    <DataCard
      title="Completed tests per day"
      query={query}
      className={className}
      empty={({ series }) =>
        !series[0]?.points.some((p) => p.arrived + p.completed + p.failed > 0) &&
        'No tests match these filters'
      }
      file="completed-tests-per-day"
      table={({ series }) => ({
        columns: ['Day', 'Arrived', 'Completed', 'Failed'],
        rows: (series[0]?.points ?? []).map((p) => [
          p.start.slice(0, 10),
          p.arrived,
          p.completed,
          p.failed,
        ]),
      })}
    >
      {({ series }) => (
        <TimeChart
          title="Completed tests per day"
          data={(series[0]?.points ?? []).map((p) => ({ time: p.start, completed: p.completed }))}
          series={DONE}
          format={count}
          height={330}
        />
      )}
    </DataCard>
  )
}

/** By the hour, because laboratories catch up at night and a daily figure is always near zero. */
function OpenTests({ className }: { className?: string }) {
  const { period, place } = useScope()
  const week = addDays(period.end_date, -6)
  const start = week > period.start_date ? week : period.start_date
  const query = useApi(PATH, {
    ...place,
    interval: 'hour',
    start_date: start,
    end_date: period.end_date,
  })
  return (
    <DataCard
      title="Open tests by the hour"
      note="Waiting or running, in the last week of the period"
      query={query}
      unavailable={
        place.instrument ? 'Waiting tests are not assigned to an instrument yet' : undefined
      }
      className={className}
      empty={({ series }) =>
        !series[0]?.points.some((p) => (p.backlog ?? 0) > 0) && 'No tests were open in this week'
      }
      file="open-tests"
      table={({ series }) => ({
        columns: ['Start of the hour (UTC)', 'Open tests'],
        rows: (series[0]?.points ?? []).map((p) => [p.start.slice(0, 16).replace('T', ' '), p.backlog]),
      })}
    >
      {({ series }) => (
        <TimeChart
          title="Open tests by the hour"
          data={(series[0]?.points ?? []).map((p) => ({ time: p.start, backlog: p.backlog }))}
          series={OPEN}
          format={count}
          formatTime={dayAndTime}
        />
      )}
    </DataCard>
  )
}

export function Operations() {
  return (
    <>
      <Figures />
      <div className="grid gap-5 lg:grid-cols-3">
        <DailyTests className="lg:col-span-2" />
        <Alerts />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <OpenTests />
        <Forecast />
      </div>
    </>
  )
}
