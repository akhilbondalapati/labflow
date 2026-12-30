import { lazy } from 'react'
import { Route, Routes } from 'react-router'

import { AppShell } from './components/AppShell'
import { FilteredPages } from './filters/FilteredPages'
import { NotFound } from './pages/NotFound'
import { SystemStatus } from './pages/SystemStatus'

// The chart library is most of the code, so the frame of the page does not wait for it.
const Analytics = lazy(() => import('./pages/Analytics').then((m) => ({ default: m.Analytics })))
const Operations = lazy(() => import('./pages/Operations').then((m) => ({ default: m.Operations })))

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route element={<FilteredPages />}>
          <Route index element={<Operations />} />
          <Route path="analytics" element={<Analytics />} />
        </Route>
        <Route path="system" element={<SystemStatus />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
