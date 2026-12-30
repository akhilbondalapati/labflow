# ADR 0014: Keep the filters in the address

Status: accepted, 2026-12-30

## Context

Every page has the same six filters. They have to be stored somewhere: in React state, in a
store, in the browser's storage, or in the address.

## Decision

The address is the only place. React Router reads and writes it. There is no copy in React state.

## Why

- **A finding can be shared.** "Look at LAB-02 last week" is a link, not a description.
- **Back and reload work** without any code for them.
- **No second truth.** A copy in a store would have to be kept in step with the address.
- **It fits the cache.** The filters are the key under which TanStack Query remembers an answer, so going
  back shows it at once.

## Consequences

- An address can be wrong. Malformed dates are ignored. An unknown laboratory is sent to the API, which
  refuses it, and the filter still shows the unknown value. Ignoring it would show numbers for all
  laboratories under a link that asked for one.
- "Last 30 days" is stored as nothing, and "last 7 days" as `days=7`, so these links move along with new
  data. Chosen dates stay as they are.
- React Router was added for three pages. Session 12 adds pages with their own addresses, such as one per alert.
- `/analytics/filters` now says which departments offer a test category. Without that, the interface could
  offer combinations that do not exist, and their zeros would look like a quiet laboratory.
