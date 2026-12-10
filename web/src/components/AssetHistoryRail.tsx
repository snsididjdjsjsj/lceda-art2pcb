import React, { useRef, useState } from 'react';
import { motion } from 'motion/react';
import { Upload, Image as ImageIcon, CheckCircle2 } from 'lucide-react';
import type { CraftPresetId, DemoItem, HistorySnapshot } from '../types';

interface AssetHistoryRailProps {
  demos: Record<string, DemoItem>;
  activeDemoId: string;
  onSelectDemo: (id: string) => void;
  frontThumb: string | undefined;
  backThumb: string | undefined;
  frontLabel: string;
  backLabel: string | null;
  onUploadFile: (side: 'front' | 'back', file: File) => Promise<void>;
  history: HistorySnapshot[];
  activeSnapshotId: string | null;
  onSelectSnapshot: (snap: HistorySnapshot) => void;
}

const DEMO_ORDER: string[] = [
  'endfield_vertical',
  'endfield_horizontal',
  'black_gold_enig',
  'white_color_silk',
  'cyber_translucent',
  'halftone_retro',
];

export const AssetHistoryRail: React.FC<AssetHistoryRailProps> = ({
  demos,
  activeDemoId,
  onSelectDemo,
  frontThumb,
  backThumb,
  frontLabel,
  backLabel,
  onUploadFile,
  history,
  activeSnapshotId,
  onSelectSnapshot,
}) => {
  const [tab, setTab] = useState<'assets' | 'history'>('assets');
  const [dragTarget, setDragTarget] = useState<'front' | 'back' | null>(null);
  const frontRef = useRef<HTMLInputElement>(null);
  const backRef = useRef<HTMLInputElement>(null);

  const handleDrop = (side: 'front' | 'back', e: React.DragEvent) => {
    e.preventDefault();
    setDragTarget(null);
    const f = e.dataTransfer.files?.[0];
    if (f && f.type.startsWith('image/')) {
      onUploadFile(side, f);
    }
  };

  return (
    <aside className="flex h-full w-full flex-col bg-[#18181B] select-none">
      {/* Clean 2-Tab Header */}
      <div className="shrink-0 border-b border-[#26262B] px-4 py-3">
        <div className="relative grid grid-cols-2 rounded-lg bg-[#121214] p-1">
          {(
            [
              { id: 'assets', label: '画稿与样例' },
              { id: 'history', label: `历史 (${history.length})` },
            ] as const
          ).map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`relative z-10 cursor-pointer rounded-md py-1.5 text-[13px] transition-colors ${
                  active ? 'font-medium text-[#F2F2F5]' : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                }`}
              >
                {active && (
                  <motion.div
                    layoutId="left-rail-tab"
                    transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                    className="absolute inset-0 -z-10 rounded-md bg-[#28282F]"
                  />
                )}
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto px-4 py-4">
        {tab === 'assets' ? (
          <div className="space-y-6">
            {/* Drag-and-Drop Front & Back Slots */}
            <div className="space-y-2.5">
              <div className="text-[12px] font-medium text-[#8E8E98]">正反面画稿（支持拖入）</div>

              <input
                ref={frontRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onUploadFile('front', f);
                }}
              />
              <button
                type="button"
                onClick={() => frontRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragTarget('front');
                }}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => handleDrop('front', e)}
                className={`group flex w-full cursor-pointer items-center gap-3 rounded-lg border p-2.5 text-left transition-colors ${
                  dragTarget === 'front'
                    ? 'border-dashed border-[#F2F2F5] bg-[#24242C]'
                    : 'border-[#2C2C33] bg-[#141417] hover:border-[#464652]'
                }`}
              >
                <div className="flex h-11 w-14 shrink-0 items-center justify-center overflow-hidden rounded-md bg-[#0F0F11]">
                  {frontThumb ? (
                    <img src={frontThumb} alt="正面" className="h-full w-full object-contain" />
                  ) : (
                    <ImageIcon className="h-4 w-4 text-[#52525B]" />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between">
                    <span className="text-[12px] text-[#8E8E98]">正面画稿</span>
                    <Upload className="h-3.5 w-3.5 text-[#71717A] group-hover:text-[#F2F2F5]" />
                  </div>
                  <div className="mt-0.5 truncate text-[13px] font-medium text-[#F2F2F5]">
                    {frontLabel}
                  </div>
                </div>
              </button>

              <input
                ref={backRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onUploadFile('back', f);
                }}
              />
              <button
                type="button"
                onClick={() => backRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragTarget('back');
                }}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => handleDrop('back', e)}
                className={`group flex w-full cursor-pointer items-center gap-3 rounded-lg border p-2.5 text-left transition-colors ${
                  dragTarget === 'back'
                    ? 'border-dashed border-[#F2F2F5] bg-[#24242C]'
                    : 'border-[#2C2C33] bg-[#141417] hover:border-[#464652]'
                }`}
              >
                <div className="flex h-11 w-14 shrink-0 items-center justify-center overflow-hidden rounded-md bg-[#0F0F11]">
                  {backThumb ? (
                    <img src={backThumb} alt="背面" className="h-full w-full object-contain" />
                  ) : (
                    <ImageIcon className="h-4 w-4 text-[#3F3F46]" />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between">
                    <span className="text-[12px] text-[#8E8E98]">背面画稿（自动镜像）</span>
                    <Upload className="h-3.5 w-3.5 text-[#71717A] group-hover:text-[#F2F2F5]" />
                  </div>
                  <div className="mt-0.5 truncate text-[13px] text-[#B8B8C0]">
                    {backLabel || '点击或拖入背面图'}
                  </div>
                </div>
              </button>
            </div>

            {/* Built-in Craft Demos */}
            <div className="space-y-2.5">
              <div className="text-[12px] font-medium text-[#8E8E98]">精选工艺样例</div>
              <div className="space-y-2">
                {DEMO_ORDER.map((id) => {
                  const d = demos[id];
                  if (!d) return null;
                  const active = activeDemoId === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() => onSelectDemo(id)}
                      className={`flex w-full cursor-pointer items-center gap-3 rounded-lg border p-2.5 text-left transition-colors ${
                        active
                          ? 'border-[#4A4A55] bg-[#24242B] text-[#F2F2F5]'
                          : 'border-transparent bg-transparent text-[#A1A1AA] hover:bg-[#202026] hover:text-[#F2F2F5]'
                      }`}
                    >
                      <div className="h-11 w-14 shrink-0 overflow-hidden rounded-md bg-[#111114] p-1">
                        {d.layers.front_cutout && (
                          <img
                            src={d.layers.front_cutout}
                            alt={d.title}
                            className="h-full w-full object-contain"
                          />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] leading-snug font-medium text-[#F2F2F5]">
                          {d.title}
                        </div>
                        <div className="mt-0.5 font-mono text-[12px] tabular-nums text-[#8E8E98]">
                          {d.width_mm}×{d.height_mm} mm
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            {history.map((snap) => {
              const active = snap.id === activeSnapshotId;
              return (
                <button
                  key={snap.id}
                  type="button"
                  onClick={() => onSelectSnapshot(snap)}
                  className={`flex w-full cursor-pointer items-center gap-3 rounded-lg border p-2.5 text-left transition-colors ${
                    active
                      ? 'border-[#4A4A55] bg-[#24242B]'
                      : 'border-transparent hover:bg-[#202026]'
                  }`}
                >
                  <div className="h-10 w-12 shrink-0 overflow-hidden rounded-md bg-[#111114] p-0.5">
                    {snap.layers.front_cutout && (
                      <img
                        src={snap.layers.front_cutout}
                        alt={snap.label}
                        className="h-full w-full object-contain"
                      />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-[13px] font-medium text-[#F2F2F5]">
                        {snap.label}
                      </span>
                      <span className="shrink-0 font-mono text-[12px] text-[#71717A]">
                        {snap.timestamp}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 font-mono text-[12px] tabular-nums text-[#8E8E98]">
                      <span>
                        {snap.widthMm}×{snap.heightMm}mm
                      </span>
                      <span className="flex items-center gap-1 text-emerald-400">
                        <CheckCircle2 className="h-3 w-3" />
                        {snap.auditScore.toFixed(0)}
                      </span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </aside>
  );
};
