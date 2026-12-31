import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { count, day, fullDay } from '../lib/format'
import type { Forecasts } from '../types/api'
import { axis, Legend, margin, readout, type Series, yAxis } from './chart'

type Day = Forecasts['series'][number]['forecast'][number]

const SERIES: Series[] = [
  { key: 'actual', name: 'Actual', color: 'var(--color-series-1)' },
  { key: 'predicted', name: 'Forecast', color: 'var(--color-series-2)' },
]

interface Props {
  days: Day[]
  coverage: string
  /** The last day that the forecast knew. */
  knownUntil?: string | undefined
  title?: string
  height?: number
}

export function ForecastChart(props: Props) {
  const { days, coverage, knownUntil, height = 240 } = props
  const { title = 'Tests per day, actual and forecast' } = props
  const data = days.map((d) => ({ ...d, range: [d.lower, d.upper] }))
  return (
    <>
      <Legend series={SERIES}>
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-3 w-4 rounded-sm bg-series-2/20" />
          {coverage} interval
        </li>
        {knownUntil && (
          <li className="flex items-center gap-1.5">
            <span aria-hidden className="h-3.5 border-l-2 border-dashed border-muted" />
            Data ends
          </li>
        )}
      </Legend>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={margin} title={title}>
          <CartesianGrid vertical={false} stroke="var(--color-grid)" />
          <XAxis dataKey="date" {...axis} tickFormatter={day} minTickGap={28} />
          <YAxis {...yAxis} tickFormatter={count} allowDecimals={false} />
          <Tooltip
            content={readout(
              SERIES,
              fullDay,
              (value) => count(value === null ? null : Math.round(value)),
              (row) => `${coverage} interval: ${count(Number(row.lower))} to ${count(Number(row.upper))}`,
            )}
            cursor={{ stroke: 'var(--color-muted)', strokeWidth: 1 }}
            isAnimationActive={false}
          />
          {knownUntil && (
            <ReferenceLine
              x={knownUntil}
              stroke="var(--color-muted)"
              strokeWidth={1.5}
              strokeDasharray="4 4"
            />
          )}
          <Area
            dataKey="range"
            fill="var(--color-series-2)"
            fillOpacity={0.15}
            stroke="none"
            activeDot={false}
            isAnimationActive={false}
          />
          {[...SERIES].reverse().map(({ key, name, color }) => (
            <Line
              key={key}
              dataKey={key}
              name={name}
              stroke={color}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: 'var(--color-surface)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
    </>
  )
}
