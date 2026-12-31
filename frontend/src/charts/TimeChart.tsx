import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { day, fullDay } from '../lib/format'
import { axis, Legend, margin, readout, type Series, yAxis } from './chart'

interface Props {
  title: string
  data: Record<string, string | number | null>[]
  series: Series[]
  format: (value: number | null) => string
  formatTick?: (value: number) => string
  formatTime?: (time: string) => string
  formatTimeTick?: (time: string) => string
  /** Which times to label. Otherwise as many as fit. */
  ticks?: string[]
  reference?: { value: number; label: string } | null
  /** A stretch of time to shade. Both ends must be times of the data. */
  span?: { from: string; to: string; label: string } | null
  /** Whether values between whole numbers exist. */
  fractions?: boolean
  height?: number
}

export function TimeChart(props: Props) {
  const { title, data, series, format, reference, span, fractions = false, height = 260 } = props
  const { formatTick = format, formatTime = fullDay, formatTimeTick = day, ticks } = props
  return (
    <>
      {(series.length > 1 || reference || span) && (
        <Legend series={series}>
          {reference && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="w-4 border-t-2 border-dashed border-muted" />
              {reference.label}
            </li>
          )}
          {span && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="h-3 w-4 rounded-sm bg-bad/15" />
              {span.label}
            </li>
          )}
        </Legend>
      )}
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={margin} title={title}>
          {span && (
            <ReferenceArea
              x1={span.from}
              x2={span.to}
              fill="var(--color-bad)"
              fillOpacity={0.1}
              stroke="none"
            />
          )}
          <CartesianGrid vertical={false} stroke="var(--color-grid)" />
          <XAxis dataKey="time" {...axis} tickFormatter={formatTimeTick} minTickGap={32} {...(ticks && { ticks })} />
          <YAxis
            {...yAxis}
            tickFormatter={formatTick}
            allowDecimals={fractions}
          />
          <Tooltip
            content={readout(series, formatTime, format)}
            cursor={{ stroke: 'var(--color-muted)', strokeWidth: 1 }}
            isAnimationActive={false}
          />
          {reference && (
            <ReferenceLine
              y={reference.value}
              stroke="var(--color-muted)"
              strokeWidth={1.5}
              strokeDasharray="6 4"
            />
          )}
          {series.map(({ key, name, color }) => (
            <Line
              key={key}
              dataKey={key}
              name={name}
              stroke={color}
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              // A single day has no line to draw, only a point.
              dot={data.length === 1 ? { r: 4, fill: color } : false}
              activeDot={{ r: 4, stroke: 'var(--color-surface)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </>
  )
}
