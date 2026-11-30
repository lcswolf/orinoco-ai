"""Shared, bounded progressive investigation primitives."""

from orinoco.investigation.coordinator import InvestigationCoordinator
from orinoco.investigation.contracts import CheckContext, CheckResult, CheckSpec

__all__ = ["CheckContext", "CheckResult", "CheckSpec", "InvestigationCoordinator"]
