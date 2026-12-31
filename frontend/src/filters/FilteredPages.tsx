import { Suspense } from 'react'
import { Link, Outlet, useLocation, useSearchParams } from 'react-router'

import { useApi } from '../api/useApi'
import { Failure, Loading, Notice } from '../components/Notice'
import { PageTitle } from '../components/PageTitle'
import { fullDay } from '../lib/format'
import { hasPeriod, PAGES } from '../pages/pages'
import { FilterBar } from './FilterBar'
import { periodOf, readFilters } from './filters'
import type { Scope } from './useFilters'

/** Finds out which data exists before a page asks for any of it. */
export function FilteredPages() {
  const { pathname } = useLocation()
  const title = PAGES.find((page) => page.path === pathname)?.name ?? 'LabFlow'
  return (
    <div className="space-y-5">
      <Content title={title} dated={hasPeriod(pathname)} />
    </div>
  )
}

function Content({ title, dated }: { title: string; dated: boolean }) {
  const [search] = useSearchParams()
  const options = useApi('/api/v1/analytics/filters', {})
  const instruments = useApi('/api/v1/instruments', { limit: 200 })
  const error = options.error ?? instruments.error

  const known = options.data && instruments.data
  // A failed refresh does not make the known options wrong. Each part reports its own failure.
  if (error && !known) {
    const retry = () => {
      void options.refetch()
      void instruments.refetch()
    }
    return (
      <>
        <PageTitle title={title} />
        <div className="rounded-lg border border-line bg-surface">
          <Failure error={error} onRetry={retry} />
        </div>
      </>
    )
  }
  if (!options.data || !instruments.data) {
    return (
      <>
        <PageTitle title={title} />
        <Loading label="the available data" className="h-96" />
      </>
    )
  }
  if (!options.data.data) {
    return (
      <>
        <PageTitle title={title} />
        <div className="rounded-lg border border-line bg-surface">
          <Notice title="There are no results yet">
            <Link to="/ingestion" className="link">
              Upload a file
            </Link>
            , or run <code>make data</code> and <code>make ingest</code> to generate and load
            synthetic records. This page notices them by itself.
          </Notice>
        </div>
      </>
    )
  }
  const scope: Scope = {
    options: options.data,
    instruments: instruments.data.items,
    data: options.data.data,
  }
  const period = periodOf(readFilters(search), scope.data)
  return (
    <>
      <PageTitle title={title}>
        {dated
          ? `${fullDay(period.start_date)} to ${fullDay(period.end_date)}. All times are in UTC.`
          : `The seven days after the data ends on ${fullDay(scope.data.end_date)}, in UTC.`}
      </PageTitle>
      <FilterBar {...scope} dated={dated} />
      <Suspense fallback={<Loading label="the page" className="h-96" />}>
        <Outlet context={scope} />
      </Suspense>
    </>
  )
}
