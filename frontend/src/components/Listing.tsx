import { type ReactNode, useState } from 'react'

export interface Column {
  name: string
  numeric?: boolean
}

interface Props {
  caption: string
  columns: Column[]
  rows: { key: string | number; cells: ReactNode[] }[]
  more?: { available: boolean; loading: boolean; load: () => void }
}

/** A table for reading and following links. The first cell of each row names it. */
export function Listing({ caption, columns, rows, more }: Props) {
  const side = (i: number) => (columns[i]?.numeric ? 'text-right tabular-nums' : 'text-left')
  const [asked, setAsked] = useState(false)
  return (
    <>
      {/* Focusable, because a keyboard could not scroll it otherwise. */}
      <div tabIndex={0} role="region" aria-label={caption} className="relative overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {columns.map(({ name }, i) => (
                <th
                  key={name}
                  scope="col"
                  className={`border-b border-line px-2 pb-1.5 font-medium whitespace-nowrap text-muted first:pl-0 last:pr-0 ${side(i)}`}
                >
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ key, cells }) => (
              <tr key={key} className="border-b border-line last:border-0">
                {cells.map((cell, i) =>
                  i === 0 ? (
                    <th key={i} scope="row" className="py-2 pr-2 text-left align-top font-normal">
                      {cell}
                    </th>
                  ) : (
                    <td key={i} className={`px-2 py-2 align-top whitespace-nowrap last:pr-0 ${side(i)}`}>
                      {cell}
                    </td>
                  ),
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {/* It stays after the last page, because the focus is on it. */}
      {more && (more.available || asked) && (
        <button
          type="button"
          className="button mt-3"
          aria-disabled={more.loading || !more.available}
          onClick={() => {
            if (more.loading || !more.available) return
            setAsked(true)
            more.load()
          }}
        >
          {more.loading ? 'Loading' : more.available ? 'Show more' : 'Everything is shown'}
        </button>
      )}
    </>
  )
}
