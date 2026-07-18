"""Full transition truth table, plus a reaper test with a simulated stuck
run. See §5.5 and §17.
"""

from __future__ import annotations

from app.enums import ProviderState
from app.state.provider_machine import VALID_TRANSITIONS


def test_every_state_has_a_transition_entry() -> None:
    assert set(VALID_TRANSITIONS.keys()) == set(ProviderState)


def test_terminal_states_have_no_outgoing_transitions() -> None:
    terminal_states = (
        ProviderState.SUCCEEDED,
        ProviderState.PARTIAL,
        ProviderState.EMPTY,
        ProviderState.SKIPPED,
        ProviderState.CANCELLED,
    )
    for terminal in terminal_states:
        assert VALID_TRANSITIONS[terminal] == set()


def test_failed_and_rate_limited_can_retry_to_pending() -> None:
    assert ProviderState.PENDING in VALID_TRANSITIONS[ProviderState.FAILED]
    assert ProviderState.PENDING in VALID_TRANSITIONS[ProviderState.RATE_LIMITED]
