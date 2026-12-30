import type { ReactNode } from 'react'

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div>
      <title>{`${title} · LabFlow`}</title>
      <h1 className="text-xl font-semibold">{title}</h1>
      {children && <p className="mt-1 text-sm text-muted">{children}</p>}
    </div>
  )
}
