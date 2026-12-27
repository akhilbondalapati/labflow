import { AppShell } from './components/AppShell'
import { SystemStatus } from './pages/SystemStatus'

export function App() {
  return (
    <AppShell>
      <SystemStatus />
    </AppShell>
  )
}
