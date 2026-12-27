import type { ReactNode } from 'react'

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex h-14 w-full max-w-5xl items-center gap-2.5 px-4 sm:px-6">
          <img src="/favicon.svg" alt="" className="size-6" />
          <span className="font-semibold">LabFlow</span>
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6">{children}</main>
      <footer className="mx-auto w-full max-w-5xl px-4 py-6 text-sm text-muted sm:px-6">
        Synthetic data only. Not clinically validated.
      </footer>
    </div>
  )
}
