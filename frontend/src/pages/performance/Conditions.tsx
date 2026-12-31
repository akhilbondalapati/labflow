import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import { capitalized, fullDay } from '../../lib/format'
import type { Benchmarks } from '../../types/api'
import type { BenchmarkQuery } from '../Performance'

const COLUMNS = [{ name: 'Benchmark' }, { name: 'Date' }, { name: 'Computer' }, { name: 'Software' }, { name: 'Code' }]

function conditions({ ingestion, api, indexes }: Benchmarks) {
  const found = { Ingestion: ingestion, 'API and first answers': api, Indexes: indexes }
  return Object.entries(found).flatMap(([name, result]) => (result ? [{ name, on: result.measured_on }] : []))
}

export function Conditions({ query }: { query: BenchmarkQuery }) {
  return (
    <DataCard
      title="How it was measured"
      note="Speeds depend on all of this. The scores of anomaly detection and forecasts do not"
      query={query}
      empty={(data) => conditions(data).length === 0 && 'No benchmark has saved results here'}
    >
      {(data) => (
        <Listing
          caption="Conditions of each benchmark"
          columns={COLUMNS}
          rows={conditions(data).map(({ name, on }) => ({
            key: name,
            cells: [
              <span key="name" className="block max-w-56 min-w-44">
                <span className="block font-medium">{name}</span>
                <span className="text-muted">{capitalized(on.where)}. {capitalized(on.settings)}</span>
              </span>,
              fullDay(on.date),
              <Lines
                key="computer"
                lines={[
                  `${on.cpu}, ${String(on.cpu_cores)} cores, ${String(on.memory_gb)} GB`,
                  on.docker && `Docker with ${on.docker}`,
                  on.power && `on ${on.power}`,
                ]}
              />,
              <Lines
                key="software"
                lines={[on.operating_system, `PostgreSQL ${on.postgresql}`, `Python ${on.python}`]}
              />,
              <code key="code">{on.commit}</code>,
            ],
          }))}
        />
      )}
    </DataCard>
  )
}

function Lines({ lines }: { lines: string[] }) {
  return lines.filter(Boolean).map((line) => (
    <span key={line} className="block">
      {line}
    </span>
  ))
}
