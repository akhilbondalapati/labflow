import { Suspense } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'

import { hasFilters, PAGES } from '../pages/pages'
import { Loading } from './Notice'

export function AppShell() {
  const { pathname, search } = useLocation()
  // The filters come along from one page to the next.
  const kept = hasFilters(pathname) ? search : ''
  return (
    <div className="flex min-h-screen flex-col lg:flex-row">
      <a
        href="#content"
        className="sr-only z-20 rounded-md bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <header className="shrink-0 border-b border-line bg-surface lg:sticky lg:top-0 lg:h-screen lg:w-52 lg:border-r lg:border-b-0">
        <div className="flex h-14 items-center gap-2.5 px-4">
          <img src="/favicon.svg" alt="" className="size-6" />
          <span className="font-semibold">LabFlow</span>
        </div>
        <nav aria-label="Pages" className="px-2 pb-2">
          <ul className="flex gap-1 overflow-x-auto p-0.5 lg:flex-col">
            {PAGES.map(({ path, name }) => (
              <li key={path}>
                <NavLink
                  end={path === '/'}
                  to={{ pathname: path, search: hasFilters(path) ? kept : '' }}
                  className="block rounded-md px-3 py-2 text-sm text-muted hover:bg-canvas hover:text-ink aria-[current=page]:bg-accent-soft aria-[current=page]:font-medium aria-[current=page]:text-accent"
                >
                  {name}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <div className="flex min-w-0 flex-1 flex-col">
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 outline-none sm:px-6">
          <Suspense fallback={<Loading label="the page" className="h-96" />}>
            <Outlet />
          </Suspense>
        </main>
        <footer className="mx-auto w-full max-w-7xl px-4 py-5 text-sm text-muted sm:px-6">
          Synthetic data only. Not clinically validated.
        </footer>
      </div>
    </div>
  )
}
