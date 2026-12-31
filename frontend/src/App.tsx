import { lazy } from 'react'
import { Route, Routes } from 'react-router'

import { AppShell } from './components/AppShell'
import { FilteredPages } from './filters/FilteredPages'
import { NotFound } from './pages/NotFound'
import { SystemStatus } from './pages/SystemStatus'

// The chart library is most of the code, so the frame of the page does not wait for it.
const Analytics = lazy(() => import('./pages/Analytics').then((m) => ({ default: m.Analytics })))
const Anomalies = lazy(() => import('./pages/Anomalies').then((m) => ({ default: m.Anomalies })))
const Anomaly = lazy(() => import('./pages/Anomaly').then((m) => ({ default: m.Anomaly })))
const Forecasting = lazy(() => import('./pages/Forecasting').then((m) => ({ default: m.Forecasting })))
const Ingestion = lazy(() => import('./pages/Ingestion').then((m) => ({ default: m.Ingestion })))
const IngestionJob = lazy(() => import('./pages/IngestionJob').then((m) => ({ default: m.IngestionJob })))
const Performance = lazy(() => import('./pages/Performance').then((m) => ({ default: m.Performance })))
const Operations = lazy(() => import('./pages/Operations').then((m) => ({ default: m.Operations })))

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route element={<FilteredPages />}>
          <Route index element={<Operations />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="anomalies" element={<Anomalies />} />
          <Route path="forecasts" element={<Forecasting />} />
        </Route>
        <Route path="anomalies/:id" element={<Anomaly />} />
        <Route path="ingestion" element={<Ingestion />} />
        <Route path="ingestion/:id" element={<IngestionJob />} />
        <Route path="performance" element={<Performance />} />
        <Route path="system" element={<SystemStatus />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
