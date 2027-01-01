import { useId, useState } from 'react'

import { Segmented } from '../components/Segmented'
import { capitalized } from '../lib/format'
import { isDay } from '../lib/days'
import { choices, type Filters, periodOf, type Range } from './filters'
import { type Scope, useFilterControls } from './useFilters'

const RANGES: { value: Range; label: string }[] = [
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: 'all', label: 'All' },
]

export function Select(props: {
  label: string
  all: string
  value: string | undefined
  options: { value: string; label: string }[]
  onChange: (value: string | undefined) => void
}) {
  const { label, all, value, options, onChange } = props
  // An address can name something that does not exist. The list must not hide that.
  const unknown = value !== undefined && !options.some((option) => option.value === value)
  return (
    <label className="block min-w-0">
      <span className="mb-1 block text-xs font-medium text-muted">{label}</span>
      <select
        className="field"
        value={value ?? ''}
        onChange={(event) => {
          onChange(event.target.value || undefined)
        }}
      >
        <option value="">{all}</option>
        {unknown && <option value={value}>{value}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

function DayField(props: {
  label: string
  value: string
  min: string
  max: string
  onChange: (day: string) => void
}) {
  const { label, value, min, max, onChange } = props
  // While a date is typed, it is often not a date yet, or one in the year 2.
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <label className="block min-w-0">
      <span className="mb-1 block text-xs font-medium text-muted">{label}</span>
      <input
        type="date"
        className="field"
        value={draft ?? value}
        min={min}
        max={max}
        onChange={(event) => {
          const day = event.target.value
          const usable = isDay(day) && day >= min && day <= max
          setDraft(usable ? null : day)
          if (usable) onChange(day)
        }}
        onBlur={() => {
          setDraft(null)
        }}
      />
    </label>
  )
}

const named = (value: string) => ({ value, label: capitalized(value) })

export function FilterBar({ options, instruments, data, dated }: Scope & { dated: boolean }) {
  const { filters, update, reset } = useFilterControls({ options, instruments })
  const [open, setOpen] = useState(false)
  const panel = useId()
  const period = periodOf(filters, data)
  const available = choices(filters, options, instruments)

  const setDays = (start: string, end: string) => {
    update({ range: 'custom', start, end })
  }
  const setPlace = (name: keyof Filters) => (value: string | undefined) => {
    update({ [name]: value })
  }
  const places = [filters.laboratory, filters.department, filters.instrument, filters.test_category]
  const chosen = places.filter(Boolean).length
  const changed = chosen > 0 || (dated && filters.range !== '30')

  return (
    <div role="group" aria-label="Filters" className="rounded-lg border border-line bg-surface p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {dated ? (
          <Segmented
            label="Period"
            options={RANGES}
            value={filters.range === 'custom' ? null : filters.range}
            onChange={(range) => {
              update({ range })
            }}
          />
        ) : (
          <p className="text-sm text-muted">Forecasts always start where the data ends.</p>
        )}
        <div className="flex gap-2">
          <button
            type="button"
            className="button lg:hidden"
            aria-expanded={open}
            aria-controls={panel}
            onClick={() => {
              setOpen(!open)
            }}
          >
            {chosen > 0 ? `Filters (${String(chosen)})` : 'Filters'}
          </button>
          <button
            type="button"
            className="button"
            // Always there, because the focus would be lost if it disappeared when it is used.
            aria-disabled={!changed}
            onClick={() => {
              if (changed) reset()
            }}
          >
            Reset
          </button>
        </div>
      </div>
      <div
        id={panel}
        className={`mt-3 grid-cols-2 gap-3 sm:grid-cols-3 lg:grid ${dated ? 'lg:grid-cols-6' : 'lg:grid-cols-4'} ${open ? 'grid' : 'hidden'}`}
      >
        {dated && (
          <>
            <DayField
              label="From"
              value={period.start_date}
              min={data.start_date}
              max={data.end_date}
              onChange={(start) => {
                setDays(start, start > period.end_date ? start : period.end_date)
              }}
            />
            <DayField
              label="To"
              value={period.end_date}
              min={data.start_date}
              max={data.end_date}
              onChange={(end) => {
                setDays(end < period.start_date ? end : period.start_date, end)
              }}
            />
          </>
        )}
        <Select
          label="Laboratory"
          all="All laboratories"
          value={filters.laboratory}
          options={available.laboratories.map((code) => ({ value: code, label: code }))}
          onChange={setPlace('laboratory')}
        />
        <Select
          label="Department"
          all="All departments"
          value={filters.department}
          options={available.departments.map(named)}
          onChange={setPlace('department')}
        />
        <Select
          label="Instrument"
          all="All instruments"
          value={filters.instrument}
          options={available.instruments.map(({ code }) => ({ value: code, label: code }))}
          onChange={setPlace('instrument')}
        />
        <Select
          label="Test category"
          all="All tests"
          value={filters.test_category}
          options={available.categories.map(({ name }) => ({ value: name, label: name }))}
          onChange={setPlace('test_category')}
        />
      </div>
    </div>
  )
}
