import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ReactFlow,
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  Position,
  useNodesState,
  useEdgesState,
  addEdge,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { motion, AnimatePresence } from 'motion/react';
import {
  Image as ImageIcon,
  Wand2,
  Layers,
  Sliders,
  Play,
  Plus,
  Copy,
  Check,
  Sparkles,
  X,
  RotateCcw,
  Cpu,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import type {
  BoardShape,
  CraftPresetId,
  GeometrySummary,
  LayerUrls,
  StylizeResponse,
} from '../types';

interface WorkflowCanvasProps {
  presetId: CraftPresetId;
  onSelectPreset: (p: CraftPresetId) => void;
  widthMm: number;
  heightMm: number;
  thicknessMm: number;
  minFeatureMm: number;
  shape: BoardShape;
  addHole: boolean;
  showOrderId: boolean;
  onChangeShape: (s: BoardShape) => void;
  onChangeAddHole: (v: boolean) => void;
  onToggleOrderId: () => void;
  layers: LayerUrls;
  frontLabel: string;
  auditScore: number;
  summary: GeometrySummary | null;
  isRendering: boolean;
  comfyOnline: boolean;
  onUploadFile: (side: 'front' | 'back', file: File) => Promise<void>;
  onRunPreview: () => Promise<void> | void;
  onRunBuild: () => void;
  onCompilePrompt: (
    subject: string,
    syntax: 'novelai_v5' | 'natural',
    mode: 'generate' | 'edit'
  ) => Promise<StylizeResponse | null>;
}

interface StudioNodeData extends Record<string, unknown> {
  kind: 'input' | 'ai' | 'craft' | 'mech' | 'output' | 'addon';
  title: string;
  subtitle?: string;
  badge?: string;
  pulsing?: boolean;
  enabled?: boolean;
  comfyOnline?: boolean;
  thumb?: string;
  backThumb?: string;
  presetId?: CraftPresetId;
  widthMm?: number;
  heightMm?: number;
  thicknessMm?: number;
  minFeatureMm?: number;
  shape?: BoardShape;
  addHole?: boolean;
  showOrderId?: boolean;
  auditScore?: number;
  vertices?: number;
  onTriggerUpload?: (side: 'front' | 'back') => void;
  onSelectPreset?: (p: CraftPresetId) => void;
  onToggleEnabled?: () => void;
  onOpenAiModal?: () => void;
  onChangeShape?: (s: BoardShape) => void;
  onChangeAddHole?: (v: boolean) => void;
  onToggleOrderId?: () => void;
  onRunPreview?: () => void;
  onRunBuild?: () => void;
  onRemoveSelf?: () => void;
}

const CRAFT_OPTIONS: { id: CraftPresetId; label: string }[] = [
  { id: 'black_gold_enig', label: '黑金沉金' },
  { id: 'white_color_silk', label: '白油彩印' },
  { id: 'cyber_translucent', label: '0.8 透光' },
  { id: 'halftone_retro', label: '沉金半调' },
];

const StudioFlowNode = memo(({ data, selected }: NodeProps<Node<StudioNodeData>>) => {
  const bypassed = data.enabled === false;
  const iconMap = {
    input: ImageIcon,
    ai: Wand2,
    craft: Layers,
    mech: Sliders,
    output: Play,
    addon: Cpu,
  };
  const Icon = iconMap[data.kind] || Cpu;

  return (
    <div
      className={`w-[266px] rounded-xl border transition-all duration-200 ${
        data.pulsing
          ? 'border-[#F2F2F5] bg-[#202026] shadow-[0_0_0_2px_rgba(242,242,245,0.22),0_14px_36px_rgba(0,0,0,0.65)]'
          : selected
            ? 'border-[#F2F2F5]/70 bg-[#1D1D22] shadow-[0_14px_40px_rgba(0,0,0,0.6)]'
            : 'border-[#2E2E35] bg-[#18181C] shadow-[0_10px_28px_rgba(0,0,0,0.45)] hover:border-[#42424C]'
      } ${bypassed ? 'opacity-55' : 'opacity-100'}`}
    >
      {data.kind !== 'input' && (
        <Handle
          type="target"
          position={Position.Left}
          className="!h-3 !w-3 !border-2 !border-[#18181C] !bg-[#A1A1AA]"
        />
      )}

      {/* Node Header */}
      <div className="flex items-center justify-between border-b border-[#27272E] px-4 py-3">
        <div className="flex items-center gap-2">
          <Icon className="h-4 w-4 text-[#D4D4DC]" />
          <span className="text-[14px] font-medium text-[#F2F2F5]">{data.title}</span>
        </div>
        <div className="flex items-center gap-1.5">
          {data.badge && (
            <span className="rounded-md bg-[#26262D] px-2 py-0.5 font-mono text-[12px] text-[#A1A1AA]">
              {data.badge}
            </span>
          )}
          {data.kind === 'addon' && data.onRemoveSelf && (
            <button
              type="button"
              onClick={data.onRemoveSelf}
              title="移除节点"
              className="cursor-pointer rounded p-0.5 text-[#71717A] hover:bg-[#2A2A32] hover:text-[#F2F2F5]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Node Body */}
      <div className="space-y-3 p-4">
        {data.kind === 'input' && (
          <>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => data.onTriggerUpload?.('front')}
                className="group cursor-pointer overflow-hidden rounded-lg border border-[#2C2C33] bg-[#121214] p-1.5 text-center transition-colors hover:border-[#52525E]"
              >
                <div className="relative h-20 w-full overflow-hidden rounded bg-[#0E0E10]">
                  {data.thumb && (
                    <img src={data.thumb} alt="正面" className="h-full w-full object-contain" />
                  )}
                  <div className="absolute inset-0 flex items-center justify-center bg-black/55 opacity-0 transition-opacity group-hover:opacity-100">
                    <Upload className="h-4 w-4 text-white" />
                  </div>
                </div>
                <div className="mt-1.5 text-[12px] text-[#A1A1AA]">点击换正面</div>
              </button>

              <button
                type="button"
                onClick={() => data.onTriggerUpload?.('back')}
                className="group cursor-pointer overflow-hidden rounded-lg border border-[#2C2C33] bg-[#121214] p-1.5 text-center transition-colors hover:border-[#52525E]"
              >
                <div className="relative flex h-20 w-full items-center justify-center overflow-hidden rounded bg-[#0E0E10]">
                  {data.backThumb ? (
                    <img src={data.backThumb} alt="背面" className="h-full w-full object-contain" />
                  ) : (
                    <span className="text-[12px] text-[#52525B]">单面</span>
                  )}
                  <div className="absolute inset-0 flex items-center justify-center bg-black/55 opacity-0 transition-opacity group-hover:opacity-100">
                    <Upload className="h-4 w-4 text-white" />
                  </div>
                </div>
                <div className="mt-1.5 text-[12px] text-[#A1A1AA]">点击换背面</div>
              </button>
            </div>
            <div className="truncate text-[13px] text-[#A1A1AA]">{data.subtitle}</div>
          </>
        )}

        {data.kind === 'ai' && (
          <>
            <div className="flex items-center justify-between text-[13px]">
              <span className="text-[#A1A1AA]">启用 AI 重绘 / 生图</span>
              <button
                type="button"
                onClick={data.onToggleEnabled}
                className={`relative h-5 w-9 cursor-pointer rounded-full transition-colors ${
                  !bypassed ? 'bg-[#F2F2F5]' : 'bg-[#32323A]'
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full transition-transform ${
                    !bypassed ? 'translate-x-4 bg-[#141416]' : 'translate-x-0 bg-[#8E8E98]'
                  }`}
                />
              </button>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-[#131316] px-3 py-2 text-[12px]">
              <span className="text-[#8E8E98]">本机 Novel Studio</span>
              <span className={data.comfyOnline ? 'text-emerald-400' : 'text-[#71717A]'}>
                {data.comfyOnline ? '在线' : '离线配方'}
              </span>
            </div>
            <button
              type="button"
              onClick={data.onOpenAiModal}
              className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-lg border border-[#363640] bg-[#24242A] py-2 text-[13px] font-medium text-[#F2F2F5] transition-colors hover:bg-[#2E2E36]"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>打开提示词编译器</span>
            </button>
          </>
        )}

        {data.kind === 'craft' && (
          <>
            <div className="grid grid-cols-2 gap-1.5">
              {CRAFT_OPTIONS.map((c) => {
                const isSel = data.presetId === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => data.onSelectPreset?.(c.id)}
                    className={`cursor-pointer rounded-md border px-2.5 py-1.5 text-[13px] transition-colors ${
                      isSel
                        ? 'border-[#F2F2F5]/60 bg-[#2C2C34] font-medium text-[#F2F2F5]'
                        : 'border-[#2B2B32] bg-[#141416] text-[#A1A1AA] hover:text-[#F2F2F5]'
                    }`}
                  >
                    {c.label}
                  </button>
                );
              })}
            </div>
            <div className="flex items-center justify-between rounded-lg bg-[#131316] px-3 py-2 font-mono text-[12px] tabular-nums">
              <span className="text-[#8E8E98]">DFM 质检</span>
              <span className="font-medium text-emerald-400">
                {(data.auditScore ?? 100).toFixed(0)} · ≥{data.minFeatureMm?.toFixed(2)}mm
              </span>
            </div>
          </>
        )}

        {data.kind === 'mech' && (
          <div className="space-y-2.5 text-[13px]">
            <div className="flex items-center justify-between font-mono text-[13px] tabular-nums text-[#D4D4DC]">
              <span className="font-sans text-[#A1A1AA]">物理规格</span>
              <span>
                {data.widthMm}×{data.heightMm}×{data.thicknessMm}mm
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[#A1A1AA]">板框形态</span>
              <button
                type="button"
                onClick={() =>
                  data.onChangeShape?.(data.shape === 'contour' ? 'rounded_rect' : 'contour')
                }
                className={`cursor-pointer rounded px-2.5 py-1 text-[12px] ${
                  data.shape === 'contour'
                    ? 'bg-[#F2F2F5] font-medium text-[#141416]'
                    : 'bg-[#26262D] text-[#A1A1AA]'
                }`}
              >
                {data.shape === 'contour' ? '异形轮廓' : '圆角矩形'}
              </button>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[#A1A1AA]">质心防歪挂孔</span>
              <button
                type="button"
                onClick={() => data.onChangeAddHole?.(!data.addHole)}
                className={`cursor-pointer rounded px-2.5 py-1 text-[12px] ${
                  data.addHole
                    ? 'bg-[#F2F2F5] font-medium text-[#141416]'
                    : 'bg-[#26262D] text-[#A1A1AA]'
                }`}
              >
                {data.addHole ? '已打孔' : '关闭'}
              </button>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[#A1A1AA]">客编避让预览</span>
              <button
                type="button"
                onClick={data.onToggleOrderId}
                className={`cursor-pointer rounded px-2.5 py-1 text-[12px] ${
                  data.showOrderId
                    ? 'bg-[#F2F2F5] font-medium text-[#141416]'
                    : 'bg-[#26262D] text-[#A1A1AA]'
                }`}
              >
                {data.showOrderId ? '显示' : '隐藏'}
              </button>
            </div>
          </div>
        )}

        {data.kind === 'output' && (
          <div className="space-y-3">
            <div className="flex items-center justify-between rounded-lg bg-[#131316] px-3 py-2 font-mono text-[12px] tabular-nums">
              <span className="text-[#8E8E98]">矢量顶点数</span>
              <span className="text-[#F2F2F5]">{(data.vertices ?? 0).toLocaleString()}</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={data.onRunPreview}
                className="cursor-pointer rounded-lg border border-[#363640] bg-[#24242A] py-2 text-[13px] font-medium text-[#F2F2F5] hover:bg-[#2E2E36]"
              >
                重算预览
              </button>
              <button
                type="button"
                onClick={data.onRunBuild}
                className="cursor-pointer rounded-lg bg-[#F2F2F5] py-2 text-[13px] font-medium text-[#141416] hover:bg-white"
              >
                导出 .eprj3
              </button>
            </div>
          </div>
        )}

        {data.kind === 'addon' && (
          <div className="text-[13px] leading-relaxed text-[#A1A1AA]">{data.subtitle}</div>
        )}
      </div>

      {data.kind !== 'output' && (
        <Handle
          type="source"
          position={Position.Right}
          className="!h-3 !w-3 !border-2 !border-[#18181C] !bg-[#F2F2F5]"
        />
      )}
    </div>
  );
});

const nodeTypes = { studio: StudioFlowNode };

export const WorkflowCanvas: React.FC<WorkflowCanvasProps> = ({
  presetId,
  onSelectPreset,
  widthMm,
  heightMm,
  thicknessMm,
  minFeatureMm,
  shape,
  addHole,
  showOrderId,
  onChangeShape,
  onChangeAddHole,
  onToggleOrderId,
  layers,
  frontLabel,
  auditScore,
  summary,
  comfyOnline,
  onUploadFile,
  onRunPreview,
  onRunBuild,
  onCompilePrompt,
}) => {
  const [aiEnabled, setAiEnabled] = useState(true);
  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [pulsingId, setPulsingId] = useState<string | null>(null);

  const frontUploadRef = useRef<HTMLInputElement>(null);
  const backUploadRef = useRef<HTMLInputElement>(null);

  // Prompt Compiler Modal State
  const [subject, setSubject] = useState('白发赛博巫女，金色微芯片护符，锐利眼线，动态半身像');
  const [syntax, setSyntax] = useState<'novelai_v5' | 'natural'>('novelai_v5');
  const [mode, setMode] = useState<'generate' | 'edit'>('generate');
  const [compiled, setCompiled] = useState<StylizeResponse | null>(null);
  const [compiling, setCompiling] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const handleRunAnimatedPipeline = useCallback(async () => {
    const seq = ['n-input', 'n-ai', 'n-craft', 'n-mech', 'n-output'];
    let idx = 0;
    setPulsingId(seq[0]);
    const timer = window.setInterval(() => {
      idx = (idx + 1) % seq.length;
      setPulsingId(seq[idx]);
    }, 320);
    try {
      await onRunPreview();
    } finally {
      window.clearInterval(timer);
      setPulsingId(null);
    }
  }, [onRunPreview]);

  const triggerUpload = useCallback((side: 'front' | 'back') => {
    if (side === 'front') frontUploadRef.current?.click();
    else backUploadRef.current?.click();
  }, []);

  const buildCoreNodes = useCallback(
    (): Node<StudioNodeData>[] => [
      {
        id: 'n-input',
        type: 'studio',
        position: { x: 40, y: 120 },
        data: {
          kind: 'input',
          title: '画稿输入',
          badge: 'SOURCE',
          subtitle: frontLabel,
          thumb: layers.front_cutout,
          backThumb: layers.back_cutout,
          pulsing: pulsingId === 'n-input',
          onTriggerUpload: triggerUpload,
        },
      },
      {
        id: 'n-ai',
        type: 'studio',
        position: { x: 356, y: 130 },
        data: {
          kind: 'ai',
          title: 'AI 工艺约束',
          badge: aiEnabled ? '3-SKILL' : '直通',
          enabled: aiEnabled,
          comfyOnline,
          pulsing: pulsingId === 'n-ai',
          onToggleEnabled: () => setAiEnabled((v) => !v),
          onOpenAiModal: () => setAiModalOpen(true),
        },
      },
      {
        id: 'n-craft',
        type: 'studio',
        position: { x: 672, y: 110 },
        data: {
          kind: 'craft',
          title: '工艺分色与 DFM',
          badge: 'LAB',
          presetId,
          auditScore,
          minFeatureMm,
          pulsing: pulsingId === 'n-craft',
          onSelectPreset,
        },
      },
      {
        id: 'n-mech',
        type: 'studio',
        position: { x: 988, y: 100 },
        data: {
          kind: 'mech',
          title: '板框与机械加工',
          badge: 'CAD',
          widthMm,
          heightMm,
          thicknessMm,
          shape,
          addHole,
          showOrderId,
          pulsing: pulsingId === 'n-mech',
          onChangeShape,
          onChangeAddHole,
          onToggleOrderId,
        },
      },
      {
        id: 'n-output',
        type: 'studio',
        position: { x: 1304, y: 130 },
        data: {
          kind: 'output',
          title: '原生 .eprj3 输出',
          badge: 'DRC=0',
          vertices: summary?.total_vertices ?? 0,
          pulsing: pulsingId === 'n-output',
          onRunPreview: handleRunAnimatedPipeline,
          onRunBuild,
        },
      },
    ],
    [
      frontLabel,
      layers.front_cutout,
      layers.back_cutout,
      pulsingId,
      triggerUpload,
      aiEnabled,
      comfyOnline,
      presetId,
      auditScore,
      minFeatureMm,
      onSelectPreset,
      widthMm,
      heightMm,
      thicknessMm,
      shape,
      addHole,
      showOrderId,
      onChangeShape,
      onChangeAddHole,
      onToggleOrderId,
      summary?.total_vertices,
      handleRunAnimatedPipeline,
      onRunBuild,
    ]
  );

  const initialEdges = useMemo<Edge[]>(
    () => [
      { id: 'e1', source: 'n-input', target: 'n-ai', animated: true },
      { id: 'e2', source: 'n-ai', target: 'n-craft', animated: true },
      { id: 'e3', source: 'n-craft', target: 'n-mech', animated: true },
      { id: 'e4', source: 'n-mech', target: 'n-output', animated: true },
    ],
    []
  );

  const [nodes, setNodes, onNodesChange] = useNodesState<Node<StudioNodeData>>(buildCoreNodes());
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges);

  useEffect(() => {
    const fresh = buildCoreNodes();
    const byId = new Map(fresh.map((n) => [n.id, n.data]));
    setNodes((prev) =>
      prev.map((node) => {
        const nextData = byId.get(node.id);
        return nextData ? { ...node, data: nextData } : node;
      })
    );
  }, [buildCoreNodes, setNodes]);

  const onConnect = useCallback(
    (params: Connection) => setEdges((eds) => addEdge({ ...params, animated: true }, eds)),
    [setEdges]
  );

  const removeAddonNode = useCallback(
    (id: string) => {
      setNodes((prev) => prev.filter((n) => n.id !== id));
      setEdges((prev) => prev.filter((e) => e.source !== id && e.target !== id));
      toast('已移除扩展节点');
    },
    [setNodes, setEdges]
  );

  const addAddonNode = (title: string, badge: string, subtitle: string) => {
    const id = `addon-${Date.now()}`;
    const newNode: Node<StudioNodeData> = {
      id,
      type: 'studio',
      position: { x: 988, y: 390 },
      data: {
        kind: 'addon',
        title,
        badge,
        subtitle,
        onRemoveSelf: () => removeAddonNode(id),
      },
    };
    setNodes((prev) => [...prev, newNode]);
    setEdges((prev) => [
      ...prev,
      { id: `e-${id}-in`, source: 'n-craft', target: id, animated: true },
      { id: `e-${id}-out`, source: id, target: 'n-output', animated: true },
    ]);
    setAddMenuOpen(false);
    toast.success(`已挂载「${title}」扩展节点`);
  };

  const resetLayout = () => {
    setNodes(buildCoreNodes());
    setEdges(initialEdges);
    toast('已整理画布布局');
  };

  const handleCompile = async () => {
    setCompiling(true);
    try {
      const res = await onCompilePrompt(subject, syntax, mode);
      if (res) {
        setCompiled(res);
        toast.success('已编译 PCB 专精提示词配方');
      }
    } finally {
      setCompiling(false);
    }
  };

  const copyText = (k: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(k);
    toast.success('已复制到剪贴板');
    setTimeout(() => setCopiedKey(null), 1500);
  };

  return (
    <div className="relative flex flex-1 overflow-hidden bg-[#121214]">
      {/* Hidden file pickers wired directly to the Input Node */}
      <input
        ref={frontUploadRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onUploadFile('front', f);
        }}
      />
      <input
        ref={backUploadRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onUploadFile('back', f);
        }}
      />

      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        fitView
        fitViewOptions={{ padding: 0.22 }}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} color="#2C2C34" />
        <Controls showInteractive={false} />
      </ReactFlow>

      {/* Minimal Floating Canvas Toolbar */}
      <div className="absolute top-4 left-4 z-10 flex items-center gap-2">
        <div className="relative">
          <button
            type="button"
            onClick={() => setAddMenuOpen((v) => !v)}
            className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#32323A] bg-[#1A1A1F]/95 px-3.5 py-2 text-[13px] font-medium text-[#F2F2F5] shadow-lg backdrop-blur-md transition-colors hover:bg-[#24242B]"
          >
            <Plus className="h-4 w-4" />
            <span>添加扩展节点</span>
          </button>

          <AnimatePresence>
            {addMenuOpen && (
              <motion.div
                initial={{ opacity: 0, y: 6, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 4, scale: 0.97 }}
                transition={{ duration: 0.14 }}
                className="absolute top-12 left-0 w-68 rounded-xl border border-[#32323A] bg-[#1A1A1F] p-1.5 shadow-2xl"
              >
                <button
                  type="button"
                  onClick={() =>
                    addAddonNode(
                      'NFC 13.56MHz 线圈',
                      'Phase 2B',
                      '自动布放 13.56MHz 天线线圈与立创 NTAG215 焊盘，并在正面自动避让铺铜。'
                    )
                  }
                  className="flex w-full cursor-pointer flex-col rounded-lg px-3 py-2 text-left hover:bg-[#26262D]"
                >
                  <span className="text-[13px] font-medium text-[#F2F2F5]">
                    NFC 13.56MHz 互动线圈
                  </span>
                  <span className="text-[12px] text-[#8E8E98]">立创 NTAG215 名片扩展槽</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    addAddonNode(
                      '透光板 LED 供电焊盘',
                      'Phase 2B',
                      '为 0.8mm 赛博透光板预留 0603 侧发光 LED 阵列与 Type-C 取电接口。'
                    )
                  }
                  className="flex w-full cursor-pointer flex-col rounded-lg px-3 py-2 text-left hover:bg-[#26262D]"
                >
                  <span className="text-[13px] font-medium text-[#F2F2F5]">
                    0.8mm 透光 LED 供电模块
                  </span>
                  <span className="text-[12px] text-[#8E8E98]">Type-C + 侧发光 LED 扩展槽</span>
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <button
          type="button"
          onClick={resetLayout}
          className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#32323A] bg-[#1A1A1F]/95 px-3 py-2 text-[13px] text-[#A1A1AA] shadow-lg backdrop-blur-md transition-colors hover:bg-[#24242B] hover:text-[#F2F2F5]"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          <span>整理布局</span>
        </button>

        <button
          type="button"
          onClick={handleRunAnimatedPipeline}
          className="flex cursor-pointer items-center gap-1.5 rounded-lg bg-[#F2F2F5] px-3.5 py-2 text-[13px] font-medium text-[#141416] shadow-lg transition-colors hover:bg-white"
        >
          <Play className="h-3.5 w-3.5" />
          <span>运行整条管线</span>
        </button>
      </div>

      {/* Focused AI Prompt Compiler Modal */}
      <AnimatePresence>
        {aiModalOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setAiModalOpen(false)}
              className="fixed inset-0 z-40 bg-black/60 backdrop-blur-[2px]"
            />
            <motion.div
              initial={{ opacity: 0, scale: 0.96, y: 12 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
              className="fixed top-1/2 left-1/2 z-50 w-[680px] max-w-[92vw] -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-[#34343D] bg-[#1A1A1F] p-6 shadow-2xl"
            >
              <div className="mb-5 flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <Wand2 className="h-4 w-4 text-[#F2F2F5]" />
                  <h3 className="text-[15px] font-medium text-[#F2F2F5]">
                    二次元 PCB 提示词编译器
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => setAiModalOpen(false)}
                  className="cursor-pointer rounded-md p-1.5 text-[#8E8E98] hover:bg-[#282830] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="mb-4 flex flex-wrap items-center gap-2">
                <div className="flex rounded-lg border border-[#2E2E35] bg-[#131316] p-1">
                  {(['generate', 'edit'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(m)}
                      className={`cursor-pointer rounded-md px-3 py-1 text-[13px] ${
                        mode === m
                          ? 'bg-[#2A2A32] font-medium text-[#F2F2F5]'
                          : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                      }`}
                    >
                      {m === 'generate' ? '无图起手' : '原图减法重绘'}
                    </button>
                  ))}
                </div>
                <div className="flex rounded-lg border border-[#2E2E35] bg-[#131316] p-1 font-mono">
                  {(['novelai_v5', 'natural'] as const).map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setSyntax(s)}
                      className={`cursor-pointer rounded-md px-3 py-1 text-[13px] ${
                        syntax === s
                          ? 'bg-[#2A2A32] font-medium text-[#F2F2F5]'
                          : 'text-[#8E8E98] hover:text-[#D4D4DC]'
                      }`}
                    >
                      {s === 'novelai_v5' ? 'NovelAI V5' : 'Nano Banana'}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex gap-2.5">
                <input
                  type="text"
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  placeholder="描述角色、服饰与配饰..."
                  className="flex-1 rounded-lg border border-[#32323A] bg-[#121214] px-3.5 py-2.5 text-[14px] text-[#F2F2F5] placeholder-[#65656E] focus:border-[#52525B] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleCompile}
                  disabled={compiling}
                  className="cursor-pointer rounded-lg bg-[#F2F2F5] px-4 py-2.5 text-[14px] font-medium text-[#141416] hover:bg-white disabled:opacity-50"
                >
                  {compiling ? '编译中...' : '生成配方'}
                </button>
              </div>

              {compiled && (
                <div className="mt-5 max-h-[340px] space-y-3 overflow-y-auto pr-1">
                  <div className="rounded-xl border border-[#2C2C33] bg-[#131316] p-3.5">
                    <div className="mb-1.5 flex items-center justify-between font-mono text-[12px] text-[#A1A1AA]">
                      <span>BASE PROMPT · 线宽 ≥ {compiled.min_printable_line_mm}mm</span>
                      <button
                        type="button"
                        onClick={() => copyText('base', compiled.prompt)}
                        className="flex cursor-pointer items-center gap-1 text-[#F2F2F5]"
                      >
                        {copiedKey === 'base' ? (
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                        复制
                      </button>
                    </div>
                    <p className="font-mono text-[12px] leading-relaxed text-[#D4D4DC]">
                      {compiled.prompt}
                    </p>
                  </div>

                  {compiled.character_prompt && (
                    <div className="rounded-xl border border-[#2C2C33] bg-[#131316] p-3.5">
                      <div className="mb-1.5 flex items-center justify-between font-mono text-[12px] text-[#A1A1AA]">
                        <span>CHARACTER SLOT</span>
                        <button
                          type="button"
                          onClick={() => copyText('char', compiled.character_prompt!)}
                          className="flex cursor-pointer items-center gap-1 text-[#F2F2F5]"
                        >
                          {copiedKey === 'char' ? (
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                          复制
                        </button>
                      </div>
                      <p className="font-mono text-[12px] text-[#D4D4DC]">
                        {compiled.character_prompt}
                      </p>
                    </div>
                  )}

                  {compiled.undesired_content && (
                    <div className="rounded-xl border border-[#2C2C33] bg-[#131316] p-3.5">
                      <div className="mb-1.5 flex items-center justify-between font-mono text-[12px] text-[#A1A1AA]">
                        <span>UNDESIRED CONTENT</span>
                        <button
                          type="button"
                          onClick={() => copyText('uc', compiled.undesired_content!)}
                          className="flex cursor-pointer items-center gap-1 text-[#F2F2F5]"
                        >
                          {copiedKey === 'uc' ? (
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                          复制
                        </button>
                      </div>
                      <p className="font-mono text-[12px] leading-relaxed text-[#8E8E98]">
                        {compiled.undesired_content}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  );
};
