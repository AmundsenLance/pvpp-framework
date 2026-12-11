"""Environment or simulator plug-in (Runtime spec §4 steps 5–6; Active Policy State §10).

EnvReal comes from the environment, counterparties and institutions; the runtime never infers it from the selection.

Protocol (duck-typed):

    realize(t, attempts, state) -> {"realized": [event], "projected_only": [event], "unknown": [event]}

An event is {"event": name, "delta": {state_key: change}, optional "source": "OWN" | "OTHER" | "TESTIMONY",
optional "rows": [typed effect rows, Symbol Table §5A]}. Only "realized" events enter the bundle."""
import copy


class FixtureEnvironment:
    def __init__(self, scenario):
        self.cycles = scenario["cycles"]
        self.i = None

    def begin(self, index):
        self.i = index

    def realize(self, t, attempts, state):
        env = copy.deepcopy(self.cycles[self.i].get("environment", {}))
        return {"realized": env.get("realized", []), "projected_only": env.get("projected_only", []),
                "unknown": env.get("unknown", [])}
