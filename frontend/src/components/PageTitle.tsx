import { type ReactNode, useEffect, useRef } from 'react'
import { useLocation } from 'react-router'

import { CONTENT } from './AppShell'

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  const { pathname } = useLocation()
  const heading = useRef<HTMLHeadingElement>(null)
  // After following a link, the frame of the page has put the focus on the content. From here, a
  // screen reader says where that is.
  useEffect(() => {
    if (document.activeElement?.id === CONTENT) heading.current?.focus({ preventScroll: true })
  }, [pathname])
  return (
    <div>
      <title>{`${title} · LabFlow`}</title>
      <h1 ref={heading} tabIndex={-1} className="text-xl font-semibold">{title}</h1>
      {children && <p className="mt-1 text-sm text-muted">{children}</p>}
    </div>
  )
}
