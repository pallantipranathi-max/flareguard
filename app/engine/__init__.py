"""
Public exports for FlareGuard's 3-stage deterministic industrial fire verification engine.
"""

from app.engine.classifier import ClassificationDecision, classify_hotspot
from app.engine.persistence import PersistenceMetrics, evaluate_temporal_persistence
from app.engine.pipeline import PipelineVerificationOutput, verify_and_persist_hotspot
from app.engine.spatial import SpatialContext, evaluate_spatial_context

__all__ = [
    "ClassificationDecision",
    "PersistenceMetrics",
    "PipelineVerificationOutput",
    "SpatialContext",
    "classify_hotspot",
    "evaluate_spatial_context",
    "evaluate_temporal_persistence",
    "verify_and_persist_hotspot",
]
