from django.test import TestCase

from scheduler.schedule_logic_intelligence import (
    compare_relationships, compare_calendar_assignments, compare_calendar_definitions, compare_wbs,
)


def _act(code, **extra):
    d = {
        'id': code, 'code': code, 'name': f'Activity {code}',
        'wbs': 'General', 'wbsId': 'W1', 'wbsCode': 'ROOT.GEN', 'wbsPath': 'Root > General', 'wbsLevel': 2,
        'wbsIdPath': ['WROOT', 'W1'],
        'calendarName': 'Standard 5 Day Workweek', 'calendarId': 'C1',
        'predecessors': [], 'successors': [],
    }
    d.update(extra)
    return d


class RelationshipComparisonTests(TestCase):
    def test_added_relationship_detected_when_both_endpoints_present_both_sides(self):
        prev = [_act('A1'), _act('A2')]
        curr = [_act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]), _act('A2')]
        result = compare_relationships(prev, curr)
        self.assertEqual(len(result['added']), 1)
        self.assertEqual(result['added'][0], {'predecessorId': 'A1', 'successorId': 'A2', 'relationshipType': 'FS', 'lagDays': 0.0})
        self.assertEqual(result['removed'], [])

    def test_removed_relationship_detected(self):
        prev = [_act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]), _act('A2')]
        curr = [_act('A1'), _act('A2')]
        result = compare_relationships(prev, curr)
        self.assertEqual(len(result['removed']), 1)
        self.assertEqual(result['added'], [])

    def test_relationship_type_change_detected(self):
        prev = [_act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]), _act('A2')]
        curr = [_act('A1', successors=[{'actId': 'A2', 'relType': 'SS', 'lagDays': 0}]), _act('A2')]
        result = compare_relationships(prev, curr)
        self.assertEqual(len(result['typeChanged']), 1)
        self.assertEqual(result['typeChanged'][0]['previousType'], 'FS')
        self.assertEqual(result['typeChanged'][0]['currentType'], 'SS')
        self.assertEqual(result['lagChanged'], [])

    def test_lag_change_detected_without_a_type_change(self):
        prev = [_act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 2}]), _act('A2')]
        curr = [_act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 5}]), _act('A2')]
        result = compare_relationships(prev, curr)
        self.assertEqual(len(result['lagChanged']), 1)
        self.assertEqual(result['lagChanged'][0]['previousLagDays'], 2.0)
        self.assertEqual(result['lagChanged'][0]['currentLagDays'], 5.0)
        self.assertEqual(result['typeChanged'], [])

    def test_relationship_resolved_through_this_versions_own_id_to_code_map_not_raw_ids_across_versions(self):
        # Same two activities, but their raw internal `id` differs between
        # versions (a fresh re-import re-numbered task_id) while the
        # Activity Code stays the same — the relationship must still
        # resolve correctly in each version and show NO change.
        prev = [
            {'id': 'raw100', 'code': 'A1', 'wbsCode': '', 'successors': [{'actId': 'raw200', 'relType': 'FS', 'lagDays': 0}]},
            {'id': 'raw200', 'code': 'A2', 'wbsCode': ''},
        ]
        curr = [
            {'id': 'raw555', 'code': 'A1', 'wbsCode': '', 'successors': [{'actId': 'raw777', 'relType': 'FS', 'lagDays': 0}]},
            {'id': 'raw777', 'code': 'A2', 'wbsCode': ''},
        ]
        result = compare_relationships(prev, curr)
        self.assertEqual(result['added'], [])
        self.assertEqual(result['removed'], [])
        self.assertEqual(result['typeChanged'], [])
        self.assertEqual(result['lagChanged'], [])

    def test_endpoint_not_present_in_both_versions_is_unmatched_not_added_or_removed(self):
        # A3 is brand new in `curr` — a relationship FROM a brand-new
        # activity must never be reported as a plain "added relationship",
        # since the relationship's presence is just a consequence of the
        # activity itself being new.
        prev = [_act('A1'), _act('A2')]
        curr = [_act('A1'), _act('A2'), _act('A3', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])]
        result = compare_relationships(prev, curr)
        self.assertEqual(result['added'], [])
        self.assertEqual(len(result['unmatchedReferences']), 1)
        self.assertEqual(result['unmatchedReferences'][0]['side'], 'CURRENT_ONLY')

    def test_dangling_relationship_reported_when_actId_does_not_resolve_within_its_own_version(self):
        curr = [_act('A1', successors=[{'actId': 'ghost-task-id', 'relType': 'FS', 'lagDays': 0}])]
        result = compare_relationships([], curr)
        self.assertEqual(len(result['danglingRelationships']), 1)
        self.assertEqual(result['danglingRelationships'][0]['activityId'], 'A1')
        self.assertEqual(result['danglingRelationships'][0]['unresolvedActId'], 'ghost-task-id')

    def test_supports_all_four_relationship_types(self):
        result = compare_relationships([], [])
        self.assertEqual(set(result['supportedRelationshipTypes']), {'FS', 'SS', 'FF', 'SF'})


class DuplicateActivityCodeTests(TestCase):
    """Confirmed against a REAL Project Barn version that genuinely
    contains duplicate Activity Codes (two different raw ids sharing one
    code — see ScheduleUpload.duplicate_activity_ids). None of the three
    comparisons may crash or misattribute one activity's data to a
    DIFFERENT, unrelated activity; dict-keyed per-activity lookups
    (calendar assignment, WBS activities-moved) deterministically keep
    the LAST-iterated duplicate and silently shadow the other — a known,
    documented limitation, not a corrupting one, since relationship
    comparison never relies on code uniqueness (it resolves every
    relationship through its own raw task_id first) and the shadowed
    activity's own code never leaks into a different activity's result."""

    def test_duplicate_codes_never_crash_any_comparison(self):
        dup_a = _act('DUP1', id='raw1', wbsCode='ROOT.AREA1', wbsPath='Root > Area1', calendarName='5 Day')
        dup_b = _act('DUP1', id='raw2', wbsCode='ROOT.AREA2', wbsPath='Root > Area2', calendarName='6 Day')
        prev = [dup_a, dup_b]
        curr = [_act('DUP1', id='raw3', wbsCode='ROOT.AREA3', wbsPath='Root > Area3', calendarName='7 Day')]
        rel_result = compare_relationships(prev, curr)
        cal_result = compare_calendar_assignments(prev, curr)
        wbs_result = compare_wbs(prev, curr)
        self.assertIsInstance(rel_result, dict)
        self.assertIsInstance(cal_result, dict)
        self.assertIsInstance(wbs_result, dict)

    def test_duplicate_code_shadowing_is_deterministic_last_wins_never_random(self):
        dup_a = _act('DUP1', id='raw1', calendarName='5 Day')
        dup_b = _act('DUP1', id='raw2', calendarName='6 Day')
        curr = [_act('DUP1', id='raw3', calendarName='7 Day')]
        result1 = compare_calendar_assignments([dup_a, dup_b], curr)
        result2 = compare_calendar_assignments([dup_a, dup_b], curr)
        self.assertEqual(result1, result2)
        # The LAST entry for the duplicated code (dup_b, "6 Day") is the
        # one visible to this lookup — never dup_a, and never arbitrary.
        self.assertEqual(result1['assignmentChanges'][0]['previousCalendar'], '6 Day')


class CalendarAssignmentTests(TestCase):
    def test_assignment_change_detected_via_calendarName_only_for_common_activities(self):
        prev = [_act('A1', calendarName='5 Day'), _act('A2', calendarName='7 Day')]
        curr = [_act('A1', calendarName='6 Day'), _act('A2', calendarName='7 Day'), _act('A3', calendarName='5 Day')]
        result = compare_calendar_assignments(prev, curr)
        self.assertEqual(result['changedCount'], 1)
        self.assertEqual(result['assignmentChanges'][0], {'activityId': 'A1', 'previousCalendar': '5 Day', 'currentCalendar': '6 Day'})

    def test_no_changes_when_calendar_names_identical(self):
        prev = [_act('A1', calendarName='5 Day')]
        curr = [_act('A1', calendarName='5 Day')]
        result = compare_calendar_assignments(prev, curr)
        self.assertEqual(result['changedCount'], 0)


def _cal(name, **extra):
    d = {'name': name, 'calendar_type': 'CA_Base', 'is_default': False,
         'hours_per_day': 8.0, 'hours_per_week': 40.0, 'hours_per_month': None, 'hours_per_year': None,
         'has_detailed_definition': False, 'standard_workweek': {}, 'exceptions': []}
    d.update(extra)
    return d


class CalendarDefinitionTests(TestCase):
    def test_matched_by_name_never_by_raw_calendar_id(self):
        prev = [_cal('Standard 5 Day Workweek')]
        curr = [_cal('Standard 5 Day Workweek')]  # different calendar_id in the DB row, irrelevant here — dicts carry no id field at all
        result = compare_calendar_definitions(prev, curr)
        self.assertEqual(result['added'], [])
        self.assertEqual(result['removed'], [])
        self.assertEqual(result['changed'], [])

    def test_added_and_removed_calendars(self):
        prev = [_cal('5 Day')]
        curr = [_cal('6 Day')]
        result = compare_calendar_definitions(prev, curr)
        self.assertEqual([a['name'] for a in result['added']], ['6 Day'])
        self.assertEqual([r['name'] for r in result['removed']], ['5 Day'])

    def test_hours_per_day_change_detected_even_without_detailed_definition(self):
        prev = [_cal('5 Day', hours_per_day=8.0)]
        curr = [_cal('5 Day', hours_per_day=10.0)]
        result = compare_calendar_definitions(prev, curr)
        self.assertEqual(len(result['changed']), 1)
        self.assertEqual(result['changed'][0]['fieldChanges']['hours_per_day'], {'previous': 8.0, 'current': 10.0})
        self.assertEqual(result['changed'][0]['workweekComparisonStatus'], 'UNAVAILABLE')

    def test_workweek_comparison_unavailable_unless_both_sides_have_detailed_definition(self):
        prev = [_cal('5 Day', has_detailed_definition=True, standard_workweek={'Mon': True})]
        curr = [_cal('5 Day', has_detailed_definition=False, standard_workweek={})]
        result = compare_calendar_definitions(prev, curr)
        # No field_changes and workweek unavailable on one side -> not reported as changed at all
        self.assertEqual(result['changed'], [])

    def test_workweek_and_exceptions_compared_when_both_sides_detailed(self):
        prev = [_cal('5 Day', has_detailed_definition=True, standard_workweek={'Mon': True}, exceptions=[{'date': '2026-01-01'}])]
        curr = [_cal('5 Day', has_detailed_definition=True, standard_workweek={'Mon': False}, exceptions=[{'date': '2026-01-01'}, {'date': '2026-07-04'}])]
        result = compare_calendar_definitions(prev, curr)
        self.assertEqual(len(result['changed']), 1)
        row = result['changed'][0]
        self.assertEqual(row['workweekComparisonStatus'], 'COMPARED')
        self.assertTrue(row['workweekChanged'])
        self.assertEqual(row['exceptionsComparisonStatus'], 'COMPARED')
        self.assertEqual(row['exceptionsDelta'], {'added': 1, 'removed': 0})


class WbsComparisonTests(TestCase):
    def test_per_import_root_segment_never_causes_a_false_moved_or_added_removed(self):
        # Real Project Barn finding: a P6 export's WBS root node is named
        # after THAT export's own filename/version label (here even
        # containing a literal trailing period, which would corrupt a
        # naive dot-split) — every activity's full path differs between
        # any two versions purely because of the root segment, even when
        # the real sub-structure (everything below the root) is
        # identical. The comparable identity must strip that root segment
        # using the " > "-delimited wbsPath, never a dot-split of wbsCode.
        prev = [_act('A1', wbsCode='Barn 26-Aug-26- BLDG 2 COMP 1.2.1.1.25', wbsPath='Barn 26-Aug-26- BLDG 2 COMP 1 > B > C > 25', wbsIdPath=['R1', 'W2', 'W1', 'WLEAF'])]
        curr = [_act('A1', wbsCode='Barn 25-Sep-26- BLDG 2 COMP 1..2.1.1.25', wbsPath='Barn 25-Sep-26- BLDG 2 COMP 1. > B > C > 25', wbsIdPath=['R2', 'W2', 'W1', 'WLEAF'])]
        result = compare_wbs(prev, curr)
        self.assertEqual(result['added'], [])
        self.assertEqual(result['removed'], [])
        self.assertEqual(result['activitiesMoved'], [])

    def test_added_and_removed_wbs_nodes(self):
        prev = [_act('A1', wbsCode='ROOT.GEN', wbs='General', wbsPath='Root > General', wbsIdPath=['WROOT', 'WGEN'])]
        curr = [_act('A1', wbsCode='ROOT.MECH', wbs='Mechanical', wbsPath='Root > Mechanical', wbsIdPath=['WROOT', 'WMECH'])]
        result = compare_wbs(prev, curr)
        self.assertEqual([a['wbsCode'] for a in result['added']], ['ROOT.MECH'])
        self.assertEqual([r['wbsCode'] for r in result['removed']], ['ROOT.GEN'])

    def test_candidate_rename_detected_via_shared_raw_wbs_id_leaf(self):
        prev = [_act('A1', wbsCode='ROOT.FOUNDATIONS', wbsPath='Root > Foundations', wbs='Foundations', wbsIdPath=['WROOT', 'W77'])]
        curr = [_act('A1', wbsCode='ROOT.FOOTINGS', wbsPath='Root > Footings', wbs='Footings', wbsIdPath=['WROOT', 'W77'])]
        result = compare_wbs(prev, curr)
        self.assertEqual(result['added'], [])
        self.assertEqual(result['removed'], [])
        self.assertEqual(len(result['candidateRenames']), 1)
        # Candidate-rename codes are the root-stripped comparable path
        # (the "Root" segment is the per-import artifact — see module docstring).
        self.assertEqual(result['candidateRenames'][0], {'previousCode': 'Foundations', 'currentCode': 'Footings', 'sharedWbsId': 'W77'})

    def test_similarly_named_wbs_under_different_parents_never_treated_as_the_same_node(self):
        # A realistic P6 WBS tree has exactly ONE shared root per project
        # (stripped from the comparable identity — see module docstring);
        # Area A/Area B are the genuinely-differentiating level-2 nodes.
        prev = [_act('A1', wbsCode='ROOT.AREA-A.FOUNDATIONS', wbsPath='Root > Area A > Foundations', wbs='Foundations', wbsIdPath=['WR', 'WA', 'WAF'])]
        curr = [_act('A2', wbsCode='ROOT.AREA-B.FOUNDATIONS', wbsPath='Root > Area B > Foundations', wbs='Foundations', wbsIdPath=['WR', 'WB', 'WBF'])]
        result = compare_wbs(prev, curr)
        self.assertEqual(len(result['added']), 1)
        self.assertEqual(len(result['removed']), 1)
        self.assertEqual(result['candidateRenames'], [])

    def test_parent_hierarchy_change_detected_via_raw_leaf_and_parent_ids(self):
        # Same leaf wbsId ("WL") moves from parent "W1" to parent "W2" —
        # a true reparent, detected independent of code/name text (which
        # also changes here since the path embeds the ancestor chain).
        prev = [_act('A1', wbsCode='ROOT.AREA1.LEAF', wbsPath='Root > Area1 > Leaf', wbsIdPath=['WR', 'W1', 'WL'])]
        curr = [_act('A1', wbsCode='ROOT.AREA2.LEAF', wbsPath='Root > Area2 > Leaf', wbsIdPath=['WR', 'W2', 'WL'])]
        result = compare_wbs(prev, curr)
        self.assertEqual(len(result['parentHierarchyChanged']), 1)
        row = result['parentHierarchyChanged'][0]
        self.assertEqual(row['wbsId'], 'WL')
        self.assertEqual(row['previousParentWbsId'], 'W1')
        self.assertEqual(row['currentParentWbsId'], 'W2')

    def test_ancestor_rename_alone_never_falsely_reported_as_reparent(self):
        # The parent's NAME changes but its own raw id stays "W1" — the
        # leaf's immediate parent id is therefore unchanged, so this must
        # NOT be reported as a parent-hierarchy change for the leaf.
        prev = [_act('A1', wbsCode='ROOT.AREA-ONE.LEAF', wbsPath='Root > Area-One > Leaf', wbsIdPath=['WR', 'W1', 'WL'])]
        curr = [_act('A1', wbsCode='ROOT.AREA-1.LEAF', wbsPath='Root > Area-1 > Leaf', wbsIdPath=['WR', 'W1', 'WL'])]
        result = compare_wbs(prev, curr)
        self.assertEqual(result['parentHierarchyChanged'], [])
        # The leaf's own full comparable path changed (because an
        # ancestor's name changed) while its own raw id ("WL") is
        # unchanged -> candidate rename.
        self.assertEqual(len(result['candidateRenames']), 1)

    def test_activities_moved_between_wbs_elements(self):
        prev = [_act('A1', wbsCode='ROOT.AREA1', wbsPath='Root > Area1')]
        curr = [_act('A1', wbsCode='ROOT.AREA2', wbsPath='Root > Area2')]
        result = compare_wbs(prev, curr)
        self.assertEqual(len(result['activitiesMoved']), 1)
        # previousWbsCode/currentWbsCode are display-only (the short-code
        # path) — matching itself uses the robust wbsPath-based key.
        self.assertEqual(result['activitiesMoved'][0], {'activityId': 'A1', 'previousWbsCode': 'ROOT.AREA1', 'currentWbsCode': 'ROOT.AREA2'})

    def test_zero_activity_wbs_nodes_are_invisible_by_construction_and_documented(self):
        result = compare_wbs([], [])
        self.assertIn('not visible', result['coverageNote'])
