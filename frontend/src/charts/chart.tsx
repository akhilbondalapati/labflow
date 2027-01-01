import type { ReactNode } from 'react'
import type { TooltipContentProps } from 'recharts'

import { NONE } from '../lib/format'

export interface Series {
  key: string
  name: string
  color: string
}

const COLORS = 8

/** The color belongs to the thing, not to its rank, so filtering never repaints it. */
export function colorOf(name: string, all: readonly string[]): string {
  const index = all.indexOf(name)
  return index < 0 || index >= COLORS ? 'var(--color-muted)' : `var(--color-series-${String(index + 1)})`
}

export const axis = {
  tick: { fill: 'var(--color-muted)', fontSize: 12 },
  tickLine: false,
  axisLine: { stroke: 'var(--color-line)' },
} as const

/** Steps of 1, 2 or 5, which are easier to read than 350 and 700. */
export const yAxis = {
  ...axis,
  axisLine: false,
  width: 'auto',
  niceTicks: 'snap125',
} as const

export const margin = { top: 8, right: 12, bottom: 0, left: 0 }

export function Legend({ series, children }: { series: Series[]; children?: ReactNode }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
      {series.map(({ key, name, color }) => (
        <li key={key} className="flex items-center gap-1.5">
          <span aria-hidden className="h-0.5 w-4 rounded" style={{ backgroundColor: color }} />
          {name}
        </li>
      ))}
      {children}
    </ul>
  )
}

type Row = Record<string, unknown>

/** Every series at this position, with the value first because that is what is looked for. */
export function readout(
  series: Series[],
  title: (label: string) => string,
  format: (value: number | null) => string,
  more?: (row: Row) => string | null,
) {
  return function Readout({ active, payload, label }: Partial<TooltipContentProps>) {
    const row = payload?.[0]?.payload as Row | undefined
    const shown = active && row
    const extra = shown ? more?.(row) : null
    const values = shown
      ? series.map(({ key, name, color }) => {
          const value = row[key]
          return { key, name, color, text: typeof value === 'number' ? format(value) : NONE }
        })
      : []
    return (
      <>
        {/* For screen readers. They only announce changes inside something that they already know, so
            this must be there all the time, although the chart hides what is around it. */}
        <p role="status" className="sr-only visible">
          {shown &&
            [title(String(label)), ...values.map(({ text, name }) => `${text} ${name}`), extra]
              .filter(Boolean)
              .join(', ')}
        </p>
        {shown && (
          <div aria-hidden className="rounded-md border border-line bg-surface px-3 py-2 text-sm shadow-sm">
            <p className="mb-1 text-muted">{title(String(label))}</p>
            <ul className="space-y-0.5">
              {values.map(({ key, name, color, text }) => (
                <li key={key} className="flex items-center gap-2">
                  <span className="h-0.5 w-3 rounded" style={{ backgroundColor: color }} />
                  <span className="font-semibold tabular-nums">{text}</span>
                  <span className="text-muted">{name}</span>
                </li>
              ))}
            </ul>
            {extra && <p className="mt-1 text-muted">{extra}</p>}
          </div>
        )}
      </>
    )
  }
}
