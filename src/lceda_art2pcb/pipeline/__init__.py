"""Core offline PCB artwork processing pipeline."""

from .layer_split import CraftMasks, DfmCleanupStats, split_craft_layers
from .preprocess import PreparedArtwork, prepare_artwork
from .preview import render_physical_preview
from .quality_audit import QualityAuditReport, audit_artwork_quality
from .vectorize import BoardVectorGeometry, EdaPolygonPath, vectorize_artwork

__all__ = [
    "BoardVectorGeometry",
    "CraftMasks",
    "DfmCleanupStats",
    "EdaPolygonPath",
    "PreparedArtwork",
    "QualityAuditReport",
    "audit_artwork_quality",
    "prepare_artwork",
    "render_physical_preview",
    "split_craft_layers",
    "vectorize_artwork",
]
