"""Workflow state transitions."""

from __future__ import annotations

import itertools

import pytest

from tarih_video_factory.domain.enums import (
    ALLOWED_TRANSITIONS,
    WorkflowStatus,
    is_transition_allowed,
)
from tarih_video_factory.exceptions import StateTransitionError


def test_happy_path_is_allowed():
    path = [
        WorkflowStatus.CREATED,
        WorkflowStatus.INGESTED,
        WorkflowStatus.PLANNING,
        WorkflowStatus.PLAN_READY,
        WorkflowStatus.GENERATING,
        WorkflowStatus.QA_PENDING,
        WorkflowStatus.HUMAN_REVIEW,
        WorkflowStatus.APPROVED,
        WorkflowStatus.EXPORTED,
    ]
    for current, target in itertools.pairwise(path):
        assert is_transition_allowed(current, target), f"{current} -> {target}"


def test_created_cannot_jump_to_exported():
    assert not is_transition_allowed(WorkflowStatus.CREATED, WorkflowStatus.EXPORTED)


@pytest.mark.parametrize(
    "target",
    [
        WorkflowStatus.PLANNING,
        WorkflowStatus.GENERATING,
        WorkflowStatus.QA_PENDING,
        WorkflowStatus.HUMAN_REVIEW,
        WorkflowStatus.APPROVED,
    ],
)
def test_created_cannot_skip_ingestion(target: WorkflowStatus):
    assert not is_transition_allowed(WorkflowStatus.CREATED, target)


def test_every_status_can_reach_failed_except_terminal_ones():
    for status in WorkflowStatus:
        if status in {WorkflowStatus.FAILED, WorkflowStatus.EXPORTED}:
            continue
        assert is_transition_allowed(status, WorkflowStatus.FAILED), status


def test_failed_can_be_retried_from_a_meaningful_stage():
    assert is_transition_allowed(WorkflowStatus.FAILED, WorkflowStatus.PLANNING)
    assert is_transition_allowed(WorkflowStatus.FAILED, WorkflowStatus.GENERATING)


def test_exported_can_re_enter_the_loop():
    assert is_transition_allowed(WorkflowStatus.EXPORTED, WorkflowStatus.PLANNING)
    assert is_transition_allowed(WorkflowStatus.EXPORTED, WorkflowStatus.GENERATING)


def test_a_revised_script_can_be_ingested_after_export():
    """The creator edits the script and runs the whole thing again — a normal day."""
    assert is_transition_allowed(WorkflowStatus.EXPORTED, WorkflowStatus.INGESTED)
    assert is_transition_allowed(WorkflowStatus.APPROVED, WorkflowStatus.INGESTED)
    assert is_transition_allowed(WorkflowStatus.HUMAN_REVIEW, WorkflowStatus.INGESTED)


def test_re_ingesting_mid_stage_is_refused():
    """A stage in flight owns the project; swapping the script under it is not allowed."""
    assert not is_transition_allowed(WorkflowStatus.PLANNING, WorkflowStatus.INGESTED)
    assert not is_transition_allowed(WorkflowStatus.GENERATING, WorkflowStatus.INGESTED)


def test_transition_table_covers_every_status():
    assert set(ALLOWED_TRANSITIONS) == set(WorkflowStatus)


def test_service_rejects_an_illegal_transition(pipeline, turkish_script):
    context = pipeline.init_project("gecis")
    with pytest.raises(StateTransitionError, match="cannot move"):
        pipeline.projects.transition(context, WorkflowStatus.EXPORTED)


def test_service_records_failure_state(pipeline):
    context = pipeline.init_project("hata")
    updated = pipeline.projects.record_failure(context, code="TVF_TEST", message="bir sorun")

    assert updated.project.status is WorkflowStatus.FAILED
    assert updated.project.last_error_code == "TVF_TEST"
    assert updated.project.last_error_message == "bir sorun"

    reopened = pipeline.projects.open("hata")
    assert reopened.project.status is WorkflowStatus.FAILED
    assert reopened.project.last_error_code == "TVF_TEST"
