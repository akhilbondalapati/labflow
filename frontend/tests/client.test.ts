import { expect, test, vi } from 'vitest'

import { getJson } from '../src/api/client'

function respond(body: string, status: number) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { status })))
}

test('surfaces the message and request ID from the error envelope', async () => {
  respond('{"error":{"code":"not_found","message":"No such job.","details":[],"request_id":"abc"}}', 404)
  await expect(getJson('/x')).rejects.toMatchObject({
    message: 'No such job.',
    status: 404,
    requestId: 'abc',
  })
})

test('an accepted status returns its body', async () => {
  respond('{"status":"not_ready"}', 503)
  await expect(getJson('/ready', { accept: [503] })).resolves.toEqual({ status: 'not_ready' })
})

test('the same status is an error when it is not accepted', async () => {
  respond('{"status":"not_ready"}', 503)
  await expect(getJson('/ready')).rejects.toMatchObject({ status: 503 })
})

test.each([200, 502, 503])('an HTML body with status %i is an error', async (status) => {
  respond('<html>proxy page</html>', status)
  await expect(getJson('/ready', { accept: [503] })).rejects.toMatchObject({ status })
})

test('a network failure has no status', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
  await expect(getJson('/x')).rejects.toMatchObject({
    message: 'The API could not be reached.',
    status: null,
  })
})

test('cancellation is passed through instead of being reported as an outage', async () => {
  const controller = new AbortController()
  controller.abort()
  const aborted = new DOMException('Aborted', 'AbortError')
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(aborted))
  await expect(getJson('/x', { signal: controller.signal })).rejects.toBe(aborted)
})
