import { useApi } from '../../api/useApi'
import { Failure, Loading } from '../../components/Notice'
import { type Change, changeOf, StatTile } from '../../components/StatTile'
import { previousPeriod } from '../../filters/filters'
import { useScope } from '../../filters/useFilters'
import { daysBetween } from '../../lib/days'
import { count, dayAndTime, decimal, duration, percent } from '../../lib/format'
import type { Overview } from '../../types/api'

const PATH = '/api/v1/analytics/overview'

function failedShare({ completed, failed }: Overview): number | null {
  return completed + failed > 0 ? failed / (completed + failed) : null
}

export function Figures() {
  const { period, place, data } = useScope()
  const earlier = previousPeriod(period, data)
  const now = useApi(PATH, { ...period, ...place })
  const before = useApi(PATH, earlier && { ...earlier, ...place })

  if (now.error) {
    return (
      <div className="rounded-lg border border-line bg-surface">
        <Failure error={now.error} onRetry={() => void now.refetch()} />
      </div>
    )
  }
  if (!now.data) return <Loading label="the main figures" className="h-60" />

  const it = now.data
  // Only compare answers to questions that belong together.
  const settled = !now.isPlaceholderData && !before.isPlaceholderData && !before.error
  const old = earlier && settled ? before.data : undefined
  const days = daysBetween(period.start_date, period.end_date)
  const versus = days === 1 ? 'vs. the day before' : `vs. the ${String(days)} days before`
  const compare = (
    pick: (overview: Overview) => number | null,
    options?: Parameters<typeof changeOf>[3],
  ): Change | null => changeOf(pick(it), old && pick(old), versus, options)

  const { turnaround_minutes: turnaround, backlog } = it
  return (
    <section aria-labelledby="figures" aria-busy={now.isPlaceholderData}>
      <h2 id="figures" className="sr-only">
        Main figures
      </h2>
      <dl
        className={`grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line transition-opacity lg:grid-cols-4 ${now.isPlaceholderData ? 'opacity-50' : ''}`}
      >
        <StatTile
          label="Samples processed"
          value={count(it.samples_processed)}
          detail={`${count(it.completed)} tests completed`}
          change={compare((o) => o.samples_processed)}
        />
        <StatTile
          label="Throughput"
          value={`${decimal(it.completed_per_hour)} per hour`}
          detail="tests, day and night"
          change={compare((o) => o.completed_per_hour)}
        />
        <StatTile
          label="Median turnaround"
          value={duration(turnaround.median)}
          detail={`${duration(turnaround.mean)} on average`}
          change={compare((o) => o.turnaround_minutes.median, { better: 'less' })}
        />
        <StatTile
          label="95th percentile turnaround"
          value={duration(turnaround.p95)}
          detail="1 in 20 tests takes longer"
          change={compare((o) => o.turnaround_minutes.p95, { better: 'less' })}
        />
        <StatTile
          label="Open tests"
          value={count(backlog.waiting === null ? backlog.running : backlog.waiting + backlog.running)}
          detail={
            backlog.waiting === null
              ? `running at ${dayAndTime(backlog.as_of)}`
              : `${count(backlog.waiting)} waiting, ${count(backlog.running)} running at ${dayAndTime(backlog.as_of)}`
          }
        />
        <StatTile
          label="Instrument utilization"
          value={percent(it.utilization)}
          detail="of the time, on average"
          change={compare((o) => o.utilization, { share: true })}
        />
        <StatTile
          label="Failed tests"
          value={percent(failedShare(it))}
          detail={`${count(it.failed)} tests`}
          change={compare(failedShare, { share: true, better: 'less' })}
        />
        <StatTile
          label="Accepted records"
          value={percent(it.acceptance_rate)}
          detail={
            it.rejected === null
              ? 'not known for one test category'
              : `${count(it.rejected)} records rejected`
          }
          change={compare((o) => o.acceptance_rate, { share: true, better: 'more' })}
        />
      </dl>
    </section>
  )
}
