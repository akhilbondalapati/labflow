import { Link, useLocation, useParams } from 'react-router'

import { useItem } from '../api/useApi'
import { TimeChart } from '../charts/TimeChart'
import { AlertList } from '../components/AlertList'
import { type Asked, DataCard } from '../components/DataCard'
import { Failure, Loading } from '../components/Notice'
import { PageTitle } from '../components/PageTitle'
import { SeverityBadge } from '../components/SeverityBadge'
import { StatTile } from '../components/StatTile'
import { around, duration, measured, METHODS, placeName } from '../lib/anomalies'
import { dayAndTime, decimal } from '../lib/format'
import type { AnomalyDetail } from '../types/api'

const VALUES = [
  { key: 'observed', name: 'Observed', color: 'var(--color-series-1)' },
  { key: 'expected', name: 'Expected', color: 'var(--color-series-2)' },
]
const SCORE = [{ key: 'score', name: 'Score', color: 'var(--color-series-1)' }]
const MISSING =
  'This alert is from before LabFlow stored the numbers behind it. Run make detect to add them.'

const hours = (count: number) =>
  `${decimal(count, Number.isInteger(count) ? 0 : 1)} ${count === 1 ? 'hour' : 'hours'}`

function Figures({ alert }: { alert: AnomalyDetail }) {
  const { unit, peak, rule, details } = alert
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
      <StatTile
        label="Observed"
        value={measured(alert.observed, unit)}
        detail={`${unit}, in ${hours(details.window_hours ?? 0)}`}
      />
      <StatTile
        label="Expected"
        value={measured(alert.expected, unit)}
        detail="from the past of the same place"
      />
      <StatTile
        label="Score"
        value={decimal(alert.score)}
        detail={`${decimal(Number(rule.threshold))} raises an alert, 30 is the most`}
      />
      <StatTile
        label={alert.resolved_at ? 'Lasted' : 'State'}
        value={duration(alert)}
        detail={`strongest ${dayAndTime(peak.at)}: ${measured(peak.observed, unit)}`}
      />
    </dl>
  )
}

function Evidence({ query }: { query: Asked<AnomalyDetail> }) {
  const alert = query.data
  if (!alert) return null
  const series = alert.series ?? []
  const last = series.at(-1)?.at
  // One label per day. Hours of the same day would all have the same one.
  const midnights = series.map((p) => p.at).filter((at) => at.includes('T00:00'))
  const gaps = series.some((p) => p.score === null)
  const span = last
    ? {
        from: alert.detected_at,
        to: alert.resolved_at && alert.resolved_at < last ? alert.resolved_at : last,
        label: 'Alert',
      }
    : null
  const threshold = Number(alert.rule.threshold)
  const empty = (d: AnomalyDetail) => d.series === null && MISSING
  const time = (at: string) => at.slice(0, 16).replace('T', ' ')
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <DataCard
        title="Observed and expected"
        note={`${alert.unit.charAt(0).toUpperCase()}${alert.unit.slice(1)}. Each point looks back over ${hours(alert.details.window_hours ?? 0)}`}
        query={query}
        className="lg:col-span-2"
        empty={empty}
        file={`alert-${String(alert.id)}`}
        table={() => ({
          columns: ['Time (UTC)', 'Observed', 'Expected', 'Score'],
          rows: series.map((p) => [time(p.at), p.observed, p.expected, p.score]),
        })}
      >
        {() => (
          <TimeChart
            title={`${METHODS[alert.category].name}, observed and expected`}
            data={series.map((p) => ({ time: p.at, observed: p.observed, expected: p.expected }))}
            series={VALUES}
            span={span}
            ticks={midnights}
            format={(value) => measured(value, alert.unit)}
            formatTime={dayAndTime}
            fractions
            height={300}
          />
        )}
      </DataCard>
      <DataCard
        title="Score"
        note={`How far from normal, in standard deviations${gaps ? '. Without a line, there was nothing to judge' : ''}`}
        query={query}
        empty={empty}
      >
        {() => (
          <TimeChart
            title="Score of the detector"
            // Below zero means less than usual, which this detector does not look for.
            data={series.map((p) => ({ time: p.at, score: p.score === null ? null : Math.max(p.score, 0) }))}
            series={SCORE}
            span={span}
            ticks={midnights}
            reference={{ value: threshold, label: `Threshold ${decimal(threshold)}` }}
            format={(value) => decimal(value)}
            formatTick={(value) => decimal(value, 0)}
            formatTime={dayAndTime}
            height={300}
          />
        )}
      </DataCard>
    </div>
  )
}

function Method({ alert }: { alert: AnomalyDetail }) {
  const { rule, detector } = alert
  const least = Number(rule.least_effect)
  const enough =
    alert.category === 'instrument_outage'
      ? `the instrument has been idle for at least ${hours(least)}`
      : `the value is at least ${decimal(least, Number.isInteger(least) ? 0 : 2)} times the expected one`
  return (
    <section aria-labelledby="method" className="rounded-lg border border-line bg-surface p-4 sm:p-5">
      <h2 id="method" className="mb-2 font-semibold">
        How it was detected
      </h2>
      <div className="max-w-prose space-y-2 text-sm">
        <p>{METHODS[alert.category].method}</p>
        <p>
          An alert starts when the score reaches {decimal(Number(rule.threshold))} and {enough}. It is over
          once the score has stayed below half of that for {String(rule.quiet_hours)} hours.
        </p>
        <p className="text-muted">
          Detector {detector.name}, version {detector.version}. It only used data that was known when the
          alert started.
        </p>
      </div>
    </section>
  )
}

export function Anomaly() {
  const { id = '' } = useParams()
  const { search } = useLocation()
  const query = useItem('/api/v1/anomalies/{anomaly_id}', id)
  const alert = query.data
  const lastDay = alert?.series?.at(-1)?.at ?? alert?.resolved_at ?? alert?.detected_at

  return (
    <div className="space-y-5">
      <Link to={{ pathname: '/anomalies', search }} className="link text-sm">
        All alerts
      </Link>
      <PageTitle title={alert ? `${METHODS[alert.category].name}: ${placeName(alert)}` : `Alert ${id}`}>
        {alert && (
          <>
            <SeverityBadge severity={alert.severity} />, detected {dayAndTime(alert.detected_at)} UTC
            {alert.instrument && ` in ${alert.laboratory} ${alert.department}`}
          </>
        )}
      </PageTitle>
      {query.error ? (
        <div className="rounded-lg border border-line bg-surface">
          <Failure error={query.error} onRetry={() => void query.refetch()} />
        </div>
      ) : !alert ? (
        <Loading label="the alert" className="h-96" />
      ) : (
        <>
          <p className="max-w-prose">{alert.summary}</p>
          <Figures alert={alert} />
          <Evidence query={query} />
          <div className="grid gap-5 lg:grid-cols-2">
            <Method alert={alert} />
            <DataCard
              title="At the same time"
              note={`Other alerts in ${alert.laboratory} ${alert.department}, which may have the same cause`}
              query={query}
              empty={(d) => d.related.length === 0 && 'Nothing else was unusual here'}
            >
              {(d) => <AlertList caption="Other alerts at the same time" alerts={d.related} />}
            </DataCard>
          </div>
          {lastDay && (
            <Link
              to={{ pathname: '/analytics', search: around(alert, lastDay.slice(0, 10)) }}
              className="button"
            >
              See this place and time in analytics
            </Link>
          )}
        </>
      )}
    </div>
  )
}
