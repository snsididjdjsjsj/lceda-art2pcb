"""Core offline PCB artwork processing pipeline."""

from .focal_detector import FocalCandidate, detect_grounded_focal_points
from .layer_split import CraftMasks, DfmCleanupStats, split_craft_layers
from .palette_quantizer import (
    DEFAULT_TONE_THRESHOLDS,
    PaletteAnalysis,
    PaletteSwatch,
    extract_dominant_palette,
)
from .preprocess import PreparedArtwork, prepare_artwork
from .preview import render_physical_preview, render_studio_layers
from .quality_audit import (
    InputComplexityReport,
    QualityAuditReport,
    analyze_image_complexity,
    audit_artwork_quality,
)
from .sam_segment import SegmentResult, segment_object_by_points
from .vectorize import BoardVectorGeometry, EdaPolygonPath, vectorize_artwork

__all__ = [
    "BoardVectorGeometry",
    "CraftMasks",
    "DEFAULT_TONE_THRESHOLDS",
    "DfmCleanupStats",
    "EdaPolygonPath",
    "FocalCandidate",
    "InputComplexityReport",
    "PaletteAnalysis",
    "PaletteSwatch",
    "PreparedArtwork",
    "QualityAuditReport",
    "SegmentResult",
    "analyze_image_complexity",
    "audit_artwork_quality",
    "detect_grounded_focal_points",
    "extract_dominant_palette",
    "prepare_artwork",
    "render_physical_preview",
    "render_studio_layers",
    "segment_object_by_points",
    "split_craft_layers",
    "vectorize_artwork",
]
