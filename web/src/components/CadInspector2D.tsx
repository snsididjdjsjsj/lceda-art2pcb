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
import type { BoardShape, CraftPresetId, EditSide, LayerUrls, OrderIdCorner, SamPoint } from '../types';

type Tool2D = 'pan' | 'sam' | 'eyedropper' | 'brush' | 'eraser';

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
  layers: LayerUrls;
  hasBack: boolean;
  showOrderId: boolean;
  orderIdCorner: OrderIdCorner;
  onToggleOrderId: () => void;
  onChangeOrderIdCorner: (c: OrderIdCorner) => void;
  externalFlipSeq: number;
  onPickGoldRgb: (side: EditSide, rgb: [number, number, number]) => void;
  onCommitGoldMasks: (side: EditSide, addB64: string | null, eraseB64: string | null) => void;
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
  layers,
  hasBack,
  showOrderId,
  orderIdCorner,
  onToggleOrderId,
  onChangeOrderIdCorner,
  externalFlipSeq,
  onPickGoldRgb,
  onCommitGoldMasks,
  onClearAllGoldEdits,
  hasManualGoldEdits,
  goldToolRequestSeq,
}) => {
  const boardRef = useRef<HTMLDivElement>(null);
  const masksRef = useRef<{
    front: { add: HTMLCanvasElement | null; erase: HTMLCanvasElement | null };
    back: { add: HTMLCanvasElement | null; erase: HTMLCanvasElement | null };
  }>({
    front: { add: null, erase: null },
    back: { add: null, erase: null },
  });
  const displayCanvasRef = useRef<HTMLCanvasElement>(null);
  const srcImgRef = useRef<HTMLImageElement | null>(null);

  const side = activeSide;
  const setSide = (next: EditSide | ((prev: EditSide) => EditSide)) => {
    const resolved = typeof next === 'function' ? next(activeSide) : next;
    onChangeActiveSide(resolved);
  };
  const [tool, setTool] = useState<Tool2D>('pan');
  const [brushMm, setBrushMm] = useState(5.0);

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
    masksRef.current.front = { add: makeCanvas(), erase: makeCanvas() };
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
    masksRef.current.back = { add: makeCanvas(), erase: makeCanvas() };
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
    const { add: addC, erase: erC } = masksRef.current[targetSide];
    if (!disp || !addC || !erC) return;
    if (disp.width !== boardW || disp.height !== boardH) {
      disp.width = boardW;
      disp.height = boardH;
    }
    const ctx = disp.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, disp.width, disp.height);
    ctx.save();
    ctx.globalAlpha = 0.28;
    ctx.drawImage(addC, 0, 0);
    ctx.drawImage(erC, 0, 0);
    ctx.restore();
  };

  // Refresh overlay whenever switching front/back or clearing edits
  useEffect(() => {
    if (!hasManualGoldEdits) {
      masksRef.current[activeEditSide].add?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
      masksRef.current[activeEditSide].erase?.getContext('2d')?.clearRect(0, 0, boardW, boardH);
    }
    redrawOverlayPreview(activeEditSide);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasManualGoldEdits, activeEditSide, boardW, boardH]);

  const getLocalBoardPt = (clientX: number, clientY: number) => {
    if (!boardRef.current) return null;
    const rect = boardRef.current.getBoundingClientRect();
    const x = ((clientX - rect.left) / rect.width) * boardW;
    const y = ((clientY - rect.top) / rect.height) * boardH;
    return { x, y, normX: (clientX - rect.left) / rect.width, normY: (clientY - rect.top) / rect.height };
  };

  const paintStrokeAt = (x: number, y: number, prev: { x: number; y: number } | null) => {
    const { add: addC, erase: erC } = masksRef.current[activeEditSide];
    if (!addC || !erC) return;
    const pxPerMm = boardW / Math.max(10, widthMm);
    const radiusPx = Math.max(3, (brushMm * pxPerMm) / 2);

    const isAdd = tool === 'brush';
    const targetCtx = (isAdd ? addC : erC).getContext('2d')!;
    const oppositeCtx = (isAdd ? erC : addC).getContext('2d')!;

    // Draw stroke on target mask
    targetCtx.save();
    targetCtx.strokeStyle = isAdd ? '#E5BE4B' : '#F87171';
    targetCtx.fillStyle = isAdd ? '#E5BE4B' : '#F87171';
    targetCtx.lineWidth = radiusPx * 2;
    targetCtx.lineCap = 'round';
    targetCtx.lineJoin = 'round';
    targetCtx.beginPath();
    if (prev) {
      targetCtx.moveTo(prev.x, prev.y);
      targetCtx.lineTo(x, y);
      targetCtx.stroke();
    } else {
      targetCtx.arc(x, y, radiusPx, 0, Math.PI * 2);
      targetCtx.fill();
    }
    targetCtx.restore();

    // Clear overlapping pixels from opposite mask so brush & eraser cleanly override each other
    oppositeCtx.save();
    oppositeCtx.globalCompositeOperation = 'destination-out';
    oppositeCtx.lineWidth = radiusPx * 2;
    oppositeCtx.lineCap = 'round';
    oppositeCtx.beginPath();
    if (prev) {
      oppositeCtx.moveTo(prev.x, prev.y);
      oppositeCtx.lineTo(x, y);
      oppositeCtx.stroke();
    } else {
      oppositeCtx.arc(x, y, radiusPx, 0, Math.PI * 2);
      oppositeCtx.fill();
    }
    oppositeCtx.restore();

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

  const applySamSelectionToGold = (mode: 'add' | 'erase') => {
    const targetSide = activeEditSide;
    const { add: addC, erase: erC } = masksRef.current[targetSide];
    if (!samMaskB64 || !addC || !erC) return;
    const maskImg = new Image();
    maskImg.onload = () => {
      const cur = masksRef.current[targetSide];
      if (!cur.add || !cur.erase) return;

      // Convert grayscale mask PNG (black/white) into alpha-masked tint canvas so destination-out works!
      const tmp = document.createElement('canvas');
      tmp.width = boardW;
      tmp.height = boardH;
      const tctx = tmp.getContext('2d')!;
      tctx.drawImage(maskImg, 0, 0, boardW, boardH);
      const idata = tctx.getImageData(0, 0, boardW, boardH);
      const px = idata.data;
      const isAdd = mode === 'add';
      for (let i = 0; i < px.length; i += 4) {
        const v = px[i];
        if (v > 127) {
          px[i] = isAdd ? 229 : 248;
          px[i + 1] = isAdd ? 190 : 113;
          px[i + 2] = isAdd ? 75 : 113;
          px[i + 3] = 255;
        } else {
          px[i + 3] = 0;
        }
      }
      tctx.putImageData(idata, 0, 0);

      const targetCtx = (isAdd ? cur.add : cur.erase).getContext('2d')!;
      const oppositeCtx = (isAdd ? cur.erase : cur.add).getContext('2d')!;

      targetCtx.drawImage(tmp, 0, 0);
      oppositeCtx.save();
      oppositeCtx.globalCompositeOperation = 'destination-out';
      oppositeCtx.drawImage(tmp, 0, 0);
      oppositeCtx.restore();

      redrawOverlayPreview(targetSide);
      onCommitGoldMasks(targetSide, cur.add.toDataURL('image/png'), cur.erase.toDataURL('image/png'));
      setSamPoints([]);
      setSamOverlayUrl(null);
      setSamMaskB64(null);
      setSamMeta(null);
      const sideLabel = targetSide === 'front' ? '正面' : '背面';
      toast.success(
        isAdd ? `已将${sideLabel}选中对象转为沉金` : `已将${sideLabel}选中对象取消沉金`
      );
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
    if (paintingRef.current) {
      paintingRef.current = false;
      lastPtRef.current = null;
      const cur = masksRef.current[activeEditSide];
      const addB64 = cur.add ? cur.add.toDataURL('image/png') : null;
      const eraseB64 = cur.erase ? cur.erase.toDataURL('image/png') : null;
      onCommitGoldMasks(activeEditSide, addB64, eraseB64);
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
            <div className="mt-1 flex flex-col items-center gap-1 border-t border-[#2A2A32] pt-2 pb-1">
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
                  onClick={() => applySamSelectionToGold('add')}
                  className="flex cursor-pointer items-center gap-1 rounded-md bg-[#F2F2F5] px-2.5 py-1 font-medium text-[#141416] hover:bg-white"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>设为沉金</span>
                </button>
                <button
                  type="button"
                  onClick={() => applySamSelectionToGold('erase')}
                  className="flex cursor-pointer items-center gap-1 rounded-md border border-[#34343D] bg-[#222228] px-2.5 py-1 text-[#F2F2F5] hover:bg-[#2C2C34]"
                >
                  <Minus className="h-3.5 w-3.5" />
                  <span>取消沉金</span>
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
