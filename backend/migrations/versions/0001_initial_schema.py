"""initial schema"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", sa.SmallInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_departments")),
        sa.UniqueConstraint("name", name=op.f("uq_departments_name")),
    )
    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("source_format", sa.Text(), nullable=False),
        sa.Column("source_sha256", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("pending", "running", "succeeded", "failed", name="run_status"),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("accepted", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rejected", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("duplicates", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_line", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(status = 'failed') = (error IS NOT NULL)",
            name=op.f("ck_ingestion_runs_error_matches_status"),
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (started_at IS NULL) AND (status IN ('succeeded', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_ingestion_runs_times_match_status"),
        ),
        sa.CheckConstraint(
            "source_format IN ('csv', 'json', 'jsonl')",
            name=op.f("ck_ingestion_runs_source_format_known"),
        ),
        sa.CheckConstraint(
            "source_sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_ingestion_runs_source_sha256_valid")
        ),
        sa.CheckConstraint(
            "finished_at >= started_at", name=op.f("ck_ingestion_runs_times_ordered")
        ),
        sa.CheckConstraint(
            "least(received, accepted, rejected, duplicates, last_line) >= 0",
            name=op.f("ck_ingestion_runs_counts_not_negative"),
        ),
        sa.CheckConstraint(
            "received = accepted + rejected + duplicates",
            name=op.f("ck_ingestion_runs_counts_balance"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_runs")),
    )
    op.create_table(
        "laboratories",
        sa.Column("id", sa.SmallInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_laboratories")),
        sa.UniqueConstraint("code", name=op.f("uq_laboratories_code")),
    )
    op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column(
            "parameters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("trained_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trained_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('anomaly_detection', 'forecasting')",
            name=op.f("ck_model_versions_purpose_known"),
        ),
        sa.CheckConstraint(
            "trained_from < trained_to", name=op.f("ck_model_versions_training_window_ordered")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_versions")),
        sa.UniqueConstraint(
            "purpose", "name", "version", name=op.f("uq_model_versions_purpose_name_version")
        ),
    )
    op.create_table(
        "instruments",
        sa.Column("id", sa.SmallInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_instruments_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_instruments_laboratory_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instruments")),
        sa.UniqueConstraint("code", name=op.f("uq_instruments_code")),
        sa.UniqueConstraint(
            "id",
            "laboratory_id",
            "department_id",
            name=op.f("uq_instruments_id_laboratory_id_department_id"),
        ),
    )
    op.create_table(
        "reagent_batches",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_reagent_batches_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_reagent_batches_laboratory_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reagent_batches")),
        sa.UniqueConstraint("code", name=op.f("uq_reagent_batches_code")),
        sa.UniqueConstraint(
            "id",
            "laboratory_id",
            "department_id",
            name=op.f("uq_reagent_batches_id_laboratory_id_department_id"),
        ),
    )
    op.create_table(
        "rejected_records",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("ingestion_run_id", sa.BigInteger(), nullable=False),
        sa.Column("source_line", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("errors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("raw", sa.Text(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=True),
        sa.Column("department_id", sa.SmallInteger(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(errors) = 'array' AND errors <> '[]'::jsonb",
            name=op.f("ck_rejected_records_errors_listed"),
        ),
        sa.CheckConstraint(
            "reason ~ '^[a-z][a-z_]*$'", name=op.f("ck_rejected_records_reason_is_a_code")
        ),
        sa.CheckConstraint(
            "source_line > 0", name=op.f("ck_rejected_records_source_line_positive")
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_rejected_records_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["ingestion_run_id"],
            ["ingestion_runs.id"],
            name=op.f("fk_rejected_records_ingestion_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_rejected_records_laboratory_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rejected_records")),
        sa.UniqueConstraint(
            "ingestion_run_id",
            "source_line",
            name=op.f("uq_rejected_records_ingestion_run_id_source_line"),
        ),
    )
    op.create_table(
        "samples",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("arrived_at >= collected_at", name=op.f("ck_samples_times_ordered")),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_samples_laboratory_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_samples")),
        sa.UniqueConstraint("code", name=op.f("uq_samples_code")),
        sa.UniqueConstraint(
            "id", "laboratory_id", "arrived_at", name=op.f("uq_samples_id_laboratory_id_arrived_at")
        ),
    )
    op.create_table(
        "test_definitions",
        sa.Column("id", sa.SmallInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("reference_low", sa.Double(), nullable=True),
        sa.Column("reference_high", sa.Double(), nullable=True),
        sa.CheckConstraint(
            "(reference_low IS NULL) = (reference_high IS NULL)",
            name=op.f("ck_test_definitions_reference_range_complete"),
        ),
        sa.CheckConstraint(
            "reference_low <= reference_high",
            name=op.f("ck_test_definitions_reference_range_ordered"),
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_test_definitions_department_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_definitions")),
        sa.UniqueConstraint("code", name=op.f("uq_test_definitions_code")),
        sa.UniqueConstraint(
            "id", "department_id", name=op.f("uq_test_definitions_id_department_id")
        ),
    )
    op.create_table(
        "detected_anomalies",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("severity", sa.Enum("low", "medium", "high", name="severity"), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Double(), nullable=False),
        sa.Column("observed", sa.Double(), nullable=False),
        sa.Column("expected", sa.Double(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('turnaround_time', 'failure_rate', 'workload', 'performance_degradation', 'measurement_shift', 'queue_length', 'rejection_rate')",
            name=op.f("ck_detected_anomalies_category_known"),
        ),
        sa.CheckConstraint(
            "least(score, observed, expected) > '-Infinity' AND greatest(score, observed, expected) < 'Infinity'",
            name=op.f("ck_detected_anomalies_numbers_finite"),
        ),
        sa.CheckConstraint(
            "detected_at >= window_end", name=op.f("ck_detected_anomalies_detected_after_window")
        ),
        sa.CheckConstraint(
            "window_start < window_end", name=op.f("ck_detected_anomalies_window_ordered")
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_detected_anomalies_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_detected_anomalies_instrument",
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_detected_anomalies_laboratory_id")
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_detected_anomalies_model_version_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detected_anomalies")),
        sa.UniqueConstraint(
            "model_version_id",
            "category",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "window_start",
            name="uq_detected_anomalies_finding",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "test_results",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("ingestion_run_id", sa.BigInteger(), nullable=False),
        sa.Column("sample_id", sa.BigInteger(), nullable=False),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("value", sa.Double(), nullable=True),
        sa.Column("reagent_batch_id", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("queued", "in_progress", "completed", "failed", name="processing_status"),
            nullable=False,
        ),
        sa.Column("qc_status", sa.Enum("pass", "warning", "fail", name="qc_status"), nullable=True),
        sa.Column(
            "instrument_status",
            sa.Enum("ok", "warning", "error", name="instrument_status"),
            nullable=True,
        ),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.Column("test_definition_id", sa.SmallInteger(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("source_record_id", sa.Text(), nullable=False),
        sa.Column("converted_from", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "CASE status WHEN 'queued' THEN num_nonnulls(instrument_id, reagent_batch_id, started_at, instrument_status, completed_at, value, qc_status) = 0 WHEN 'in_progress' THEN num_nulls(instrument_id, reagent_batch_id, started_at, instrument_status) = 0 AND num_nonnulls(completed_at, value, qc_status) = 0 WHEN 'failed' THEN num_nulls(instrument_id, reagent_batch_id, started_at, instrument_status, completed_at) = 0 AND num_nonnulls(value, qc_status) = 0 WHEN 'completed' THEN num_nulls(instrument_id, reagent_batch_id, started_at, instrument_status, completed_at, value, qc_status) = 0 ELSE false END",
            name=op.f("ck_test_results_fields_match_status"),
        ),
        sa.CheckConstraint(
            "completed_at > started_at AND completed_at - started_at <= interval '1 day'",
            name=op.f("ck_test_results_run_time_possible"),
        ),
        sa.CheckConstraint(
            "value > '-Infinity' AND value < 'Infinity'", name=op.f("ck_test_results_value_finite")
        ),
        sa.CheckConstraint(
            "started_at >= arrived_at", name=op.f("ck_test_results_starts_after_arrival")
        ),
        sa.ForeignKeyConstraint(
            ["ingestion_run_id"],
            ["ingestion_runs.id"],
            name=op.f("fk_test_results_ingestion_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_test_results_instrument",
        ),
        sa.ForeignKeyConstraint(
            ["reagent_batch_id", "laboratory_id", "department_id"],
            [
                "reagent_batches.id",
                "reagent_batches.laboratory_id",
                "reagent_batches.department_id",
            ],
            name="fk_test_results_reagent_batch",
        ),
        sa.ForeignKeyConstraint(
            ["sample_id", "laboratory_id", "arrived_at"],
            ["samples.id", "samples.laboratory_id", "samples.arrived_at"],
            name="fk_test_results_sample",
        ),
        sa.ForeignKeyConstraint(
            ["test_definition_id", "department_id"],
            ["test_definitions.id", "test_definitions.department_id"],
            name="fk_test_results_test_definition",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_results")),
        sa.UniqueConstraint("source_record_id", name=op.f("uq_test_results_source_record_id")),
    )
    op.create_table(
        "unit_conversions",
        sa.Column("test_definition_id", sa.SmallInteger(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("factor", sa.Double(), nullable=False),
        sa.CheckConstraint(
            "factor > 0 AND factor < 'Infinity'", name=op.f("ck_unit_conversions_factor_positive")
        ),
        sa.ForeignKeyConstraint(
            ["test_definition_id"],
            ["test_definitions.id"],
            name=op.f("fk_unit_conversions_test_definition_id"),
        ),
        sa.PrimaryKeyConstraint("test_definition_id", "unit", name=op.f("pk_unit_conversions")),
    )
    op.create_table(
        "workload_forecasts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=True),
        sa.Column("department_id", sa.SmallInteger(), nullable=True),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("test_category", sa.Text(), nullable=True),
        sa.Column("predicted", sa.Double(), nullable=False),
        sa.Column("lower", sa.Double(), nullable=False),
        sa.Column("upper", sa.Double(), nullable=False),
        sa.Column("coverage", sa.Double(), nullable=False),
        sa.CheckConstraint(
            "0 <= lower AND lower <= predicted AND predicted <= upper AND upper < 'Infinity'",
            name=op.f("ck_workload_forecasts_interval_ordered"),
        ),
        sa.CheckConstraint(
            "coverage > 0 AND coverage < 1",
            name=op.f("ck_workload_forecasts_coverage_is_a_fraction"),
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_workload_forecasts_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_workload_forecasts_instrument_id")
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_workload_forecasts_laboratory_id")
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_workload_forecasts_model_version_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workload_forecasts")),
        sa.UniqueConstraint(
            "generated_at",
            "model_version_id",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "test_category",
            "target_date",
            name="uq_workload_forecasts_target",
            postgresql_nulls_not_distinct=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("workload_forecasts")
    op.drop_table("unit_conversions")
    op.drop_table("test_results")
    op.drop_table("detected_anomalies")
    op.drop_table("test_definitions")
    op.drop_table("samples")
    op.drop_table("rejected_records")
    op.drop_table("reagent_batches")
    op.drop_table("instruments")
    op.drop_table("model_versions")
    op.drop_table("laboratories")
    op.drop_table("ingestion_runs")
    op.drop_table("departments")
    # Dropping a table does not drop the enum types its columns used.
    for name in ("processing_status", "qc_status", "instrument_status", "run_status", "severity"):
        op.execute(f"DROP TYPE {name}")
