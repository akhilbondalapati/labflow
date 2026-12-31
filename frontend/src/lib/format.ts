// Everything is shown in UTC, because the API counts in UTC days.

const locale = 'en-US'
const whole = new Intl.NumberFormat(locale)
const shortDay = new Intl.DateTimeFormat(locale, { month: 'short', day: 'numeric', timeZone: 'UTC' })
const longDay = new Intl.DateTimeFormat(locale, {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
})
const clock = new Intl.DateTimeFormat(locale, {
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
  timeZone: 'UTC',
})

export const NONE = '–'

export function count(value: number | null): string {
  return value === null ? NONE : whole.format(value)
}

export function decimal(value: number | null, digits = 1): string {
  return value === null
    ? NONE
    : value.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function percent(share: number | null, digits = 1): string {
  return share === null ? NONE : `${decimal(share * 100, digits)}%`
}

/** Minutes, or hours once minutes would be hard to picture. */
export function duration(minutes: number | null): string {
  if (minutes === null) return NONE
  return minutes < 600 ? `${decimal(minutes)} min` : `${decimal(minutes / 60)} h`
}

/** Between two moments, in the largest unit that keeps the number readable. */
export function lasted(from: string, to: string): string {
  const hours = (Date.parse(to) - Date.parse(from)) / 3_600_000
  if (hours < 1) return `${decimal(hours * 60, 0)} min`
  return hours < 48 ? `${decimal(hours, Number.isInteger(hours) ? 0 : 1)} h` : `${decimal(hours / 24)} days`
}

/** Seconds of work, from fractions of a second to minutes. */
export function working(seconds: number): string {
  return seconds < 120 ? `${decimal(seconds)} s` : `${decimal(seconds / 60)} min`
}

export function fileSize(bytes: number): string {
  if (bytes < 1000) return `${String(bytes)} bytes`
  return bytes < 1e6 ? `${decimal(bytes / 1000, 0)} KB` : `${decimal(bytes / 1e6)} MB`
}

/** "missing_field" as a person would write it. */
export function spoken(code: string): string {
  return capitalized(code.replaceAll('_', ' '))
}

export function day(value: string): string {
  return shortDay.format(new Date(value))
}

export function fullDay(value: string): string {
  return longDay.format(new Date(value))
}

export function dayAndTime(value: string): string {
  const date = new Date(value)
  return `${shortDay.format(date)}, ${clock.format(date)}`
}

export function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}
