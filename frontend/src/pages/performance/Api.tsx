import { useState } from 'react'

import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import { Measures } from '../../components/Measures'
import { Segmented } from '../../components/Segmented'
import { capitalized, count, decimal } from '../../lib/format'
import { millis } from '../../lib/performance'
import type { Benchmarks } from '../../types/api'
import type { BenchmarkQuery } from '../Performance'

type Scenario = NonNullable<Benchmarks['api']>['scenarios'][number]

const PERIODS = [
  { value: '30', label: 'A month' },
  { value: '365', label: 'A year' },
]
const COLUMNS = ['Question', 'Requests', 'Errors', 'P50 (ms)', 'P95 (ms)', 'P99 (ms)']

export function Api({ query }: { query: BenchmarkQuery }) {
  const [days, setDays] = useState('30')
  const [wanted, setClients] = useState('10')
  const scenarios = query.data?.api?.scenarios.filter((s) => String(s.days) === days) ?? []
  const clients = scenarios.map((s) => s.clients).sort((a, b) => a - b)
  const scenario: Scenario | undefined =
    scenarios.find((s) => String(s.clients) === wanted) ?? scenarios[0]
  const target = query.data?.api?.target_p95_ms ?? 0
  const results = query.data?.api?.test_results
  const among = results === undefined ? '' : `, among ${count(results)} results`
  const missed = scenario?.endpoints.filter((e) => e.p95_ms >= target).length ?? 0
  return (
    <>
      <DataCard
        title="Response times of the API"
        note={`95% of the answers arrived within this time${among}. Each client asks again as soon as it has an answer`}
        query={query}
        empty={(data) => !data.api && 'Not measured yet. Run make benchmark-api.'}
        controls={
          scenario && (
            <>
              <Segmented label="Period" options={PERIODS} value={days} onChange={setDays} />
              <Segmented
                label="Clients"
                options={clients.map((n) => ({
                  value: String(n),
                  label: `${String(n)} ${n === 1 ? 'client' : 'clients'}`,
                }))}
                value={String(scenario.clients)}
                onChange={setClients}
              />
            </>
          )
        }
        file={`response-times-${days}-days-${String(scenario?.clients ?? 0)}-clients`}
        table={() => ({
          columns: COLUMNS,
          rows: (scenario?.endpoints ?? []).map((e) => [
            capitalized(e.name), e.requests, e.errors, e.p50_ms, e.p95_ms, e.p99_ms,
          ]),
        })}
      >
        {() =>
          scenario && (
            <>
              <Measures
                measures={scenario.endpoints.map((e) => ({
                  key: e.name,
                  label: capitalized(e.name),
                  value: e.p95_ms,
                  remark: e.p95_ms >= target ? 'Too slow' : null,
                }))}
                format={millis}
                target={{ value: target, label: `Target: ${millis(target)}` }}
              />
              <p className="mt-4 text-sm text-muted">
                {decimal(scenario.requests_per_second, 0)} requests per second, all together.{' '}
                {missed === 0
                  ? 'Every question stayed below the target.'
                  : `${String(missed)} of ${String(scenario.endpoints.length)} questions missed the target.`}
              </p>
            </>
          )
        }
      </DataCard>
      <FirstAnswers query={query} days={days} />
    </>
  )
}

/** Comparisons are named "overview, month". */
function FirstAnswers({ query, days }: { query: BenchmarkQuery; days: string }) {
  const period = days === '30' ? 'month' : 'year'
  const found = (data: Benchmarks) =>
    data.api?.first_answers.filter((c) => c.question.endsWith(`, ${period}`)) ?? []
  const names = (data: Benchmarks) => found(data)[0]?.ways.map((way) => way.name) ?? []
  const nameOf = (question: string) => capitalized(question.slice(0, question.lastIndexOf(',')))
  return (
    <DataCard
      title="The first answer after a restart"
      note={`Median time for questions about a ${period}, one at a time. After a restart of the computer nothing is in memory, and after one of PostgreSQL the files still are`}
      query={query}
      empty={(data) => found(data).length === 0 && 'Not measured yet. Run make benchmark-api.'}
      file={`first-answers-${period}`}
      table={(data) => ({
        columns: ['Question', ...names(data).map((name) => `${name} (ms)`)],
        rows: found(data).map((c) => [nameOf(c.question), ...c.ways.map((way) => way.median_ms)]),
      })}
    >
      {(data) => (
        <Listing
          caption="First and repeated answers"
          columns={[
            { name: 'Question' },
            ...names(data).map((name) => ({ name, numeric: true })),
          ]}
          rows={found(data).map((c) => ({
            key: c.question,
            cells: [nameOf(c.question), ...c.ways.map((way) => millis(way.median_ms))],
          }))}
        />
      )}
    </DataCard>
  )
}
