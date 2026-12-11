"""Productive Value–Productive Power (PV-PP) framework runtime, line V2.3 (build 250): the single-unit engine, MODEL and GOVERNED profiles.

Public API: Runtime (pvpp_runtime.api). Plug-ins: a domain adapter (pvpp_runtime.adapter) and an environment
(pvpp_runtime.environment). The decision engine is pvpp_runtime.core, the Phase 3 reference model of Framework 2.3."""
__version__ = "2.3.259"

from .api import Runtime  # noqa: E402

from .scaling import evaluate_alignment  # noqa: E402

__all__ = ["Runtime", "evaluate_alignment", "__version__"]
