import { type KeyboardEvent, useState } from 'react'

import { decimal } from '../lib/format'
import { HOURS, WEEKDAYS } from './heat'

const STEPS = 7
const clock = (hour: number) => `${String(hour % 24).padStart(2, '0')}:00`

const MOVES: Partial<Record<string, [number, number]>> = {
  ArrowUp: [-1, 0],
  ArrowDown: [1, 0],
  ArrowLeft: [0, -1],
  ArrowRight: [0, 1],
}

/** One row per weekday, one column per hour. The readout below follows pointer and arrow keys. */
export function Heatmap({ week }: { week: (number | null)[][] }) {
  const all = week.flatMap((values, row) =>
    values.map((value, hour) => ({ row, hour, value: value ?? -1 })),
  )
  const busiest = all.reduce((a, b) => (b.value > a.value ? b : a))
  const most = Math.max(busiest.value, 0)
  const [picked, setPicked] = useState<{ row: number; hour: number } | null>(null)
  const shown = picked ?? busiest
  const value = week[shown.row]?.[shown.hour] ?? null

  const color = (tests: number | null) => {
    if (tests === null) return 'transparent'
    const step = most > 0 ? Math.min(STEPS - 1, Math.floor((tests / most) * STEPS)) : 0
    return `var(--color-heat-${String(step)})`
  }
  const onKeyDown = (event: KeyboardEvent) => {
    const move = MOVES[event.key]
    if (!move) return
    event.preventDefault()
    setPicked({
      row: (shown.row + move[0] + WEEKDAYS.length) % WEEKDAYS.length,
      hour: (shown.hour + move[1] + HOURS.length) % HOURS.length,
    })
  }
  const readout = `${WEEKDAYS[shown.row] ?? ''}, ${clock(shown.hour)} to ${clock(shown.hour + 1)}: ${
    value === null ? 'not in this period' : `${decimal(value)} tests on average`
  }`

  return (
    <>
      <div
        role="application"
        aria-label="Tests that arrive per hour of the week. Use the arrow keys to read them."
        tabIndex={0}
        onKeyDown={onKeyDown}
        onPointerLeave={() => {
          setPicked(null)
        }}
        className="overflow-x-auto"
      >
        <div
          aria-hidden
          className="grid min-w-140 gap-0.5 text-xs text-muted"
          style={{ gridTemplateColumns: 'auto repeat(24, minmax(0, 1fr))' }}
        >
          {week.map((values, row) => [
            <span key={`day-${String(row)}`} className="pr-2 leading-7">
              {WEEKDAYS[row]?.slice(0, 3)}
            </span>,
            ...values.map((tests, hour) => (
              <span
                key={`${String(row)}-${String(hour)}`}
                className={`h-7 rounded-xs ${row === shown.row && hour === shown.hour ? 'outline-2 -outline-offset-2 outline-ink' : ''}`}
                style={{ backgroundColor: color(tests) }}
                onPointerEnter={() => {
                  setPicked({ row, hour })
                }}
              />
            )),
          ])}
          <span />
          {HOURS.map((hour) => (
            <span key={hour} className="pt-1 tabular-nums">
              {hour % 3 === 0 ? String(hour).padStart(2, '0') : ''}
            </span>
          ))}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 text-sm">
        <p aria-live="polite">
          {!picked && <span className="text-muted">Busiest hour. </span>}
          {readout}
        </p>
        <div aria-hidden className="flex items-center gap-1.5 text-xs text-muted">
          0
          <span className="flex">
            {Array.from({ length: STEPS }, (_, step) => (
              <span
                key={step}
                className="h-3 w-5"
                style={{ backgroundColor: `var(--color-heat-${String(step)})` }}
              />
            ))}
          </span>
          {decimal(most, 0)}
        </div>
      </div>
    </>
  )
}
