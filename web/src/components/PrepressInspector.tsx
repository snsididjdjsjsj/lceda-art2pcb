import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  RefreshCw,
  AlertTriangle,
  ChevronDown,
  ArrowLeftRight,
  Sparkles,
  Wand2,
  X,
  Loader2,
  RotateCcw,
  Type,
  Plus,
  Trash2,
  SlidersHorizontal,
} from 'lucide-react';
import type {
  BoardShape,
  ComplexityReport,
  CraftPresetId,
  EditSide,
  FocalCandidate,
  GoldStrategy,
  PaletteSwatch,
  PcbMaterial,
  TextMaterial,
  TextOverlayItem,
} from '../types';

interface PrepressInspectorProps {
  presetId: CraftPresetId;
  onSelectPreset: (p: CraftPresetId) => void;
  activeSide: EditSide;
  hasBack: boolean;
  onChangeActiveSide: (s: EditSide) => void;
  goldStrategy: GoldStrategy;
  onSelectGoldStrategy: (g: GoldStrategy) => void;
  goldTargetRgb: [number, number, number] | null;
  goldTolerance: number;
  onChangeGoldTolerance: (v: number) => void;
  onClearGoldTarget: () => void;
  hasManualGoldEdits: boolean;
  onClearManualGoldEdits: () => void;
  onJumpTo2dGoldTools: () => void;
  paletteK: number;
  paletteSwatches: PaletteSwatch[];
  paletteMap: PcbMaterial[];
  paletteLoading: boolean;
  onChangePaletteK: (k: number) => void;
  onChangePaletteMaterial: (idx: number, mat: PcbMaterial) => void;
  onResetPaletteMap: () => void;
  toneThresholds: [number, number, number, number];
  onChangeToneThresholds: (t: [number, number, number, number], commit?: boolean) => void;
  preserveLineart: boolean;
  onTogglePreserveLineart: (v: boolean) => void;
  shadowDepth: number;
  lineWeight: number;
  invertBw: boolean;
  artScale: number;
  onChangeShadowDepth: (v: number, commit?: boolean) => void;
  onChangeLineWeight: (v: number, commit?: boolean) => void;
  onToggleInvertBw: (v: boolean) => void;
  onChangeArtScale: (v: number, commit?: boolean) => void;
  onResetFraming: () => void;
  focalCandidates: FocalCandidate[];
  focalLoading: boolean;
  onDetectFocalPoints: () => void;
  onApplyFocalCandidate: (cand: FocalCandidate, mat: 'gold' | 'black' | 'white') => void;
  textOverlays: TextOverlayItem[];
  onAddTextOverlay: (text: string, material: TextMaterial, vertical: boolean) => void;
  onUpdateTextOverlay: (id: string, patch: Partial<TextOverlayItem>, commit?: boolean) => void;
  onRemoveTextOverlay: (id: string) => void;
  widthMm: number;
  heightMm: number;
  thicknessMm: number;
  cornerRadiusMm: number;
  minFeatureMm: number;
  shape: BoardShape;
  addHole: boolean;
  holeDia: number;
  backLabel: string;
  showOrderId: boolean;
  onChangeWidth: (v: number) => void;
  onChangeHeight: (v: number) => void;
  onChangeThickness: (v: number) => void;
  onChangeRadius: (v: number) => void;
  onChangeMinFeature: (v: number) => void;
  onChangeShape: (s: BoardShape) => void;
  onChangeAddHole: (v: boolean) => void;
  onChangeHoleDia: (v: number) => void;
  onChangeBackLabel: (v: string) => void;
  onToggleOrderId: () => void;
  onAutoFixCoupon: () => void;
  onSwapOrientation: () => void;
  onApplyPreview: () => void;
  onJumpToAiWorkflow: () => void;
  onSwitchToColorSilk: () => void;
  isRendering: boolean;
  dirty: boolean;
  auditScore: number;
  complexity: ComplexityReport | null;
}

const CRAFTS: { id: CraftPresetId; label: string; dot: string }[] = [
  { id: 'black_gold_enig', label: '黑金沉金', dot: 'bg-[#D4AF37]' },
  { id: 'white_color_silk', label: '白油彩印', dot: 'bg-[#F4F4F5]' },
  { id: 'cyber_translucent', label: '0.8 透光', dot: 'bg-[#F59E0B]' },
  { id: 'halftone_retro', label: '沉金半调', dot: 'bg-[#A1A1AA]' },
];

const GOLD_STRATEGIES: { id: GoldStrategy; label: string }[] = [
  { id: 'eyes_only', label: '仅瞳孔点金' },
  { id: 'text_and_frame', label: '字体与金框' },
  { id: 'auto_gold', label: '克制点金' },
  { id: 'none', label: '纯黑白版画' },
];

const PCB_MATERIALS: { id: PcbMaterial; short: string; title: string; swatch: string }[] = [
  { id: 'black', short: '黑', title: '无铜黑油（最深哑黑）', swatch: '#111215' },
  { id: 'copper_black', short: '铜', title: '盖铜黑油（微浮雕暗纹）', swatch: '#2D303A' },
  { id: 'bare_fr4', short: '基', title: '裸 FR-4 基材开窗', swatch: '#7B7048' },
  { id: 'gold', short: '金', title: '沉金露铜（镜面真金）', swatch: '#D4AF37' },
  { id: 'white', short: '白', title: '白色丝印油墨', swatch: '#F4F3EE' },
];

const FIVE_TONE_PRESETS: { label: string; thresholds: [number, number, number, number] }[] = [
  { label: '克制五阶', thresholds: [60, 122, 148, 178] },
  { label: '黑金高反差', thresholds: [76, 128, 144, 176] },
  { label: '重浮雕暗纹', thresholds: [42, 134, 154, 192] },
];

const THICKNESS_OPTIONS = [0.8, 1.0, 1.2, 1.6];

export const PrepressInspector: React.FC<PrepressInspectorProps> = ({
  presetId,
  onSelectPreset,
  activeSide,
  hasBack,
  onChangeActiveSide,
  goldStrategy,
  onSelectGoldStrategy,
  goldTargetRgb,
  goldTolerance,
  onChangeGoldTolerance,
  onClearGoldTarget,
  hasManualGoldEdits,
  onClearManualGoldEdits,
  onJumpTo2dGoldTools,
  paletteK,
  paletteSwatches,
  paletteMap,
  paletteLoading,
  onChangePaletteK,
  onChangePaletteMaterial,
  onResetPaletteMap,
  toneThresholds,
  onChangeToneThresholds,
  preserveLineart,
  onTogglePreserveLineart,
  shadowDepth,
  lineWeight,
  invertBw,
  artScale,
  onChangeShadowDepth,
  onChangeLineWeight,
  onToggleInvertBw,
  onChangeArtScale,
  onResetFraming,
  focalCandidates,
  focalLoading,
  onDetectFocalPoints,
  onApplyFocalCandidate,
  textOverlays,
  onAddTextOverlay,
  onUpdateTextOverlay,
  onRemoveTextOverlay,
  widthMm,
  heightMm,
  thicknessMm,
  cornerRadiusMm,
  minFeatureMm,
  shape,
  addHole,
  holeDia,
  backLabel,
  showOrderId,
  onChangeWidth,
  onChangeHeight,
  onChangeThickness,
  onChangeRadius,
  onChangeMinFeature,
  onChangeShape,
  onChangeAddHole,
  onChangeHoleDia,
  onChangeBackLabel,
  onToggleOrderId,
  onAutoFixCoupon,
  onSwapOrientation,
  onApplyPreview,
  onJumpToAiWorkflow,
  onSwitchToColorSilk,
  isRendering,
  dirty,
  auditScore,
  complexity,
}) => {
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [toneTweakOpen, setToneTweakOpen] = useState(true);
  const [textDraft, setTextDraft] = useState('');
  const [textMatDraft, setTextMatDraft] = useState<TextMaterial>('gold');
  const [textVertDraft, setTextVertDraft] = useState(false);

  const overCoupon = widthMm > 100 || heightMm > 100;
  const showBusyWarning =
    Boolean(complexity?.recommend_ai_stylize) && presetId === 'black_gold_enig';

  return (
    <aside className="flex h-full w-full flex-col bg-[#18181B] select-none">
      {/* Header */}
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[#26262B] px-5">
        <span className="text-[14px] font-medium text-[#F2F2F5]">板卡参数</span>
        <span className="font-mono text-[12px] tabular-nums text-emerald-400">
          DFM {auditScore.toFixed(0)}
        </span>
      </div>

      {/* Clean, breathing inspector body */}
      <div className="flex-1 divide-y divide-[#26262B] overflow-y-auto">
        {/* Smart Complex-Artwork Guard Banner (only when needed!) */}
        <AnimatePresence>
          {showBusyWarning && complexity && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="overflow-hidden"
            >
              <div className="bg-amber-500/10 p-4 text-[13px] text-amber-100">
                <div className="flex items-center gap-2 font-medium text-amber-300">
                  <Sparkles className="h-4 w-4 shrink-0" />
                  <span>原图纹理较繁碎（复杂度 {complexity.complexity_score.toFixed(0)}）</span>
                </div>
                <p className="mt-1.5 text-[12px] leading-relaxed text-amber-200/85">
                  直接纯算法转黑金易出现碎点或误镀金，建议优先走 AI 三色版画减法重绘，或改用白油全彩丝印完整保留画面。
                </p>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={onSwitchToColorSilk}
                    className="cursor-pointer rounded-md bg-amber-400 px-2.5 py-1.5 text-[12px] font-medium text-[#141416] hover:bg-amber-300"
                  >
                    改用白油彩印
                  </button>
                  <button
                    type="button"
                    onClick={onJumpToAiWorkflow}
                    className="cursor-pointer rounded-md border border-amber-400/40 bg-amber-500/15 px-2.5 py-1.5 text-[12px] font-medium text-amber-200 hover:bg-amber-500/25"
                  >
                    AI 工艺重绘
                  </button>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* 1. Craft Selector */}
        <div className="p-5">
          <div className="mb-3 text-[12px] font-medium text-[#8E8E98]">表面工艺</div>
          <div className="grid grid-cols-2 gap-2">
            {CRAFTS.map((c) => {
              const active = presetId === c.id;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onSelectPreset(c.id)}
                  className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2.5 text-[13px] transition-colors ${active
                      ? 'border-[#52525E] bg-[#26262D] font-medium text-[#F2F2F5]'
                      : 'border-[#2A2A32] bg-[#141417] text-[#A1A1AA] hover:border-[#3E3E48] hover:text-[#F2F2F5]'
                    }`}
                >
                  <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${c.dot}`} />
                  <span>{c.label}</span>
                </button>
              );
            })}
          </div>

          {/* 1B. ENIG Gold & Physical Layer Assignment Studio (black_gold_enig only, Front & Back!) */}
          {presetId === 'black_gold_enig' && (
            <div className="mt-4 space-y-3 border-t border-[#26262B] pt-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[12px] font-medium text-[#8E8E98]">分层与沉金</span>
                <div className="flex items-center gap-1.5">
                  {hasBack && (
                    <div className="flex rounded-md border border-[#2A2A32] bg-[#121214] p-0.5 text-[11px]">
                      {(
                        [
                          { id: 'front', label: '正面' },
                          { id: 'back', label: '背面' },
                        ] as const
                      ).map((s) => (
                        <button
                          key={s.id}
                          type="button"
                          onClick={() => onChangeActiveSide(s.id)}
                          className={`cursor-pointer rounded px-2 py-0.5 transition-colors ${
                            activeSide === s.id
                              ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
                              : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                          }`}
                        >
                          {s.label}
                        </button>
                      ))}
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={onJumpTo2dGoldTools}
                    title="在 2D 中用 MobileSAM 点选单个人物/瞳孔/道具一键镀金"
                    className="flex cursor-pointer items-center gap-1 rounded-md border border-[#303039] bg-[#141417] px-2 py-0.5 text-[12px] text-[#D4D4DC] hover:border-[#4A4A55] hover:text-white"
                  >
                    <Wand2 className="h-3 w-3" />
                    <span>选物镀金</span>
                  </button>
                </div>
              </div>

              {/* 3-Tab Mode Switcher: 智能 / 色板 / 五阶 */}
              <div className="grid grid-cols-3 rounded-lg border border-[#2A2A32] bg-[#121214] p-0.5">
                {(
                  [
                    {
                      id: 'smart',
                      label: '智能预设',
                      active:
                        goldStrategy !== 'palette_map' && goldStrategy !== 'tone_5_level',
                      onClick: () =>
                        onSelectGoldStrategy(
                          goldStrategy === 'palette_map' || goldStrategy === 'tone_5_level'
                            ? 'auto_gold'
                            : goldStrategy
                        ),
                    },
                    {
                      id: 'palette',
                      label: '主色调色板',
                      active: goldStrategy === 'palette_map',
                      onClick: () => onSelectGoldStrategy('palette_map'),
                    },
                    {
                      id: 'tone5',
                      label: '五阶物理',
                      active: goldStrategy === 'tone_5_level',
                      onClick: () => onSelectGoldStrategy('tone_5_level'),
                    },
                  ] as const
                ).map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={t.onClick}
                    className={`cursor-pointer rounded-md py-1.5 text-[12px] transition-colors ${
                      t.active
                        ? 'bg-[#282830] font-medium text-[#F2F2F5]'
                        : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {/* TAB 1: Smart Presets */}
              {goldStrategy !== 'palette_map' && goldStrategy !== 'tone_5_level' && (
                <div className="space-y-2.5">
                  <div className="grid grid-cols-2 gap-1.5">
                    {GOLD_STRATEGIES.map((g) => {
                      const active = !goldTargetRgb && goldStrategy === g.id;
                      return (
                        <button
                          key={g.id}
                          type="button"
                          onClick={() => onSelectGoldStrategy(g.id)}
                          className={`cursor-pointer rounded-md border px-2.5 py-1.5 text-[12px] transition-colors ${
                            active
                              ? 'border-[#52525E] bg-[#26262D] font-medium text-[#F2F2F5]'
                              : 'border-[#2A2A32] bg-[#141417] text-[#A1A1AA] hover:border-[#3E3E48] hover:text-[#F2F2F5]'
                          }`}
                        >
                          {g.label}
                        </button>
                      );
                    })}
                  </div>

                  {goldTargetRgb && (
                    <div className="rounded-lg border border-[#34343D] bg-[#141417] p-2.5">
                      <div className="flex items-center justify-between text-[12px]">
                        <div className="flex items-center gap-2">
                          <span
                            className="h-3.5 w-3.5 rounded-sm border border-white/20"
                            style={{
                              backgroundColor: `rgb(${goldTargetRgb[0]}, ${goldTargetRgb[1]}, ${goldTargetRgb[2]})`,
                            }}
                          />
                          <span className="text-[#D4D4DC]">吸管选色转金</span>
                        </div>
                        <button
                          type="button"
                          onClick={onClearGoldTarget}
                          title="清除吸管选色"
                          className="cursor-pointer rounded p-0.5 text-[#8E8E98] hover:text-white"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="mt-2 flex items-center gap-2">
                        <span className="text-[12px] text-[#8E8E98]">容差</span>
                        <input
                          type="range"
                          min={10}
                          max={65}
                          step={1}
                          value={goldTolerance}
                          onChange={(e) => onChangeGoldTolerance(Number(e.target.value))}
                          className="studio-range flex-1"
                        />
                        <span className="w-6 text-right font-mono text-[12px] tabular-nums text-[#D4D4DC]">
                          {goldTolerance}
                        </span>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: HueForge / quantette CIE Lab Dominant Palette Material Remapper */}
              {goldStrategy === 'palette_map' && (
                <div className="space-y-2.5 rounded-lg border border-[#2A2A32] bg-[#141417] p-3">
                  <div className="flex items-center justify-between text-[12px]">
                    <div className="flex items-center gap-1">
                      <span className="text-[#8E8E98]">色块</span>
                      {[6, 7, 8].map((k) => (
                        <button
                          key={k}
                          type="button"
                          onClick={() => onChangePaletteK(k)}
                          className={`cursor-pointer rounded px-1.5 py-0.5 font-mono text-[11px] ${
                            paletteK === k
                              ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
                              : 'text-[#7E7E88] hover:text-[#D4D4DC]'
                          }`}
                        >
                          {k}
                        </button>
                      ))}
                    </div>
                    <div className="flex items-center gap-2">
                      <label className="flex cursor-pointer items-center gap-1 text-[11px] text-[#A1A1AA]">
                        <input
                          type="checkbox"
                          checked={preserveLineart}
                          onChange={(e) => onTogglePreserveLineart(e.target.checked)}
                          className="accent-[#F2F2F5]"
                        />
                        <span>保留线稿</span>
                      </label>
                      <button
                        type="button"
                        onClick={onResetPaletteMap}
                        title="恢复智能建议配色"
                        className="cursor-pointer rounded p-1 text-[#8E8E98] hover:bg-[#23232A] hover:text-white"
                      >
                        <RotateCcw className="h-3 w-3" />
                      </button>
                    </div>
                  </div>

                  {paletteLoading ? (
                    <div className="flex items-center justify-center gap-2 py-6 text-[12px] text-[#8E8E98]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>正在聚类提取 CIE Lab 主色…</span>
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      {paletteSwatches.map((sw, idx) => {
                        const curMat = paletteMap[idx] || sw.default_material;
                        return (
                          <div
                            key={sw.index}
                            className="flex items-center justify-between gap-2 rounded-md bg-[#1A1A1F] px-2 py-1.5"
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <span
                                className="h-4 w-4 shrink-0 rounded-[4px] border border-white/20 shadow-inner"
                                style={{ backgroundColor: sw.hex }}
                                title={`${sw.hex} · 占比 ${(sw.ratio * 100).toFixed(1)}%`}
                              />
                              <span className="font-mono text-[11px] tabular-nums text-[#8E8E98]">
                                {Math.max(1, Math.round(sw.ratio * 100))}%
                              </span>
                            </div>
                            <div className="flex items-center gap-1">
                              {PCB_MATERIALS.map((m) => {
                                const on = curMat === m.id;
                                return (
                                  <button
                                    key={m.id}
                                    type="button"
                                    title={m.title}
                                    onClick={() => onChangePaletteMaterial(idx, m.id)}
                                    className={`flex h-6 w-6 cursor-pointer items-center justify-center rounded text-[11px] transition-all ${
                                      on
                                        ? 'ring-1 ring-[#F2F2F5] font-semibold text-white'
                                        : 'opacity-55 hover:opacity-100'
                                    }`}
                                    style={{
                                      backgroundColor: m.swatch,
                                      color:
                                        m.id === 'white' || m.id === 'gold' ? '#141416' : '#F2F2F5',
                                    }}
                                  >
                                    {m.short}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 3: rei512/img2pcb 5-Tone Physical PCB Luminance Stackup */}
              {goldStrategy === 'tone_5_level' && (
                <div className="space-y-3 rounded-lg border border-[#2A2A32] bg-[#141417] p-3">
                  {/* Visual 5-Tone Real PCB Material Proportion Bar */}
                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-[11px] text-[#8E8E98]">
                      <span>5 阶物理色阶（无铜黑→铜暗→基材→沉金→白油）</span>
                    </div>
                    <div className="flex h-5 w-full overflow-hidden rounded-md border border-[#32323B]">
                      {[
                        { w: toneThresholds[0], bg: '#111215', label: '无铜黑油' },
                        {
                          w: Math.max(2, toneThresholds[1] - toneThresholds[0]),
                          bg: '#2A2E38',
                          label: '盖铜黑油',
                        },
                        {
                          w: Math.max(2, toneThresholds[2] - toneThresholds[1]),
                          bg: '#7B7048',
                          label: '裸 FR-4',
                        },
                        {
                          w: Math.max(2, toneThresholds[3] - toneThresholds[2]),
                          bg: '#D4AF37',
                          label: '沉金露铜',
                        },
                        {
                          w: Math.max(2, 255 - toneThresholds[3]),
                          bg: '#F4F3EE',
                          label: '白色丝印',
                        },
                      ].map((seg) => (
                        <div
                          key={seg.label}
                          title={seg.label}
                          style={{
                            width: `${(seg.w / 255) * 100}%`,
                            backgroundColor: seg.bg,
                          }}
                        />
                      ))}
                    </div>
                  </div>

                  {/* 4 Ordered Luminance Cut Sliders */}
                  <div className="space-y-2">
                    {(
                      [
                        { idx: 0, label: '无铜黑 / 盖铜暗', min: 10, max: toneThresholds[1] - 6 },
                        {
                          idx: 1,
                          label: '盖铜暗 / 裸基材',
                          min: toneThresholds[0] + 6,
                          max: toneThresholds[2] - 6,
                        },
                        {
                          idx: 2,
                          label: '裸基材 / 沉金',
                          min: toneThresholds[1] + 6,
                          max: toneThresholds[3] - 6,
                        },
                        {
                          idx: 3,
                          label: '沉金 / 白色丝印',
                          min: toneThresholds[2] + 6,
                          max: 245,
                        },
                      ] as const
                    ).map((row) => (
                      <div key={row.idx} className="space-y-1">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="text-[#A1A1AA]">{row.label}</span>
                          <span className="font-mono tabular-nums text-[#D4D4DC]">
                            {toneThresholds[row.idx]}
                          </span>
                        </div>
                        <input
                          type="range"
                          min={row.min}
                          max={row.max}
                          value={toneThresholds[row.idx]}
                          onChange={(e) => {
                            const next: [number, number, number, number] = [...toneThresholds];
                            next[row.idx] = Number(e.target.value);
                            onChangeToneThresholds(next, false);
                          }}
                          onPointerUp={() => onChangeToneThresholds(toneThresholds, true)}
                          onKeyUp={() => onChangeToneThresholds(toneThresholds, true)}
                          className="studio-range w-full"
                        />
                      </div>
                    ))}
                  </div>

                  {/* Quick 5-Tone Recipes + Lineart Guard */}
                  <div className="flex flex-wrap items-center justify-between gap-1.5 border-t border-[#26262B] pt-2.5">
                    <div className="flex items-center gap-1">
                      {FIVE_TONE_PRESETS.map((pr) => (
                        <button
                          key={pr.label}
                          type="button"
                          onClick={() => onChangeToneThresholds(pr.thresholds, true)}
                          className="cursor-pointer rounded border border-[#2F2F37] bg-[#1A1A1F] px-2 py-0.5 text-[11px] text-[#A1A1AA] hover:border-[#4A4A55] hover:text-[#F2F2F5]"
                        >
                          {pr.label}
                        </button>
                      ))}
                    </div>
                    <label className="flex cursor-pointer items-center gap-1 text-[11px] text-[#A1A1AA]">
                      <input
                        type="checkbox"
                        checked={preserveLineart}
                        onChange={(e) => onTogglePreserveLineart(e.target.checked)}
                        className="accent-[#F2F2F5]"
                      />
                      <span>线稿</span>
                    </label>
                  </div>
                </div>
              )}

              {hasManualGoldEdits && (
                <div className="flex items-center justify-between rounded-md bg-[#141417] px-2.5 py-1.5 text-[12px] text-[#A1A1AA]">
                  <span>已叠加本面三材质选物/手绘</span>
                  <button
                    type="button"
                    onClick={onClearManualGoldEdits}
                    className="cursor-pointer text-[#F2F2F5] underline underline-offset-2"
                  >
                    清空
                  </button>
                </div>
              )}

              {/* AI Grounded-SAM Focal Point Discovery */}
              <div className="rounded-lg border border-[#2A2A32] bg-[#141417] p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[12px] font-medium text-[#D4D4DC]">
                    <Sparkles className="h-3.5 w-3.5 text-[#E5BE4B]" />
                    <span>AI 吸睛点识别</span>
                  </div>
                  <button
                    type="button"
                    disabled={focalLoading}
                    onClick={onDetectFocalPoints}
                    className="flex cursor-pointer items-center gap-1 rounded-md border border-[#34343D] bg-[#202026] px-2 py-1 text-[11px] text-[#F2F2F5] hover:bg-[#2A2A32] disabled:opacity-50"
                  >
                    {focalLoading ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Wand2 className="h-3 w-3" />
                    )}
                    <span>{focalLoading ? '分析中…' : '识别本面'}</span>
                  </button>
                </div>
                {focalCandidates.length > 0 && (
                  <div className="mt-2 space-y-1.5">
                    {focalCandidates.map((c) => (
                      <div
                        key={c.id}
                        className="flex items-center justify-between gap-2 rounded-md bg-[#1A1A20] px-2 py-1.5 text-[11px]"
                      >
                        <div className="min-w-0">
                          <div className="truncate font-medium text-[#F2F2F5]">{c.label}</div>
                          <div className="truncate text-[10px] text-[#8E8E98]">
                            {(c.coverage_ratio * 100).toFixed(1)}% · {c.reason}
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={() => onApplyFocalCandidate(c, 'gold')}
                            className="cursor-pointer rounded bg-[#D4AF37] px-2 py-0.5 font-medium text-[#141416] hover:bg-[#E5C158]"
                          >
                            镀金
                          </button>
                          <button
                            type="button"
                            onClick={() => onApplyFocalCandidate(c, 'white')}
                            title="改白油留线稿"
                            className="cursor-pointer rounded border border-[#34343D] px-1.5 py-0.5 text-[#D4D4DC] hover:bg-[#282830]"
                          >
                            白
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Base B&W Engraving + Framing Freedom Controls (Rescue crushed skirts!) */}
              <div className="rounded-lg border border-[#2A2A32] bg-[#141417] p-2.5">
                <button
                  type="button"
                  onClick={() => setToneTweakOpen((v) => !v)}
                  className="flex w-full cursor-pointer items-center justify-between text-[12px] font-medium text-[#D4D4DC]"
                >
                  <span className="flex items-center gap-1.5">
                    <SlidersHorizontal className="h-3.5 w-3.5 text-[#8E8E98]" />
                    <span>底稿明暗 · 线宽 · 构图</span>
                  </span>
                  <ChevronDown
                    className={`h-3.5 w-3.5 text-[#8E8E98] transition-transform ${
                      toneTweakOpen ? 'rotate-180' : ''
                    }`}
                  />
                </button>
                {toneTweakOpen && (
                  <div className="mt-2.5 space-y-2.5">
                    <div>
                      <div className="mb-1 flex justify-between text-[11px]">
                        <span className="text-[#A1A1AA]">暗部压黑（0=纯线稿不糊）</span>
                        <span className="font-mono tabular-nums text-[#F2F2F5]">{shadowDepth}</span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={115}
                        step={2}
                        value={shadowDepth}
                        onChange={(e) => onChangeShadowDepth(Number(e.target.value), false)}
                        onPointerUp={() => onChangeShadowDepth(shadowDepth, true)}
                        onKeyUp={() => onChangeShadowDepth(shadowDepth, true)}
                        className="studio-range w-full"
                      />
                    </div>
                    <div>
                      <div className="mb-1 flex justify-between text-[11px]">
                        <span className="text-[#A1A1AA]">线条粗细</span>
                        <span className="font-mono tabular-nums text-[#F2F2F5]">
                          {lineWeight.toFixed(1)}×
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0.7}
                        max={1.8}
                        step={0.1}
                        value={lineWeight}
                        onChange={(e) => onChangeLineWeight(Number(e.target.value), false)}
                        onPointerUp={() => onChangeLineWeight(lineWeight, true)}
                        onKeyUp={() => onChangeLineWeight(lineWeight, true)}
                        className="studio-range w-full"
                      />
                    </div>
                    <div>
                      <div className="mb-1 flex items-center justify-between text-[11px]">
                        <span className="text-[#A1A1AA]">画稿缩放</span>
                        <div className="flex items-center gap-2">
                          <span className="font-mono tabular-nums text-[#F2F2F5]">
                            {Math.round(artScale * 100)}%
                          </span>
                          {Math.abs(artScale - 1.0) > 0.02 && (
                            <button
                              type="button"
                              onClick={onResetFraming}
                              className="cursor-pointer text-[10px] text-[#A1A1AA] underline"
                            >
                              重置
                            </button>
                          )}
                        </div>
                      </div>
                      <input
                        type="range"
                        min={0.7}
                        max={1.45}
                        step={0.05}
                        value={artScale}
                        onChange={(e) => onChangeArtScale(Number(e.target.value), false)}
                        onPointerUp={() => onChangeArtScale(artScale, true)}
                        onKeyUp={() => onChangeArtScale(artScale, true)}
                        className="studio-range w-full"
                      />
                    </div>
                    <div className="flex items-center justify-between pt-0.5 text-[12px]">
                      <span className="text-[#A1A1AA]">黑白反相（黑底白线）</span>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={invertBw}
                        onClick={() => onToggleInvertBw(!invertBw)}
                        className={`relative h-5 w-9 cursor-pointer rounded-full transition-colors ${
                          invertBw ? 'bg-[#F2F2F5]' : 'bg-[#32323A]'
                        }`}
                      >
                        <span
                          className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full transition-transform ${
                            invertBw ? 'translate-x-4 bg-[#141416]' : 'translate-x-0 bg-[#8E8E98]'
                          }`}
                        />
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Draggable Custom Typography Layer (Gold / White / Black) */}
              <div className="space-y-2 rounded-lg border border-[#2A2A32] bg-[#141417] p-2.5">
                <div className="flex items-center justify-between text-[12px] font-medium text-[#D4D4DC]">
                  <span className="flex items-center gap-1.5">
                    <Type className="h-3.5 w-3.5 text-[#8E8E98]" />
                    <span>自由文字排版（2D 可拖拽）</span>
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={textDraft}
                    onChange={(e) => setTextDraft(e.target.value)}
                    placeholder="输入编号 / 英文 / 角色名…"
                    className="min-w-0 flex-1 rounded-md border border-[#2F2F37] bg-[#121214] px-2 py-1 text-[12px] text-[#F2F2F5] placeholder-[#52525B] focus:border-[#52525E] focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const t = textDraft.trim();
                      if (!t) return;
                      onAddTextOverlay(t, textMatDraft, textVertDraft);
                      setTextDraft('');
                    }}
                    className="flex cursor-pointer items-center gap-1 rounded-md bg-[#F2F2F5] px-2.5 py-1 text-[12px] font-medium text-[#141416] hover:bg-white"
                  >
                    <Plus className="h-3 w-3" />
                    <span>加字</span>
                  </button>
                </div>
                <div className="flex items-center justify-between text-[11px]">
                  <div className="flex items-center gap-1">
                    {(
                      [
                        { id: 'gold', label: '沉金' },
                        { id: 'white', label: '白油' },
                        { id: 'black', label: '黑油' },
                      ] as const
                    ).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setTextMatDraft(m.id)}
                        className={`cursor-pointer rounded px-1.5 py-0.5 ${
                          textMatDraft === m.id
                            ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
                            : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                        }`}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                  <label className="flex cursor-pointer items-center gap-1 text-[#A1A1AA]">
                    <input
                      type="checkbox"
                      checked={textVertDraft}
                      onChange={(e) => setTextVertDraft(e.target.checked)}
                      className="accent-[#F2F2F5]"
                    />
                    <span>竖排</span>
                  </label>
                </div>

                {textOverlays.length > 0 && (
                  <div className="space-y-1.5 border-t border-[#26262B] pt-2">
                    {textOverlays.map((item) => (
                      <div
                        key={item.id}
                        className="flex items-center justify-between gap-2 rounded-md bg-[#1A1A20] px-2 py-1 text-[11px]"
                      >
                        <span className="truncate font-mono text-[#F2F2F5]">{item.text}</span>
                        <div className="flex shrink-0 items-center gap-1">
                          <input
                            type="range"
                            min={3}
                            max={18}
                            step={0.5}
                            value={item.font_size_mm}
                            title={`字号 ${item.font_size_mm}mm`}
                            onChange={(e) =>
                              onUpdateTextOverlay(
                                item.id,
                                { font_size_mm: Number(e.target.value) },
                                false
                              )
                            }
                            onPointerUp={() =>
                              onUpdateTextOverlay(
                                item.id,
                                { font_size_mm: item.font_size_mm },
                                true
                              )
                            }
                            className="studio-range w-14"
                          />
                          <button
                            type="button"
                            onClick={() =>
                              onUpdateTextOverlay(
                                item.id,
                                {
                                  material:
                                    item.material === 'gold'
                                      ? 'white'
                                      : item.material === 'white'
                                        ? 'black'
                                        : 'gold',
                                },
                                true
                              )
                            }
                            className="cursor-pointer rounded border border-[#34343D] px-1.5 py-0.5 text-[10px] text-[#D4D4DC]"
                          >
                            {item.material === 'gold'
                              ? '金'
                              : item.material === 'white'
                                ? '白'
                                : '黑'}
                          </button>
                          <button
                            type="button"
                            onClick={() => onRemoveTextOverlay(item.id)}
                            className="cursor-pointer p-0.5 text-[#8E8E98] hover:text-rose-300"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* 2. Dimensions */}
        <div className="space-y-4 p-5">
          <div className="flex items-center justify-between">
            <span className="text-[12px] font-medium text-[#8E8E98]">
              板幅尺寸 ({widthMm < heightMm ? '竖版' : widthMm > heightMm ? '横版' : '方形'})
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onSwapOrientation}
                title="一键横竖互换 (W ↔ H)"
                className="flex cursor-pointer items-center gap-1 rounded border border-[#2F2F37] bg-[#141417] px-2 py-0.5 text-[12px] text-[#A1A1AA] hover:border-[#4A4A55] hover:text-[#F2F2F5]"
              >
                <ArrowLeftRight className="h-3 w-3" />
                <span>横竖互换</span>
              </button>
              <span
                className={`text-[12px] ${overCoupon ? 'text-amber-400' : 'text-emerald-400'}`}
              >
                {overCoupon ? '超红线' : '合规'}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="mb-1.5 block text-[12px] text-[#8E8E98]">宽度 W</span>
              <input
                type="number"
                min={20}
                max={150}
                step={1}
                value={widthMm}
                onChange={(e) => onChangeWidth(Math.max(20, Number(e.target.value) || 20))}
                className="w-full rounded-lg border border-[#2F2F37] bg-[#121214] px-3 py-2 font-mono text-[14px] tabular-nums text-[#F2F2F5] focus:border-[#52525E] focus:outline-none"
              />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-[12px] text-[#8E8E98]">高度 H</span>
              <input
                type="number"
                min={20}
                max={150}
                step={1}
                value={heightMm}
                onChange={(e) => onChangeHeight(Math.max(20, Number(e.target.value) || 20))}
                className="w-full rounded-lg border border-[#2F2F37] bg-[#121214] px-3 py-2 font-mono text-[14px] tabular-nums text-[#F2F2F5] focus:border-[#52525E] focus:outline-none"
              />
            </label>
          </div>

          <div className="space-y-3 pt-1">
            <input
              type="range"
              min={30}
              max={125}
              step={1}
              value={widthMm}
              onChange={(e) => onChangeWidth(Number(e.target.value))}
              aria-label="宽度"
              className="studio-range w-full"
            />
            <input
              type="range"
              min={30}
              max={125}
              step={1}
              value={heightMm}
              onChange={(e) => onChangeHeight(Number(e.target.value))}
              aria-label="高度"
              className="studio-range w-full"
            />
          </div>

          <AnimatePresence>
            {overCoupon && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="overflow-hidden"
              >
                <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 text-[13px] text-amber-200">
                  <div className="flex items-center gap-2 font-medium text-amber-300">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>超出 100×100mm 免费券尺寸</span>
                  </div>
                  <button
                    type="button"
                    onClick={onAutoFixCoupon}
                    className="mt-2.5 w-full cursor-pointer rounded-md bg-amber-400 py-1.5 text-[13px] font-medium text-[#141416] hover:bg-amber-300"
                  >
                    等比缩进 100mm 红线
                  </button>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Outline Shape */}
          <div className="grid grid-cols-2 gap-2 pt-1">
            {(
              [
                { id: 'rounded_rect', label: '圆角矩形' },
                { id: 'contour', label: '异形轮廓' },
              ] as const
            ).map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => onChangeShape(s.id)}
                className={`cursor-pointer rounded-lg border py-2 text-[13px] transition-colors ${shape === s.id
                    ? 'border-[#52525E] bg-[#26262D] font-medium text-[#F2F2F5]'
                    : 'border-[#2A2A32] bg-[#141417] text-[#A1A1AA] hover:text-[#F2F2F5]'
                  }`}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>

        {/* 3. Progressive Disclosure Accordion: Advanced Mechanical & Prepress */}
        <div className="p-5">
          <button
            type="button"
            onClick={() => setAdvancedOpen((v) => !v)}
            className="flex w-full cursor-pointer items-center justify-between text-left"
          >
            <span className="text-[13px] font-medium text-[#D4D4DC]">进阶印前与机械设置</span>
            <ChevronDown
              className={`h-4 w-4 text-[#8E8E98] transition-transform duration-200 ${advancedOpen ? 'rotate-180' : ''
                }`}
            />
          </button>

          <AnimatePresence initial={false}>
            {advancedOpen && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: 'auto', opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
                className="overflow-hidden"
              >
                <div className="space-y-4 pt-4">
                  {/* Thickness */}
                  <div>
                    <div className="mb-2 flex justify-between text-[13px]">
                      <span className="text-[#A1A1AA]">FR-4 板厚</span>
                      <span className="font-mono tabular-nums text-[#F2F2F5]">
                        {thicknessMm.toFixed(1)} mm
                      </span>
                    </div>
                    <div className="grid grid-cols-4 gap-1.5">
                      {THICKNESS_OPTIONS.map((t) => (
                        <button
                          key={t}
                          type="button"
                          onClick={() => onChangeThickness(t)}
                          className={`cursor-pointer rounded-md border py-1.5 font-mono text-[12px] tabular-nums ${Math.abs(thicknessMm - t) < 0.05
                              ? 'border-[#52525E] bg-[#26262D] text-[#F2F2F5]'
                              : 'border-[#2A2A32] bg-[#141417] text-[#8E8E98] hover:text-[#F2F2F5]'
                            }`}
                        >
                          {t.toFixed(1)}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Corner Radius */}
                  {shape === 'rounded_rect' && (
                    <div>
                      <div className="mb-1.5 flex justify-between text-[13px]">
                        <span className="text-[#A1A1AA]">圆角半径</span>
                        <span className="font-mono tabular-nums text-[#F2F2F5]">
                          R{cornerRadiusMm.toFixed(1)}
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={8}
                        step={0.5}
                        value={cornerRadiusMm}
                        onChange={(e) => onChangeRadius(Number(e.target.value))}
                        className="studio-range w-full"
                      />
                    </div>
                  )}

                  {/* Min Printable Line Width */}
                  <div>
                    <div className="mb-1.5 flex justify-between text-[13px]">
                      <span className="text-[#A1A1AA]">最小特征线宽</span>
                      <span className="font-mono tabular-nums text-[#F2F2F5]">
                        {minFeatureMm.toFixed(2)} mm
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0.14}
                      max={0.35}
                      step={0.01}
                      value={minFeatureMm}
                      onChange={(e) => onChangeMinFeature(Number(e.target.value))}
                      className="studio-range w-full"
                    />
                  </div>

                  {/* Lanyard Hole */}
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="text-[#D4D4DC]">质心防歪挂孔</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={addHole}
                      onClick={() => onChangeAddHole(!addHole)}
                      className={`relative h-5 w-9 cursor-pointer rounded-full transition-colors ${addHole ? 'bg-[#F2F2F5]' : 'bg-[#32323A]'
                        }`}
                    >
                      <span
                        className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full transition-transform ${addHole ? 'translate-x-4 bg-[#141416]' : 'translate-x-0 bg-[#8E8E98]'
                          }`}
                      />
                    </button>
                  </div>

                  {addHole && (
                    <div>
                      <div className="mb-1.5 flex justify-between text-[12px] text-[#8E8E98]">
                        <span>挂孔孔径</span>
                        <span className="font-mono tabular-nums text-[#F2F2F5]">
                          Ø{holeDia.toFixed(1)} mm
                        </span>
                      </div>
                      <input
                        type="range"
                        min={2.2}
                        max={5.0}
                        step={0.1}
                        value={holeDia}
                        onChange={(e) => onChangeHoleDia(Number(e.target.value))}
                        className="studio-range w-full"
                      />
                    </div>
                  )}

                  {/* Order ID Safe-Zone */}
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="text-[#D4D4DC]">2D 客编避让标记</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={showOrderId}
                      onClick={onToggleOrderId}
                      className={`relative h-5 w-9 cursor-pointer rounded-full transition-colors ${showOrderId ? 'bg-[#F2F2F5]' : 'bg-[#32323A]'
                        }`}
                    >
                      <span
                        className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full transition-transform ${showOrderId ? 'translate-x-4 bg-[#141416]' : 'translate-x-0 bg-[#8E8E98]'
                          }`}
                      />
                    </button>
                  </div>

                  {/* Back Label */}
                  <div>
                    <label className="mb-1.5 block text-[13px] text-[#A1A1AA]">背面丝印署名</label>
                    <input
                      type="text"
                      value={backLabel}
                      onChange={(e) => onChangeBackLabel(e.target.value)}
                      placeholder="例如：ArtPCB-001"
                      className="w-full rounded-lg border border-[#2F2F37] bg-[#121214] px-3 py-2 font-mono text-[13px] text-[#F2F2F5] placeholder-[#52525B] focus:border-[#52525E] focus:outline-none"
                    />
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      {/* Bottom Sticky Apply Button */}
      <div className="border-t border-[#26262B] p-4">
        <button
          type="button"
          disabled={isRendering}
          onClick={onApplyPreview}
          className={`flex w-full cursor-pointer items-center justify-center gap-2 rounded-lg py-2.5 text-[14px] font-medium transition-colors disabled:opacity-50 ${dirty
              ? 'bg-[#F2F2F5] text-[#141416] hover:bg-white'
              : 'border border-[#34343D] bg-[#222228] text-[#F2F2F5] hover:bg-[#2B2B33]'
            }`}
        >
          <RefreshCw className={`h-4 w-4 ${isRendering ? 'animate-spin' : ''}`} />
          <span>{dirty ? '应用并重算实板' : '重新矢量化预览'}</span>
        </button>
      </div>
    </aside>
  );
};
