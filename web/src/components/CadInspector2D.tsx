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
} from 'lucide-react';
import type { LayerUrls, OrderIdCorner } from '../types';

interface CadInspector2DProps {
  widthMm: number;
  heightMm: number;
  layers: LayerUrls;
  hasBack: boolean;
  showOrderId: boolean;
  orderIdCorner: OrderIdCorner;
  onToggleOrderId: () => void;
  onChangeOrderIdCorner: (c: OrderIdCorner) => void;
  externalFlipSeq: number;
}

export const CadInspector2D: React.FC<CadInspector2DProps> = ({
  widthMm,
  heightMm,
  layers,
  hasBack,
  showOrderId,
  orderIdCorner,
  onToggleOrderId,
  onChangeOrderIdCorner,
  externalFlipSeq,
}) => {
  const boardRef = useRef<HTMLDivElement>(null);

  const [side, setSide] = useState<'front' | 'back'>('front');
  const [zoom, setZoom] = useState(1.0);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [draggingPan, setDraggingPan] = useState(false);
  const [draggingSplit, setDraggingSplit] = useState(false);
  const dragStartRef = useRef({ x: 0, y: 0, panX: 0, panY: 0 });

  const [splitCompare, setSplitCompare] = useState(true);
  const [splitPct, setSplitPct] = useState(50);
  const [showDfmHeatmap, setShowDfmHeatmap] = useState(true);
  const [layerVis, setLayerVis] = useState({ silk: true, gold: true, substrate: true });
  const [cursorInfo, setCursorInfo] = useState<{
    mmX: number;
    mmY: number;
    pctX: number;
    pctY: number;
  } | null>(null);

  useEffect(() => {
    if (externalFlipSeq === 0 || !hasBack) return;
    setSide((s) => (s === 'front' ? 'back' : 'front'));
  }, [externalFlipSeq, hasBack]);

  const baseWidthPx = 580;
  const aspect = Math.max(0.4, Math.min(2.6, widthMm / Math.max(10, heightMm)));
  const boardW = aspect >= 1 ? baseWidthPx : Math.round(baseWidthPx * aspect);
  const boardH = aspect >= 1 ? Math.round(baseWidthPx / aspect) : baseWidthPx;

  const isBack = side === 'back' && Boolean(layers.back_cutout);
  const substrateUrl = isBack ? layers.back_substrate : layers.front_substrate;
  const goldUrl = isBack ? layers.back_gold : layers.front_gold;
  const silkUrl = isBack ? layers.back_silk : layers.front_silk;
  const sourceUrl = isBack ? layers.back_source : layers.front_source;
  const heatmapUrl = isBack ? layers.back_dfm_heatmap : layers.front_dfm_heatmap;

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
    setDraggingPan(true);
    dragStartRef.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (draggingSplit) {
      updateSplitFromClientX(e.clientX);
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

  return (
    <div className="cad-grid-bg relative flex flex-1 flex-col overflow-hidden select-none">
      {/* Clean 2D Toolbar */}
      <div className="z-20 flex h-12 shrink-0 items-center justify-between border-b border-[#26262B] bg-[#18181B] px-4">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!hasBack}
            onClick={() => setSide((s) => (s === 'front' ? 'back' : 'front'))}
            className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#2F2F37] bg-[#222228] px-3 py-1.5 text-[13px] text-[#F2F2F5] hover:bg-[#2C2C34] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <FlipHorizontal2 className="h-3.5 w-3.5" />
            <span>{isBack ? '背面' : '正面'}</span>
          </button>

          <button
            type="button"
            disabled={!sourceUrl}
            onClick={() => setSplitCompare((v) => !v)}
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] transition-colors disabled:opacity-40 ${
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
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] transition-colors ${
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
            className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] transition-colors ${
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
              className="cursor-pointer rounded-md border border-[#2F2F37] px-2.5 py-1 text-[12px] text-[#A1A1AA] hover:text-[#F2F2F5]"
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
                className={`flex cursor-pointer items-center gap-1 rounded-md px-2.5 py-1 text-[12px] ${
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

      {/* Infinite Pan & Zoom CAD Canvas */}
      <div
        onWheel={handleWheel}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
        className={`relative flex flex-1 items-center justify-center overflow-hidden ${
          draggingSplit ? 'cursor-ew-resize' : draggingPan ? 'cursor-grabbing' : 'cursor-grab'
        }`}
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
          </div>

          {/* Precision CAD Cursor Crosshairs */}
          {cursorInfo && !draggingSplit && (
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

              {/* Directly Grabbable Vertical Split Bar + Handle */}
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
      </div>

      {/* Bottom Telemetry Bar */}
      <div className="z-20 flex h-11 shrink-0 items-center justify-between border-t border-[#26262B] bg-[#18181B] px-5 text-[13px] text-[#A1A1AA]">
        <div className="flex items-center gap-4 font-mono tabular-nums">
          <span>
            {cursorInfo
              ? `X ${cursorInfo.mmX.toFixed(1)} mm · Y ${cursorInfo.mmY.toFixed(1)} mm`
              : '滚轮缩放 · 拖拽平移 · 直接拖动卷帘中线'}
          </span>
          {showDfmHeatmap && (
            <span className="hidden font-sans text-[12px] text-rose-300 md:inline">
              红区 = 低于最小线宽特征
            </span>
          )}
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
