# Security

Result of a review on 2027-01-01, what protects LabFlow, and what does not.

## What has to be protected, and from whom

LabFlow runs on one computer, holds synthetic data and has **no login**. Every port is bound to `127.0.0.1`, so other
computers cannot reach it. That leaves three ways in:

- **Pages of other sites**, open in the same browser. They cannot be kept from sending requests to this computer.
- **Uploaded files**, which can contain anything.
- **Dependencies**, which run with the rights of the application.

Programs that already run on this computer are not kept out. They could read the database password from `.env` as well.

> **Do not expose LabFlow to a network.** It would first need a login, TLS, and other passwords than those in
> `.env.example`.

## Findings of the review

| Finding | Severity here | Result |
|---|---|---|
| **DNS rebinding.** The API answered under every host name. The owner of a domain could let it point to `127.0.0.1`, and a page of that domain could then read everything and upload files | High | Fixed. Only the names in `LABFLOW_ALLOWED_HOSTS` are answered, all others get 421. A test does it with a real browser |
| **A full disk.** Uploads could fill the disk that PostgreSQL also writes to, which stops it | Medium | Fixed. An upload must leave 1 GB free, or it is refused with 507 |
| **Long error texts.** The names of repeated columns were copied from the file into the message, up to 64 KB for each file | Low | Fixed. At most five names of 40 characters |
| **Scripts from elsewhere.** `/docs` and `/redoc` load scripts from a public server | Low | They are switched off with `LABFLOW_ENVIRONMENT=production`. In development, they stay |
| **Rights of the containers.** They ran as ordinary users, but could have gained more rights | Low | Fixed. They give up all capabilities and cannot get new ones. The database image needs some to start, so it keeps them |
| **Headers.** The content policy did not cover forms | Low | Fixed. Other origins may also no longer embed anything |
| **CI kept its GitHub token** on disk after the checkout | Low | Fixed. The token could only read |
| **Pillow 13.0.0** has a known flaw without a fix ([GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)) | None | Accepted until there is a fix. It comes with matplotlib, which only draws the charts of the documentation, and is not part of any image |

These were checked and were in order: SQL and its parameters, rights of the database roles, file names and paths, uploaded text
in pages and CSV downloads, limits for rows and requests, error messages, logs, and the Git history (searched for common
forms of keys and passwords).

## What protects it

**Requests**

- The `Host` header must be an allowed name ([ADR 0017](adr/0017-allowed-hosts.md)).
- The API never gives other origins permission (CORS). Uploads need a content type that browsers only send after asking for
  that permission ([ADR 0015](adr/0015-upload-queue.md#what-a-request-may-do)).
- Parameters are validated, and unknown ones are errors. Values reach SQL only as bound parameters.
- Every wait for the database has a limit, and answers have at most 200 items per page.

**Files**

- The name of an uploaded file is only stored and shown. On disk, it is called after the number of its job.
- The size is limited (250 MB) and counted while the file arrives. A row may have 64 KB.
- React shows text as text. The content policy would also stop a script that got into a page.
- Downloads mark cells that a spreadsheet would run as a formula.

**If something gets through anyway**

- The API's database role can add and change rows, but cannot delete them or change tables.
- API, worker and web server run without special rights.
- Error messages do not contain causes. Those are in the log, under the ID of the request.

**Supply chain**

- All dependencies are locked, and actions are pinned to commits. `make audit` looks up known vulnerabilities, also in CI.
- Base images are referred to by version and not by content, so a rebuild gets their security updates.

## Accepted risks

- **No login and no TLS.** See above.
- **No limit on the number of requests or waiting files.** Who can reach the API can also keep it busy. Slow queries end after
  ten seconds, and the disk has its reserve.
- **New vulnerabilities are only noticed by the next CI run.** There are no automatic updates of dependencies.

This was a review by the author with AI assistance, not an independent penetration test.
