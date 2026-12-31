import { useSearchParams } from 'react-router'

import { useApi } from '../../api/useApi'
import { TimeChart } from '../../charts/TimeChart'
import { Bars } from '../../components/Bars'
import { DataCard } from '../../components/DataCard'
import { Segmented } from '../../components/Segmented'
import { periodOf, readFilters, writeFilters } from '../../filters/filters'
import { count, percent, spoken } from '../../lib/format'
import { meaningOf } from '../../lib/reasons'

const RANGES = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: 'all', label: 'All' },
] as const
const SHARE = [{ key: 'share', name: 'rejected', color: 'var(--color-series-1)' }]

const shareOf = (rejected: number, accepted: number) =>
  rejected + accepted > 0 ? rejected / (rejected + accepted) : null

/** The quality of the records by the day they arrived in the laboratory, over all files. */
export function Quality() {
  const [search, setSearch] = useSearchParams()
  const filters = readFilters(search)
  const known = useApi('/api/v1/analytics/filters', {})
  const data = known.data?.data
  const range = RANGES.find(({ value }) => value === filters.range)?.value ?? '30'
  const report = useApi('/api/v1/analytics/data-quality', data ? periodOf({ range }, data) : null)
  // Without the known days, nothing is asked, so their failure is the one to show.
  const query = known.error && !data ? { ...report, error: known.error, refetch: known.refetch } : report
  const unavailable = known.data && !data ? 'There are no records yet' : null
  const empty = (d: { accepted: number; rejected: number }) =>
    d.accepted + d.rejected === 0 && 'No records arrived in these days'

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <DataCard
        title="Rejected records per day"
        note={
          report.data && !unavailable
            ? `${percent(report.data.acceptance_rate)} of ${count(report.data.accepted + report.data.rejected)} records were accepted`
            : 'Share of the records that arrived on each day'
        }
        query={query}
        unavailable={unavailable}
        empty={empty}
        controls={
          <Segmented
            label="Days"
            options={RANGES}
            value={range}
            onChange={(value) => {
              setSearch(writeFilters(search, { range: value }))
            }}
          />
        }
        file="data-quality"
        table={(d) => ({
          columns: ['Day', 'Accepted', 'Rejected', 'Share rejected'],
          rows: d.daily.map((q) => [q.day, q.accepted, q.rejected, shareOf(q.rejected, q.accepted)]),
        })}
      >
        {(d) => (
          <TimeChart
            title="Share of rejected records per day"
            data={d.daily.map((q) => ({ time: q.day, share: shareOf(q.rejected, q.accepted) }))}
            series={SHARE}
            format={percent}
            formatTick={(value) => percent(value, value * 100 === Math.round(value * 100) ? 0 : 1)}
            fractions
          />
        )}
      </DataCard>
      <DataCard
        title="Reasons for rejection"
        note={
          report.data && report.data.unattributed > 0 && !unavailable
            ? `In the same days. ${count(report.data.unattributed)} more rows are too damaged to have a date.`
            : 'In the same days, by the first problem found in each row'
        }
        query={query}
        unavailable={unavailable}
        empty={(d) => empty(d) || (d.rejected === 0 && 'Nothing was rejected in these days')}
        file="rejection-reasons"
        table={(d) => ({
          columns: ['Reason', 'Rejected'],
          rows: d.reasons.map((r) => [r.reason, r.rejected]),
        })}
      >
        {(d) => (
          <div tabIndex={0} role="region" aria-label="List of reasons" className="max-h-72 overflow-y-auto pr-2">
            <Bars
              total={d.rejected}
              bars={d.reasons.map(({ reason, rejected }) => ({
                key: reason,
                label: spoken(reason),
                detail: meaningOf(reason),
                value: rejected,
              }))}
            />
          </div>
        )}
      </DataCard>
    </div>
  )
}
