"""Compatibility entry point; external-input reconciliation is an operator policy.

The implementation is insert-only and never replaces refined content with a whole
native page. New reconciliation rules belong outside the fixed execution core.
"""
from app.operators._external_repair import repair_manual_content  # noqa: F401
