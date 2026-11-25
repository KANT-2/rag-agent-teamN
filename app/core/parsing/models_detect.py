"""Compatibility exports for the original model policy.

New domain rules belong in app.policies and are selected by operators. This module
keeps historical imports stable without embedding a product-specific rule in core.
"""
from app.policies.brother_models import (  # noqa: F401
    BODY, CANONICAL, MODEL_ONLY_LINE_RE, MODEL_RE, QUERY_MODEL_RE, SERIES,
    canonical_model, find_models, find_models_in_query, is_model_only_line,
    model_scope_header, model_scope_markers, normalize_model,
)
