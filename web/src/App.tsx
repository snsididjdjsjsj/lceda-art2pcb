import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Group, Panel, Separator, usePanelRef } from 'react-resizable-panels';
import { motion, AnimatePresence } from 'motion/react';
import { toast } from 'sonner';
import {
  Box,
  ScanEye,
  Workflow,
  ArrowUpRight,
  Loader2,
  ShieldCheck,
  PanelLeft,
  PanelRight,
  Keyboard,
} from 'lucide-react';
import { PcbViewport3D } from './components/PcbViewport3D';
import { CadInspector2D } from './components/CadInspector2D';
import { WorkflowCanvas } from './components/WorkflowCanvas';
import { AssetHistoryRail } from './components/AssetHistoryRail';
import { PrepressInspector } from './components/PrepressInspector';
import { BuildDrawer } from './components/BuildDrawer';
import type {
  BoardShape,
  BuildResponse,
  ComplexityReport,
  CraftPresetId,
  DemoItem,
  EditSide,
  FocalCandidate,
  GeometrySummary,
  GoldStrategy,
  HistorySnapshot,
  LayerUrls,
  OrderIdCorner,
  PaletteSwatch,
  PcbMaterial,
  SideGoldConfig,
  StatusPayload,
  StylizeResponse,
  TextMaterial,
  TextOverlayItem,
  ViewportMode,
} from './types';

function createDefaultSideGold(): SideGoldConfig {
  return {
    goldStrategy: 'auto_gold',
    goldTargetRgb: null,
    goldTolerance: 28,
    goldAddMaskB64: null,
    goldEraseMaskB64: null,
    blackAddMaskB64: null,
    whiteAddMaskB64: null,
    paletteK: 7,
    paletteSwatches: [],
    paletteMap: [],
    toneThresholds: [60, 122, 148, 178],
    preserveLineart: true,
    shadowDepth: 68,
    lineWeight: 1.0,
    invertBw: false,
    artScale: 1.0,
    artOffsetX: 0.0,
    artOffsetY: 0.0,
    textOverlays: [],
  };
}

async function unionMaskB64(existingB64: string | null, incomingB64: string): Promise<string> {
  const loadImg = (src: string) =>
    new Promise<HTMLImageElement>((resolve, reject) => {
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = reject;
      im.src = src;
    });
  const inc = await loadImg(incomingB64);
  const c = document.createElement('canvas');
  c.width = inc.naturalWidth || 560;
  c.height = inc.naturalHeight || 560;
  const ctx = c.getContext('2d')!;
  if (existingB64) {
    try {
      const ex = await loadImg(existingB64);
      ctx.drawImage(ex, 0, 0, c.width, c.height);
    } catch {
      /* ignore */
    }
  }
  // Convert incoming grayscale mask into white-on-transparent alpha so union works cleanly
  const tmp = document.createElement('canvas');
  tmp.width = c.width;
  tmp.height = c.height;
  const tctx = tmp.getContext('2d')!;
  tctx.drawImage(inc, 0, 0, c.width, c.height);
  const id = tctx.getImageData(0, 0, c.width, c.height);
  const d = id.data;
  for (let i = 0; i < d.length; i += 4) {
    if (d[i] > 127) {
      d[i] = 255;
      d[i + 1] = 255;
      d[i + 2] = 255;
      d[i + 3] = 255;
    } else {
      d[i + 3] = 0;
    }
  }
  tctx.putImageData(id, 0, 0);
  ctx.drawImage(tmp, 0, 0);
  return c.toDataURL('image/png');
}

function nowTimeStr(): string {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

export default function App() {
  const leftPanelRef = usePanelRef();
  const rightPanelRef = usePanelRef();
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // Keyboard shortcut trigger counters for 3D & 2D canvases
  const [flipSeq, setFlipSeq] = useState(0);
  const [explodeSeq, setExplodeSeq] = useState(0);
  const [turntableSeq, setTurntableSeq] = useState(0);

  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [demos, setDemos] = useState<Record<string, DemoItem>>({});
  const [viewMode, setViewMode] = useState<ViewportMode>('3d');

  // Active design state
  const [activeDemoId, setActiveDemoId] = useState<string>('endfield_vertical');
  const [projectName, setProjectName] = useState('Endfield_ArtPCB');
  const [presetId, setPresetId] = useState<CraftPresetId>('black_gold_enig');
  const [widthMm, setWidthMm] = useState(100);
  const [heightMm, setHeightMm] = useState(56);
  const [thicknessMm, setThicknessMm] = useState(1.6);
  const [cornerRadiusMm, setCornerRadiusMm] = useState(2.0);
  const [minFeatureMm, setMinFeatureMm] = useState(0.18);
  const [shape, setShape] = useState<BoardShape>('rounded_rect');
  const [addHole, setAddHole] = useState(false);
  const [holeDia, setHoleDia] = useState(3.2);
  const [backLabel, setBackLabel] = useState('');

  const [showOrderId, setShowOrderId] = useState(true);
  const [orderIdCorner, setOrderIdCorner] = useState<OrderIdCorner>('bottom_right');

  // Independent Front & Back ENIG Gold + Lab Palette + 5-Tone + 2D MobileSAM/brush state
  const [activeSide, setActiveSide] = useState<EditSide>('front');
  const [frontGold, setFrontGold] = useState<SideGoldConfig>(createDefaultSideGold);
  const [backGold, setBackGold] = useState<SideGoldConfig>(createDefaultSideGold);
  const [goldToolRequestSeq, setGoldToolRequestSeq] = useState(0);
  const [paletteLoading, setPaletteLoading] = useState(false);
  const [focalCandidatesBySide, setFocalCandidatesBySide] = useState<{
    front: FocalCandidate[];
    back: FocalCandidate[];
  }>({ front: [], back: [] });
  const [focalLoading, setFocalLoading] = useState(false);

  const [frontPath, setFrontPath] = useState('assets/demos/demo_black_gold_front.jpg');
  const [backPath, setBackPath] = useState<string | null>('assets/demos/demo_black_gold_back.jpg');
  const [frontLabel, setFrontLabel] = useState('Remielle 黑金沉金双面书签');
  const [backFileLabel, setBackFileLabel] = useState<string | null>('内置背面样例');

  const currentSideGold = activeSide === 'back' && backPath ? backGold : frontGold;
  const [layers, setLayers] = useState<LayerUrls>({});
  const [hasBack, setHasBack] = useState(true);
  const [auditScore, setAuditScore] = useState(100.0);
  const [summary, setSummary] = useState<GeometrySummary | null>(null);
  const [frontComplexity, setFrontComplexity] = useState<ComplexityReport | null>(null);

  const [history, setHistory] = useState<HistorySnapshot[]>([]);
  const [activeSnapshotId, setActiveSnapshotId] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [isRendering, setIsRendering] = useState(false);

  // Instant 0ms craft-switch cache & race-condition AbortController guard
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewReqIdRef = useRef(0);
  const previewCacheRef = useRef<
    Map<
      string,
      {
        layers: LayerUrls;
        summary: GeometrySummary;
        auditScore: number;
        hasBack: boolean;
        widthMm: number;
        heightMm: number;
        complexity?: ComplexityReport;
      }
    >
  >(new Map());

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [building, setBuilding] = useState(false);
  const [buildResult, setBuildResult] = useState<BuildResponse | null>(null);
  const [buildError, setBuildError] = useState<string | null>(null);

  const pushSnapshot = useCallback((snap: HistorySnapshot) => {
    setHistory((prev) => [snap, ...prev].slice(0, 14));
    setActiveSnapshotId(snap.id);
  }, []);

  const applyDemo = useCallback(
    (demo: DemoItem) => {
      const targetPreset = (demo.preset_id || demo.id) as CraftPresetId;
      setActiveDemoId(demo.id);
      setPresetId(targetPreset);
      setWidthMm(demo.width_mm);
      setHeightMm(demo.height_mm);
      setThicknessMm(demo.thickness_mm);
      setCornerRadiusMm(targetPreset === 'halftone_retro' ? 3.0 : 2.0);
      setMinFeatureMm(targetPreset === 'cyber_translucent' ? 0.25 : 0.18);
      setShape(demo.shape);
      setAddHole(demo.summary.has_lanyard_hole);
      setFrontPath(demo.source_front);
      setBackPath(demo.source_back);
      setFrontLabel(demo.title);
      setBackFileLabel(demo.source_back ? '内置背面样例' : null);
      setLayers(demo.layers);
      setHasBack(demo.has_back);
      setAuditScore(demo.audit_score);
      setSummary(demo.summary);
      setFrontComplexity(null);
      setActiveSide('front');
      setFrontGold(createDefaultSideGold());
      setBackGold(createDefaultSideGold());
      setFocalCandidatesBySide({ front: [], back: [] });
      setProjectName(`ArtPCB_${demo.id}`);
      setDirty(false);

      pushSnapshot({
        id: `demo_${demo.id}_${Date.now()}`,
        timestamp: nowTimeStr(),
        label: demo.title,
        presetId: targetPreset,
        widthMm: demo.width_mm,
        heightMm: demo.height_mm,
        thicknessMm: demo.thickness_mm,
        shape: demo.shape,
        minFeatureMm: targetPreset === 'cyber_translucent' ? 0.25 : 0.18,
        addHole: demo.summary.has_lanyard_hole,
        holeDia: 3.2,
        frontPath: demo.source_front,
        backPath: demo.source_back,
        auditScore: demo.audit_score,
        summary: demo.summary,
        layers: demo.layers,
        hasBack: demo.has_back,
      });
    },
    [pushSnapshot]
  );

  useEffect(() => {
    fetch('/api/status')
      .then((r) => r.json())
      .then((data: StatusPayload) => {
        setStatus(data);
        setDemos(data.demos || {});
        const first =
          data.demos?.endfield_vertical ||
          data.demos?.black_gold_enig ||
          Object.values(data.demos || {})[0];
        if (first) applyDemo(first);
      })
      .catch(async () => {
        try {
          const r = await fetch('/demos/manifest.json');
          const m = (await r.json()) as Record<string, DemoItem>;
          setDemos(m);
          if (m.black_gold_enig) applyDemo(m.black_gold_enig);
        } catch {
          /* ignore */
        }
      });
  }, [applyDemo]);

  const toggleLeftPanel = useCallback(() => {
    const p = leftPanelRef.current;
    if (!p) return;
    if (p.isCollapsed()) {
      p.expand();
      setLeftCollapsed(false);
    } else {
      p.collapse();
      setLeftCollapsed(true);
    }
  }, [leftPanelRef]);

  const toggleRightPanel = useCallback(() => {
    const p = rightPanelRef.current;
    if (!p) return;
    if (p.isCollapsed()) {
      p.expand();
      setRightCollapsed(false);
    } else {
      p.collapse();
      setRightCollapsed(true);
    }
  }, [rightPanelRef]);

  // Pro Desktop Keyboard Shortcuts (1/2/3, [, ], Space, E, R, ?)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      if (e.key === '1') setViewMode('3d');
      else if (e.key === '2') setViewMode('2d');
      else if (e.key === '3') setViewMode('pipeline');
      else if (e.key === '[') toggleLeftPanel();
      else if (e.key === ']') toggleRightPanel();
      else if (e.code === 'Space') {
        e.preventDefault();
        setFlipSeq((s) => s + 1);
      } else if (e.key.toLowerCase() === 'e') {
        setExplodeSeq((s) => s + 1);
      } else if (e.key.toLowerCase() === 'r') {
        setTurntableSeq((s) => s + 1);
      } else if (e.key === '?') {
        setShortcutsOpen((v) => !v);
      } else if (e.key === 'Escape') {
        setShortcutsOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [toggleLeftPanel, toggleRightPanel]);

  const handleSelectDemo = (id: string) => {
    const d = demos[id];
    if (d) {
      applyDemo(d);
      toast(`已切换至「${d.title}」`);
    }
  };

  const handleSelectSnapshot = (snap: HistorySnapshot) => {
    setActiveSnapshotId(snap.id);
    setPresetId(snap.presetId);
    setWidthMm(snap.widthMm);
    setHeightMm(snap.heightMm);
    setThicknessMm(snap.thicknessMm);
    setShape(snap.shape);
    setMinFeatureMm(snap.minFeatureMm);
    setAddHole(snap.addHole);
    setHoleDia(snap.holeDia);
    setFrontPath(snap.frontPath);
    setBackPath(snap.backPath);
    setFrontLabel(snap.label);
    setAuditScore(snap.auditScore);
    setSummary(snap.summary);
    setLayers(snap.layers);
    setHasBack(snap.hasBack);
    setDirty(false);
    toast(`已回溯快照「${snap.label}」`);
  };

  const handleAutoFixCoupon = async () => {
    const resp = await fetch('/api/preflight', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        preset_id: presetId,
        width_mm: widthMm,
        height_mm: heightMm,
        thickness_mm: thicknessMm,
        shape,
        add_lanyard_hole: addHole,
        hole_diameter_mm: holeDia,
        free_coupon_mode: true,
        auto_fix: true,
      }),
    });
    if (resp.ok) {
      const data = await resp.json();
      setWidthMm(data.spec.board.width_mm);
      setHeightMm(data.spec.board.height_mm);
      setDirty(true);
      toast.success(
        `已等比缩进至 ${data.spec.board.width_mm}×${data.spec.board.height_mm}mm（免费券合规）`
      );
    }
  };

  const runLivePreview = useCallback(
    async (
      overrideFront?: string,
      overrideBack?: string | null,
      customLabel?: string,
      overrides?: {
        w?: number;
        h?: number;
        preset?: CraftPresetId;
        shape?: BoardShape;
        thickness?: number;
        frontGold?: SideGoldConfig;
        backGold?: SideGoldConfig;
      }
    ) => {
      const effFront = overrideFront ?? frontPath;
      const effBack = overrideBack !== undefined ? overrideBack : backPath;
      const effW = overrides?.w ?? widthMm;
      const effH = overrides?.h ?? heightMm;
      const effPreset = overrides?.preset ?? presetId;
      const effShape = overrides?.shape ?? shape;
      const effThick = overrides?.thickness ?? thicknessMm;
      const fg = overrides?.frontGold ?? frontGold;
      const bg = overrides?.backGold ?? backGold;

      const cacheKey = JSON.stringify([
        effFront,
        effBack,
        effPreset,
        effW,
        effH,
        effShape,
        cornerRadiusMm,
        minFeatureMm,
        addHole,
        holeDia,
        fg.goldStrategy,
        fg.goldTargetRgb,
        fg.goldTolerance,
        fg.paletteK,
        fg.paletteMap,
        fg.toneThresholds,
        fg.preserveLineart,
        fg.goldAddMaskB64 ? fg.goldAddMaskB64.length : 0,
        fg.goldEraseMaskB64 ? fg.goldEraseMaskB64.length : 0,
        fg.blackAddMaskB64 ? fg.blackAddMaskB64.length : 0,
        fg.whiteAddMaskB64 ? fg.whiteAddMaskB64.length : 0,
        fg.shadowDepth,
        fg.lineWeight,
        fg.invertBw,
        fg.artScale,
        fg.artOffsetX,
        fg.artOffsetY,
        fg.textOverlays,
        bg.goldStrategy,
        bg.goldTargetRgb,
        bg.goldTolerance,
        bg.paletteK,
        bg.paletteMap,
        bg.toneThresholds,
        bg.preserveLineart,
        bg.goldAddMaskB64 ? bg.goldAddMaskB64.length : 0,
        bg.goldEraseMaskB64 ? bg.goldEraseMaskB64.length : 0,
        bg.blackAddMaskB64 ? bg.blackAddMaskB64.length : 0,
        bg.whiteAddMaskB64 ? bg.whiteAddMaskB64.length : 0,
        bg.shadowDepth,
        bg.lineWeight,
        bg.invertBw,
        bg.artScale,
        bg.artOffsetX,
        bg.artOffsetY,
        bg.textOverlays,
      ]);

      // Skip cache when manual SAM/brush masks are actively edited so every edit reflects immediately
      const hasBrushMasks = Boolean(
        fg.goldAddMaskB64 ||
          fg.goldEraseMaskB64 ||
          fg.blackAddMaskB64 ||
          fg.whiteAddMaskB64 ||
          bg.goldAddMaskB64 ||
          bg.goldEraseMaskB64 ||
          bg.blackAddMaskB64 ||
          bg.whiteAddMaskB64
      );
      const cached = !hasBrushMasks ? previewCacheRef.current.get(cacheKey) : undefined;
      if (cached) {
        previewAbortRef.current?.abort();
        setLayers(cached.layers);
        setSummary(cached.summary);
        setAuditScore(cached.auditScore);
        setHasBack(cached.hasBack);
        setWidthMm(cached.widthMm);
        setHeightMm(cached.heightMm);
        if (cached.complexity) setFrontComplexity(cached.complexity);
        setDirty(false);
        setIsRendering(false);
        return;
      }

      previewAbortRef.current?.abort();
      const controller = new AbortController();
      previewAbortRef.current = controller;
      const reqId = ++previewReqIdRef.current;

      setIsRendering(true);
      try {
        const resp = await fetch('/api/preview', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          signal: controller.signal,
          body: JSON.stringify({
            project_name: projectName,
            preset_id: effPreset,
            front_path: effFront,
            back_path: effBack,
            width_mm: effW,
            height_mm: effH,
            thickness_mm: effThick,
            corner_radius_mm: cornerRadiusMm,
            min_feature_mm: minFeatureMm,
            shape: effShape,
            add_lanyard_hole: addHole,
            hole_diameter_mm: holeDia,
            free_coupon_mode: true,
            auto_fix: true,
            gold_strategy: fg.goldStrategy,
            gold_target_rgb: fg.goldTargetRgb,
            gold_tolerance: fg.goldTolerance,
            gold_add_mask_b64: fg.goldAddMaskB64,
            gold_erase_mask_b64: fg.goldEraseMaskB64,
            black_add_mask_b64: fg.blackAddMaskB64,
            white_add_mask_b64: fg.whiteAddMaskB64,
            palette_k: fg.paletteK,
            palette_map: fg.paletteMap.length > 0 ? fg.paletteMap : null,
            tone_thresholds: fg.toneThresholds,
            preserve_lineart: fg.preserveLineart,
            shadow_depth: fg.shadowDepth,
            line_weight: fg.lineWeight,
            invert_bw: fg.invertBw,
            art_scale: fg.artScale,
            art_offset_x: fg.artOffsetX,
            art_offset_y: fg.artOffsetY,
            text_overlays: fg.textOverlays,
            back_gold_strategy: bg.goldStrategy,
            back_gold_target_rgb: bg.goldTargetRgb,
            back_gold_tolerance: bg.goldTolerance,
            back_gold_add_mask_b64: bg.goldAddMaskB64,
            back_gold_erase_mask_b64: bg.goldEraseMaskB64,
            back_black_add_mask_b64: bg.blackAddMaskB64,
            back_white_add_mask_b64: bg.whiteAddMaskB64,
            back_palette_k: bg.paletteK,
            back_palette_map: bg.paletteMap.length > 0 ? bg.paletteMap : null,
            back_tone_thresholds: bg.toneThresholds,
            back_preserve_lineart: bg.preserveLineart,
            back_shadow_depth: bg.shadowDepth,
            back_line_weight: bg.lineWeight,
            back_invert_bw: bg.invertBw,
            back_art_scale: bg.artScale,
            back_art_offset_x: bg.artOffsetX,
            back_art_offset_y: bg.artOffsetY,
            back_text_overlays: bg.textOverlays,
          }),
        });
        if (!resp.ok || reqId !== previewReqIdRef.current) return;
        const data = await resp.json();
        if (reqId !== previewReqIdRef.current) return;
        if (data.ok) {
          const nextW = data.spec.board.width_mm;
          const nextH = data.spec.board.height_mm;
          const nextScore = data.audit?.score ?? 100;
          const nextHasBack = Boolean(data.layers.back_cutout);
          const nextComp = data.complexity as ComplexityReport | undefined;

          previewCacheRef.current.set(cacheKey, {
            layers: data.layers,
            summary: data.summary,
            auditScore: nextScore,
            hasBack: nextHasBack,
            widthMm: nextW,
            heightMm: nextH,
            complexity: nextComp,
          });

          setLayers(data.layers);
          setSummary(data.summary);
          setAuditScore(nextScore);
          setHasBack(nextHasBack);
          setWidthMm(nextW);
          setHeightMm(nextH);
          if (nextComp) setFrontComplexity(nextComp);
          setDirty(false);

          const snapLabel = customLabel || `${frontLabel} · ${effPreset}`;
          pushSnapshot({
            id: `snap_${Date.now()}`,
            timestamp: nowTimeStr(),
            label: snapLabel,
            presetId: effPreset,
            widthMm: nextW,
            heightMm: nextH,
            thicknessMm: effThick,
            shape: effShape,
            minFeatureMm,
            addHole,
            holeDia,
            frontPath: effFront,
            backPath: effBack,
            auditScore: nextScore,
            summary: data.summary,
            layers: data.layers,
            hasBack: nextHasBack,
          });
        }
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return;
      } finally {
        if (reqId === previewReqIdRef.current) {
          setIsRendering(false);
        }
      }
    },
    [
      projectName,
      presetId,
      frontPath,
      backPath,
      frontLabel,
      widthMm,
      heightMm,
      thicknessMm,
      cornerRadiusMm,
      minFeatureMm,
      shape,
      addHole,
      holeDia,
      frontGold,
      backGold,
      pushSnapshot,
    ]
  );

  const loadDominantPalette = useCallback(
    async (
      side: EditSide,
      targetPath: string,
      k: number,
      w: number,
      h: number,
      sh: BoardShape,
      autoPreview = true
    ) => {
      setPaletteLoading(true);
      try {
        const resp = await fetch('/api/palette', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            front_path: targetPath,
            width_mm: w,
            height_mm: h,
            shape: sh,
            corner_radius_mm: cornerRadiusMm,
            palette_k: k,
          }),
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (data.ok) {
          const swatches = (data.swatches || []) as PaletteSwatch[];
          const defaults = (data.default_materials || []) as PcbMaterial[];
          const base = side === 'back' ? backGold : frontGold;
          const nextSide: SideGoldConfig = {
            ...base,
            goldStrategy: 'palette_map',
            goldTargetRgb: null,
            paletteK: k,
            paletteSwatches: swatches,
            paletteMap: defaults,
          };
          if (side === 'back') setBackGold(nextSide);
          else setFrontGold(nextSide);

          if (autoPreview) {
            void runLivePreview(
              side === 'front' ? targetPath : undefined,
              side === 'back' ? targetPath : undefined,
              `${frontLabel} · ${side === 'back' ? '背面' : '正面'}调色板`,
              {
                w,
                h,
                shape: sh,
                frontGold: side === 'front' ? nextSide : frontGold,
                backGold: side === 'back' ? nextSide : backGold,
              }
            );
          }
        }
      } finally {
        setPaletteLoading(false);
      }
    },
    [cornerRadiusMm, frontLabel, frontGold, backGold, runLivePreview]
  );

  const handleUploadFile = async (targetSide: 'front' | 'back', file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    const resp = await fetch(
      `/api/upload?preset_id=${presetId}&width_mm=${widthMm}&height_mm=${heightMm}`,
      { method: 'POST', body: fd }
    );
    if (!resp.ok) return;
    const data = await resp.json();
    const cleanName = file.name.replace(/\.[^.]+$/, '');
    const safeProj = cleanName.replace(/[^a-zA-Z0-9_\-\u4e00-\u9fa5]/g, '_').slice(0, 28) || 'Custom_ArtPCB';
    if (targetSide === 'front') {
      setActiveDemoId('');
      setProjectName(safeProj);
      setFrontPath(data.path);
      setFrontLabel(cleanName);
      const resetFront: SideGoldConfig = {
        ...frontGold,
        goldTargetRgb: null,
        goldAddMaskB64: null,
        goldEraseMaskB64: null,
        blackAddMaskB64: null,
        whiteAddMaskB64: null,
        paletteSwatches: [],
        paletteMap: [],
      };
      setFrontGold(resetFront);
      setFocalCandidatesBySide((prev) => ({ ...prev, front: [] }));
      if (data.complexity) setFrontComplexity(data.complexity as ComplexityReport);

      const nextBack =
        backPath && backPath.startsWith('assets/demos/') ? null : backPath;
      if (nextBack !== backPath) {
        setBackPath(null);
        setBackFileLabel(null);
        setActiveSide('front');
        setBackGold(createDefaultSideGold());
      }

      const [sugW, sugH]: [number, number] = data.suggested_board_mm || [widthMm, heightMm];
      setWidthMm(sugW);
      setHeightMm(sugH);
      const orientText =
        data.orientation === 'portrait'
          ? '竖版'
          : data.orientation === 'landscape'
            ? '横版'
            : '方形';
      toast(`已识别${orientText}原图，自动适配为 ${sugW}×${sugH}mm`);
      if (data.complexity?.recommend_ai_stylize && presetId === 'black_gold_enig') {
        toast.warning('检测到繁碎彩图：建议改用「白油彩印」或先经「AI 三色版画重绘」');
      }
      if (resetFront.goldStrategy === 'palette_map') {
        await loadDominantPalette('front', data.path, resetFront.paletteK, sugW, sugH, shape, true);
      } else {
        await runLivePreview(data.path, nextBack, cleanName, {
          w: sugW,
          h: sugH,
          frontGold: resetFront,
        });
      }
    } else {
      const resetBack: SideGoldConfig = {
        ...createDefaultSideGold(),
        goldStrategy: frontGold.goldStrategy === 'eyes_only' ? 'eyes_only' : 'auto_gold',
      };
      setBackPath(data.path);
      setBackFileLabel(file.name);
      setBackGold(resetBack);
      setFocalCandidatesBySide((prev) => ({ ...prev, back: [] }));
      await runLivePreview(frontPath, data.path, `${frontLabel} + 背面`, {
        backGold: resetBack,
      });
    }
  };

  const handleCompilePrompt = async (
    subject: string,
    syntax: 'novelai_v5' | 'natural',
    mode: 'generate' | 'edit'
  ): Promise<StylizeResponse | null> => {
    const resp = await fetch('/api/stylize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        preset_id: presetId,
        mode,
        syntax,
        subject,
        width_mm: widthMm,
        height_mm: heightMm,
      }),
    });
    if (!resp.ok) return null;
    return (await resp.json()) as StylizeResponse;
  };

  const handleBuildProject = async () => {
    setDrawerOpen(true);
    setBuilding(true);
    setBuildError(null);
    setBuildResult(null);
    try {
      const resp = await fetch('/api/build', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_name: projectName.replace(/\s+/g, '_') || 'ArtPCB_Studio',
          preset_id: presetId,
          front_path: frontPath,
          back_path: backPath,
          width_mm: widthMm,
          height_mm: heightMm,
          thickness_mm: thicknessMm,
          corner_radius_mm: cornerRadiusMm,
          min_feature_mm: minFeatureMm,
          shape,
          add_lanyard_hole: addHole,
          hole_diameter_mm: holeDia,
          back_label: backLabel || null,
          free_coupon_mode: true,
          auto_fix: true,
          run_drc: true,
          gold_strategy: frontGold.goldStrategy,
          gold_target_rgb: frontGold.goldTargetRgb,
          gold_tolerance: frontGold.goldTolerance,
          gold_add_mask_b64: frontGold.goldAddMaskB64,
          gold_erase_mask_b64: frontGold.goldEraseMaskB64,
          black_add_mask_b64: frontGold.blackAddMaskB64,
          white_add_mask_b64: frontGold.whiteAddMaskB64,
          palette_k: frontGold.paletteK,
          palette_map: frontGold.paletteMap.length > 0 ? frontGold.paletteMap : null,
          tone_thresholds: frontGold.toneThresholds,
          preserve_lineart: frontGold.preserveLineart,
          shadow_depth: frontGold.shadowDepth,
          line_weight: frontGold.lineWeight,
          invert_bw: frontGold.invertBw,
          art_scale: frontGold.artScale,
          art_offset_x: frontGold.artOffsetX,
          art_offset_y: frontGold.artOffsetY,
          text_overlays: frontGold.textOverlays,
          back_gold_strategy: backGold.goldStrategy,
          back_gold_target_rgb: backGold.goldTargetRgb,
          back_gold_tolerance: backGold.goldTolerance,
          back_gold_add_mask_b64: backGold.goldAddMaskB64,
          back_gold_erase_mask_b64: backGold.goldEraseMaskB64,
          back_black_add_mask_b64: backGold.blackAddMaskB64,
          back_white_add_mask_b64: backGold.whiteAddMaskB64,
          back_palette_k: backGold.paletteK,
          back_palette_map: backGold.paletteMap.length > 0 ? backGold.paletteMap : null,
          back_tone_thresholds: backGold.toneThresholds,
          back_preserve_lineart: backGold.preserveLineart,
          back_shadow_depth: backGold.shadowDepth,
          back_line_weight: backGold.lineWeight,
          back_invert_bw: backGold.invertBw,
          back_art_scale: backGold.artScale,
          back_art_offset_x: backGold.artOffsetX,
          back_art_offset_y: backGold.artOffsetY,
          back_text_overlays: backGold.textOverlays,
        }),
      });
      if (!resp.ok) {
        setBuildError((await resp.text()) || '构建服务异常');
      } else {
        const res = (await resp.json()) as BuildResponse;
        setBuildResult(res);
        if (res.ok) toast.success('原生 .eprj3 构建并验收通过（DRC = 0）');
      }
    } catch (e) {
      setBuildError(e instanceof Error ? e.message : '网络请求失败');
    } finally {
      setBuilding(false);
    }
  };

  const handleOpenInLceda = async (projectDir: string) => {
    await fetch('/api/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project_dir: projectDir }),
    });
    toast.success('已向嘉立创 EDA 专业版发送打开工程指令');
  };

  const couponOk = widthMm <= 100 && heightMm <= 100;

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#121214] text-[#F2F2F5]">
      {/* 48px Minimalist Top Header */}
      <header className="relative flex h-12 shrink-0 items-center justify-between border-b border-[#26262B] bg-[#18181B] px-3.5">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={toggleLeftPanel}
            title={leftCollapsed ? '展开画稿栏 ([)' : '收起画稿栏 ([)'}
            className={`cursor-pointer rounded-md p-1.5 transition-colors ${
              leftCollapsed
                ? 'bg-[#28282F] text-[#F2F2F5]'
                : 'text-[#8E8E98] hover:bg-[#23232A] hover:text-[#F2F2F5]'
            }`}
          >
            <PanelLeft className="h-4 w-4" />
          </button>

          <span className="text-[14px] font-semibold tracking-tight text-[#F2F2F5]">
            Art2PCB
          </span>
          <span className="text-[#3F3F46]">/</span>
          <input
            type="text"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            aria-label="工程名称"
            className="w-40 rounded-md border border-transparent bg-transparent px-2 py-1 font-mono text-[13px] text-[#A1A1AA] hover:border-[#2F2F37] focus:border-[#52525E] focus:bg-[#121214] focus:text-white focus:outline-none"
          />
        </div>

        {/* Center: Smooth Animated 3-Mode Switcher */}
        <nav
          aria-label="工作区模式"
          className="relative flex items-center rounded-lg border border-[#2B2B33] bg-[#121214] p-1"
        >
          {(
            [
              { id: '3d', label: '3D 影棚', icon: Box },
              { id: '2d', label: '2D 检视', icon: ScanEye },
              { id: 'pipeline', label: '节点工作流', icon: Workflow },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = viewMode === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setViewMode(tab.id)}
                className={`relative z-10 flex cursor-pointer items-center gap-1.5 rounded-md px-3.5 py-1 text-[13px] transition-colors ${
                  active ? 'font-medium text-[#F2F2F5]' : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                }`}
              >
                {active && (
                  <motion.div
                    layoutId="top-mode-pill"
                    transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                    className="absolute inset-0 -z-10 rounded-md bg-[#282830]"
                  />
                )}
                <Icon className="h-3.5 w-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Right: Quiet Spec Dot + Shortcuts + Export CTA + Right Toggle */}
        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-2 pr-1 font-mono text-[12px] tabular-nums lg:flex">
            <span
              className={`h-2 w-2 rounded-full ${
                couponOk ? 'bg-emerald-400' : 'bg-amber-400'
              }`}
            />
            <span className="text-[#A1A1AA]">
              {widthMm.toFixed(0)}×{heightMm.toFixed(0)}mm
            </span>
            {status?.lceda?.ready && <span className="text-[#52525B]">· EDA 就绪</span>}
          </div>

          {buildResult && (
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className="flex cursor-pointer items-center gap-1 rounded-md bg-emerald-500/15 px-2.5 py-1 font-mono text-[12px] text-emerald-300 hover:bg-emerald-500/25"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              DRC={buildResult.drc_errors ?? 0}
            </button>
          )}

          <button
            type="button"
            onClick={() => setShortcutsOpen((v) => !v)}
            title="键盘快捷键 (?)"
            className={`cursor-pointer rounded-md p-1.5 transition-colors ${
              shortcutsOpen
                ? 'bg-[#28282F] text-[#F2F2F5]'
                : 'text-[#8E8E98] hover:bg-[#23232A] hover:text-[#F2F2F5]'
            }`}
          >
            <Keyboard className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={handleBuildProject}
            disabled={building}
            className="flex cursor-pointer items-center gap-1.5 rounded-lg bg-[#F2F2F5] px-3.5 py-1.5 text-[13px] font-medium text-[#141416] transition-all hover:bg-white active:scale-[0.98] disabled:opacity-50"
          >
            {building ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ArrowUpRight className="h-3.5 w-3.5" />
            )}
            <span>导出 .eprj3</span>
          </button>

          <button
            type="button"
            onClick={toggleRightPanel}
            title={rightCollapsed ? '展开参数栏 (])' : '收起参数栏 (])'}
            className={`cursor-pointer rounded-md p-1.5 transition-colors ${
              rightCollapsed
                ? 'bg-[#28282F] text-[#F2F2F5]'
                : 'text-[#8E8E98] hover:bg-[#23232A] hover:text-[#F2F2F5]'
            }`}
          >
            <PanelRight className="h-4 w-4" />
          </button>
        </div>

        {/* Minimal Monochrome Keyboard Shortcuts Popover */}
        <AnimatePresence>
          {shortcutsOpen && (
            <motion.div
              initial={{ opacity: 0, y: 6, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 4, scale: 0.97 }}
              transition={{ duration: 0.14 }}
              className="absolute top-13 right-4 z-50 w-64 rounded-xl border border-[#32323B] bg-[#1A1A1F] p-4 shadow-2xl"
            >
              <div className="mb-3 text-[13px] font-medium text-[#F2F2F5]">快捷键</div>
              <div className="space-y-2 text-[12px] text-[#A1A1AA]">
                {[
                  ['1 / 2 / 3', '切换 3D / 2D / 节点流'],
                  ['Space', '翻转正反面'],
                  ['E', '5 层实体爆破'],
                  ['R', '展台缓慢自转'],
                  ['[ / ]', '收起或展开左右栏'],
                  ['双击 3D', '重置最佳机位'],
                ].map(([k, desc]) => (
                  <div key={k} className="flex items-center justify-between">
                    <span>{desc}</span>
                    <kbd className="rounded border border-[#34343D] bg-[#121214] px-1.5 py-0.5 font-mono text-[11px] text-[#D4D4DC]">
                      {k}
                    </kbd>
                  </div>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </header>

      {/* Resizable 3-Pane Desktop Studio */}
      <main className="min-h-0 flex-1 overflow-hidden">
        <Group orientation="horizontal" className="h-full w-full">
          <Panel
            id="left-rail"
            panelRef={leftPanelRef}
            defaultSize={272}
            minSize={220}
            maxSize={420}
            collapsible
            collapsedSize={0}
            onResize={(sz) => setLeftCollapsed(sz.inPixels < 20)}
          >
            <AssetHistoryRail
              demos={demos}
              activeDemoId={activeDemoId}
              onSelectDemo={handleSelectDemo}
              frontThumb={layers.front_cutout}
              backThumb={layers.back_cutout}
              frontLabel={frontLabel}
              backLabel={backFileLabel}
              onUploadFile={handleUploadFile}
              history={history}
              activeSnapshotId={activeSnapshotId}
              onSelectSnapshot={handleSelectSnapshot}
            />
          </Panel>

          <Separator className="studio-resize-handle" />

          <Panel id="center-stage" minSize="40%">
            <div className="flex h-full w-full overflow-hidden">
              {viewMode === '3d' && (
                <PcbViewport3D
                  presetId={presetId}
                  shape={shape}
                  widthMm={widthMm}
                  heightMm={heightMm}
                  thicknessMm={thicknessMm}
                  cornerRadiusMm={cornerRadiusMm}
                  layers={layers}
                  hasBack={hasBack}
                  isRendering={isRendering}
                  externalFlipSeq={flipSeq}
                  externalExplodeToggleSeq={explodeSeq}
                  externalTurntableToggleSeq={turntableSeq}
                />
              )}

              {viewMode === '2d' && (
                <CadInspector2D
                  presetId={presetId}
                  frontPath={frontPath}
                  backPath={backPath}
                  activeSide={activeSide}
                  onChangeActiveSide={(s) => setActiveSide(s)}
                  shape={shape}
                  cornerRadiusMm={cornerRadiusMm}
                  widthMm={widthMm}
                  heightMm={heightMm}
                  artScale={currentSideGold.artScale}
                  artOffsetX={currentSideGold.artOffsetX}
                  artOffsetY={currentSideGold.artOffsetY}
                  textOverlays={currentSideGold.textOverlays}
                  onMoveTextOverlay={(id, xNorm, yNorm) => {
                    const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                    const base = side === 'back' ? backGold : frontGold;
                    const nextTexts = base.textOverlays.map((t) =>
                      t.id === id ? { ...t, x_norm: xNorm, y_norm: yNorm } : t
                    );
                    const nextSide: SideGoldConfig = { ...base, textOverlays: nextTexts };
                    if (side === 'back') setBackGold(nextSide);
                    else setFrontGold(nextSide);
                    void runLivePreview(undefined, undefined, `${frontLabel} · 文字排版`, {
                      frontGold: side === 'front' ? nextSide : frontGold,
                      backGold: side === 'back' ? nextSide : backGold,
                    });
                  }}
                  layers={layers}
                  hasBack={hasBack}
                  showOrderId={showOrderId}
                  orderIdCorner={orderIdCorner}
                  onToggleOrderId={() => setShowOrderId((v) => !v)}
                  onChangeOrderIdCorner={setOrderIdCorner}
                  externalFlipSeq={flipSeq}
                  onPickGoldRgb={(side, rgb) => {
                    const nextSide: SideGoldConfig = {
                      ...(side === 'back' ? backGold : frontGold),
                      goldTargetRgb: rgb,
                    };
                    if (side === 'back') setBackGold(nextSide);
                    else setFrontGold(nextSide);
                    void runLivePreview(
                      undefined,
                      undefined,
                      `${frontLabel} · ${side === 'back' ? '背面' : '正面'}吸管`,
                      {
                        frontGold: side === 'front' ? nextSide : frontGold,
                        backGold: side === 'back' ? nextSide : backGold,
                      }
                    );
                  }}
                  onCommitMasks={(side, bundle) => {
                    const nextSide: SideGoldConfig = {
                      ...(side === 'back' ? backGold : frontGold),
                      goldAddMaskB64: bundle.goldAdd,
                      goldEraseMaskB64: bundle.goldErase,
                      blackAddMaskB64: bundle.blackAdd,
                      whiteAddMaskB64: bundle.whiteAdd,
                    };
                    if (side === 'back') setBackGold(nextSide);
                    else setFrontGold(nextSide);
                    void runLivePreview(
                      undefined,
                      undefined,
                      `${frontLabel} · ${side === 'back' ? '背面' : '正面'}三材质编辑`,
                      {
                        frontGold: side === 'front' ? nextSide : frontGold,
                        backGold: side === 'back' ? nextSide : backGold,
                      }
                    );
                  }}
                  onClearAllGoldEdits={(side) => {
                    const nextSide: SideGoldConfig = {
                      ...(side === 'back' ? backGold : frontGold),
                      goldTargetRgb: null,
                      goldAddMaskB64: null,
                      goldEraseMaskB64: null,
                      blackAddMaskB64: null,
                      whiteAddMaskB64: null,
                    };
                    if (side === 'back') setBackGold(nextSide);
                    else setFrontGold(nextSide);
                    void runLivePreview(
                      undefined,
                      undefined,
                      `${frontLabel} · 清空${side === 'back' ? '背面' : '正面'}手动层`,
                      {
                        frontGold: side === 'front' ? nextSide : frontGold,
                        backGold: side === 'back' ? nextSide : backGold,
                      }
                    );
                    toast(`已清空${side === 'back' ? '背面' : '正面'}选物与手绘修正`);
                  }}
                  hasManualGoldEdits={Boolean(
                    currentSideGold.goldTargetRgb ||
                      currentSideGold.goldAddMaskB64 ||
                      currentSideGold.goldEraseMaskB64 ||
                      currentSideGold.blackAddMaskB64 ||
                      currentSideGold.whiteAddMaskB64
                  )}
                  goldToolRequestSeq={goldToolRequestSeq}
                />
              )}

              {viewMode === 'pipeline' && (
                <WorkflowCanvas
                  presetId={presetId}
                  onSelectPreset={(p) => {
                    const nextThick =
                      p === 'cyber_translucent' ? 0.8 : thicknessMm === 0.8 ? 1.6 : thicknessMm;
                    setPresetId(p);
                    setThicknessMm(nextThick);
                    runLivePreview(undefined, undefined, `${frontLabel} · ${p}`, {
                      preset: p,
                      thickness: nextThick,
                    });
                  }}
                  widthMm={widthMm}
                  heightMm={heightMm}
                  thicknessMm={thicknessMm}
                  minFeatureMm={minFeatureMm}
                  shape={shape}
                  addHole={addHole}
                  showOrderId={showOrderId}
                  onChangeShape={(s) => {
                    setShape(s);
                    setDirty(true);
                  }}
                  onChangeAddHole={(v) => {
                    setAddHole(v);
                    setDirty(true);
                  }}
                  onToggleOrderId={() => setShowOrderId((v) => !v)}
                  layers={layers}
                  frontLabel={frontLabel}
                  auditScore={auditScore}
                  summary={summary}
                  isRendering={isRendering}
                  comfyOnline={Boolean(status?.comfyui_novel_studio_online)}
                  onUploadFile={handleUploadFile}
                  onRunPreview={() => runLivePreview()}
                  onRunBuild={handleBuildProject}
                  onCompilePrompt={handleCompilePrompt}
                />
              )}
            </div>
          </Panel>

          <Separator className="studio-resize-handle" />

          <Panel
            id="right-inspector"
            panelRef={rightPanelRef}
            defaultSize={312}
            minSize={260}
            maxSize={440}
            collapsible
            collapsedSize={0}
            onResize={(sz) => setRightCollapsed(sz.inPixels < 20)}
          >
            <PrepressInspector
              presetId={presetId}
              onSelectPreset={(p) => {
                const nextThick =
                  p === 'cyber_translucent' ? 0.8 : thicknessMm === 0.8 ? 1.6 : thicknessMm;
                setPresetId(p);
                setThicknessMm(nextThick);
                runLivePreview(undefined, undefined, `${frontLabel} · ${p}`, {
                  preset: p,
                  thickness: nextThick,
                });
              }}
              activeSide={activeSide}
              hasBack={hasBack && Boolean(backPath)}
              onChangeActiveSide={(s) => setActiveSide(s)}
              goldStrategy={currentSideGold.goldStrategy}
              onSelectGoldStrategy={(g) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const targetPath = side === 'back' && backPath ? backPath : frontPath;
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, goldStrategy: g, goldTargetRgb: null };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);

                if (g === 'palette_map') {
                  if (base.paletteSwatches.length === 0) {
                    void loadDominantPalette(side, targetPath, base.paletteK, widthMm, heightMm, shape, true);
                  } else {
                    void runLivePreview(
                      undefined,
                      undefined,
                      `${frontLabel} · ${side === 'back' ? '背面' : '正面'}调色板`,
                      {
                        frontGold: side === 'front' ? nextSide : frontGold,
                        backGold: side === 'back' ? nextSide : backGold,
                      }
                    );
                  }
                } else {
                  void runLivePreview(
                    undefined,
                    undefined,
                    `${frontLabel} · ${side === 'back' ? '背面' : '正面'} ${g}`,
                    {
                      frontGold: side === 'front' ? nextSide : frontGold,
                      backGold: side === 'back' ? nextSide : backGold,
                    }
                  );
                }
              }}
              goldTargetRgb={currentSideGold.goldTargetRgb}
              goldTolerance={currentSideGold.goldTolerance}
              onChangeGoldTolerance={(tol) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, goldTolerance: tol };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (base.goldTargetRgb) {
                  void runLivePreview(undefined, undefined, `${frontLabel} · 吸管沉金`, {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  });
                }
              }}
              onClearGoldTarget={() => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, goldTargetRgb: null };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · ${base.goldStrategy}`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              hasManualGoldEdits={Boolean(
                currentSideGold.goldAddMaskB64 ||
                  currentSideGold.goldEraseMaskB64 ||
                  currentSideGold.blackAddMaskB64 ||
                  currentSideGold.whiteAddMaskB64
              )}
              onClearManualGoldEdits={() => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = {
                  ...base,
                  goldAddMaskB64: null,
                  goldEraseMaskB64: null,
                  blackAddMaskB64: null,
                  whiteAddMaskB64: null,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 重置手动层`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
                toast(`已清空${side === 'back' ? '背面' : '正面'}三材质选物与手绘`);
              }}
              onJumpTo2dGoldTools={() => {
                setViewMode('2d');
                setGoldToolRequestSeq((s) => s + 1);
              }}
              paletteK={currentSideGold.paletteK}
              paletteSwatches={currentSideGold.paletteSwatches}
              paletteMap={currentSideGold.paletteMap}
              paletteLoading={paletteLoading}
              onChangePaletteK={(k) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const targetPath = side === 'back' && backPath ? backPath : frontPath;
                void loadDominantPalette(side, targetPath, k, widthMm, heightMm, shape, true);
              }}
              onChangePaletteMaterial={(idx, mat) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextMap = [...base.paletteMap];
                while (nextMap.length < base.paletteSwatches.length) {
                  nextMap.push(base.paletteSwatches[nextMap.length]?.default_material || 'white');
                }
                nextMap[idx] = mat;
                const nextSide: SideGoldConfig = {
                  ...base,
                  goldStrategy: 'palette_map',
                  paletteMap: nextMap,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(
                  undefined,
                  undefined,
                  `${frontLabel} · ${side === 'back' ? '背面' : '正面'}调色板`,
                  {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  }
                );
              }}
              onResetPaletteMap={() => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const defaults = base.paletteSwatches.map((s) => s.default_material);
                const nextSide: SideGoldConfig = {
                  ...base,
                  goldStrategy: 'palette_map',
                  paletteMap: defaults,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 默认调色板`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              toneThresholds={currentSideGold.toneThresholds}
              onChangeToneThresholds={(nextT, commit) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = {
                  ...base,
                  goldStrategy: 'tone_5_level',
                  toneThresholds: nextT,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (commit) {
                  void runLivePreview(
                    undefined,
                    undefined,
                    `${frontLabel} · ${side === 'back' ? '背面' : '正面'}五阶`,
                    {
                      frontGold: side === 'front' ? nextSide : frontGold,
                      backGold: side === 'back' ? nextSide : backGold,
                    }
                  );
                }
              }}
              preserveLineart={currentSideGold.preserveLineart}
              onTogglePreserveLineart={(v) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, preserveLineart: v };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 线稿保护`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              shadowDepth={currentSideGold.shadowDepth}
              lineWeight={currentSideGold.lineWeight}
              invertBw={currentSideGold.invertBw}
              artScale={currentSideGold.artScale}
              onChangeShadowDepth={(v, commit) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, shadowDepth: v };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (commit) {
                  void runLivePreview(undefined, undefined, `${frontLabel} · 暗部压黑 ${v}`, {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  });
                }
              }}
              onChangeLineWeight={(v, commit) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, lineWeight: v };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (commit) {
                  void runLivePreview(undefined, undefined, `${frontLabel} · 线条 ${v}×`, {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  });
                }
              }}
              onToggleInvertBw={(v) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, invertBw: v };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 黑白反相`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              onChangeArtScale={(v, commit) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = { ...base, artScale: v };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (commit) {
                  void runLivePreview(undefined, undefined, `${frontLabel} · 构图缩放`, {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  });
                }
              }}
              onResetFraming={() => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = {
                  ...base,
                  artScale: 1.0,
                  artOffsetX: 0.0,
                  artOffsetY: 0.0,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 重置构图`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              focalCandidates={
                focalCandidatesBySide[activeSide === 'back' && backPath ? 'back' : 'front']
              }
              focalLoading={focalLoading}
              onDetectFocalPoints={async () => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const targetPath = side === 'back' && backPath ? backPath : frontPath;
                const base = side === 'back' ? backGold : frontGold;
                setFocalLoading(true);
                try {
                  const resp = await fetch('/api/ai/focal_points', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                      front_path: targetPath,
                      width_mm: widthMm,
                      height_mm: heightMm,
                      shape,
                      corner_radius_mm: cornerRadiusMm,
                      art_scale: base.artScale,
                      art_offset_x: base.artOffsetX,
                      art_offset_y: base.artOffsetY,
                    }),
                  });
                  if (!resp.ok) {
                    toast.error('AI 吸睛点识别失败');
                    return;
                  }
                  const data = await resp.json();
                  const cands = (data.candidates || []) as FocalCandidate[];
                  setFocalCandidatesBySide((prev) => ({ ...prev, [side]: cands }));
                  if (cands.length === 0) {
                    toast('未检测到明显高亮吸睛点，可直接用 2D MobileSAM 点选');
                  } else {
                    toast.success(`已识别 ${cands.length} 个吸睛候选区域`);
                  }
                } finally {
                  setFocalLoading(false);
                }
              }}
              onApplyFocalCandidate={async (cand, mat) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const merged = await unionMaskB64(
                  mat === 'gold'
                    ? base.goldAddMaskB64
                    : mat === 'black'
                      ? base.blackAddMaskB64
                      : base.whiteAddMaskB64,
                  cand.mask_b64
                );
                const nextSide: SideGoldConfig = {
                  ...base,
                  goldAddMaskB64: mat === 'gold' ? merged : base.goldAddMaskB64,
                  blackAddMaskB64: mat === 'black' ? merged : base.blackAddMaskB64,
                  whiteAddMaskB64: mat === 'white' ? merged : base.whiteAddMaskB64,
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · ${cand.label}`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
                toast.success(`已将「${cand.label}」应用为${mat === 'gold' ? '沉金' : mat === 'white' ? '白油' : '纯黑'}`);
              }}
              textOverlays={currentSideGold.textOverlays}
              onAddTextOverlay={(text: string, material: TextMaterial, vertical: boolean) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const newItem: TextOverlayItem = {
                  id: `txt_${Date.now()}`,
                  text,
                  x_norm: vertical ? 0.14 : 0.5,
                  y_norm: vertical ? 0.32 : 0.12,
                  font_size_mm: 6.5,
                  vertical,
                  material,
                };
                const nextSide: SideGoldConfig = {
                  ...base,
                  textOverlays: [...base.textOverlays, newItem],
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 文字 ${text}`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
                toast.success('已添加文字层（切到 2D 检视可直接拖拽位置）');
              }}
              onUpdateTextOverlay={(id, patch, commit) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextTexts = base.textOverlays.map((t) =>
                  t.id === id ? { ...t, ...patch } : t
                );
                const nextSide: SideGoldConfig = { ...base, textOverlays: nextTexts };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                if (commit) {
                  void runLivePreview(undefined, undefined, `${frontLabel} · 文字调整`, {
                    frontGold: side === 'front' ? nextSide : frontGold,
                    backGold: side === 'back' ? nextSide : backGold,
                  });
                }
              }}
              onRemoveTextOverlay={(id) => {
                const side: EditSide = activeSide === 'back' && backPath ? 'back' : 'front';
                const base = side === 'back' ? backGold : frontGold;
                const nextSide: SideGoldConfig = {
                  ...base,
                  textOverlays: base.textOverlays.filter((t) => t.id !== id),
                };
                if (side === 'back') setBackGold(nextSide);
                else setFrontGold(nextSide);
                void runLivePreview(undefined, undefined, `${frontLabel} · 移除文字`, {
                  frontGold: side === 'front' ? nextSide : frontGold,
                  backGold: side === 'back' ? nextSide : backGold,
                });
              }}
              widthMm={widthMm}
              heightMm={heightMm}
              thicknessMm={thicknessMm}
              cornerRadiusMm={cornerRadiusMm}
              minFeatureMm={minFeatureMm}
              shape={shape}
              addHole={addHole}
              holeDia={holeDia}
              backLabel={backLabel}
              showOrderId={showOrderId}
              onChangeWidth={(v) => {
                setWidthMm(v);
                setDirty(true);
              }}
              onChangeHeight={(v) => {
                setHeightMm(v);
                setDirty(true);
              }}
              onChangeThickness={(v) => {
                setThicknessMm(v);
                setDirty(false);
              }}
              onChangeRadius={(v) => {
                setCornerRadiusMm(v);
                setDirty(true);
              }}
              onChangeMinFeature={(v) => {
                setMinFeatureMm(v);
                setDirty(true);
              }}
              onChangeShape={(s) => {
                setShape(s);
                runLivePreview(undefined, undefined, `${frontLabel} · ${s}`, { shape: s });
              }}
              onChangeAddHole={(v) => {
                setAddHole(v);
                setDirty(true);
              }}
              onChangeHoleDia={(v) => {
                setHoleDia(v);
                setDirty(true);
              }}
              onChangeBackLabel={setBackLabel}
              onToggleOrderId={() => setShowOrderId((v) => !v)}
              onAutoFixCoupon={handleAutoFixCoupon}
              onSwapOrientation={() => {
                const nw = heightMm;
                const nh = widthMm;
                setWidthMm(nw);
                setHeightMm(nh);
                runLivePreview(undefined, undefined, `${frontLabel} (${nw}×${nh})`, {
                  w: nw,
                  h: nh,
                });
              }}
              onApplyPreview={() => runLivePreview()}
              onJumpToAiWorkflow={() => setViewMode('pipeline')}
              onSwitchToColorSilk={() => {
                setPresetId('white_color_silk');
                setThicknessMm(1.6);
                runLivePreview(undefined, undefined, `${frontLabel} · 白油彩印`, {
                  w: widthMm,
                  h: heightMm,
                  preset: 'white_color_silk',
                });
              }}
              isRendering={isRendering}
              dirty={dirty}
              auditScore={auditScore}
              complexity={frontComplexity}
            />
          </Panel>
        </Group>
      </main>

      <BuildDrawer
        open={drawerOpen}
        building={building}
        result={buildResult}
        error={buildError}
        onClose={() => setDrawerOpen(false)}
        onOpenInLceda={handleOpenInLceda}
      />
    </div>
  );
}
