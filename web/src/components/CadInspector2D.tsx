import React, { useEffect, useRef, useState } from 'react';
import {
  ZoomIn,
  ZoomOut,
  Maximize2,
  Columns2,
  Flame,
  Hash,
  Eye,
  EyeOff,
  FlipHorizontal2,
  MoveHorizontal,
  Hand,
  Wand2,
  Pipette,
  Paintbrush,
  Eraser,
  RotateCcw,
  Loader2,
  Plus,
  Minus,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import type {
  BoardShape,
  CraftPresetId,
  EditSide,
  LayerUrls,
  OrderIdCorner,
  SamPoint,
  TextOverlayItem,
} from '../types';

type Tool2D = 'pan' | 'sam' | 'eyedropper' | 'brush' | 'eraser';
type BrushMat = 'gold' | 'black' | 'white';

interface SideMaskBundle {
  goldAdd: string | null;
  goldErase: string | null;
  blackAdd: string | null;
  whiteAdd: string | null;
}

interface CadInspector2DProps {
  presetId: CraftPresetId;
  frontPath: string;
  backPath: string | null;
  activeSide: EditSide;
  onChangeActiveSide: (s: EditSide) => void;
  shape: BoardShape;
  cornerRadiusMm: number;
  widthMm: number;
  heightMm: number;
  artScale: number;
  artOffsetX: number;
  artOffsetY: number;
  textOverlays: TextOverlayItem[];
  onMoveTextOverlay: (id: string, xNorm: number, yNorm: number) => void;
  layers: LayerUrls;
  hasBack: boolean;
  showOrderId: boolean;
  orderIdCorner: OrderIdCorner;
  onToggleOrderId: () => void;
  onChangeOrderIdCorner: (c: OrderIdCorner) => void;
  externalFlipSeq: number;
  onPickGoldRgb: (side: EditSide, rgb: [number, number, number]) => void;
  onCommitMasks: (side: EditSide, bundle: SideMaskBundle) => void;
  onClearAllGoldEdits: (side: EditSide) => void;
  hasManualGoldEdits: boolean;
  goldToolRequestSeq: number;
}

export const CadInspector2D: React.FC<CadInspector2DProps> = ({
  presetId,
  frontPath,
  backPath,
  activeSide,
  onChangeActiveSide,
  shape,
  cornerRadiusMm,
  widthMm,
  heightMm,
  artScale,
  artOffsetX,
  artOffsetY,
  textOverlays,
  onMoveTextOverlay,
  layers,
  hasBack,
  showOrderId,
  orderIdCorner,
  onToggleOrderId,
  onChangeOrderIdCorner,
  externalFlipSeq,
  onPickGoldRgb,
  onCommitMasks,
  onClearAllGoldEdits,
  hasManualGoldEdits,
  goldToolRequestSeq,
}) => {
  const boardRef = useRef<HTMLDivElement>(null);
  const masksRef = useRef<{
    front: {
      goldAdd: HTMLCanvasElement | null;
      goldErase: HTMLCanvasElement | null;
      blackAdd: HTMLCanvasElement | null;
      whiteAdd: HTMLCanvasElement | null;
    };
    back: {
      goldAdd: HTMLCanvasElement | null;
      goldErase: HTMLCanvasElement | null;
      blackAdd: HTMLCanvasElement | null;
      whiteAdd: HTMLCanvasElement | null;
    };
  }>({
    front: { goldAdd: null, goldErase: null, blackAdd: null, whiteAdd: null },
    back: { goldAdd: null, goldErase: null, blackAdd: null, whiteAdd: null },
  });
  const displayCanvasRef = useRef<HTMLCanvasElement>(null);
  const srcImgRef = useRef<HTMLImageElement | null>(null);

  const side = activeSide;
  const setSide = (next: EditSide | ((prev: EditSide) => EditSide)) => {
    const resolved = typeof next === 'function' ? next(activeSide) : next;
    onChangeActiveSide(resolved);
  };
  const [tool, setTool] = useState<Tool2D>('pan');
  const [brushMat, setBrushMat] = useState<BrushMat>('gold');
  const [brushMm, setBrushMm] = useState(5.0);
  const [draggingTextId, setDraggingTextId] = useState<string | null>(null);
  const [dragTextPos, setDragTextPos] = useState<{ x: number; y: number } | null>(null);

  // MobileSAM interactive click-to-segment state
  const [samPoints, setSamPoints] = useState<SamPoint[]>([]);
  const [samLoading, setSamLoading] = useState(false);
  const [samOverlayUrl, setSamOverlayUrl] = useState<string | null>(null);
  const [samMaskB64, setSamMaskB64] = useState<string | null>(null);
  const [samMeta, setSamMeta] = useState<{ backend: string; iou: number; coverage: number } | null>(
    null
  );

  const [zoom, setZoom] = useState(1.0);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [draggingPan, setDraggingPan] = useState(false);
  const [draggingSplit, setDraggingSplit] = useState(false);
  const paintingRef = useRef(false);
  const lastPtRef = useRef<{ x: number; y: number } | null>(null);
  const dragStartRef = useRef({ x: 0, y: 0, panX: 0, panY: 0 });

  const [splitCompare, setSplitCompare] = useState(true);
  const [splitPct, setSplitPct] = useState(50);
  const [showDfmHeatmap, setShowDfmHeatmap] = useState(false);
  const [layerVis, setLayerVis] = useState({ silk: true, gold: true, substrate: true });
  const [cursorInfo, setCursorInfo] = useState<{
    mmX: number;
    mmY: number;
    pctX: number;
    pctY: number;
  } | null>(null);

  const isBack = side === 'back' && Boolean(layers.back_cutout);
  const activeEditSide: EditSide = isBack ? 'back' : 'front';
  const activeImagePath = isBack && backPath ? backPath : frontPath;
  const isBlackGoldEditable = presetId === 'black_gold_enig';

  useEffect(() => {
    if (externalFlipSeq === 0 || !hasBack) return;
    onChangeActiveSide(activeSide === 'front' ? 'back' : 'front');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalFlipSeq]);

  useEffect(() => {
    if (goldToolRequestSeq > 0 && presetId === 'black_gold_enig') {
      setTool('sam');
      setSplitCompare(true);
    }
  }, [goldToolRequestSeq, presetId]);

  // Reset active MobileSAM overlay when image or side changes
  useEffect(() => {
    setSamPoints([]);
    setSamOverlayUrl(null);
    setSamMaskB64(null);
    setSamMeta(null);
  }, [activeImagePath, activeEditSide]);

  const baseWidthPx = 560;
  const aspect = Math.max(0.4, Math.min(2.6, widthMm / Math.max(10, heightMm)));
  const boardW = aspect >= 1 ? baseWidthPx : Math.round(baseWidthPx * aspect);
  const boardH = aspect >= 1 ? Math.round(baseWidthPx / aspect) : baseWidthPx;

  const substrateUrl = isBack ? layers.back_substrate : layers.front_substrate;
  const goldUrl = isBack ? layers.back_gold : layers.front_gold;
  const silkUrl = isBack ? layers.back_silk : layers.front_silk;
  const sourceUrl = isBack ? layers.back_source : layers.front_source;
  const heatmapUrl = isBack ? layers.back_dfm_heatmap : layers.front_dfm_heatmap;

  // Keep per-side offscreen mask canvases initialized when source or board dimensions change
  useEffect(() => {
    const makeCanvas = () => {
      const c = document.createElement('canvas');
      c.width = boardW;
      c.height = boardH;
      return c;
    };
    masksRef.current.front = {
      goldAdd: makeCanvas(),
      goldErase: makeCanvas(),
      blackAdd: makeCanvas(),
      whiteAdd: makeCanvas(),
    };
    const disp = displayCanvasRef.current;
    if (disp) {
      disp.width = boardW;
      disp.height = boardH;
      disp.getContext('2d')?.clearRect(0, 0, boardW, boardH);
    }
  }, [boardW, boardH, frontPath]);

  useEffect(() => {
    const makeCanvas = () => {
      const c = document.createElement('canvas');
      c.width = boardW;
      c.height = boardH;
      return c;
    };
    masksRef.current.back = {
      goldAdd: makeCanvas(),
      goldErase: makeCanvas(),
      blackAdd: makeCanvas(),
      whiteAdd: makeCanvas(),
    };
  }, [boardW, boardH, backPath]);

  // Preload active side aligned source image for accurate eyedropper RGB sampling
  useEffect(() => {
    if (!sourceUrl) {
      srcImgRef.current = null;
      return;
    }
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = sourceUrl;
    img.onload = () => {
      srcImgRef.current = img;
    };
  }, [sourceUrl]);

  const redrawOverlayPreview = (targetSide: EditSide = activeEditSide) => {
    const disp = displayCanvasRef.current;
    const cur = masksRef.current[targetSide];
    if (!disp || !cur.goldAdd || !cur.goldErase || !cur.blackAdd || !cur.whiteAdd) return;
    if (disp.width !== boardW || disp.height !== boardH) {
      disp.width = boardW;
      disp.height = boardH;
    }
    const ctx = disp.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, disp.width, disp.height);
    ctx.save();
    ctx.globalAlpha = 0.24;
    ctx.drawImage(cur.goldAdd, 0, 0);
    ctx.drawImage(cur.goldErase, 0, 0);
    ctx.drawImage(cur.blackAdd, 0, 0);
    ctx.drawImage(cur.whiteAdd, 0, 0);
    ctx.restore();
  };

  // Refresh overlay whenever switching front/back or clearing edits
  useEffect(() => {
    const cur = masksRef.current[activeEditSide];
    if (!hasManualGoldEdits) {
      cur.goldAdd?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
      cur.goldErase?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
      cur.blackAdd?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
      cur.whiteAdd?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
    }
    redrawOverlayPreview(activeEditSide);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasManualGoldEdits, activeEditSide, boardW, boardH]);

  const exportMaskBundle = (targetSide: EditSide): SideMaskBundle => {
    const cur = masksRef.current[targetSide];
    return {
      goldAdd: cur.goldAdd ? cur.goldAdd.toDataURL('image/png') : null,
      goldErase: cur.goldErase ? cur.goldErase.toDataURL('image/png') : null,
      blackAdd: cur.blackAdd ? cur.blackAdd.toDataURL('image/png') : null,
      whiteAdd: cur.whiteAdd ? cur.whiteAdd.toDataURL('image/png') : null,
    };
  };

  const getLocalBoardPt = (clientX: number, clientY: number) => {
    if (!boardRef.current) return null;
    const rect = boardRef.current.getBoundingClientRect();
    const x = ((clientX - rect.left) / rect.width) * boardW;
    const y = ((clientY - rect.top) / rect.height) * boardH;
    return { x, y, normX: (clientX - rect.left) / rect.width, normY: (clientY - rect.top) / rect.height };
  };

  const paintStrokeAt = (x: number, y: number, prev: { x: number; y: number } | null) => {
    const cur = masksRef.current[activeEditSide];
    if (!cur.goldAdd || !cur.goldErase || !cur.blackAdd || !cur.whiteAdd) return;
    const pxPerMm = boardW / Math.max(10, widthMm);
    const radiusPx = Math.max(3, (brushMm * pxPerMm) / 2);

    const mode: 'gold' | 'black' | 'white' | 'erase_gold' =
      tool === 'eraser' ? 'erase_gold' : brushMat;
    const colorMap = {
      gold: '#E5BE4B',
      black: '#3F3F46',
      white: '#93C5FD',
      erase_gold: '#F87171',
    };
    const targetCanvas =
      mode === 'gold'
        ? cur.goldAdd
        : mode === 'black'
          ? cur.blackAdd
          : mode === 'white'
            ? cur.whiteAdd
            : cur.goldErase;
    const others = [cur.goldAdd, cur.goldErase, cur.blackAdd, cur.whiteAdd].filter(
      (c) => c !== targetCanvas
    );

    const drawPath = (ctx: CanvasRenderingContext2D) => {
      ctx.lineWidth = radiusPx * 2;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      if (prev) {
        ctx.moveTo(prev.x, prev.y);
        ctx.lineTo(x, y);
        ctx.stroke();
      } else {
        ctx.arc(x, y, radiusPx, 0, Math.PI * 2);
        ctx.fill();
      }
    };

    const targetCtx = targetCanvas.getContext('2d')!;
    targetCtx.save();
    targetCtx.strokeStyle = colorMap[mode];
    targetCtx.fillStyle = colorMap[mode];
    drawPath(targetCtx);
    targetCtx.restore();

    for (const oc of others) {
      const octx = oc.getContext('2d')!;
      octx.save();
      octx.globalCompositeOperation = 'destination-out';
      drawPath(octx);
      octx.restore();
    }

    redrawOverlayPreview();
  };

  const runSamSegment = async (nextPts: SamPoint[]) => {
    setSamPoints(nextPts);
    if (nextPts.length === 0) {
      setSamOverlayUrl(null);
      setSamMaskB64(null);
      setSamMeta(null);
      return;
    }
    setSamLoading(true);
    try {
      const resp = await fetch('/api/segment/point', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          front_path: activeImagePath,
          width_mm: widthMm,
          height_mm: heightMm,
          shape,
          corner_radius_mm: cornerRadiusMm,
          art_scale: artScale,
          art_offset_x: artOffsetX,
          art_offset_y: artOffsetY,
          points: nextPts,
        }),
      });
      if (!resp.ok) {
        toast.error('智能选物分割失败');
        return;
      }
      const data = await resp.json();
      if (data.ok) {
        setSamOverlayUrl(data.overlay_b64);
        setSamMaskB64(data.mask_b64);
        setSamMeta({
          backend: data.backend === 'mobilesam_onnx' ? 'MobileSAM' : '区域分割',
          iou: data.iou ?? 0,
          coverage: data.coverage_ratio ?? 0,
        });
      }
    } catch {
      toast.error('智能选物请求异常');
    } finally {
      setSamLoading(false);
    }
  };

  const applySamSelectionToMaterial = (mode: 'gold' | 'black' | 'white' | 'erase_gold') => {
    const targetSide = activeEditSide;
    const cur = masksRef.current[targetSide];
    if (!samMaskB64 || !cur.goldAdd || !cur.goldErase || !cur.blackAdd || !cur.whiteAdd) return;
    const maskImg = new Image();
    maskImg.onload = () => {
      const cset = masksRef.current[targetSide];
      if (!cset.goldAdd || !cset.goldErase || !cset.blackAdd || !cset.whiteAdd) return;

      const rgbMap: Record<typeof mode, [number, number, number]> = {
        gold: [229, 190, 75],
        black: [63, 63, 70],
        white: [147, 197, 253],
        erase_gold: [248, 113, 113],
      };
      const [cr, cg, cb] = rgbMap[mode];

      const tmp = document.createElement('canvas');
      tmp.width = boardW;
      tmp.height = boardH;
      const tctx = tmp.getContext('2d')!;
      tctx.drawImage(maskImg, 0, 0, boardW, boardH);
      const idata = tctx.getImageData(0, 0, boardW, boardH);
      const px = idata.data;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i] > 127) {
          px[i] = cr;
          px[i + 1] = cg;
          px[i + 2] = cb;
          px[i + 3] = 255;
        } else {
          px[i + 3] = 0;
        }
      }
      tctx.putImageData(idata, 0, 0);

      const targetCanvas =
        mode === 'gold'
          ? cset.goldAdd
          : mode === 'black'
            ? cset.blackAdd
            : mode === 'white'
              ? cset.whiteAdd
              : cset.goldErase;
      const others = [cset.goldAdd, cset.goldErase, cset.blackAdd, cset.whiteAdd].filter(
        (c) => c !== targetCanvas
      );

      targetCanvas.getContext('2d')!.drawImage(tmp, 0, 0);
      for (const oc of others) {
        const octx = oc.getContext('2d')!;
        octx.save();
        octx.globalCompositeOperation = 'destination-out';
        octx.drawImage(tmp, 0, 0);
        octx.restore();
      }

      redrawOverlayPreview(targetSide);
      onCommitMasks(targetSide, exportMaskBundle(targetSide));
      setSamPoints([]);
      setSamOverlayUrl(null);
      setSamMaskB64(null);
      setSamMeta(null);
      const sideLabel = targetSide === 'front' ? '正面' : '背面';
      const labelMap = {
        gold: '沉金',
        black: '纯黑阻焊',
        white: '白油留线稿',
        erase_gold: '取消沉金',
      };
      toast.success(`已将${sideLabel}选中区域设为「${labelMap[mode]}」`);
    };
    maskImg.src = samMaskB64;
  };

  const sampleEyedropperAt = (normX: number, normY: number) => {
    const img = srcImgRef.current;
    if (!img) {
      toast.warning('当前样例暂无原图可供吸管采样');
      return;
    }
    const tmp = document.createElement('canvas');
    tmp.width = img.naturalWidth;
    tmp.height = img.naturalHeight;
    const ctx = tmp.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(img, 0, 0);
    const px = Math.max(0, Math.min(img.naturalWidth - 1, Math.round(normX * img.naturalWidth)));
    const py = Math.max(0, Math.min(img.naturalHeight - 1, Math.round(normY * img.naturalHeight)));
    const d = ctx.getImageData(px, py, 1, 1).data;
    onPickGoldRgb(activeEditSide, [d[0], d[1], d[2]]);
    toast.success(
      `${activeEditSide === 'front' ? '正面' : '背面'}吸管已采样 RGB(${d[0]}, ${d[1]}, ${d[2]})`
    );
  };

  const handleWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.14 : 0.88;
    setZoom((z) => Math.max(0.45, Math.min(8.0, Number((z * factor).toFixed(2)))));
  };

  const updateSplitFromClientX = (clientX: number) => {
    if (!boardRef.current) return;
    const rect = boardRef.current.getBoundingClientRect();
    const pct = ((clientX - rect.left) / rect.width) * 100;
    setSplitPct(Math.max(0, Math.min(100, Math.round(pct))));
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest('[data-role="split-handle"]')) {
      e.stopPropagation();
      setDraggingSplit(true);
      updateSplitFromClientX(e.clientX);
      return;
    }

    if (isBlackGoldEditable && tool !== 'pan') {
      const pt = getLocalBoardPt(e.clientX, e.clientY);
      if (pt && pt.normX >= 0 && pt.normX <= 1 && pt.normY >= 0 && pt.normY <= 1) {
        if (tool === 'sam') {
          e.preventDefault();
          const label: 1 | 0 = e.button === 2 || e.altKey ? 0 : 1;
          void runSamSegment([...samPoints, { x: pt.normX, y: pt.normY, label }]);
          return;
        }
        if (tool === 'eyedropper') {
          sampleEyedropperAt(pt.normX, pt.normY);
          return;
        }
        paintingRef.current = true;
        lastPtRef.current = { x: pt.x, y: pt.y };
        paintStrokeAt(pt.x, pt.y, null);
        return;
      }
    }

    setDraggingPan(true);
    dragStartRef.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (draggingTextId) {
      const pt = getLocalBoardPt(e.clientX, e.clientY);
      if (pt) {
        setDragTextPos({
          x: Math.max(0.05, Math.min(0.95, pt.normX)),
          y: Math.max(0.05, Math.min(0.95, pt.normY)),
        });
      }
      return;
    }
    if (draggingSplit) {
      updateSplitFromClientX(e.clientX);
      return;
    }
    if (paintingRef.current) {
      const pt = getLocalBoardPt(e.clientX, e.clientY);
      if (pt) {
        paintStrokeAt(pt.x, pt.y, lastPtRef.current);
        lastPtRef.current = { x: pt.x, y: pt.y };
      }
      return;
    }
    if (draggingPan) {
      setPan({
        x: dragStartRef.current.panX + (e.clientX - dragStartRef.current.x),
        y: dragStartRef.current.panY + (e.clientY - dragStartRef.current.y),
      });
    }
  };

  const handlePointerUp = () => {
    if (draggingTextId && dragTextPos) {
      onMoveTextOverlay(draggingTextId, dragTextPos.x, dragTextPos.y);
      setDraggingTextId(null);
      setDragTextPos(null);
      return;
    }
    if (paintingRef.current) {
      paintingRef.current = false;
      lastPtRef.current = null;
      onCommitMasks(activeEditSide, exportMaskBundle(activeEditSide));
    }
    setDraggingPan(false);
    setDraggingSplit(false);
  };

  const handleBoardMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const rx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const ry = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    setCursorInfo({
      mmX: rx * widthMm,
      mmY: ry * heightMm,
      pctX: rx * 100,
      pctY: ry * 100,
    });
  };

  const orderBoxW = Math.max(40, (10.5 / Math.max(10, widthMm)) * boardW);
  const orderBoxH = Math.max(15, (2.4 / Math.max(10, heightMm)) * boardH);
  const orderPosClass: Record<OrderIdCorner, string> = {
    bottom_right: 'right-3 bottom-3',
    bottom_left: 'left-3 bottom-3',
    top_right: 'right-3 top-3',
    top_left: 'left-3 top-3',
  };

  const cycleCorner = () => {
    const order: OrderIdCorner[] = ['bottom_right', 'bottom_left', 'top_right', 'top_left'];
    const next = order[(order.indexOf(orderIdCorner) + 1) % order.length];
    onChangeOrderIdCorner(next);
  };

  const canvasCursor = draggingSplit
    ? 'cursor-ew-resize'
    : isBlackGoldEditable && tool !== 'pan'
      ? 'cursor-crosshair'
      : draggingPan
        ? 'cursor-grabbing'
        : 'cursor-grab';

  return (
    <div className="cad-grid-bg relative flex flex-1 flex-col overflow-hidden select-none">
      {/* Top 2D CAD Toolbar */}
      <div className="z-20 flex h-12 shrink-0 items-center justify-between border-b border-[#26262B] bg-[#18181B] px-4">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!hasBack}
            onClick={() => setSide((s) => (s === 'front' ? 'back' : 'front'))}
            className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#2F2F37] bg-[#222228] px-3 py-1.5 text-[13px] whitespace-nowrap text-[#F2F2F5] hover:bg-[#2C2C34] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <FlipHorizontal2 className="h-3.5 w-3.5" />
            <span>{isBack ? '背面' : '正面'}</span>
          </button>

          <button
            type="button"
            disabled={!sourceUrl}
            onClick={() => setSplitCompare((v) => !v)}
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] whitespace-nowrap transition-colors disabled:opacity-40 ${
              splitCompare && sourceUrl
                ? 'bg-[#F2F2F5] font-medium text-[#141416]'
                : 'text-[#A1A1AA] hover:bg-[#24242B] hover:text-[#F2F2F5]'
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            <span>卷帘对比</span>
          </button>

          <button
            type="button"
            onClick={() => setShowDfmHeatmap((v) => !v)}
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] whitespace-nowrap transition-colors ${
              showDfmHeatmap
                ? 'bg-rose-500/20 font-medium text-rose-300'
                : 'text-[#A1A1AA] hover:bg-[#24242B] hover:text-[#F2F2F5]'
            }`}
          >
            <Flame className="h-3.5 w-3.5" />
            <span>DFM 红区</span>
          </button>

          <button
            type="button"
            onClick={onToggleOrderId}
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] whitespace-nowrap transition-colors ${
              showOrderId
                ? 'bg-amber-500/15 font-medium text-amber-300'
                : 'text-[#A1A1AA] hover:bg-[#24242B] hover:text-[#F2F2F5]'
            }`}
          >
            <Hash className="h-3.5 w-3.5" />
            <span>客编避让</span>
          </button>
          {showOrderId && (
            <button
              type="button"
              onClick={cycleCorner}
              className="cursor-pointer rounded-md border border-[#2F2F37] px-2.5 py-1 text-[12px] whitespace-nowrap text-[#A1A1AA] hover:text-[#F2F2F5]"
            >
              换角
            </button>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {(
            [
              { k: 'silk', label: '丝印' },
              { k: 'gold', label: '沉金' },
              { k: 'substrate', label: '阻焊' },
            ] as const
          ).map((l) => {
            const on = layerVis[l.k];
            return (
              <button
                key={l.k}
                type="button"
                onClick={() => setLayerVis((p) => ({ ...p, [l.k]: !p[l.k] }))}
                className={`flex cursor-pointer items-center gap-1 rounded-md px-2.5 py-1 text-[12px] whitespace-nowrap ${
                  on ? 'bg-[#28282F] text-[#F2F2F5]' : 'text-[#65656E] line-through'
                }`}
              >
                {on ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                {l.label}
              </button>
            );
          })}

          <div className="mx-1 h-4 w-px bg-[#2E2E36]" />

          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.45, Number((z * 0.8).toFixed(2))))}
            className="cursor-pointer rounded-md p-1.5 text-[#A1A1AA] hover:bg-[#24242B] hover:text-white"
            aria-label="缩小"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="w-12 text-center font-mono text-[13px] tabular-nums text-[#F2F2F5]">
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(8.0, Number((z * 1.25).toFixed(2))))}
            className="cursor-pointer rounded-md p-1.5 text-[#A1A1AA] hover:bg-[#24242B] hover:text-white"
            aria-label="放大"
          >
            <ZoomIn className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => {
              setZoom(1.0);
              setPan({ x: 0, y: 0 });
            }}
            title="重置缩放"
            className="cursor-pointer rounded-md p-1.5 text-[#A1A1AA] hover:bg-[#24242B] hover:text-white"
          >
            <Maximize2 className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Left Floating Point-to-Gold Tool Rail (supports BOTH Front & Back!) */}
      {isBlackGoldEditable && (
        <div className="absolute top-16 left-4 z-30 flex flex-col items-center gap-1 rounded-xl border border-[#2F2F37] bg-[#18181C]/95 p-1.5 shadow-xl backdrop-blur-md">
          {(
            [
              { id: 'pan', label: '平移检视', icon: Hand },
              {
                id: 'sam',
                label: 'MobileSAM 智能选物（左键点物体加选，右键/Alt 排除）',
                icon: Wand2,
              },
              { id: 'eyedropper', label: '吸管选色转金', icon: Pipette },
              { id: 'brush', label: '涂金笔（精细微调）', icon: Paintbrush },
              { id: 'eraser', label: '擦金橡皮（精细微调）', icon: Eraser },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            const active = tool === item.id;
            return (
              <button
                key={item.id}
                type="button"
                title={item.label}
                onClick={() => {
                  setTool(item.id);
                  if (item.id === 'eyedropper' || item.id === 'sam') setSplitCompare(true);
                  if (item.id === 'brush' || item.id === 'eraser') setSplitCompare(false);
                }}
                className={`flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg transition-colors ${
                  active
                    ? 'bg-[#F2F2F5] text-[#141416]'
                    : 'text-[#A1A1AA] hover:bg-[#26262E] hover:text-[#F2F2F5]'
                }`}
              >
                <Icon className="h-4 w-4" />
              </button>
            );
          })}

          {(tool === 'brush' || tool === 'eraser') && (
            <div className="mt-1 flex flex-col items-center gap-1.5 border-t border-[#2A2A32] pt-2 pb-1">
              {tool === 'brush' && (
                <div className="flex flex-col gap-1">
                  {(
                    [
                      { id: 'gold', label: '金', bg: '#D4AF37', fg: '#141416' },
                      { id: 'black', label: '黑', bg: '#18181D', fg: '#F2F2F5' },
                      { id: 'white', label: '白', bg: '#F4F3EE', fg: '#141416' },
                    ] as const
                  ).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setBrushMat(m.id)}
                      className={`h-6 w-7 cursor-pointer rounded text-[11px] font-medium ${
                        brushMat === m.id ? 'ring-1 ring-white' : 'opacity-60 hover:opacity-100'
                      }`}
                      style={{ backgroundColor: m.bg, color: m.fg }}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              )}
              <span className="font-mono text-[10px] tabular-nums text-[#8E8E98]">
                {brushMm.toFixed(0)}mm
              </span>
              <input
                type="range"
                min={2}
                max={16}
                step={1}
                value={brushMm}
                onChange={(e) => setBrushMm(Number(e.target.value))}
                aria-label="笔刷直径"
                className="studio-range w-14"
              />
            </div>
          )}

          {hasManualGoldEdits && (
            <button
              type="button"
              title="清空当前面选物与手绘沉金"
              onClick={() => onClearAllGoldEdits(activeEditSide)}
              className="mt-1 flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border-t border-[#2A2A32] text-[#A1A1AA] hover:bg-[#26262E] hover:text-rose-300"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Infinite Pan & Zoom CAD Canvas */}
      <div
        onWheel={handleWheel}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
        onContextMenu={(e) => {
          if (isBlackGoldEditable && tool === 'sam') e.preventDefault();
        }}
        className={`relative flex flex-1 items-center justify-center overflow-hidden ${canvasCursor}`}
      >
        <div
          ref={boardRef}
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: 'center center',
            width: boardW,
            height: boardH,
          }}
          onMouseMove={handleBoardMouseMove}
          onMouseLeave={() => setCursorInfo(null)}
          className="relative shadow-[0_24px_64px_rgba(0,0,0,0.68)]"
        >
          <div className="pointer-events-none absolute -top-7 right-0 left-0 flex items-center justify-between font-mono text-[12px] text-[#8E8E98]">
            <span>0</span>
            <span>{widthMm.toFixed(1)} mm</span>
          </div>

          {/* Vector PCB Layers */}
          <div className="relative h-full w-full">
            {layerVis.substrate && substrateUrl && (
              <img
                src={substrateUrl}
                alt="阻焊层"
                draggable={false}
                className="absolute inset-0 h-full w-full object-contain"
              />
            )}
            {layerVis.gold && goldUrl && (
              <img
                src={goldUrl}
                alt="沉金层"
                draggable={false}
                className="absolute inset-0 h-full w-full object-contain"
              />
            )}
            {layerVis.silk && silkUrl && (
              <img
                src={silkUrl}
                alt="丝印层"
                draggable={false}
                className="absolute inset-0 h-full w-full object-contain"
              />
            )}
            {showDfmHeatmap && heatmapUrl && (
              <img
                src={heatmapUrl}
                alt="DFM 热力图"
                draggable={false}
                className="pointer-events-none absolute inset-0 h-full w-full object-contain opacity-90"
              />
            )}

            {/* Live Gold Brush / Eraser Preview Canvas */}
            <canvas
              ref={displayCanvasRef}
              className="pointer-events-none absolute inset-0 h-full w-full"
            />

            {/* MobileSAM Glowing Object Selection Overlay + Prompt Pins */}
            {samOverlayUrl && (
              <img
                src={samOverlayUrl}
                alt="MobileSAM 选区"
                draggable={false}
                className="pointer-events-none absolute inset-0 z-10 h-full w-full object-contain"
              />
            )}
            {samPoints.map((pt, idx) => (
              <span
                key={`${idx}-${pt.x}-${pt.y}`}
                style={{ left: `${pt.x * 100}%`, top: `${pt.y * 100}%` }}
                className={`pointer-events-none absolute z-20 flex h-4 w-4 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-white text-[10px] font-bold text-white shadow-md ${
                  pt.label === 1 ? 'bg-emerald-500' : 'bg-rose-500'
                }`}
              >
                {pt.label === 1 ? '+' : '−'}
              </span>
            ))}

            {/* Draggable Custom Typography Handles */}
            {textOverlays.map((item) => {
              const isDrag = draggingTextId === item.id;
              const pxX = (isDrag && dragTextPos ? dragTextPos.x : item.x_norm) * 100;
              const pxY = (isDrag && dragTextPos ? dragTextPos.y : item.y_norm) * 100;
              return (
                <div
                  key={item.id}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    setDraggingTextId(item.id);
                    setDragTextPos({ x: item.x_norm, y: item.y_norm });
                  }}
                  style={{ left: `${pxX}%`, top: `${pxY}%` }}
                  title="拖拽调整文字排版位置"
                  className="absolute z-25 -translate-x-1/2 -translate-y-1/2 cursor-move rounded border border-dashed border-amber-300/70 bg-black/45 px-2 py-0.5 text-[11px] font-medium whitespace-nowrap text-amber-200 backdrop-blur-[2px] hover:border-amber-200"
                >
                  {item.text}
                </div>
              );
            })}
          </div>

          {/* Precision CAD Cursor Crosshairs */}
          {cursorInfo && !draggingSplit && tool === 'pan' && (
            <>
              <div
                style={{ top: `${cursorInfo.pctY}%` }}
                className="pointer-events-none absolute right-0 left-0 z-10 h-px bg-white/12"
              />
              <div
                style={{ left: `${cursorInfo.pctX}%` }}
                className="pointer-events-none absolute top-0 bottom-0 z-10 w-px bg-white/12"
              />
            </>
          )}

          {/* Direct-Manipulation Original vs. PCB Curtain Wipe */}
          {splitCompare && sourceUrl && (
            <>
              <div
                className="pointer-events-none absolute inset-0 overflow-hidden"
                style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
              >
                <img
                  src={sourceUrl}
                  alt="原始输入图"
                  draggable={false}
                  className="h-full w-full object-contain"
                />
                <span className="absolute top-2.5 left-2.5 rounded-md bg-black/75 px-2 py-0.5 text-[12px] text-white">
                  原图
                </span>
              </div>
              <span className="pointer-events-none absolute top-2.5 right-2.5 rounded-md bg-black/75 px-2 py-0.5 text-[12px] text-[#F2F2F5]">
                PCB 实板
              </span>

              <div
                data-role="split-handle"
                style={{ left: `${splitPct}%` }}
                className="group absolute top-0 bottom-0 z-20 w-5 -translate-x-1/2 cursor-ew-resize"
              >
                <div className="mx-auto h-full w-0.5 bg-white/90 shadow-[0_0_8px_rgba(0,0,0,0.85)]" />
                <div className="absolute top-1/2 left-1/2 flex h-7 w-7 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-[#3A3A44] bg-[#18181C]/95 text-[#F2F2F5] shadow-lg transition-transform group-hover:scale-110">
                  <MoveHorizontal className="h-3.5 w-3.5" />
                </div>
              </div>
            </>
          )}

          {/* JLC Order ID Safe-Zone Footprint */}
          {showOrderId && (
            <div
              className={`pointer-events-none absolute z-10 flex items-center justify-center rounded-[2px] border border-dashed border-amber-400/90 bg-amber-500/20 font-mono text-[8px] font-semibold tracking-tight text-amber-200 ${orderPosClass[orderIdCorner]}`}
              style={{ width: orderBoxW, height: orderBoxH }}
            >
              JLCJLCJLCJLC
            </div>
          )}
        </div>

        {/* Floating MobileSAM Action Bar when an object is selected */}
        {(samLoading || samOverlayUrl) && isBlackGoldEditable && (
          <div className="absolute bottom-5 left-1/2 z-30 flex -translate-x-1/2 items-center gap-2 rounded-xl border border-[#363640] bg-[#18181C]/95 px-3 py-2 text-[12px] shadow-2xl backdrop-blur-md">
            {samLoading ? (
              <div className="flex items-center gap-2 px-2 text-[#D4D4DC]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>MobileSAM 语义抠取中…</span>
              </div>
            ) : (
              <>
                <span className="font-mono text-[#A1A1AA]">
                  {samMeta?.backend || 'MobileSAM'} ·{' '}
                  {((samMeta?.coverage ?? 0) * 100).toFixed(1)}%
                </span>
                <div className="h-4 w-px bg-[#2E2E36]" />
                <button
                  type="button"
                  onClick={() => applySamSelectionToMaterial('gold')}
                  className="flex cursor-pointer items-center gap-1 rounded-md bg-[#D4AF37] px-2.5 py-1 font-medium text-[#141416] hover:bg-[#E5C158]"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>沉金</span>
                </button>
                <button
                  type="button"
                  onClick={() => applySamSelectionToMaterial('black')}
                  className="flex cursor-pointer items-center gap-1 rounded-md border border-[#3A3A44] bg-[#141417] px-2 py-1 text-[#F2F2F5] hover:bg-[#222228]"
                >
                  <span>纯黑</span>
                </button>
                <button
                  type="button"
                  onClick={() => applySamSelectionToMaterial('white')}
                  className="flex cursor-pointer items-center gap-1 rounded-md bg-[#F2F2F5] px-2 py-1 font-medium text-[#141416] hover:bg-white"
                >
                  <span>白油</span>
                </button>
                <button
                  type="button"
                  onClick={() => applySamSelectionToMaterial('erase_gold')}
                  className="flex cursor-pointer items-center gap-1 rounded-md border border-[#34343D] bg-[#222228] px-2 py-1 text-[#F2F2F5] hover:bg-[#2C2C34]"
                >
                  <Minus className="h-3.5 w-3.5" />
                  <span>去金</span>
                </button>
                <button
                  type="button"
                  title="清除当前选区"
                  onClick={() => {
                    setSamPoints([]);
                    setSamOverlayUrl(null);
                    setSamMaskB64(null);
                    setSamMeta(null);
                  }}
                  className="cursor-pointer rounded-md p-1 text-[#8E8E98] hover:bg-[#26262E] hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </>
            )}
          </div>
        )}
      </div>

      {/* Bottom Telemetry Bar */}
      <div className="z-20 flex h-11 shrink-0 items-center justify-between border-t border-[#26262B] bg-[#18181B] px-5 text-[13px] text-[#A1A1AA]">
        <div className="flex items-center gap-4 font-mono tabular-nums">
          <span>
            {tool === 'sam'
              ? 'MobileSAM 智能选物：左键点击任意物体轮廓选中 · 右键/Alt 点选排除背景'
              : tool === 'eyedropper'
                ? '吸管模式：点击原图采样色彩映射沉金'
                : tool === 'brush'
                  ? '涂金笔：精细手绘增加沉金'
                  : tool === 'eraser'
                    ? '擦金橡皮：精细擦除误镀金'
                    : cursorInfo
                      ? `X ${cursorInfo.mmX.toFixed(1)} mm · Y ${cursorInfo.mmY.toFixed(1)} mm`
                      : '滚轮缩放 · 拖拽平移 · 左侧工具栏支持 MobileSAM 点选物体镀金'}
          </span>
        </div>

        {splitCompare && sourceUrl && (
          <div className="flex items-center gap-3">
            <span className="text-[13px] text-[#A1A1AA]">对比比例</span>
            <input
              type="range"
              min={0}
              max={100}
              value={splitPct}
              onChange={(e) => setSplitPct(Number(e.target.value))}
              aria-label="原图与实板对比滑块"
              className="studio-range w-36"
            />
            <span className="w-10 text-right font-mono tabular-nums text-[#F2F2F5]">
              {splitPct}%
            </span>
          </div>
        )}
      </div>
    </div>
  );
};
