import { useApi } from '../../api/useApi'
import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import { count, dayAndTime, fileSize, NONE, spoken, working } from '../../lib/format'
import { millis } from '../../lib/performance'

const TABLES = [
  { name: 'Table' },
  { name: 'Rows', numeric: true },
  { name: 'Data', numeric: true },
  { name: 'Indexes', numeric: true },
]
const ROUTES = [
  { name: 'Endpoint' },
  { name: 'Requests', numeric: true },
  { name: 'P50', numeric: true },
  { name: 'P95', numeric: true },
  { name: 'P99', numeric: true },
  { name: 'Errors', numeric: true },
]

export function Stored() {
  const query = useApi('/api/v1/performance/database', {})
  return (
    <DataCard
      title="Stored records"
      note="Counted now, row by row"
      query={query}
      empty={() => false}
      file="stored-records"
      table={(data) => ({
        columns: ['Table', 'Rows', 'Data (bytes)', 'Indexes (bytes)'],
        rows: data.tables.map((t) => [t.name, t.rows, t.table_bytes, t.index_bytes]),
      })}
    >
      {({ tables, database_bytes: size, ingestion }) => (
        <>
          <Listing
            caption="Rows and size of each table"
            columns={TABLES}
            rows={tables.map((t) => ({
              key: t.name,
              cells: [spoken(t.name), count(t.rows), fileSize(t.table_bytes), fileSize(t.index_bytes)],
            }))}
          />
          <p className="mt-4 text-sm text-muted">
            The whole database has {fileSize(size)}.{' '}
            {ingestion.records_per_second === null
              ? 'No file with records was ingested yet.'
              : `${count(ingestion.files)} ${ingestion.files === 1 ? 'file' : 'files'} with ${count(ingestion.records)} records ${ingestion.files === 1 ? 'was' : 'were'} ingested in ${working(ingestion.active_seconds)}, or ${count(Math.round(ingestion.records_per_second))} records per second.`}
          </p>
        </>
      )}
    </DataCard>
  )
}

export function ResponseTimes() {
  const query = useApi('/api/v1/performance/response-times', {})
  const { data } = query
  return (
    <DataCard
      title="Latest response times"
      note={
        data
          ? `Measured in the API since ${dayAndTime(data.since)} UTC, up to ${count(data.kept)} of the latest requests to each endpoint. The way to the browser is not included`
          : 'Measured in the API'
      }
      query={query}
      empty={({ routes }) => routes.length === 0 && 'The API has not answered anything yet'}
      file="latest-response-times"
      table={({ routes }) => ({
        columns: ['Method', 'Endpoint', 'Requests', 'P50 (ms)', 'P95 (ms)', 'P99 (ms)', 'Server errors'],
        rows: routes.map((r) => [r.method, r.route, r.requests, r.p50_ms, r.p95_ms, r.p99_ms, r.server_errors]),
      })}
    >
      {({ routes }) => (
        <Listing
          caption="Latest response times, the slowest first"
          columns={ROUTES}
          rows={routes.map((r) => ({
            key: `${r.method} ${r.route}`,
            cells: [
              <code key="route" className="wrap-anywhere">
                {r.method} {r.route}
              </code>,
              count(r.requests),
              millis(r.p50_ms),
              millis(r.p95_ms),
              millis(r.p99_ms),
              r.server_errors > 0 ? (
                <span key="errors" className="font-medium text-bad">
                  {count(r.server_errors)}
                </span>
              ) : (
                NONE
              ),
            ],
          }))}
        />
      )}
    </DataCard>
  )
}
