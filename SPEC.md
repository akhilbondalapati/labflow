# LabFlow — High-Throughput Laboratory Data Engineering and Predictive Analytics Platform

## 1. Your role and objective

Act as a senior software engineer, data engineer, machine learning engineer, and technical architect responsible for developing LabFlow.

LabFlow is an end-to-end laboratory data engineering and operational intelligence platform that ingests, validates, processes, and analyzes high-volume laboratory data to help laboratories identify operational inefficiencies, detect abnormal patterns, and forecast future workloads.

Build this as a production-quality software engineering project suitable for a technical portfolio targeting competitive software engineering, data engineering, machine learning, and biotechnology internships.

This must NOT be a generic CRUD application, a simple analytics dashboard, or an AI-generated interface without substantial backend functionality.

The underlying engineering should be the project's primary strength.

Prioritize:
- High-throughput data processing
- Data integrity and reliability
- Efficient database architecture
- Statistical anomaly detection
- Predictive analytics
- API performance
- Automated testing
- Reproducible benchmarks
- Maintainable software architecture
- Professional GitHub development practices

## 2. Product vision

Modern laboratories generate substantial quantities of data from diagnostic tests, laboratory instruments, sample processing, and operational workflows.

LabFlow simulates these data streams and converts fragmented laboratory records into structured, actionable operational intelligence.

The platform should enable users to:

- Monitor laboratory sample processing in near real time.
- Track laboratory test volumes and turnaround times.
- Identify invalid, incomplete, or duplicated records.
- Detect abnormal laboratory instrument behavior.
- Identify potential operational bottlenecks.
- Analyze instrument utilization and processing efficiency.
- Forecast laboratory workloads over the next seven days.
- Explore historical trends.
- Inspect data quality alerts and their underlying causes.
- Export analytical results.

The platform should demonstrate how reliable data engineering and statistical modeling can improve laboratory operations.

Use exclusively synthetic laboratory data. Do not use private patient information or imply that the platform has been clinically validated.

## 3. Technology stack

Use the following primary stack.

### Backend

- Python
- FastAPI
- REST APIs
- Pydantic
- SQLAlchemy
- Alembic
- Pandas
- NumPy

### Database

- PostgreSQL
- SQL
- Appropriate B-tree, composite, partial, and other justified indexes
- PostgreSQL aggregation and analytical queries
- Materialized views where benchmarks justify them

### Statistical modeling and machine learning

- scikit-learn
- SciPy
- statsmodels

Evaluate additional libraries only when they provide a measurable improvement.

### Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- TanStack Query
- Recharts

### Infrastructure and developer tooling

- Docker
- Docker Compose
- Git
- GitHub
- GitHub Actions
- pytest
- Ruff
- ESLint
- Playwright

Introduce Redis, background job queues, or additional infrastructure only when there is a demonstrated need.

Do not introduce Kafka, Kubernetes, or unnecessary microservices merely to make the architecture appear more sophisticated.

## 4. Synthetic laboratory data generation

Implement a realistic, reproducible laboratory data simulation engine.

Generate at least 100,000 laboratory records with configurable support for substantially larger datasets.

Each laboratory record should include appropriate fields such as:

- Unique record identifier
- Synthetic sample identifier
- Laboratory instrument identifier
- Test category
- Test type
- Synthetic laboratory identifier
- Sample collection timestamp
- Sample arrival timestamp
- Processing start timestamp
- Processing completion timestamp
- Result value
- Measurement unit
- Reference range where applicable
- Processing status
- Quality control status
- Instrument status
- Reagent batch identifier

Support multiple laboratory departments, including hematology, clinical chemistry, immunology, and molecular diagnostics.

Simulate realistic operational patterns, including:

- Daily and weekly workload seasonality
- Morning processing peaks
- Weekend workload reductions
- Different test processing durations
- Instrument capacity constraints
- Sample processing queues
- Equipment downtime
- Reagent batch effects
- Gradual instrument drift
- Sudden workload spikes

Intentionally inject controlled data-quality problems:

- Duplicate records
- Missing fields
- Invalid timestamps
- Inconsistent measurement units
- Out-of-order events
- Malformed records
- Impossible processing durations
- Unusually high instrument error rates
- Abnormal operational measurements

Use deterministic random seeds for reproducibility.

Record ground-truth injected anomalies separately from production-facing features so that anomaly detection algorithms can be independently evaluated without accessing the correct answers.

Allow simulation parameters and anomaly prevalence to be configured.

Clearly document which distributions and operational assumptions are synthetic.

## 5. High-throughput ETL pipeline

The Extract, Transform, Load pipeline is the centerpiece of LabFlow.

Build a robust ingestion architecture supporting CSV, JSON, and simulated streaming or incremental batches.

### Extraction

Implement:

- File-based ingestion
- Batch ingestion
- Configurable batch sizes
- Incremental ingestion
- Source metadata tracking
- Schema detection and validation
- Resumable ingestion jobs

### Transformation

Implement:

- Data validation using explicit schemas
- Timestamp normalization
- Measurement unit normalization where valid conversions exist
- Data type conversion
- Missing-value handling
- Duplicate detection
- Referential integrity checks
- Invalid record isolation
- Derived operational features

Calculate derived features such as:

- Sample turnaround time
- Queue waiting time
- Instrument processing duration
- Instrument utilization
- Test throughput
- Instrument error rate
- Delayed sample processing indicators

Do not silently discard invalid records.

Create a quarantine mechanism for rejected records, including machine-readable rejection reasons and ingestion provenance.

Do not classify legitimate unusual results as invalid merely because they fall outside a reference range.

### Loading

Implement efficient PostgreSQL persistence using:

- Batch inserts
- PostgreSQL COPY where appropriate
- Staging tables
- Transaction management
- Conflict handling
- Idempotent upserts
- Database constraints
- Reliable rollback behavior

Repeated ingestion of the same dataset must not create duplicate laboratory records.

Benchmark alternative loading strategies and select the approach based on measured performance.

Track:

- Records received
- Records accepted
- Records rejected
- Duplicate records
- Processing duration
- Records processed per second
- Error rates
- Ingestion run status

Make ingestion runs auditable and reproducible.

## 6. Database architecture

Design a well-normalized PostgreSQL schema.

Consider tables for:

- Laboratories
- Laboratory departments
- Instruments
- Samples
- Test definitions
- Test results
- Processing events
- Reagent batches
- Ingestion runs
- Rejected records
- Data quality alerts
- Detected anomalies
- Workload forecasts
- Model metadata
- Operational metrics

Use appropriate primary keys, foreign keys, unique constraints, check constraints, and indexes.

Optimize common analytical queries involving:

- Historical laboratory workloads
- Instrument-specific processing times
- Department-level throughput
- Turnaround-time distributions
- Data quality trends
- Anomaly history
- Time-series aggregations

Use EXPLAIN ANALYZE to inspect query execution plans.

Investigate table partitioning, materialized views, and precomputed aggregations when dataset size and measured performance justify them.

Document database design decisions and their tradeoffs.

Use Alembic for reproducible database schema migrations.

## 7. Statistical anomaly detection engine

Develop an anomaly detection system focused primarily on laboratory operations and data quality.

Detect patterns such as:

- Sudden increases in sample turnaround time
- Unusually high instrument failure rates
- Abnormal laboratory workload
- Gradual instrument performance degradation
- Unexpected measurement distribution shifts
- Unusually long processing queues
- Unexpected changes in rejection rates

Evaluate multiple detection approaches.

### Statistical baselines

- Z-score detection
- Median absolute deviation
- Interquartile range
- Rolling mean and standard deviation
- Exponentially weighted moving averages

### Machine learning

Evaluate Isolation Forest and other appropriate unsupervised anomaly detection methods.

Introduce more complex models only when they improve measured performance.

Construct features using:

- Historical rolling averages
- Rolling variance
- Rate of change
- Instrument-specific baselines
- Time-of-day patterns
- Day-of-week patterns
- Queue length
- Processing duration
- Error frequency

Avoid temporal leakage and prevent injected anomaly labels from entering model features.

Fit preprocessing and models using only appropriate training data.

Use chronological training, validation, and test splits.

Compare detection methods using:

- Precision
- Recall
- F1-score
- False-positive rate
- PR-AUC where appropriate
- Detection delay
- Performance by anomaly type

Support configurable anomaly thresholds and severity categories.

Each alert should contain:

- Detection timestamp
- Affected instrument or department
- Anomaly category
- Anomaly score
- Observed measurement
- Expected baseline
- Supporting evidence
- Severity
- Model or method version

Provide interpretable explanations rather than simply labeling an observation as anomalous.

The target is an F1-score of at least 0.90 on a documented synthetic anomaly evaluation dataset.

Do not manipulate anomaly difficulty or test data to artificially achieve this target.

## 8. Seven-day workload forecasting

Build a forecasting system that predicts laboratory workloads for the next seven days.

Support forecasts by:

- Laboratory
- Department
- Instrument where sufficient historical data exists
- Test category
- Overall daily sample volume

Evaluate forecasting methods such as:

- Historical mean
- Naive forecasting
- Seasonal naive forecasting
- Exponential smoothing
- Holt-Winters
- SARIMA or SARIMAX
- Gradient boosting with lagged features, if justified

Incorporate:

- Historical workload
- Day-of-week effects
- Weekly seasonality
- Rolling statistics
- Historical demand trends
- Lagged observations

Generate prediction intervals using a documented, statistically defensible method.

Evaluate forecasts using chronological rolling-origin backtesting.

Measure:

- Mean absolute error
- Root mean squared error
- Mean absolute percentage error
- Weighted absolute percentage error where appropriate
- Prediction interval coverage

Handle zero-volume observations explicitly because conventional MAPE is undefined when actual values are zero.

The target is a seven-day forecasting MAPE below 15% on an appropriate, documented evaluation dataset.

Compare all models against simple baselines.

If a simpler model performs better, use the simpler model.

Persist forecast generation timestamps, training windows, model versions, and evaluation results.

Display actual versus predicted workload and uncertainty intervals in the frontend.

## 9. FastAPI REST API

Implement a versioned REST API using FastAPI.

Potential endpoints include:

- POST /api/v1/ingestion/jobs
- GET /api/v1/ingestion/jobs
- GET /api/v1/ingestion/jobs/{id}
- GET /api/v1/ingestion/jobs/{id}/errors
- GET /api/v1/samples
- GET /api/v1/samples/{id}
- GET /api/v1/instruments
- GET /api/v1/instruments/{id}
- GET /api/v1/analytics/overview
- GET /api/v1/analytics/throughput
- GET /api/v1/analytics/turnaround-times
- GET /api/v1/analytics/utilization
- GET /api/v1/analytics/data-quality
- GET /api/v1/anomalies
- GET /api/v1/anomalies/{id}
- GET /api/v1/forecasts
- GET /api/v1/models/evaluation
- GET /health
- GET /ready

Implement:

- Typed request and response schemas
- Input validation
- Pagination
- Date-range filtering
- Department filtering
- Instrument filtering
- Consistent error responses
- Appropriate HTTP status codes
- Automatically generated OpenAPI documentation
- Database connection pooling
- Configurable request limits
- Structured request logging

Large ingestion operations should not block normal analytical API requests.

Avoid inefficient database queries, unbounded responses, and N+1 query patterns.

The target is P95 response latency below 200 milliseconds for representative analytical endpoints under documented benchmark conditions.

## 10. Frontend and product design

Build a polished laboratory operations dashboard that looks like a professional scientific software product.

Use a clean, restrained visual design inspired by modern enterprise analytics platforms, Grafana, and Linear.

Avoid excessive gradients, decorative animations, generic AI-generated layouts, and unnecessary visual clutter.

### Operations overview

Display:

- Total samples processed
- Current sample backlog
- Average and median turnaround times
- P95 turnaround time
- Instrument utilization
- Processing throughput
- Active operational alerts
- Data quality acceptance rate
- Forecasted upcoming workload

### Laboratory analytics

Provide interactive:

- Throughput time-series charts
- Turnaround-time distributions
- Department comparisons
- Instrument utilization charts
- Workload heatmaps
- Historical error-rate charts

Support date filters and laboratory, department, instrument, and test-category filters.

### Data ingestion workspace

Display:

- File upload interface
- Ingestion job history
- Processing status
- Accepted and rejected records
- Duplicate record counts
- Processing throughput
- Rejection reasons
- Data quality reports

### Anomaly detection center

Display:

- Recent anomalies
- Severity and anomaly scores
- Affected instruments
- Historical baselines
- Supporting time-series charts
- Detected versus expected behavior
- Detection method
- Alert history

### Forecasting workspace

Display:

- Seven-day workload forecasts
- Historical versus predicted values
- Prediction intervals
- Forecasts by department
- Expected peak workload periods
- Model performance comparisons

### System performance page

Display actual measured:

- Ingestion throughput
- API response latency
- Indexed query performance
- Database record counts
- Anomaly detection evaluation
- Forecasting evaluation

All displayed statistics must originate from real application data or benchmark results.

Never hardcode impressive-looking metrics.

Include responsive layouts, accessible colors, keyboard navigation, meaningful loading states, and robust error handling.

## 11. Performance targets

Design LabFlow toward the following measurable engineering goals:

| Metric | Target |
|---|---|
| Laboratory records processed | 100,000+ |
| ETL ingestion throughput | 1,000+ records/second |
| Analytical API P95 latency | Below 200 ms |
| Anomaly detection F1-score | At least 0.90 |
| Seven-day workload forecast MAPE | Below 15% |
| Automated backend test coverage | At least 85% |

These are development targets, not established accomplishments.

Measure every metric before reporting it as achieved.

If a target is missed, report the actual result, identify the limiting factors, and implement justified improvements.

## 12. Benchmarking and experimental evaluation

Create a dedicated benchmarking framework.

Evaluate ingestion at multiple scales:

- 10,000 records
- 100,000 records
- 500,000 records
- 1,000,000 records, if resources permit

Compare:

- Individual inserts versus batched inserts
- Batched inserts versus PostgreSQL COPY
- Different batch sizes
- Indexed versus non-indexed analytical queries
- Raw aggregation versus precomputed aggregation
- Cold-cache versus warm-cache API performance

Measure:

- Records processed per second
- End-to-end ingestion time
- Database storage size
- Memory consumption
- CPU utilization where measurable
- P50, P95, and P99 API latency
- Concurrent request performance
- Query execution times

For anomaly detection and forecasting, document evaluation methodology, baselines, dataset characteristics, and limitations.

Save machine-readable benchmark results and generate reproducible comparison charts.

Record hardware specifications, software versions, dataset size, concurrency, configuration, and benchmark date.

Clearly distinguish performance measured locally from performance measured in a deployed environment.

Do not cherry-pick the fastest execution or best-performing experimental seed.

## 13. Automated testing and reliability

Write meaningful tests throughout development.

Include:

- ETL unit tests
- Data validation tests
- Duplicate detection tests
- Idempotency tests
- Transaction rollback tests
- Database integration tests
- API integration tests
- Anomaly detection tests
- Forecasting tests
- Temporal leakage prevention tests
- Frontend end-to-end tests
- Regression tests

Test challenging scenarios:

- Corrupted input files
- Missing columns
- Duplicate sample records
- Invalid timestamps
- Inconsistent measurement units
- Empty datasets
- Interrupted ingestion
- Database failures
- Unexpected model inputs
- Insufficient forecasting history
- Simultaneous API requests

Use reproducible fixtures.

Target at least 85% backend test coverage, but prioritize meaningful behavior verification over superficial coverage inflation.

Do not suppress failing tests or weaken assertions simply to make CI pass.

## 14. Docker, deployment, and CI/CD

Create a reproducible Docker Compose development environment containing:

- FastAPI backend
- React frontend
- PostgreSQL database
- Optional background worker where justified

Include:

- Dockerfiles
- Persistent database volumes
- Health checks
- Environment variable templates
- Database migration commands
- Data generation commands
- Ingestion commands
- Model training commands
- Benchmark commands

Configure GitHub Actions to automatically perform:

- Python linting
- Backend tests
- Test coverage reporting
- PostgreSQL integration tests
- TypeScript type checking
- Frontend linting
- Frontend tests
- Production builds

Keep deployment portable.

Do not provision paid cloud resources or incur hosting charges without explicit authorization.

Never commit API credentials, secrets, private records, large generated datasets, database volumes, or model caches.

## 15. Repository structure

Use a professional monorepo structure similar to:

    labflow/
    ├── .github/
    │   └── workflows/
    ├── backend/
    │   ├── app/
    │   │   ├── api/
    │   │   ├── core/
    │   │   ├── models/
    │   │   ├── schemas/
    │   │   ├── ingestion/
    │   │   ├── validation/
    │   │   ├── analytics/
    │   │   ├── anomaly_detection/
    │   │   ├── forecasting/
    │   │   └── services/
    │   ├── migrations/
    │   └── tests/
    ├── frontend/
    │   ├── src/
    │   │   ├── components/
    │   │   ├── pages/
    │   │   ├── hooks/
    │   │   ├── api/
    │   │   └── types/
    │   └── tests/
    ├── simulation/
    ├── benchmarks/
    ├── scripts/
    ├── docs/
    ├── docker-compose.yml
    ├── .env.example
    ├── .gitignore
    ├── Makefile
    ├── SPEC.md
    ├── DEVELOPMENT.md
    └── README.md

Adjust the architecture when there is a documented engineering justification.

## 16. Mandatory GitHub development workflow

Develop LabFlow incrementally through genuine software development sessions spanning approximately two to three weeks, subject to my availability.

Do not build the entire application and upload everything in one enormous commit.

Before implementation:

1. Inspect the existing repository and preserve existing work.
2. Verify the configured GitHub remote and repository permissions.
3. If no repository exists, ask for authorization to create one.
4. Establish the initial architecture and development roadmap.
5. Create GitHub issues for major milestones where permissions permit.
6. Establish a consistent branching and commit convention.

Use focused feature branches and meaningful, atomic commits.

Commit implementation changes when coherent units of functionality have been completed and tested.

Push completed changes to GitHub during each genuine development session rather than accumulating all work locally until the end.

Use pull requests for significant features where appropriate.

Illustrative commit messages:

- chore: initialize LabFlow monorepo
- chore: configure Docker development environment
- ci: add automated backend testing workflow
- feat: implement synthetic laboratory data generator
- feat: add configurable workload seasonality
- feat: define PostgreSQL laboratory data schema
- feat: implement batch ingestion pipeline
- feat: add schema validation and record quarantine
- fix: prevent duplicate records during repeated ingestion
- test: verify ingestion transaction rollback
- perf: optimize ingestion using PostgreSQL COPY
- feat: implement instrument utilization analytics
- perf: add composite indexes for analytical queries
- feat: implement rolling statistical anomaly detection
- feat: evaluate Isolation Forest anomaly detection
- test: prevent temporal leakage in anomaly evaluation
- feat: implement seven-day workload forecasting
- feat: add seasonal naive forecasting baseline
- feat: integrate forecast prediction intervals
- feat: expose analytical REST endpoints
- feat: build laboratory operations dashboard
- feat: implement anomaly investigation interface
- feat: visualize workload forecasts
- fix: handle invalid analytical date ranges
- perf: benchmark concurrent API requests
- docs: publish reproducible performance evaluation
- docs: document architectural tradeoffs

These messages are examples, not a predetermined list of commits to manufacture.

Every commit must correspond to real, substantive changes.

Maintain authentic timestamps and authorship. Never backdate commits, fabricate contributions, generate empty commits, deliberately introduce bugs, or misrepresent AI-assisted development as unaided human work.

The repository should naturally demonstrate:

- Initial architecture
- Progressive feature development
- Automated testing
- Bug fixes
- Refactoring
- Performance optimization
- Experimental evaluation
- Documentation improvements

Do not artificially delay completed changes solely to manipulate contribution dates.

Instead, divide the actual engineering work into distinct sessions and complete only the authorized milestones in each session.

Never force-push, overwrite existing work, change repository visibility, or alter unrelated repositories without authorization.

## 17. Development schedule

Use the following roadmap as a suggested schedule for genuine development sessions.

### Week 1 — Data engineering foundation

Session 1:
- Repository initialization
- Architecture documentation
- Docker Compose
- FastAPI and React setup
- PostgreSQL configuration
- GitHub Actions

Session 2:
- Synthetic laboratory data generation
- Workload simulation
- Configurable anomaly injection
- Reproducibility tests

Session 3:
- Database schema
- Alembic migrations
- Database constraints
- Indexing strategy

Session 4:
- ETL extraction and transformation
- Record validation
- Deduplication
- Rejected record handling

Session 5:
- Efficient PostgreSQL loading
- Idempotency
- Ingestion benchmarks
- ETL reliability improvements

### Week 2 — Analytics and machine learning

Session 6:
- Operational SQL analytics
- Turnaround-time calculations
- Instrument utilization
- Analytical REST endpoints

Session 7:
- Statistical anomaly detection
- Rolling baseline calculations
- Anomaly explanations

Session 8:
- Isolation Forest evaluation
- Model comparison
- Precision, recall, and F1 evaluation

Session 9:
- Seven-day workload forecasting
- Baseline comparisons
- Chronological backtesting
- Prediction intervals

Session 10:
- API performance optimization
- Model evaluation endpoints
- Database query optimization
- Integration testing

### Week 3 — Product and production readiness

Session 11:
- Operations dashboard
- Laboratory analytics interface
- Interactive filters

Session 12:
- Data ingestion workspace
- Anomaly investigation interface
- Workload forecasting interface

Session 13:
- Large-scale performance benchmarks
- Concurrent request testing
- Ingestion optimization

Session 14:
- End-to-end testing
- Accessibility
- Security review
- Reliability improvements

Session 15:
- Architecture documentation
- Benchmark reports
- Application screenshots
- Final reproducibility verification
- Portfolio presentation

Each session must produce verified engineering progress and appropriate Git commits and pushes.

Adjust the schedule according to actual complexity and availability. Do not pretend that development sessions occurred when they did not.

## 18. Session continuity and token efficiency

Save this complete specification as SPEC.md.

Maintain DEVELOPMENT.md with:

- Completed milestones
- Current implementation status
- Architecture decisions
- Known bugs
- Outstanding GitHub issues
- Test results
- Actual benchmark results
- Current Git branch
- Recent commits and pushes
- Next actionable tasks

At the start of every new session:

1. Read DEVELOPMENT.md.
2. Inspect Git status and recent commits.
3. Read the relevant sections of SPEC.md.
4. Verify the existing implementation.
5. Continue from the next authorized milestone.

Avoid repeatedly reading unchanged files or regenerating existing implementations.

Prefer targeted file edits over complete rewrites.

Do not execute expensive benchmarks or train models repeatedly without a clear reason.

Keep progress summaries concise.

At the end of each session:

1. Run relevant tests.
2. Review the Git diff.
3. Commit coherent changes.
4. Push completed work to GitHub.
5. Update DEVELOPMENT.md.
6. Provide a concise continuation prompt for the next session.

Stop after completing the authorized session.

Do not attempt the entire project in one agent execution.

## 19. Documentation and portfolio presentation

Create a professional README explaining:

- The laboratory operations problem
- Product functionality
- System architecture
- ETL pipeline
- Database architecture
- Statistical anomaly detection methodology
- Forecasting methodology
- REST API
- Technology choices
- Reproducible setup
- Automated testing
- Measured benchmark results
- Engineering tradeoffs
- Known limitations

Create Mermaid architecture diagrams covering:

- End-to-end data flow
- ETL processing stages
- Database relationships
- Anomaly detection pipeline
- Forecasting pipeline
- API request lifecycle

Create architecture decision records for important technical decisions.

Include screenshots and a documented demonstration workflow.

Create docs/INTERVIEW_GUIDE.md explaining:

- How every major component works
- Why each technology was chosen
- How the ETL pipeline handles invalid records
- How deduplication and idempotency work
- Why batch loading improves throughput
- How PostgreSQL indexes improve analytical performance
- How Isolation Forest detects anomalies
- How seven-day forecasts are generated
- How model performance is evaluated
- How FastAPI exposes REST endpoints
- How Docker provides reproducible environments
- How GitHub Actions automates testing
- What limitations remain
- How the architecture could scale further

The interview guide must reflect the actual implementation, not hypothetical functionality.

## 20. Non-negotiable rules

- Do not fabricate performance metrics.
- Do not fabricate development activity.
- Do not claim clinical validation.
- Do not use private patient records.
- Do not leave core functionality as placeholders.
- Do not hide failed tests.
- Do not introduce unnecessary AI features.
- Do not overengineer the infrastructure.
- Do not silently discard invalid data.
- Do not leak evaluation labels into model inputs.
- Do not claim that deployment succeeded without verifying it.
- Do not claim a benchmark target was achieved without measuring it.
- Do not modify unrelated repositories or files.
- Explain important technical decisions so I can understand and defend the implementation during interviews.

If a blocker prevents progress, document it and continue with independent tasks within the authorized session.

## 21. Begin implementation

Inspect the available repository and development environment.

Save the specification, establish the roadmap, and create the initial development tracking files.

For this execution, implement Session 1 ONLY.

Actually create the required files, configure the development environment, execute commands, run tests, make meaningful Git commits, and push verified changes to the authorized GitHub repository.

Do not proceed to Session 2 without my authorization.

At completion, report:

- Implemented functionality
- Files created or modified
- Tests executed and their results
- Engineering decisions
- Git commits created
- GitHub push status
- Remaining work
- Continuation prompt for the next session

The final objective is a technically substantial, reproducible laboratory data engineering and predictive analytics platform that I can confidently demonstrate and explain to experienced engineers.
