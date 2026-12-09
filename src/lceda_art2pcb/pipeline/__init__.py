"""Core offline PCB artwork processing pipeline."""

from .layer_split import CraftMasks, DfmCleanupStats, split_craft_layers
from .preprocess import PreparedArtwork, prepare_artwork
from .preview import render_physical_preview, render_studio_layers
from .quality_audit import (
    InputComplexityReport,
    QualityAuditReport,
    analyze_image_complexity,
    audit_artwork_quality,
)
from .vectorize import BoardVectorGeometry, EdaPolygonPath, vectorize_artwork

__all__ = [
    "BoardVectorGeometry",
    "CraftMasks",
    "DfmCleanupStats",
    "EdaPolygonPath",
    "InputComplexityReport",
    "PreparedArtwork",
    "QualityAuditReport",
    "analyze_image_complexity",
    "audit_artwork_quality",
    "prepare_artwork",
    "render_physical_preview",
    "render_studio_layers",
    "split_craft_layers",
    "vectorize_artwork",
]
