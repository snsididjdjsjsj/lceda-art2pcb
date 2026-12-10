export type CraftPresetId =
  | 'black_gold_enig'
  | 'white_color_silk'
  | 'cyber_translucent'
  | 'halftone_retro';

export type BoardShape = 'rounded_rect' | 'contour';
export type EditSide = 'front' | 'back';
export type GoldStrategy =
  | 'auto_gold'
  | 'eyes_only'
  | 'text_and_frame'
  | 'hero_chroma'
  | 'frame_only'
  | 'none'
  | 'palette_map'
  | 'tone_5_level';
export type PcbMaterial = 'black' | 'copper_black' | 'bare_fr4' | 'gold' | 'white';
export type ViewportMode = '3d' | '2d' | 'pipeline';
export type LightingRig = 'studio' | 'gallery' | 'backlit';
export type OrderIdCorner = 'bottom_right' | 'bottom_left' | 'top_right' | 'top_left';

export interface PaletteSwatch {
  index: number;
  hex: string;
  rgb: [number, number, number];
  ratio: number;
  luma: number;
  chroma: number;
  default_material: PcbMaterial;
  is_skin_like: boolean;
}

export interface SamPoint {
  x: number;
  y: number;
  label: 1 | 0;
}

export type TextMaterial = 'gold' | 'white' | 'black';

export interface TextOverlayItem {
  id: string;
  text: string;
  x_norm: number;
  y_norm: number;
  font_size_mm: number;
  vertical: boolean;
  material: TextMaterial;
}

export interface FocalCandidate {
  id: string;
  label: string;
  category: string;
  reason: string;
  x_norm: number;
  y_norm: number;
  coverage_ratio: number;
  recommended: boolean;
  backend: string;
  mask_b64: string;
  overlay_b64: string;
}

export interface SideGoldConfig {
  goldStrategy: GoldStrategy;
  goldTargetRgb: [number, number, number] | null;
  goldTolerance: number;
  goldAddMaskB64: string | null;
  goldEraseMaskB64: string | null;
  blackAddMaskB64: string | null;
  whiteAddMaskB64: string | null;
  paletteK: number;
  paletteSwatches: PaletteSwatch[];
  paletteMap: PcbMaterial[];
  toneThresholds: [number, number, number, number];
  preserveLineart: boolean;
  shadowDepth: number;
  lineWeight: number;
  invertBw: boolean;
  artScale: number;
  artOffsetX: number;
  artOffsetY: number;
  textOverlays: TextOverlayItem[];
}

export interface LayerUrls {
  front_cutout?: string;
  front_substrate?: string;
  front_gold?: string;
  front_silk?: string;
  front_metalness?: string;
  front_roughness?: string;
  front_bump?: string;
  front_emissive?: string;
  front_dfm_heatmap?: string;
  front_source?: string;
  back_cutout?: string;
  back_substrate?: string;
  back_gold?: string;
  back_silk?: string;
  back_metalness?: string;
  back_roughness?: string;
  back_bump?: string;
  back_emissive?: string;
  back_dfm_heatmap?: string;
  back_source?: string;
}

export interface GeometrySummary {
  width_mm: number;
  height_mm: number;
  width_mil: number;
  height_mil: number;
  outline_vertices: number;
  has_lanyard_hole: boolean;
  front_copper_polys: number;
  front_solder_open_polys: number;
  front_silk_polys: number;
  back_copper_polys: number;
  back_solder_open_polys: number;
  back_silk_polys: number;
  total_vertices: number;
  mirrored_back_once: boolean;
}

export interface DemoItem {
  id: string;
  preset_id?: CraftPresetId;
  title: string;
  subtitle: string;
  width_mm: number;
  height_mm: number;
  thickness_mm: number;
  shape: BoardShape;
  has_back: boolean;
  source_front: string;
  source_back: string | null;
  audit_score: number;
  summary: GeometrySummary;
  layers: LayerUrls;
}

export interface PluginDescriptor {
  id: string;
  kind: 'craft' | 'ai_provider' | 'addon';
  name: string;
  tagline: string;
  version: string;
  status: 'active' | 'available' | 'planned';
  configurable_params: string[];
  meta: Record<string, unknown>;
}

export interface PipelineStageInfo {
  id: string;
  index: number;
  name: string;
  engine: string;
  description: string;
}

export interface PluginRegistrySnapshot {
  crafts: PluginDescriptor[];
  ai_providers: PluginDescriptor[];
  addons: PluginDescriptor[];
  pipeline_stages: PipelineStageInfo[];
}

export interface PreflightCheckItem {
  code: string;
  title: string;
  severity: 'pass' | 'warn' | 'error';
  message: string;
  auto_fixable?: boolean;
  fix_hint?: string | null;
}

export interface PreflightReport {
  passed: boolean;
  checks: PreflightCheckItem[];
  applied_fixes?: string[];
}

export interface StatusPayload {
  lceda: {
    ready: boolean;
    lceda_version: string | null;
    lceda_executable: string | null;
  };
  comfyui_novel_studio_online: boolean;
  demos: Record<string, DemoItem>;
  plugins?: PluginRegistrySnapshot;
}

export interface StylizeResponse {
  preset_id: CraftPresetId;
  mode: 'generate' | 'edit';
  syntax: 'novelai_v5' | 'natural';
  aspect_ratio: string;
  min_printable_line_mm: number;
  prompt: string;
  character_prompt: string | null;
  undesired_content: string | null;
  negative_constraints: string[];
}

export interface BuildResponse {
  ok: boolean;
  build_id: string;
  project_dir: string | null;
  format_valid: boolean;
  drc_errors: number | null;
  geometry_summary: GeometrySummary;
  audit_front: { score: number; passed: boolean } | null;
  zip_url: string | null;
  checklist_markdown: string;
  notes: string[];
}

export interface ComplexityReport {
  input_kind: string;
  complexity_score: number;
  edge_density: number;
  color_entropy: number;
  recommend_ai_stylize: boolean;
  recommended_action: string;
}

export interface HistorySnapshot {
  id: string;
  timestamp: string;
  label: string;
  presetId: CraftPresetId;
  widthMm: number;
  heightMm: number;
  thicknessMm: number;
  shape: BoardShape;
  minFeatureMm: number;
  addHole: boolean;
  holeDia: number;
  frontPath: string;
  backPath: string | null;
  auditScore: number;
  summary: GeometrySummary | null;
  layers: LayerUrls;
  hasBack: boolean;
}
