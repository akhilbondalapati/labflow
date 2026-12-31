import { useState } from 'react'

import { DataCard } from '../../components/DataCard'
import { Measures } from '../../components/Measures'
import { Segmented } from '../../components/Segmented'
import { percent } from '../../lib/format'
import type { Benchmarks } from '../../types/api'
import type { BenchmarkQuery } from '../Performance'

// Rounds like the documentation. Intl would turn 0.825 into 0.83, although it is stored as slightly less.
const two = (value: number) => value.toFixed(2)
const share = (value: number) => percent(value)

export function Detection({ query }: { query: BenchmarkQuery }) {
  const found = query.data?.detection
  return (
    <DataCard
      title="Anomaly detection"
      note={`F1 on ${String(found?.datasets ?? 0)} synthetic datasets that were kept aside, with 95% intervals. 1 would be perfect`}
      query={query}
      empty={(data) => !data.detection && 'Not measured yet. Run make benchmark-anomalies.'}
      file="anomaly-detection"
      table={(data) => ({
        columns: ['Method', 'Precision', 'Recall', 'F1', 'F1 at least', 'F1 at most'],
        rows: (data.detection?.methods ?? []).map((m) => [m.name, m.precision, m.recall, m.f1, m.f1_low, m.f1_high]),
      })}
    >
      {({ detection }) =>
        detection && (
          <Measures
            measures={detection.methods.map((m) => ({
              key: m.name, label: m.name, value: m.f1, low: m.f1_low, high: m.f1_high, secondary: !m.in_use,
            }))}
            format={two}
            spreadLabel="95% interval"
            target={{ value: detection.target_f1, label: `Target: ${two(detection.target_f1)}` }}
          />
        )
      }
    </DataCard>
  )
}

export function Forecasts({ query }: { query: BenchmarkQuery }) {
  const [wanted, setWanted] = useState<string | null>(null)
  const scenarios = query.data?.forecasts?.scenarios ?? []
  const pick = (data: Benchmarks) =>
    data.forecasts?.scenarios.find((s) => s.name === wanted) ?? data.forecasts?.scenarios[0]
  const current = query.data && pick(query.data)
  return (
    <DataCard
      title="Forecasts"
      note={`Error of all samples per day (MAPE) on ${String(query.data?.forecasts?.datasets ?? 0)} synthetic datasets that were kept aside, with 95% intervals. Lower is better`}
      query={query}
      empty={(data) => !data.forecasts && 'Not measured yet. Run make benchmark-forecasts.'}
      controls={
        current && (
          <Segmented
            label="Demand"
            options={scenarios.map(({ name }) => ({ value: name, label: name }))}
            value={current.name}
            onChange={setWanted}
          />
        )
      }
      file="forecast-methods"
      table={(data) => ({
        columns: ['Method', 'MAPE', 'At least', 'At most', 'Error compared with last week, all places'],
        rows: (pick(data)?.methods ?? []).map((m) => [m.name, m.mape, m.mape_low, m.mape_high, m.relative_error]),
      })}
    >
      {(data) =>
        data.forecasts && (
          <Measures
            measures={(pick(data)?.methods ?? []).map((m) => ({
              key: m.name,
              label: m.in_use ? `${m.name} (LabFlow)` : m.name,
              value: m.mape,
              low: m.mape_low,
              high: m.mape_high,
              secondary: !m.in_use,
            }))}
            format={share}
            spreadLabel="95% interval"
            target={{ value: data.forecasts.target_mape, label: `Target: ${percent(data.forecasts.target_mape, 0)}` }}
          />
        )
      }
    </DataCard>
  )
}
