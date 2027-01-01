# ADR 0017: Check the Host header instead of adding a login

Status: accepted, 2027-01-01

## Context

LabFlow has no login, and until now relied on being reachable only from the same computer. A browser on that computer
undermines this. Somebody can let a domain of theirs point to `127.0.0.1` after the browser has loaded a page from it. For the
browser, requests of that page to LabFlow then stay within one site, so none of its rules for other sites apply. The page could
read all data and upload files. The technique is called DNS rebinding.

## Decision

The API refuses every request whose `Host` header is not in `LABFLOW_ALLOWED_HOSTS`, with status 421. The default is
`localhost,127.0.0.1,[::1]`. This includes the health checks.

## Why

- **The header is what gives it away.** The browser sends the name from the address bar, and a page cannot change it.
- **In the API and not in nginx**, because port 8001 reaches the API directly. nginx passes the header on, so one check covers
  both ways. What nginx serves itself is the same for everybody.
- **Not Starlette's own middleware**, because it splits the header at the first colon, which breaks IPv6 addresses, and answers
  with plain text instead of our error format.
- **A login would be the right answer for a network**, but not for one user on one computer. It would need accounts,
  sessions and a way to reset passwords, and would protect synthetic data.

## Consequences

- An installation under another name has to list it. The error message names the setting.
- Health checks from outside have to send an allowed name, for example with `httpHeaders` in Kubernetes.
- This does not replace a login. Anybody who can reach the port directly can send any `Host`.
