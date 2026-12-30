import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { count, percent } from '../lib/format'
import type { TurnaroundTimes } from '../types/api'
import { axis, margin, readout, yAxis } from './chart'

type Bin = TurnaroundTimes['histogram'][number]

export function binName({ from_minutes: from, to_minutes: to }: Bin): string {
  return to === null ? `${String(from)}+` : `${String(from)}–${String(to)}`
}

export function Histogram({ bins }: { bins: Bin[] }) {
  const total = bins.reduce((sum, bin) => sum + bin.tests, 0)
  const data = bins.map((bin) => ({ name: binName(bin), tests: bin.tests }))
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={margin} title="Tests by turnaround time">
        <CartesianGrid vertical={false} stroke="var(--color-grid)" />
        <XAxis dataKey="name" {...axis} interval="preserveStart" minTickGap={6} />
        <YAxis {...yAxis} tickFormatter={count} allowDecimals={false} />
        <Tooltip
          content={readout(
            [{ key: 'tests', name: 'tests', color: 'var(--color-series-1)' }],
            (label) => `${label} minutes`,
            count,
            (row) => `${percent(Number(row.tests) / total)} of all`,
          )}
          cursor={{ fill: 'var(--color-canvas)' }}
          isAnimationActive={false}
        />
        <Bar
          dataKey="tests"
          fill="var(--color-series-1)"
          maxBarSize={24}
          radius={[4, 4, 0, 0]}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  )
}
