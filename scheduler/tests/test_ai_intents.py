from django.test import SimpleTestCase

from scheduler.ai_intents import (
    ALL_INTENTS, INTENT_CRITICALITY_FLOAT, INTENT_GENERAL, INTENT_MILESTONE_MOVEMENT,
    INTENT_PRIORITY_RISKS, INTENT_PROCUREMENT_RISK, INTENT_SCHEDULE_QUALITY, INTENT_WEEKLY_BRIEFING,
    classify_intent, detect_unsupported_scope_filters, intent_to_modules,
)


class ClassifyIntentTests(SimpleTestCase):
    def test_weekly_briefing(self):
        self.assertEqual(classify_intent('Can you give me the weekly briefing?'), INTENT_WEEKLY_BRIEFING)

    def test_schedule_quality(self):
        self.assertEqual(classify_intent('How is our schedule quality gate looking?'), INTENT_SCHEDULE_QUALITY)

    def test_priority_risks(self):
        self.assertEqual(classify_intent('What should management prioritize this week?'), INTENT_PRIORITY_RISKS)

    def test_milestone_movement(self):
        self.assertEqual(classify_intent('Which milestones have deteriorated?'), INTENT_MILESTONE_MOVEMENT)

    def test_procurement(self):
        self.assertEqual(classify_intent('Which electrical submittals are at risk?'), INTENT_PROCUREMENT_RISK)

    def test_criticality_float(self):
        self.assertEqual(classify_intent('What is driving the critical path?'), INTENT_CRITICALITY_FLOAT)

    def test_near_critical_phrasing_also_routes_to_criticality_float(self):
        self.assertEqual(classify_intent('Which activities are near-critical?'), INTENT_CRITICALITY_FLOAT)

    def test_unmatched_question_falls_back_to_general_never_a_wrong_guess(self):
        self.assertEqual(classify_intent('asdkjaslkdj random text xyz'), INTENT_GENERAL)

    def test_empty_question_falls_back_to_general(self):
        self.assertEqual(classify_intent(''), INTENT_GENERAL)
        self.assertEqual(classify_intent(None), INTENT_GENERAL)

    def test_weekly_briefing_wins_over_priority_risks_when_both_present(self):
        # "weekly briefing on priority risks" should not be classified as
        # a narrower priority-risk-only question -- a briefing already
        # bundles that evidence.
        self.assertEqual(classify_intent('Give me a weekly briefing on priority risks'), INTENT_WEEKLY_BRIEFING)


class IntentToModulesTests(SimpleTestCase):
    def test_every_intent_has_a_module_list_never_crashes(self):
        for intent in ALL_INTENTS:
            modules = intent_to_modules(intent)
            self.assertIsInstance(modules, list)

    def test_general_intent_pulls_a_broad_default_set(self):
        self.assertTrue(intent_to_modules(INTENT_GENERAL))

    def test_not_every_intent_pulls_every_module(self):
        # The directive's own explicit requirement -- confirm at least
        # one intent deliberately excludes a module.
        self.assertNotIn('quality_gate', intent_to_modules(INTENT_PRIORITY_RISKS))


class DetectUnsupportedScopeFiltersTests(SimpleTestCase):
    def test_area_reference_is_detected(self):
        found = detect_unsupported_scope_filters('Which activities are in Area C?')
        self.assertTrue(any('Area C' in f for f in found))

    def test_zone_and_building_references_are_also_detected(self):
        self.assertTrue(detect_unsupported_scope_filters('Show me Zone 2 activities'))
        self.assertTrue(detect_unsupported_scope_filters('What is happening in Building 3?'))

    def test_negative_float_only_is_detected(self):
        found = detect_unsupported_scope_filters('Show only negative-float activities.')
        self.assertTrue(any('negative-float-only' in f for f in found))

    def test_procurement_only_is_detected(self):
        found = detect_unsupported_scope_filters('Show only procurement activities.')
        self.assertTrue(any('procurement-only' in f for f in found))

    def test_bare_negative_float_mention_without_narrowing_word_is_not_flagged(self):
        # "only"/"just" is the signal that a FILTER is being requested --
        # merely mentioning float erosion is an ordinary, fully-supported
        # question (INTENT_CRITICALITY_FLOAT), not a narrowing request.
        self.assertEqual(detect_unsupported_scope_filters('How much float have they lost?'), [])

    def test_ordinary_question_has_no_findings(self):
        self.assertEqual(detect_unsupported_scope_filters('What are the biggest risks?'), [])

    def test_empty_question_has_no_findings(self):
        self.assertEqual(detect_unsupported_scope_filters(''), [])
