"""Owner batch 3 readings in the model (Master Architecture §§8–9 draft 9; ε §8 draft 3)."""
from pvpp_runtime.core.cycle import all_unresolved_sequence, no_selection_step

POL = {"id": "P0", "preconditions": {}, "hold_exit": {"type": "STATES", "states": [{"id": "pause", "kind": "HOLD",
       "entry_conditions_hold": True, "phase": None}], "binding": {"LIMIT_EXPIRED": "pause"}}, "can_cease": True,
       "adaptation_rules": [], "declared_milestones": [], "staged": False}

def test_missing_limit_stops_at_once_even_at_elapsed_zero():               # B3-01
    out = no_selection_step({"outcome": "NO_SELECTION_INVALID_INPUT", "elapsed": 0, "state": {}, "bundle": {},
                             "staleness_limit": None, "active_policies": [{"policy": POL, "continuation_sufficient": True}]})
    assert out["active"]["P0"]["cause"] == "LIMIT_EXPIRED" and "MISSING_STALENESS_LIMIT" in out["trace"]

def test_declared_limit_continues_at_exactly_the_limit():                  # C-2
    out = no_selection_step({"outcome": "NO_SELECTION_INVALID_INPUT", "elapsed": 5, "state": {}, "bundle": {},
                             "staleness_limit": 5, "active_policies": [{"policy": POL, "continuation_sufficient": True}]})
    assert out["active"]["P0"]["action"] == "CONTINUE"

def test_later_cycle_brings_deadline_forward_never_back():                 # B3-02
    base = {"staleness_limit": 10, "h_G_ub": 8, "active_policy": POL, "continuation_sufficient": True}
    fwd = all_unresolved_sequence({**base, "cycles": [{"t": 2, "outcome": "X", "h_G_ub": 3}, {"t": 6, "outcome": "X"}]})
    assert fwd["checks"][1]["cause"] == "LIMIT_EXPIRED"                    # 2 + 3 = 5 < 8: deadline moved forward
    back = all_unresolved_sequence({**base, "cycles": [{"t": 2, "outcome": "X", "h_G_ub": 20}, {"t": 9, "outcome": "X"}]})
    assert back["checks"][1]["cause"] == "LIMIT_EXPIRED"                   # a longer horizon never extends 8
