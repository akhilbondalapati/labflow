import { DataCard } from '../../components/DataCard'
import { Listing } from '../../components/Listing'
import { describeGoal } from '../../lib/performance'
import type { BenchmarkQuery } from '../Performance'

// The result comes first, so that a phone shows it without scrolling.
const COLUMNS = [{ name: 'Goal' }, { name: 'Result' }, { name: 'Measured' }, { name: 'Target' }]

export function Goals({ query }: { query: BenchmarkQuery }) {
  return (
    <DataCard
      title="Goals"
      note="Set before anything was measured. A missed goal stays here"
      query={query}
      empty={({ goals }) => goals.length === 0 && 'No benchmark has saved results here'}
    >
      {({ goals }) => (
        <Listing
          caption="Goals and what was measured"
          columns={COLUMNS}
          rows={goals.map((goal) => {
            const { name, about, target, measured } = describeGoal(goal)
            return {
              key: goal.name,
              cells: [
                <span key="name" className="block min-w-44">
                  <span className="block font-medium">{name}</span>
                  <span className="text-muted">{about}</span>
                </span>,
                <span key="result" className={`font-medium ${goal.met ? 'text-ok' : 'text-bad'}`}>
                  <span aria-hidden>{goal.met ? '✓' : '✕'}</span> {goal.met ? 'Met' : 'Missed'}
                </span>,
                <span key="measured" className="font-medium tabular-nums">
                  {measured}
                </span>,
                target,
              ],
            }
          })}
        />
      )}
    </DataCard>
  )
}
