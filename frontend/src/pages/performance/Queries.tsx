import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import { capitalized, count, decimal, NONE, spoken } from '../../lib/format'
import { millis, speedup } from '../../lib/performance'
import type { BenchmarkQuery } from '../Performance'

const INDEXED = [
  { name: 'Query' },
  { name: 'Without index', numeric: true },
  { name: 'With index', numeric: true },
  { name: 'Difference', numeric: true },
  { name: 'Size of the index', numeric: true },
]
const TOTALS = [
  { name: 'Question' },
  { name: 'All results, in PostgreSQL', numeric: true },
  { name: 'As the API does it', numeric: true },
  { name: 'Difference', numeric: true },
]

export function Queries({ query }: { query: BenchmarkQuery }) {
  return (
    <>
      <DataCard
        title="Queries with and without an index"
        note={`Time in the database, among ${count(query.data?.indexes?.test_results ?? null)} results. A dash means that no index helped enough to be worth its size`}
        query={query}
        empty={(data) => !data.indexes && 'Not measured yet. Run make benchmark-indexes.'}
        file="indexes"
        table={(data) => ({
          columns: ['Query', 'Without index (ms)', 'With index (ms)', 'Index', 'Size (MB)'],
          rows: (data.indexes?.queries ?? []).map((q) => [
            spoken(q.name), q.without_index_ms, q.with_index_ms, q.index, q.index_mb,
          ]),
        })}
      >
        {(data) => (
          <Listing
            caption="Times with and without each index"
            columns={INDEXED}
            rows={(data.indexes?.queries ?? []).map((q) => ({
              key: q.name,
              cells: [
                spoken(q.name),
                millis(q.without_index_ms),
                millis(q.with_index_ms),
                q.with_index_ms === null ? NONE : speedup(q.without_index_ms, q.with_index_ms),
                q.index_mb === null ? NONE : `${decimal(q.index_mb, 2)} MB`,
              ],
            }))}
          />
        )}
      </DataCard>
      <DataCard
        title="Queries with less to calculate"
        note="The same questions from every single result, and from totals per day. Turnaround times need every result, so NumPy sorts them instead"
        query={query}
        empty={(data) => !data.api?.daily_totals.length && 'Not measured yet. Run make benchmark-api.'}
        file="daily-totals"
        table={(data) => ({
          columns: ['Question', 'Way', 'Median (ms)', 'Fastest (ms)', 'Slowest (ms)'],
          rows: (data.api?.daily_totals ?? []).flatMap((c) =>
            c.ways.map((way) => [capitalized(c.question), way.name, way.median_ms, way.min_ms, way.max_ms]),
          ),
        })}
      >
        {(data) => (
          <Listing
            caption="Times from all results and from daily totals"
            columns={TOTALS}
            rows={(data.api?.daily_totals ?? []).map(({ question, ways: [all, used] }) => ({
              key: question,
              cells: [
                capitalized(question),
                millis(all?.median_ms ?? null),
                millis(used?.median_ms ?? null),
                all && used ? speedup(all.median_ms, used.median_ms) : NONE,
              ],
            }))}
          />
        )}
      </DataCard>
    </>
  )
}
