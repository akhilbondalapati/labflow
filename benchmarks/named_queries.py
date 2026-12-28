"""The analytical questions the schema must answer quickly, and the index each one needs.

backend/tests/test_indexes.py checks that every index in the schema appears in INDEXES here.
Parameters: :laboratory, :department, :instrument, :sample, and :since / :until (30 days).
"""

QUERIES: dict[str, str] = {
    "daily_workload": """
        SELECT date_trunc('day', arrived_at) AS day, department_id, count(*)
        FROM test_results
        WHERE laboratory_id = :laboratory AND arrived_at >= :since AND arrived_at < :until
        GROUP BY 1, 2
    """,
    "department_throughput": """
        SELECT date_trunc('hour', completed_at) AS hour, count(*)
        FROM test_results
        WHERE laboratory_id = :laboratory AND department_id = :department
          AND completed_at >= :since AND completed_at < :until
        GROUP BY 1
    """,
    "turnaround_distribution": """
        SELECT department_id,
               percentile_cont(ARRAY[0.5, 0.95])
                   WITHIN GROUP (ORDER BY extract(epoch FROM completed_at - arrived_at))
        FROM test_results
        WHERE laboratory_id = :laboratory AND completed_at >= :since AND completed_at < :until
        GROUP BY 1
    """,
    "instrument_run_times": """
        SELECT date_trunc('day', completed_at) AS day, test_definition_id,
               avg(extract(epoch FROM completed_at - started_at)),
               avg((status = 'failed')::int)
        FROM test_results
        WHERE instrument_id = :instrument AND completed_at >= :since AND completed_at < :until
        GROUP BY 1, 2
    """,
    "backlog_at_a_moment": """
        SELECT department_id, count(*)
        FROM test_results
        WHERE arrived_at < :until
          AND (completed_at >= :until OR status IN ('queued', 'in_progress'))
        GROUP BY 1
    """,
    "open_work": """
        SELECT laboratory_id, department_id, status, count(*), min(arrived_at)
        FROM test_results
        WHERE status IN ('queued', 'in_progress')
        GROUP BY 1, 2, 3
    """,
    "sample_detail": """
        SELECT * FROM test_results WHERE sample_id = :sample
    """,
    "rejections_by_day": """
        SELECT date_trunc('day', occurred_at) AS day, reason, count(*)
        FROM rejected_records
        WHERE occurred_at >= :since AND occurred_at < :until
        GROUP BY 1, 2
    """,
    "yearly_workload": """
        SELECT date_trunc('day', arrived_at) AS day, laboratory_id, department_id, count(*)
        FROM test_results
        GROUP BY 1, 2, 3
    """,
}

# Every index that does not come from a constraint, and the queries that justify it.
INDEXES: dict[str, tuple[str, ...]] = {
    "ix_test_results_times": (
        "daily_workload",
        "department_throughput",
        "turnaround_distribution",
        "instrument_run_times",
        "backlog_at_a_moment",
    ),
    "ix_test_results_open": ("open_work",),
    "ix_test_results_sample": ("sample_detail",),
}

# Queries that measured fast enough without an index, or that no index can help.
WITHOUT_INDEX = ("rejections_by_day", "yearly_workload")
