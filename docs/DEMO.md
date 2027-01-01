# Demo

Ten minutes that show what LabFlow does. All numbers on this page come from following it on a new copy of the repository on
2027-01-01. The data is generated from a fixed seed, so you will see the same ones. Only times and speeds differ.

## Prepare

Follow [Run it](../README.md#run-it), then write the files for the third step:

```bash
make data-week
```

Do not upload them yet. Open <http://127.0.0.1:8081>.

## 1. What is going on? (2 minutes)

The page **Operations** shows the last 30 days of three simulated laboratories: 11,661 samples, a median turnaround of 8.8
minutes, and four **active alerts**. Three of them began on the morning of June 29, and two of those belong together:

| Since | Alert |
|---|---|
| 09:00 | **Workload.** 30 samples arrived at LAB-02 hematology in 3 hours. About 12 are usual at this time of the week |
| 10:00 | **Queue length.** On average 24 tests were waiting there. Usually it is 1 or fewer |

More samples arrived, and an hour later tests were queuing. Two detectors with different methods saw the cause and the effect.

**Worth saying:** nothing tells LabFlow what was simulated. The simulator keeps an answer key in another folder, and it
confirms both: a workload spike at LAB-02 hematology from 06:13 to 12:19, with 2.97 times the usual demand.

## 2. Why should I believe an alert? (2 minutes)

Open the third one, **Turnaround time** of LAB-01-CHE-01.

- The sentence says what happened: tests suddenly take 16 minutes instead of 8.
- The chart shows what was observed and what was expected, for the week before too.
- The score is 15.5, and 4.5 raises an alert. It is a number of standard deviations.
- **See this place and time in analytics** leads to the numbers behind it.

**Worth saying:** two conditions must hold. It must not be chance, and it must be large enough to matter. With enough data, a
difference of 2% is certain, but nobody would act on it.

## 3. New data arrives (3 minutes)

Open **Ingestion** and choose all seven files in `data/week`. They contain 7,531 rows of the next seven days. The worker ingests
them, then looks for anomalies and makes a new forecast. That took about three seconds.

- Open `records-2026-06-30.csv`. 30 of its 1,248 rows were rejected. Each is shown as it was received, with the reason.
- **Received = accepted + rejected + duplicates.** The database itself refuses a file for which this is wrong.
- Upload one of the files again. It is recognised by its content, and nothing changes.

Then open **Anomalies** and choose **7 days**. Four things were simulated in this week, and LabFlow reported all four:

| Simulated | Reported |
|---|---|
| June 30, 10:44: LAB-01-CHE-01 gets slower | The alert from step 2 was still open, and lasts until July 1. It is listed under **30 days** |
| July 1, 13:26: too many samples at LAB-02 clinical chemistry | July 1, 17:00, **Workload** |
| July 3, 11:55: failing tests on LAB-03-CHE-01 | July 3, 15:00, **Failure rate**: 5 of 23 tests, instead of 0.8% |
| July 6, 12:38: LAB-02-CHE-02 stops | July 6, 14:00, **Instrument outage** |

A fourth alert in the list, **Performance degradation** of LAB-01-CHE-01, calls two slow days a lasting change, although each day
had a cause of its own.

**Worth saying:** a good week is not the average. Over ten datasets, LabFlow finds 71% of the anomalies, and 87% of its alerts are
correct. That is an F1 of 0.79, and the goal was 0.90. [Why](ANOMALY_DETECTION.md#why-not-090)

## 4. What comes next? (1 minute)

**Forecasts** shows the seven days after the data, about 7,350 tests. The busiest day is Thursday, July 9, with 1,145 to 1,401 tests.
On the left, earlier forecasts are drawn next to what really happened.

**Worth saying:** the method fits on one screen. SARIMA, Holt-Winters and gradient boosting were tried and were no better on
ordinary data.

## 5. How fast is it, and what was missed? (1 minute)

**Performance** has two halves. The first is measured in your installation while you look. The second has the benchmarks, with their
goals, date and computer. The missed goal is in the same list as the others.

## 6. What if something breaks? (1 minute)

```bash
docker compose stop db
```

**System status** now says that the API works and the database does not. The other pages explain that they cannot load.

```bash
docker compose start db
```

**Try again** brings the page back, and nothing had to be restarted. `make e2e` tests this, and also stops the API and the worker.

## Start again

Uploading the same week twice changes nothing. To show the upload once more, the database has to be empty. This **deletes all data
that LabFlow has stored**:

```bash
docker compose down --volumes
```

Then start again with `make up`. The files in `data` are still there, so `make ingest`, `make detect` and `make forecast` are enough.
