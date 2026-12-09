import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  X,
  CheckCircle2,
  Download,
  ExternalLink,
  ShieldCheck,
  Loader2,
  AlertCircle,
  FileText,
} from 'lucide-react';
import type { BuildResponse } from '../types';

interface BuildDrawerProps {
  open: boolean;
  building: boolean;
  result: BuildResponse | null;
  error: string | null;
  onClose: () => void;
  onOpenInLceda: (projectDir: string) => Promise<void>;
}

export const BuildDrawer: React.FC<BuildDrawerProps> = ({
  open,
  building,
  result,
  error,
  onClose,
  onOpenInLceda,
}) => {
  const [opening, setOpening] = useState(false);

  const handleOpen = async () => {
    if (!result?.project_dir) return;
    setOpening(true);
    try {
      await onOpenInLceda(result.project_dir);
    } finally {
      setOpening(false);
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.14 }}
            onClick={onClose}
            className="fixed inset-0 z-40 bg-black/60 backdrop-blur-[2px]"
          />
          <motion.aside
            initial={{ x: 460 }}
            animate={{ x: 0 }}
            exit={{ x: 460 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="fixed top-0 right-0 bottom-0 z-50 flex w-[460px] max-w-[94vw] flex-col border-l border-[#2E2E35] bg-[#18181C] shadow-2xl"
          >
            <div className="flex h-14 items-center justify-between border-b border-[#26262B] px-5">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-4 w-4 text-[#D4D4DC]" />
                <h2 className="text-[15px] font-medium text-[#F2F2F5]">原生 .eprj3 工程交付</h2>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="关闭"
                className="cursor-pointer rounded-md p-1.5 text-[#8E8E98] hover:bg-[#26262E] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-5">
              {building && (
                <div className="flex flex-col items-center justify-center py-20 text-center">
                  <Loader2 className="h-8 w-8 animate-spin text-[#F2F2F5]" />
                  <p className="mt-4 text-[14px] font-medium text-[#F2F2F5]">
                    正在通过嘉立创 EDA Pro 无头会话构建工程...
                  </p>
                  <p className="mt-2 font-mono text-[12px] text-[#8E8E98]">
                    矢量分批写入 · 阻焊板厚注入 · 格式校验 · 独立重开 DRC
                  </p>
                </div>
              )}

              {!building && error && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-[13px] text-rose-200">
                  <div className="mb-1.5 flex items-center gap-2 font-medium text-rose-300">
                    <AlertCircle className="h-4 w-4" />
                    构建中断
                  </div>
                  <p className="leading-relaxed">{error}</p>
                </div>
              )}

              {!building && result && (
                <>
                  <div
                    className={`rounded-xl border p-4 ${
                      result.ok
                        ? 'border-emerald-500/35 bg-emerald-500/10'
                        : 'border-amber-500/35 bg-amber-500/10'
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      <CheckCircle2
                        className={`h-4 w-4 ${
                          result.ok ? 'text-emerald-400' : 'text-amber-400'
                        }`}
                      />
                      <span className="text-[14px] font-medium text-[#F2F2F5]">
                        {result.ok ? '原生工程全链路验收通过' : '工程已生成，存在告警'}
                      </span>
                    </div>
                    <div className="mt-3.5 grid grid-cols-3 gap-2.5 font-mono tabular-nums">
                      <div className="rounded-lg bg-[#121214]/85 px-3 py-2.5">
                        <div className="text-[12px] text-[#8E8E98]">格式校验</div>
                        <div className="mt-1 text-[14px] font-medium text-emerald-300">
                          {result.format_valid ? 'PASS' : 'FAIL'}
                        </div>
                      </div>
                      <div className="rounded-lg bg-[#121214]/85 px-3 py-2.5">
                        <div className="text-[12px] text-[#8E8E98]">重开 DRC</div>
                        <div className="mt-1 text-[14px] font-medium text-emerald-300">
                          {result.drc_errors ?? '-'} 错误
                        </div>
                      </div>
                      <div className="rounded-lg bg-[#121214]/85 px-3 py-2.5">
                        <div className="text-[12px] text-[#8E8E98]">矢量顶点</div>
                        <div className="mt-1 text-[14px] font-medium text-[#F2F2F5]">
                          {(result.geometry_summary?.total_vertices ?? 0).toLocaleString()}
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2.5">
                    {result.project_dir && (
                      <button
                        type="button"
                        onClick={handleOpen}
                        disabled={opening}
                        className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-lg bg-[#F2F2F5] py-2.5 text-[14px] font-medium text-[#141416] hover:bg-white disabled:opacity-60"
                      >
                        {opening ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <ExternalLink className="h-4 w-4" />
                        )}
                        <span>在嘉立创 EDA 专业版中立即打开</span>
                      </button>
                    )}

                    {result.zip_url && (
                      <a
                        href={result.zip_url}
                        className="flex w-full items-center justify-center gap-2 rounded-lg border border-[#34343D] bg-[#222228] py-2.5 text-[13px] font-medium text-[#F2F2F5] hover:bg-[#2B2B33]"
                      >
                        <Download className="h-4 w-4" />
                        <span>下载完整交付包（.eprj3 + 预览 + 核对卡）</span>
                      </a>
                    )}
                  </div>

                  {result.checklist_markdown && (
                    <div className="rounded-xl border border-[#2A2A31] bg-[#121214] p-4">
                      <div className="mb-2.5 flex items-center gap-2 text-[13px] font-medium text-[#A1A1AA]">
                        <FileText className="h-4 w-4" />
                        嘉立创免费券下单核对卡
                      </div>
                      <pre className="max-h-68 overflow-y-auto font-mono text-[12px] leading-relaxed whitespace-pre-wrap text-[#C4C4CC]">
                        {result.checklist_markdown}
                      </pre>
                    </div>
                  )}
                </>
              )}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
};
