import type { Table } from '../lib/table'
import { NONE } from '../lib/format'

const number = new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 })

export function DataTable({ caption, table }: { caption: string; table: Table }) {
  return (
    // Focusable, because a keyboard could not scroll it otherwise.
    <div tabIndex={0} role="region" aria-label={`${caption}, table`} className="relative max-h-80 overflow-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 bg-surface">
          <tr>
            {table.columns.map((column, i) => (
              <th
                key={column}
                scope="col"
                className={`border-b border-line px-2 py-1.5 font-medium whitespace-nowrap text-muted ${i === 0 ? 'text-left' : 'text-right'}`}
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className="border-b border-line last:border-0">
              {row.map((cell, i) => (
                <td
                  key={i}
                  className={`px-2 py-1.5 whitespace-nowrap ${i === 0 ? 'text-left' : 'text-right tabular-nums'}`}
                >
                  {cell === null ? NONE : typeof cell === 'number' ? number.format(cell) : cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
