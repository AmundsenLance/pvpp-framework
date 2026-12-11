"""PV-PP framework, Version 2.3 — Phase 3 reference implementation (a conformance model, not a product or oracle).
Implements the 2.3 draft specifications as literally as possible; the frozen test register (SHA-256
5fa123397759331d…) was fixed before any of this code existed."""
FROZEN_REGISTER_SHA256 = "5fa123397759331d57c7b376634489ecbcdda4deef419180a934463a968e1b21"

from . import input_policy  # noqa: F401  (registers OWNER_OPTIONAL)
