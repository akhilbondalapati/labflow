# Interface

A React application with three pages. With the stack running, it is at <http://127.0.0.1:8081>.

| Page | Shows |
|---|---|
| Operations | Eight main figures, completed tests per day, active alerts, open tests by the hour, and the expected workload |
| Analytics | Tests and error rates over time, turnaround times, departments and laboratories compared, a heatmap of the week, and every instrument |
| System status | Whether the API and the database answer |

Pages for ingestion, anomalies and forecasts follow in Session 12.

## Filters

Days, laboratory, department, instrument and test category apply to everything on a page.

- **They are kept in the address.** A view can be shared, reloaded and left with the back button, and moves
  along from page to page ([ADR 0014](adr/0014-filters-in-the-address.md)).
- **"30 days" means the last 30 days with data**, because the simulated data does not end today.
- **Only combinations that exist can be chosen.** After choosing hematology, no thyroid tests are offered.
  A new choice removes an earlier one that contradicts it.
- **Two parts do not follow the dates:** active alerts and the forecast always belong to the end of the data. They say so.

## What to know when reading the numbers

- **Every number comes from the API.** Nothing is filled in. A dash means "not known", which is not the
  same as zero. A day without tests, for example, has no error rate.
- **Figures are compared with the equally long period before.** The comparison is missing if the data
  does not cover that period completely. Percentages are compared in points.
- **Open tests are shown by the hour**, because laboratories catch up at night. At midnight, there are
  almost none.
- **The heatmap shows averages, not sums**, because ten days contain some weekdays twice. It covers at most
  208 days, which is as many hours as the API gives in one answer.
- **All times are UTC.**

## States

Each part of a page loads by itself, so a slow or broken one does not stop the others.

| State | What happens |
|---|---|
| Loading | A placeholder. With changed filters, the old numbers stay but turn pale |
| Empty | A sentence that says why, for example that `make forecast` was never run |
| Refused by the API | The reason and the request ID, without a second attempt |
| Outage | One more attempt, then a message and a button |

Questions are asked again every minute, so newly ingested results appear without reloading.

## Accessibility

- **Everything works with a keyboard**, including charts and the heatmap, which are read with the arrow keys.
- **Every chart is also a table**, which can be downloaded as CSV.
- **No meaning depends on color alone.** Alerts have a symbol and a word, and changes say "better" or "worse".
  The order of the line colors was checked for color blindness. Some of them are pale on white, which is
  another reason for the tables.

An audit with real assistive technology has not been done. Session 14 covers accessibility.

## Code

| Folder in `frontend/src` | Contains |
|---|---|
| `api` | Requests. Paths, parameters and answers are typed from the API's description |
| `filters` | The filters, and which combinations make sense |
| `charts` | Recharts with one common style, and the heatmap |
| `components` | Cards with their states, tables, and the frame of the page |
| `pages` | What each page shows |

The chart library is most of the code, so it loads after the frame of the page.
