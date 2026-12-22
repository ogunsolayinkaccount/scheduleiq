"""
AI Project Controls Copilot — question routing (ScheduleIQ 2.0 Phase 5A).

Deterministic, keyword-based intent classification — never an LLM call
just to figure out routing (that would mean the AI decides what evidence
it gets to see, inverting "ScheduleIQ calculates, AI interprets"). An
unmatched question gets the GENERAL intent, which pulls a small, broad
evidence set rather than guessing a narrower one.
"""
from __future__ import annotations

import re
from typing import List, Optional

INTENT_EXECUTIVE_SUMMARY = 'executive_summary'
INTENT_SCHEDULE_QUALITY = 'schedule_quality'
INTENT_PRIORITY_RISKS = 'priority_risks'
INTENT_MILESTONE_MOVEMENT = 'milestone_movement'
INTENT_CRITICALITY_FLOAT = 'criticality_float_erosion'
INTENT_UPDATE_COMPARISON = 'update_comparison'
INTENT_PROCUREMENT_RISK = 'procurement_risk'
INTENT_COMMITMENT_RELIABILITY = 'commitment_reliability'
INTENT_LOOKAHEAD = 'lookahead'
INTENT_RECOVERY_COMPARISON = 'recovery_comparison'
INTENT_RISK_REGISTER_STATUS = 'risk_register_status'
INTENT_FIELD_MANPOWER = 'field_manpower'
INTENT_COST_EVM = 'cost_evm'
INTENT_WEEKLY_BRIEFING = 'weekly_briefing'
INTENT_WEEKLY_SCHEDULE_NARRATIVE = 'weekly_schedule_narrative'
INTENT_GENERAL = 'general'

ALL_INTENTS = [
    INTENT_EXECUTIVE_SUMMARY, INTENT_SCHEDULE_QUALITY, INTENT_PRIORITY_RISKS, INTENT_MILESTONE_MOVEMENT,
    INTENT_CRITICALITY_FLOAT, INTENT_UPDATE_COMPARISON, INTENT_PROCUREMENT_RISK, INTENT_COMMITMENT_RELIABILITY,
    INTENT_LOOKAHEAD, INTENT_RECOVERY_COMPARISON, INTENT_RISK_REGISTER_STATUS, INTENT_FIELD_MANPOWER, INTENT_COST_EVM,
    INTENT_WEEKLY_BRIEFING, INTENT_WEEKLY_SCHEDULE_NARRATIVE, INTENT_GENERAL,
]

# Ordered (first match wins) — a question may contain multiple keyword
# groups; order reflects which intent's evidence is more specific/useful
# when both match (e.g. "weekly briefing on priority risks" -> briefing,
# since a briefing already bundles priority risks).
_INTENT_KEYWORDS = [
    (INTENT_WEEKLY_SCHEDULE_NARRATIVE, ('schedule narrative', 'weekly schedule submission', 'scheduler narrative')),
    (INTENT_WEEKLY_BRIEFING, ('weekly briefing', 'weekly report', 'weekly update', 'briefing', 'executive briefing')),
    (INTENT_SCHEDULE_QUALITY, ('quality gate', 'schedule quality', 'dcma', 'logic check', 'open ends', 'circular logic')),
    (INTENT_COST_EVM, ('earned value', 'evm', 'cpi', 'spi', 'eac', 'cost variance', 'schedule variance', 'over budget', 'budget')),
    (INTENT_FIELD_MANPOWER, ('manpower', 'headcount', 'field crew', 'labor forecast', 'workforce')),
    (INTENT_RISK_REGISTER_STATUS, ('risk register', 'mitigation action', 'risk owner', 'acknowledged risk')),
    (INTENT_PROCUREMENT_RISK, ('procurement', 'submittal', 'fabrication', 'delivery', 'shop drawing', 'material release')),
    (INTENT_MILESTONE_MOVEMENT, ('milestone', 'turnover', 'substantial completion', 'contractual completion')),
    (INTENT_CRITICALITY_FLOAT, ('critical path', 'near-critical', 'near critical', 'float', 'longest path', 'criticality', 'driving')),
    (INTENT_COMMITMENT_RELIABILITY, ('reliability', 'commitment', 'ppc', 'hit rate', 'forecast accuracy')),
    (INTENT_RECOVERY_COMPARISON, ('recovery scenario', 'recovery simulator', 'what-if', 'what if', 'acceleration')),
    (INTENT_LOOKAHEAD, ('lookahead', 'look-ahead', 'look ahead', 'upcoming work', 'next four weeks', 'next 4 weeks')),
    (INTENT_UPDATE_COMPARISON, ('since the last update', 'compare', 'comparison', 'what changed', 'version to version')),
    (INTENT_PRIORITY_RISKS, ('priority', 'prioritize', 'risk', 'threat', 'warning', 'exposure', 'delay radar')),
    (INTENT_EXECUTIVE_SUMMARY, ('summary', 'overview', 'status', 'how is the project', 'executive')),
]


def classify_intent(question: str) -> str:
    q = (question or '').lower()
    for intent, keywords in _INTENT_KEYWORDS:
        if any(kw in q for kw in keywords):
            return intent
    return INTENT_GENERAL


# Phase 5D item 9 — literal detection of a FEW specific scope-narrowing
# phrasings (a geographic/area reference, or a value-based "only"/"just"
# filter) that the Copilot does NOT apply to evidence. This is deliberately
# NOT a general natural-language filter engine — it exists only so a
# request like "Which activities are in Area C?" or "Show only negative-
# float activities" gets an explicit "this filter was not applied"
# disclosure, rather than the unfiltered evidence being returned silently
# as though it had already been narrowed to match.
_AREA_SCOPE_PATTERN = re.compile(r'\b(area|zone|building|wing|block|phase)\s+[a-z0-9]+\b', re.IGNORECASE)
_NARROWING_WORD_PATTERN = re.compile(r'\b(only|just)\b', re.IGNORECASE)
_VALUE_FILTER_TERMS = [
    (re.compile(r'\bnegative[\s-]float\b', re.IGNORECASE), 'a negative-float-only value filter'),
    (re.compile(r'\bprocurement\b', re.IGNORECASE), 'a procurement-only value filter'),
    (re.compile(r'\bcritical\b', re.IGNORECASE), 'a critical-activities-only value filter'),
]


def detect_unsupported_scope_filters(question: str) -> List[str]:
    """Returns human-readable descriptions of any unsupported scope-
    narrowing phrasing detected in `question` — empty when none found.
    Evidence narrowing today is ONLY by entity id carried over from a
    conversation follow-up (see project_ai_copilot's own
    previous_entity_ids handling); geographic/area and bare value-
    threshold filters are not applied at all."""
    q = question or ''
    found: List[str] = []
    area_match = _AREA_SCOPE_PATTERN.search(q)
    if area_match:
        found.append(f'a geographic/area scope ("{area_match.group(0).strip()}")')
    if _NARROWING_WORD_PATTERN.search(q):
        for pattern, label in _VALUE_FILTER_TERMS:
            if pattern.search(q):
                found.append(label)
    return found


# Which bounded evidence MODULES an intent pulls — never "every module
# for every question" (the directive's own explicit requirement). A
# module name here must have a matching builder in copilot_evidence.py
# or be handled by the view's own pre-existing build_ai_context() call
# (recovery_scenarios, risk register, etc. — already selected there).
_INTENT_MODULES = {
    INTENT_EXECUTIVE_SUMMARY: ['delay_radar', 'quality_gate'],
    INTENT_SCHEDULE_QUALITY: ['quality_gate'],
    INTENT_PRIORITY_RISKS: ['delay_radar'],
    INTENT_MILESTONE_MOVEMENT: ['time_machine', 'delay_radar'],
    INTENT_CRITICALITY_FLOAT: ['delay_radar', 'time_machine', 'critical_path'],
    INTENT_UPDATE_COMPARISON: ['time_machine'],
    INTENT_PROCUREMENT_RISK: ['delay_radar'],
    INTENT_COMMITMENT_RELIABILITY: ['time_machine'],
    INTENT_LOOKAHEAD: ['lookahead'],
    INTENT_RECOVERY_COMPARISON: ['recovery_simulator'],
    INTENT_RISK_REGISTER_STATUS: ['risk_register'],
    INTENT_FIELD_MANPOWER: ['field_manpower'],
    INTENT_COST_EVM: ['cost_evm'],
    INTENT_WEEKLY_BRIEFING: [
        'delay_radar', 'quality_gate', 'time_machine', 'critical_path', 'lookahead',
        'field_manpower', 'cost_evm', 'recovery_simulator', 'risk_register',
    ],
    INTENT_WEEKLY_SCHEDULE_NARRATIVE: [
        'delay_radar', 'time_machine', 'critical_path', 'lookahead', 'risk_register',
    ],
    INTENT_GENERAL: ['delay_radar', 'quality_gate'],
}


def intent_to_modules(intent: str) -> List[str]:
    return _INTENT_MODULES.get(intent, _INTENT_MODULES[INTENT_GENERAL])


INTENT_LABELS = {
    INTENT_EXECUTIVE_SUMMARY: 'Executive Project Summary',
    INTENT_SCHEDULE_QUALITY: 'Schedule Quality Assessment',
    INTENT_PRIORITY_RISKS: 'Current Priority Risks',
    INTENT_MILESTONE_MOVEMENT: 'Milestone Forecast Movement',
    INTENT_CRITICALITY_FLOAT: 'Criticality and Float Erosion',
    INTENT_UPDATE_COMPARISON: 'Schedule Update Comparison',
    INTENT_PROCUREMENT_RISK: 'Procurement Risk',
    INTENT_COMMITMENT_RELIABILITY: 'Schedule Commitment Reliability',
    INTENT_LOOKAHEAD: 'Upcoming Work and Lookahead',
    INTENT_RECOVERY_COMPARISON: 'Recovery Scenario Comparison',
    INTENT_RISK_REGISTER_STATUS: 'Risk Register Status',
    INTENT_FIELD_MANPOWER: 'Field and Manpower',
    INTENT_COST_EVM: 'Cost and Earned Value',
    INTENT_WEEKLY_BRIEFING: 'Weekly Project Controls Briefing',
    INTENT_WEEKLY_SCHEDULE_NARRATIVE: 'Weekly Schedule Narrative',
    INTENT_GENERAL: 'General Project Question',
}
