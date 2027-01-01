# Interface

A React application with seven pages, and one more for each alert and each ingested file. With the stack running, it is at <http://127.0.0.1:8081>.

| Page | Shows |
|---|---|
| Operations | Eight main figures, completed tests per day, active alerts, open tests by the hour, and the expected workload |
| Analytics | Tests and error rates over time, turnaround times, departments and laboratories compared, a heatmap of the week, and every instrument |
| Anomalies | Every alert with its severity, what was observed and what was expected |
| One alert | The hours around it, observed against expected, the score against its threshold, how it was detected, and other alerts at the same time |
| Forecasts | The next seven days with their interval, the last four weeks against their forecasts, the busiest day and hours, departments, laboratories or instruments by day, and how good the forecasts are |
| Ingestion | Upload, all jobs with their counts and speed, rejected rows per day, and the reasons |
| One job | Progress and counts, why rows were rejected, and the rejected rows as they were received |
| Performance | Stored records and response times of this installation, and the results of the benchmarks against their goals |
| System status | Whether the API and the database answer |

## Filters

Days, laboratory, department, instrument and test category apply to everything on a page.

- **They are kept in the address.** A view can be shared, reloaded and left with the back button, and moves
  along from page to page ([ADR 0014](adr/0014-filters-in-the-address.md)).
- **"30 days" means the last 30 days with data**, because the simulated data does not end today.
- **Only combinations that exist can be chosen.** After choosing hematology, no thyroid tests are offered.
  A new choice removes an earlier one that contradicts it.
- **Some parts do not follow the dates.** Active alerts and forecasts always belong to the end of the data. They
  say so. The forecast page offers no dates, but keeps them for the other pages.
- **Ingestion only has a number of days.** A file belongs to no single laboratory.

## What to know when reading the numbers

- **Every number comes from the API.** Nothing is filled in. A dash means "not known", which is not the
  same as zero. A day without tests, for example, has no error rate.
- **Figures are compared with the equally long period before.** The comparison is missing if the data
  does not cover that period completely. Percentages are compared in points.
- **Open tests are shown by the hour**, because laboratories catch up at night. At midnight, there are
  almost none.
- **The heatmap shows averages, not sums**, because ten days contain some weekdays twice. It covers at most
  208 days, which is as many hours as the API gives in one answer.
- **The busiest hours** are the three hours of the day in which most tests arrived in the last four weeks.
  Forecasts are made per day, so this is what happened and not a prediction.
- **"Usual error"** is the average distance between forecast and reality as a share of the workload (WAPE).
- **The performance page keeps two things apart.** "This installation, now" is measured while you look. Benchmarks
  were measured once, under known conditions, and say when, where and with which code. Missed goals are shown like
  the others.
- **All times are UTC.**

## States

Each part of a page loads by itself, so a slow or broken one does not stop the others.

| State | What happens |
|---|---|
| Loading | A placeholder. With changed filters, the old numbers stay but turn pale |
| Empty | A sentence that says why, for example that `make forecast` was never run |
| Refused by the API | The reason and the request ID, without a second attempt |
| Outage | One more attempt, then a message and a button |

Questions are asked again every minute, so newly ingested results appear without reloading. A running job
is asked for every second, and when it is done, everything else is asked for again.

The ingestion page also works with an empty database, because that is how data gets there. A file that nobody
works on for 15 seconds leads to a hint that the worker may not be running.

## Accessibility

The goal is WCAG 2.2, level AA.

- **Everything works with a keyboard**, including charts and the heatmap, which are read with the arrow keys. Screen readers
  announce each value.
- **The focus is always somewhere sensible.** A new page starts at its title. Buttons that have nothing left to do stay, because
  the focus would be lost with them.
- **Every chart is also a table**, which can be downloaded as CSV.
- **No meaning depends on color alone.** Alerts have a symbol and a word, and changes say "better" or "worse".
  The order of the line colors was checked for color blindness.
- **Nothing has to be scrolled sideways** down to a width of 320 pixels, which is also a zoom of 400%. Wide tables scroll
  within their card.
- **High contrast modes of the system** keep the colors that carry data.

`make e2e` checks this on every page, with charts as tables, with open filters and with error messages, at two
widths. axe covers the rules that a program can judge. Separate tests press the keys: every stop of the Tab key must be
visible and marked, and no button may lose the focus.

What is missing:

- **Nobody has tried it with a screen reader.** The tests check what the browser tells one.
- **Some line colors have less than 3:1 contrast** on white. The tables are the alternative.
- Programs find only a part of all problems. In Session 14, axe found one of twelve.

## Code

| Folder in `frontend/src` | Contains |
|---|---|
| `api` | Requests. Paths, parameters and answers are typed from the API's description |
| `filters` | The filters, and which combinations make sense |
| `charts` | Recharts with one common style, and the heatmap |
| `components` | Cards with their states, tables, and the frame of the page |
| `pages` | What each page shows |

The chart library is most of the code, so it loads after the frame of the page.
