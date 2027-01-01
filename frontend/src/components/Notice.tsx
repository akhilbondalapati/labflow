import { type ReactNode, useLayoutEffect, useRef } from 'react'

import { ApiError } from '../api/client'

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex h-full min-h-32 flex-col items-center justify-center gap-2 px-4 py-6 text-center text-sm">
      <p className="font-medium">{title}</p>
      {children && <div className="max-w-prose text-muted">{children}</div>}
    </div>
  )
}

export function Failure({ error, onRetry }: { error: Error; onRetry: () => void }) {
  const box = useRef<HTMLDivElement>(null)
  // When trying again works, the button disappears. The focus then goes to what it belonged to.
  useLayoutEffect(() => {
    const it = box.current
    const around = it?.parentElement?.closest<HTMLElement>('[tabindex]')
    return () => {
      if (it?.contains(document.activeElement)) around?.focus({ preventScroll: true })
    }
  }, [])
  const requestId = error instanceof ApiError ? error.requestId : null
  return (
    <div ref={box} role="alert">
      <Notice title="This could not be loaded">
        <p>{error.message}</p>
        {requestId && <p className="mt-1 text-xs break-all">Request {requestId}</p>}
        <button type="button" className="button mt-3 text-ink" onClick={onRetry}>
          Try again
        </button>
      </Notice>
    </div>
  )
}

export function Loading({ label, className = 'h-32' }: { label: string; className?: string }) {
  return (
    <div role="status" className={`animate-pulse rounded bg-canvas motion-reduce:animate-none ${className}`}>
      <span className="sr-only">Loading {label}</span>
    </div>
  )
}
