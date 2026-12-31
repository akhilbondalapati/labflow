import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router'

import { usePages } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { JobStatus } from '../../components/JobStatus'
import { Listing } from '../../components/Listing'
import { count, dayAndTime, NONE } from '../../lib/format'
import { isActive, isStuck, pollJobs } from '../../lib/jobs'
import type { IngestionJob } from '../../types/api'

const JOBS = '/api/v1/ingestion/jobs'
const COLUMNS = [
  { name: 'File' },
  { name: 'Status' },
  { name: 'Received', numeric: true },
  { name: 'Accepted', numeric: true },
  { name: 'Rejected', numeric: true },
  { name: 'Duplicates', numeric: true },
  { name: 'Records/s', numeric: true },
  { name: 'Started', numeric: true },
]

function cellsOf(job: IngestionJob) {
  const speed = job.records_per_second
  return [
    <Link key="file" to={`/ingestion/${String(job.id)}`} className="link block min-w-40 wrap-anywhere">
      {job.source_name}
    </Link>,
    <JobStatus key="status" status={job.status} />,
    count(job.received),
    count(job.accepted),
    count(job.rejected),
    count(job.duplicates),
    speed === null ? NONE : count(Math.round(speed)),
    job.started_at ? dayAndTime(job.started_at) : NONE,
  ]
}

export function Jobs() {
  const { query, more } = usePages(
    JOBS,
    { limit: 20 },
    { every: (data) => pollJobs(data?.items ?? []) },
  )
  const items = query.data?.items ?? []

  // Everything else on the screen was calculated before the new records came.
  const client = useQueryClient()
  const active = items.filter(isActive).length
  const before = useRef(0)
  useEffect(() => {
    if (active < before.current) {
      void client.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] !== JOBS })
    }
    before.current = active
  }, [active, client])

  return (
    <DataCard
      title="Ingestion jobs"
      note="Every file that was ingested, from here or from the command line. Received = accepted + rejected + duplicates"
      query={query}
      empty={(data) => data.items.length === 0 && 'No file was ingested yet'}
    >
      {(data) => (
        <>
          {isStuck(data.items, query.dataUpdatedAt) && (
            <p role="alert" className="mb-3 text-sm text-warn">
              A file has been waiting for a while. The worker may not be running. Check it with{' '}
              <code>docker compose ps worker</code>.
            </p>
          )}
          <Listing
            caption="Ingestion jobs, the latest first"
            columns={COLUMNS}
            rows={data.items.map((job) => ({ key: job.id, cells: cellsOf(job) }))}
            more={more}
          />
        </>
      )}
    </DataCard>
  )
}
