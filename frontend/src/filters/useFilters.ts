import { useOutletContext, useSearchParams } from 'react-router'

import type { FilterOptions, InstrumentItem } from '../types/api'
import { change, type Filters, type Period, periodOf, placeOf, readFilters, writeFilters } from './filters'

/** What a page with filters receives, once it is known which data exists. */
export interface Scope {
  options: FilterOptions
  instruments: InstrumentItem[]
  data: Period
}

export function useScope() {
  const scope = useOutletContext<Scope>()
  const [search] = useSearchParams()
  const filters = readFilters(search)
  return { ...scope, filters, place: placeOf(filters), period: periodOf(filters, scope.data) }
}

export function useFilterControls({ options, instruments }: Omit<Scope, 'data'>) {
  const [search, setSearch] = useSearchParams()
  const filters = readFilters(search)
  return {
    filters,
    update: (changed: Partial<Filters>) => {
      setSearch(writeFilters(search, change(filters, changed, options, instruments)))
    },
    reset: () => {
      setSearch(writeFilters(search, { range: '30' }))
    },
  }
}
