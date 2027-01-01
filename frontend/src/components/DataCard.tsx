import { type ReactNode, useId, useState } from 'react'

import { download, type Table } from '../lib/table'
import { DataTable } from './DataTable'
import { Failure, Loading, Notice } from './Notice'

/** What a card needs to know about a question. */
export interface Asked<T> {
  data: T | undefined
  error: Error | null
  isPlaceholderData: boolean
  refetch: () => unknown
}

interface Props<T> {
  title: string
  note?: ReactNode
  query: Asked<T>
  /** Why this cannot be asked at all, for example because of a filter. */
  unavailable?: string | null | undefined
  /** Text to show instead of an empty chart. */
  empty: (data: T) => string | false
  /** The same numbers as a table, which is also what gets downloaded. */
  table?: (data: T) => Table
  file?: string
  controls?: ReactNode
  className?: string
  children: (data: T) => ReactNode
}

/** A part of a page with its own data, which can be loading, missing, refused or old. */
export function DataCard<T>(props: Props<T>) {
  const { title, note, query, unavailable, empty, table, file, controls, className = '' } = props
  const [asTable, setAsTable] = useState(false)
  const heading = useId()
  const { data, error } = query

  const nothing = data === undefined ? false : empty(data)
  const ready = !unavailable && !error && data !== undefined && nothing === false

  let body: ReactNode
  if (unavailable) body = <Notice title={unavailable} />
  else if (error) body = <Failure error={error} onRetry={() => void query.refetch()} />
  else if (data === undefined) body = <Loading label={title.toLowerCase()} className="h-64" />
  else if (nothing !== false) body = <Notice title={nothing} />
  else if (asTable && table) body = <DataTable caption={title} table={table(data)} />
  else body = props.children(data)

  return (
    <section
      // Takes the focus from a button that disappears.
      tabIndex={-1}
      aria-labelledby={heading}
      aria-busy={query.isPlaceholderData}
      className={`flex min-w-0 flex-col rounded-lg border border-line bg-surface p-4 sm:p-5 ${className}`}
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-44">
          <h2 id={heading} className="font-semibold">
            {title}
          </h2>
          {note && <p className="mt-0.5 text-sm text-muted">{note}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {controls}
          {ready && table && asTable && (
            <button
              type="button"
              className="button"
              onClick={() => {
                download(file ?? 'labflow', table(data))
              }}
            >
              Download CSV
            </button>
          )}
          {ready && table && (
            <button
              type="button"
              className="button aria-pressed:border-accent aria-pressed:bg-accent-soft aria-pressed:text-accent"
              aria-pressed={asTable}
              aria-label={`${title} as a table`}
              onClick={() => {
                setAsTable(!asTable)
              }}
            >
              Table
            </button>
          )}
        </div>
      </div>
      {/* The old answer stays while a new one loads, but it must not look current. */}
      <div className={`min-w-0 flex-1 transition-opacity ${query.isPlaceholderData ? 'opacity-50' : ''}`}>
        {body}
      </div>
    </section>
  )
}
