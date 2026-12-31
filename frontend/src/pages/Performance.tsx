import { useApi } from '../api/useApi'
import { PageTitle } from '../components/PageTitle'
import type { Benchmarks } from '../types/api'
import { Api } from './performance/Api'
import { Conditions } from './performance/Conditions'
import { Goals } from './performance/Goals'
import { IngestionSpeed } from './performance/IngestionSpeed'
import { Detection, Forecasts } from './performance/Models'
import { Queries } from './performance/Queries'
import { ResponseTimes, Stored } from './performance/ThisSystem'

/** What every card with benchmark results gets. They share one question. */
export interface BenchmarkQuery {
  data: Benchmarks | undefined
  error: Error | null
  isPlaceholderData: boolean
  refetch: () => unknown
}

export function Performance() {
  const query = useApi('/api/v1/performance/benchmarks', {})
  return (
    <div className="space-y-8">
      <PageTitle title="System performance">
        Every number here was measured, either right now in this installation or in a benchmark whose
        results are saved in the repository.
      </PageTitle>

      <section aria-labelledby="now" className="space-y-5">
        <h2 id="now" className="font-semibold">
          This installation, now
        </h2>
        <Stored />
        <ResponseTimes />
      </section>

      <section aria-labelledby="benchmarks" className="space-y-5">
        <div>
          <h2 id="benchmarks" className="font-semibold">
            Benchmarks
          </h2>
          <p className="mt-0.5 text-sm text-muted">
            Repeated under known conditions, on one computer without a network. Another computer or a
            deployed system would give other numbers.
          </p>
        </div>
        <Goals query={query} />
        <IngestionSpeed query={query} />
        <Api query={query} />
        <Queries query={query} />
        <div className="grid gap-5 xl:grid-cols-2">
          <Detection query={query} />
          <Forecasts query={query} />
        </div>
        <Conditions query={query} />
      </section>
    </div>
  )
}
