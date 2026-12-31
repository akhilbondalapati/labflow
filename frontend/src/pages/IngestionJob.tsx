import { Link, useParams, useSearchParams } from 'react-router'

import { useItem, usePages } from '../api/useApi'
import { Bars } from '../components/Bars'
import { DataCard } from '../components/DataCard'
import { JobStatus } from '../components/JobStatus'
import { Listing } from '../components/Listing'
import { Failure, Loading } from '../components/Notice'
import { PageTitle } from '../components/PageTitle'
import { StatTile } from '../components/StatTile'
import { Select } from '../filters/FilterBar'
import { count, dayAndTime, NONE, percent, spoken, working } from '../lib/format'
import { isActive, pollJobs } from '../lib/jobs'
import { meaningOf } from '../lib/reasons'
import type { Answer } from '../api/useApi'

type Job = Answer<'/api/v1/ingestion/jobs/{job_id}'>

const ROWS = [{ name: 'Line', numeric: true }, { name: 'Problems' }, { name: 'Row as received' }]

function Figures({ job }: { job: Job }) {
  const share = (part: number) =>
    job.received > 0 ? `${percent(part / job.received)} of all rows` : 'no rows yet'
  const speed = job.records_per_second
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-5">
      <StatTile
        label="Received"
        value={count(job.received)}
        detail={isActive(job) ? 'rows so far' : 'rows'}
      />
      <StatTile label="Accepted" value={count(job.accepted)} detail={share(job.accepted)} />
      <StatTile label="Rejected" value={count(job.rejected)} detail={share(job.rejected)} />
      <StatTile label="Duplicates" value={count(job.duplicates)} detail={share(job.duplicates)} />
      <StatTile
        label="Throughput"
        value={speed === null ? NONE : `${count(Math.round(speed))}/s`}
        detail={
          `${working(job.active_seconds)} of work` +
          (job.attempts > 1 ? ` in ${String(job.attempts)} attempts` : '')
        }
      />
    </dl>
  )
}

function RejectedRows({ job }: { job: Job }) {
  const [search, setSearch] = useSearchParams()
  const reason = search.get('reason') ?? undefined
  const { query, more } = usePages(
    '/api/v1/ingestion/jobs/{job_id}/errors',
    { limit: 25, ...(reason && { reason }) },
    { id: String(job.id), every: () => (isActive(job) ? 5_000 : 60_000) },
  )
  return (
    <DataCard
      title="Rejected rows"
      note="Kept exactly as they were received, so that they can be corrected and sent again"
      query={query}
      empty={(data) =>
        data.items.length === 0 && (reason ? 'No row was rejected for this reason' : 'No row was rejected')
      }
      controls={
        <Select
          label="Reason"
          all="All reasons"
          value={reason}
          options={Object.keys(job.reasons).map((value) => ({ value, label: spoken(value) }))}
          onChange={(value) => {
            const next = new URLSearchParams(search)
            if (value) next.set('reason', value)
            else next.delete('reason')
            setSearch(next, { replace: true })
          }}
        />
      }
    >
      {(data) => (
        <Listing
          caption="Rejected rows in the order of the file"
          columns={ROWS}
          more={more}
          rows={data.items.map((row) => ({
            key: row.source_line,
            cells: [
              <span key="line" className="block text-right tabular-nums">
                {count(row.source_line)}
              </span>,
              <ul key="problems">
                {row.errors.map((problem, i) => (
                  <li key={i} title={meaningOf(problem.code)}>
                    {spoken(problem.code)}
                    {problem.field && <span className="text-muted"> in {problem.field}</span>}
                  </li>
                ))}
              </ul>,
              <code key="raw" className="text-xs">
                {row.raw}
                {row.raw_truncated && ' … (shortened)'}
              </code>,
            ],
          }))}
        />
      )}
    </DataCard>
  )
}

export function IngestionJob() {
  const { id = '' } = useParams()
  const query = useItem('/api/v1/ingestion/jobs/{job_id}', id, (job) =>
    job ? pollJobs([job]) : 10_000,
  )
  const job = query.data
  const reasons = Object.entries(job?.reasons ?? {})

  return (
    <div className="space-y-5">
      <Link to="/ingestion" className="link text-sm">
        All ingestion jobs
      </Link>
      <PageTitle title={job ? job.source_name : `Ingestion job ${id}`}>
        {job && (
          <span aria-live="polite">
            <JobStatus status={job.status} />, job {job.id}, {job.source_format.toUpperCase()},{' '}
            {job.started_at
              ? `started ${dayAndTime(job.started_at)} UTC`
              : `received ${dayAndTime(job.created_at)} UTC`}
          </span>
        )}
      </PageTitle>
      {query.error ? (
        <div className="rounded-lg border border-line bg-surface">
          <Failure error={query.error} onRetry={() => void query.refetch()} />
        </div>
      ) : !job ? (
        <Loading label="the job" className="h-96" />
      ) : (
        <>
          {job.error && (
            <p role="alert" className="rounded-lg border border-bad/40 bg-surface p-4 text-sm">
              <span className="font-medium text-bad">This job stopped: {job.error}.</span>
              {job.received > 0 && ' The rows before that point are stored.'}
            </p>
          )}
          <Figures job={job} />
          {reasons.length > 0 && (
            <section
              aria-labelledby="reasons"
              className="rounded-lg border border-line bg-surface p-4 sm:p-5"
            >
              <h2 id="reasons" className="mb-4 font-semibold">
                Why rows were rejected
              </h2>
              <Bars
                total={job.rejected}
                bars={reasons.map(([reason, rejected]) => ({
                  key: reason,
                  label: spoken(reason),
                  detail: meaningOf(reason),
                  value: rejected,
                }))}
              />
            </section>
          )}
          {job.status !== 'pending' && <RejectedRows job={job} />}
          <p className="text-xs break-all text-muted">SHA-256 of the file: {job.source_sha256}</p>
        </>
      )}
    </div>
  )
}
