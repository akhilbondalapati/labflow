import type { ReactNode } from 'react'

import { type Status, StatusBadge } from '../components/StatusBadge'
import { useSystemStatus } from '../hooks/useSystemStatus'

function Row({ name, status, children }: { name: string; status: Status; children: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-5 py-4">
      <div>
        <h2 className="font-medium">{name}</h2>
        <p className="text-sm text-muted tabular-nums">{children}</p>
      </div>
      <StatusBadge status={status} />
    </li>
  )
}

export function SystemStatus() {
  const { health, readiness } = useSystemStatus()

  // After a failed poll the last good data is still cached, so errors are checked first.
  const api: Status = health.isError ? 'unavailable' : health.data ? 'operational' : 'checking'
  const database: Status = readiness.isError
    ? 'unknown'
    : readiness.data
      ? readiness.data.database.status === 'ok'
        ? 'operational'
        : 'unavailable'
      : 'checking'
  const latency = readiness.data?.database.latency_ms
  const checkedAt = Math.max(
    health.dataUpdatedAt,
    health.errorUpdatedAt,
    readiness.dataUpdatedAt,
    readiness.errorUpdatedAt,
  )
  const isFetching = health.isFetching || readiness.isFetching

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold">System status</h1>
          <p className="mt-1 text-sm text-muted tabular-nums">
            {checkedAt > 0
              ? `Last checked ${new Date(checkedAt).toLocaleTimeString()}`
              : 'Running the first check'}
          </p>
        </div>
        <button
          type="button"
          // aria-disabled keeps keyboard focus on the button while a check runs.
          aria-disabled={isFetching}
          onClick={() => {
            if (isFetching) return
            void health.refetch()
            void readiness.refetch()
          }}
          className="rounded-md border border-line bg-surface px-3 py-1.5 text-sm font-medium hover:bg-canvas aria-disabled:opacity-60"
        >
          Check now
        </button>
      </div>

      <ul className="mt-6 divide-y divide-line rounded-lg border border-line bg-surface">
        <Row name="API" status={api}>
          {health.isError
            ? health.error.message
            : health.data
              ? `Version ${health.data.version}, ${health.data.environment}`
              : 'Waiting for a response'}
        </Row>
        <Row name="Database" status={database}>
          {database === 'operational' && `Answered in ${String(latency)} ms`}
          {database === 'unavailable' && 'The API is running but cannot reach PostgreSQL.'}
          {database === 'unknown' && 'Cannot be checked while the API is unavailable.'}
          {database === 'checking' && 'Waiting for a response'}
        </Row>
      </ul>
    </>
  )
}
