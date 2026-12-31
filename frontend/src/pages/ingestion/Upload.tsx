import { useQueryClient } from '@tanstack/react-query'
import { type DragEvent, useId, useRef, useState } from 'react'
import { Link } from 'react-router'

import { sendFile } from '../../api/client'
import { urlOf } from '../../api/useApi'
import { fileSize } from '../../lib/format'
import { isActive } from '../../lib/jobs'
import type { IngestionJob } from '../../types/api'

interface Sent {
  id: number
  file: File
  outcome: 'waiting' | 'sending' | 'refused' | { created: boolean; job: IngestionJob }
  message?: string
}

const JOBS = '/api/v1/ingestion/jobs'

function Outcome({ sent: { outcome, message } }: { sent: Sent }) {
  if (outcome === 'waiting') return <span className="text-muted">Next in line</span>
  if (outcome === 'sending') return <span className="text-accent">Sending</span>
  if (outcome === 'refused') return <span className="text-bad">Not accepted. {message}</span>
  const { created, job } = outcome
  return (
    <span>
      {created ? 'Received as ' : isActive(job) ? 'Already received as ' : 'Already ingested as '}
      <Link to={`/ingestion/${String(job.id)}`} className="link">
        job {job.id}
      </Link>
      {!created && !isActive(job) && ', so nothing changes'}
    </span>
  )
}

export function Upload() {
  const client = useQueryClient()
  const [sent, setSent] = useState<Sent[]>([])
  const [over, setOver] = useState(false)
  const heading = useId()
  const hint = useId()
  const next = useRef(0)
  // One after another, in the order of their names, so that daily files arrive by date.
  const queue = useRef(Promise.resolve())

  const change = (id: number, changed: Partial<Sent>) => {
    setSent((all) => all.map((one) => (one.id === id ? { ...one, ...changed } : one)))
  }
  const send = async ({ id, file }: Sent) => {
    change(id, { outcome: 'sending' })
    try {
      const { created, body } = await sendFile(urlOf(JOBS, { name: file.name }), file)
      change(id, { outcome: { created, job: body as IngestionJob } })
      await client.invalidateQueries({ queryKey: [JOBS] })
    } catch (error) {
      change(id, { outcome: 'refused', message: error instanceof Error ? error.message : '' })
    }
  }
  const add = (files: Iterable<File>) => {
    const added = [...files]
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((file): Sent => ({ id: next.current++, file, outcome: 'waiting' }))
    // The next one to be sent is on top.
    setSent((all) => [...added, ...all])
    for (const one of added) queue.current = queue.current.then(() => send(one))
  }
  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    setOver(false)
    add(event.dataTransfer.files)
  }

  return (
    <section
      aria-labelledby={heading}
      className="flex min-w-0 flex-col rounded-lg border border-line bg-surface p-4 sm:p-5"
    >
      <h2 id={heading} className="mb-4 font-semibold">
        Upload files
      </h2>
      <div
        onDragOver={(event) => {
          event.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => {
          setOver(false)
        }}
        onDrop={onDrop}
        className={`flex min-h-36 flex-1 flex-col items-center justify-center gap-3 rounded-md border border-dashed p-5 text-center text-sm ${over ? 'border-accent bg-accent-soft' : 'border-muted/50'}`}
      >
        <label className="button cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent">
          Choose files
          <input
            type="file"
            multiple
            accept=".csv,.json,.jsonl,.ndjson"
            aria-describedby={hint}
            className="sr-only"
            onChange={(event) => {
              add(event.target.files ?? [])
              // Otherwise choosing the same file again would do nothing.
              event.target.value = ''
            }}
          />
        </label>
        <p id={hint} className="text-muted">
          or drop them here. CSV, JSON or JSON Lines with synthetic laboratory records.
        </p>
      </div>
      <ul aria-live="polite" aria-label="Uploaded files" className="max-h-52 overflow-y-auto">
        {sent.map((one) => (
          <li key={one.id} className="mt-3 text-sm">
            <span className="font-medium break-all">{one.file.name}</span>{' '}
            <span className="text-muted">{fileSize(one.file.size)}</span>
            <br />
            <Outcome sent={one} />
          </li>
        ))}
      </ul>
    </section>
  )
}
