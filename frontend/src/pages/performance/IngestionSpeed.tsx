import { useState } from 'react'

import { DataCard } from '../../components/DataCard'
import { Measures } from '../../components/Measures'
import { Segmented } from '../../components/Segmented'
import { count, working } from '../../lib/format'
import { cores } from '../../lib/performance'
import type { Benchmarks } from '../../types/api'
import type { BenchmarkQuery } from '../Performance'

type Results = NonNullable<Benchmarks['ingestion']>
type Part = 'file_sizes' | 'ways_of_writing' | 'batch_sizes'

const PARTS: { value: Part; label: string; about: string }[] = [
  { value: 'file_sizes', label: 'File size', about: 'From a small file to about a million records' },
  {
    value: 'ways_of_writing',
    label: 'Way of writing',
    about: 'The same 20,000 records, written to PostgreSQL in three ways. LabFlow uses COPY',
  },
  {
    value: 'batch_sizes',
    label: 'Batch size',
    about: 'The same 100,000 records with more or fewer rows per transaction. LabFlow uses 5,000',
  },
]

/** The largest file, because small ones are over before anything can go wrong. */
function Effort({ results }: { results: Results }) {
  const largest = results.file_sizes.reduce((a, b) => (b.records > a.records ? b : a))
  const seconds = largest.records / largest.records_per_second
  return (
    <p className="mt-4 text-sm text-muted">
      The largest file took {working(seconds)}. The ingesting process used {cores(largest.python_cpu_seconds, seconds)}{' '}
      of a processor core, PostgreSQL {cores(largest.database_cpu_seconds, seconds)}, and the process needed at
      most {count(largest.peak_memory_mb)} MB of memory. The database grew to {count(Math.round(largest.stored_mb))} MB.
    </p>
  )
}

export function IngestionSpeed({ query }: { query: BenchmarkQuery }) {
  const [part, setPart] = useState<Part>('file_sizes')
  const about = PARTS.find(({ value }) => value === part)?.about ?? ''
  const found = (data: Benchmarks) => data.ingestion?.[part] ?? []
  return (
    <DataCard
      title="Ingestion speed"
      note={`${about}. Records per second, from reading the file to the last commit`}
      query={query}
      empty={(data) => !data.ingestion && 'Not measured yet. Run make benchmark-ingestion.'}
      controls={<Segmented label="Compare" options={PARTS} value={part} onChange={setPart} />}
      file={`ingestion-${part.replaceAll('_', '-')}`}
      table={(data) => ({
        columns: ['Run', 'Records', 'Records per second', 'Slowest run', 'Fastest run', 'Python CPU seconds', 'PostgreSQL CPU seconds', 'Peak memory (MB)', 'Stored (MB)'],
        rows: found(data).map((m) => [
          m.name, m.records, m.records_per_second, m.slowest, m.fastest, m.python_cpu_seconds,
          m.database_cpu_seconds, m.peak_memory_mb, m.stored_mb,
        ]),
      })}
    >
      {(data) => (
        <>
          <Measures
            measures={found(data).map((m) => ({
              key: m.name, label: m.name, value: m.records_per_second, low: m.slowest, high: m.fastest,
            }))}
            format={count}
          />
          {data.ingestion && part === 'file_sizes' && <Effort results={data.ingestion} />}
        </>
      )}
    </DataCard>
  )
}
