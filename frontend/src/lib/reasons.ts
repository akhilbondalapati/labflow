/** What each reason for refusing a row means. docs/INGESTION.md explains the rules. */
const REASONS: Record<string, string> = {
  malformed_row: 'Wrong number of columns, broken quotes or broken JSON',
  invalid_encoding: 'Not UTF-8 text',
  row_too_long: 'More than 64 KiB in one row',
  missing_field: 'Empty, although the status needs it',
  unexpected_field: 'Filled, although the status rules it out',
  invalid_identifier: 'Cannot be an ID',
  invalid_status: 'Not a known status',
  invalid_timestamp: 'Not a time with a time zone',
  invalid_number: 'Not a number',
  unknown_laboratory: 'This laboratory is not in the catalog',
  unknown_department: 'This department is not in the catalog',
  unknown_instrument: 'This instrument is not in the catalog',
  unknown_test: 'This test is not in the catalog',
  unknown_unit: 'No conversion is known for this unit',
  wrong_location: 'Belongs to another laboratory or department',
  event_order: 'Arrived before collection, or started before arrival',
  impossible_duration: 'Ends before it starts, or takes more than a day',
  conflicting_duplicate: 'The same record ID with different content',
  sample_conflict: 'The same sample with another laboratory or time',
}

export function meaningOf(reason: string): string | undefined {
  return REASONS[reason]
}
