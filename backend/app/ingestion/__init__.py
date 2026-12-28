"""The ingestion pipeline: read source files, validate each row, and store or quarantine it.

sources.py      files into rows, one batch at a time
validation.py   a row into a typed record, or the reasons it was refused
resolution.py   duplicates, later versions of a record, and conflicts
pipeline.py     runs, transactions and counts
catalog.py      the laboratories, instruments and tests that rows may refer to
"""
