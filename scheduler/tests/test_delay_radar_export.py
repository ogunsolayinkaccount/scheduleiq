"""
Predictive Delay Radar — Excel export tests (ScheduleIQ 2.0 Phase 4C
item 5). Direct unit tests of the export module against a REAL
build_early_warnings() result (never a hand-faked dict pretending to be
one) — protects the export module's own formatting rules (no fake
zeros, formula-injection guarding, correct sheet set, riskKey/status
carried through) rather than re-testing delay_radar_engine.py's own
scoring, which test_delay_radar_engine.py already covers.
"""
from io import BytesIO

from django.test import SimpleTestCase
from openpyxl import load_workbook

from scheduler.delay_radar_engine import build_early_warnings, build_historical_risk_trend
from scheduler.delay_radar_export import generate_delay_radar_excel
from .fixtures import make_activity

_EXPECTED_SHEETS = [
    'Executive Risk Summary', 'Early Warning Register', 'Historical Findings', 'Milestone Risk',
    'Activity Risk', 'Procurement Risk', 'Float Erosion', 'Schedule Reliability',
    'Logic and Constraint Risk', 'Historical Risk Trends', 'Scoring Methodology',
]


def _version(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


def _multi_version_fixture():
    v1 = _version('v1', 'U1', '2026-01-01', [
        make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01'),
        make_activity('A1', dur=5.0, total_float=10.0),
        make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=10.0),
    ])
    v2 = _version('v2', 'U2', '2026-01-08', [
        make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10'),
        make_activity('A1', dur=5.0, total_float=-5.0),
        make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-5.0),
    ])
    v3 = _version('v3', 'U3', '2026-01-15', [
        make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-20'),
        make_activity('A1', dur=5.0, total_float=-8.0),
        make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-8.0),
    ])
    v4 = _version('v4', 'U4', '2026-01-22', [
        make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-28'),
        make_activity('A1', dur=5.0, total_float=-10.0),
        make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-10.0),
    ])
    return [v1, v2, v3, v4]


class GenerateDelayRadarExcelTests(SimpleTestCase):
    def test_workbook_valid_with_expected_sheets(self):
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        self.assertTrue(xlsx.startswith(b'PK'))
        wb = load_workbook(BytesIO(xlsx))
        self.assertEqual(wb.sheetnames, _EXPECTED_SHEETS)

    def test_early_warning_register_row_count_matches_result(self):
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Early Warning Register']
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Severity')
        data_rows = [r for r in ws.iter_rows(min_row=header_idx + 1, values_only=True) if any(r)]
        self.assertEqual(len(data_rows), len(result['warnings']))

    def test_historical_trend_not_requested_section_says_so_explicitly(self):
        # Never silently blank — the sheet must say the trend was not
        # requested for THIS export, distinct from "unavailable".
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn', historical_trend=None)
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb['Historical Risk Trends'].iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('not requested' in str(v).lower() for v in values))

    def test_historical_trend_included_when_supplied(self):
        versions = _multi_version_fixture()
        result = build_early_warnings('proj1', versions, milestone_ids=['MS1'])
        trend = build_historical_risk_trend('proj1', versions, milestone_ids=['MS1'])
        self.assertTrue(trend['available'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn', historical_trend=trend)
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb['Historical Risk Trends'].iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('NOT automatically resolved' in str(v) for v in values))

    def test_missing_risk_register_status_written_as_not_acknowledged_not_blank(self):
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Early Warning Register']
        header = next(ws.iter_rows(max_row=1000, values_only=True), None)
        header_row_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Severity')
        header_row = next(ws.iter_rows(min_row=header_row_idx, max_row=header_row_idx, values_only=True))
        status_col = header_row.index('Risk Register Status')
        data_rows = [r for r in ws.iter_rows(min_row=header_row_idx + 1, values_only=True) if any(r)]
        self.assertTrue(data_rows)
        self.assertTrue(all(r[status_col] == 'Not acknowledged' for r in data_rows))

    def test_formula_injection_prefix_is_neutralized(self):
        versions = _multi_version_fixture()
        versions[-1]['activities'][1]['name'] = '=SUM(A1:A9)'
        result = build_early_warnings('proj1', versions, milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb['Early Warning Register'].iter_rows(values_only=True) for v in row if isinstance(v, str)]
        self.assertFalse(any(v == '=SUM(A1:A9)' for v in values))

    def test_activity_id_columns_are_text_formatted(self):
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Early Warning Register']
        header_row_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Severity')
        data_row_idx = header_row_idx + 1
        entity_id_cell = ws.cell(row=data_row_idx, column=4)
        self.assertEqual(entity_id_cell.number_format, '@')

    def test_executive_summary_reports_active_vs_historical_findings_separately(self):
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb['Executive Risk Summary'].iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('Total Early Warnings' in str(v) for v in values))
        self.assertTrue(any('Historical Findings' in str(v) for v in values))

    def test_observation_periods_are_surfaced_in_the_methodology_sheet(self):
        # Final checkpoint verification gap fix — observationPeriods
        # (same-day revision collapse documentation) was computed by the
        # engine but never written to the workbook; confirm it now is.
        result = build_early_warnings('proj1', _multi_version_fixture(), milestone_ids=['MS1'])
        self.assertTrue(result['observationPeriods'])
        xlsx = generate_delay_radar_excel(result, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb['Scoring Methodology'].iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('Observation Periods' in str(v) for v in values))
        self.assertTrue(any('Raw Version IDs' in str(v) for v in values))

    def test_unavailable_result_writes_reason_only(self):
        xlsx = generate_delay_radar_excel({'available': False, 'reason': 'No historical versions supplied.'}, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb.active.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('No historical versions supplied' in str(v) for v in values))
