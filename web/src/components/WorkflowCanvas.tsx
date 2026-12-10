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
import {
  Play,
  Plus,
  Sparkles,
  Download,
  Upload,
  Cpu,
  Trash2,
  Loader2,
  ArrowUpRight,
  Wand2,
  CheckCircle2,
  AlertCircle,
  Radio,
} from 'lucide-react';
import { toast } from 'sonner';
import type {
  BuildResponse,
  CraftPresetId,
  GeometrySummary,
  LayerUrls,
} from '../types';

type PortType = 'image' | 'mask' | 'stack' | 'hardware' | 'board' | 'pcb';

interface PortSpec {
  id: string;
  label: string;
  port_type: PortType;
  required?: boolean;
}

interface CatalogEntry {
  type: string;
  category: string;
  category_label: string;
  title: string;
  description: string;
  inputs: PortSpec[];
  outputs: PortSpec[];
  default_params: Record<string, unknown>;
}

interface WireGraphNode {
  id: string;
  type: string;
  label?: string | null;
  position: { x: number; y: number };
  params: Record<string, unknown>;
}

interface WireGraphEdge {
  id: string;
  source: string;
  source_handle: string;
  target: string;
  target_handle: string;
}

interface WireGraph {
  id: string;
  name: string;
  description: string;
  nodes: WireGraphNode[];
  edges: WireGraphEdge[];
}

interface NodeTrace {
  node_id: string;
  node_type: string;
  status: 'ok' | 'cached' | 'skipped' | 'error';
  duration_ms: number;
  cached: boolean;
  preview_url?: string | null;
  meta?: Record<string, unknown>;
  error?: string | null;
}

interface DagNodeData extends Record<string, unknown> {
  nodeType: string;
  title: string;
  catalog: CatalogEntry;
  params: Record<string, unknown>;
  trace?: NodeTrace;
  onUpdateParam: (nodeId: string, key: string, value: unknown) => void;
  onDeleteNode: (nodeId: string) => void;
  onUploadForNode: (nodeId: string, file: File) => void;
  onRunDag: () => void;
  onBuildDag: () => void;
  isRunning: boolean;
}

const PORT_COLORS: Record<PortType, string> = {
  board: '#A1A1AA',
  image: '#38BDF8',
  mask: '#E5BE4B',
  stack: '#34D399',
  hardware: '#C084FC',
  pcb: '#F2F2F5',
};

const DagNodeCard = memo(({ id, data, selected }: NodeProps<Node<DagNodeData>>) => {
  const fileRef = useRef<HTMLInputElement>(null);
  const { catalog, params, trace, onUpdateParam, onDeleteNode, onUploadForNode } = data;
  const isError = trace?.status === 'error';
  const isHardware = catalog.type === 'nfc_coil';

  return (
    <div
      className={`relative w-[248px] rounded-xl border bg-[#19191E] text-[#F2F2F5] shadow-[0_14px_36px_rgba(0,0,0,0.55)] transition-all ${
        isError
          ? 'border-rose-500/75 ring-1 ring-rose-500/30'
          : selected
            ? 'border-[#6A6A7A] ring-1 ring-white/15'
            : isHardware
              ? 'border-violet-500/45 hover:border-violet-400/70'
              : 'border-[#2D2D36] hover:border-[#42424F]'
      }`}
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[#26262E] px-3 py-2">
        <div className="flex min-w-0 items-center gap-1.5">
          {isHardware && <Radio className="h-3.5 w-3.5 shrink-0 text-violet-400" />}
          <span className="truncate text-[12px] font-medium text-[#F2F2F5]">
            {data.title || catalog.title}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {trace && (
            <span
              className={`rounded px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${
                isError
                  ? 'bg-rose-500/20 text-rose-300'
                  : trace.cached
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : 'bg-[#26262F] text-[#A1A1AA]'
              }`}
            >
              {isError ? 'ERR' : trace.cached ? '0ms' : `${Math.round(trace.duration_ms)}ms`}
            </span>
          )}
          {catalog.type !== 'board_spec' && catalog.type !== 'pcb_output' && (
            <button
              type="button"
              onClick={() => onDeleteNode(id)}
              title="删除节点"
              className="nodrag cursor-pointer rounded p-0.5 text-[#71717A] hover:bg-[#272730] hover:text-rose-300"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          )}
        </div>
      </div>

      {/* Typed Ports Area */}
      <div className="relative flex justify-between gap-2 px-3 py-2 text-[11px]">
        <div className="flex flex-col gap-2">
          {catalog.inputs.map((inp) => (
            <div key={inp.id} className="relative flex items-center gap-1.5 pl-1">
              <Handle
                type="target"
                position={Position.Left}
                id={inp.id}
                style={{
                  left: -17,
                  width: 10,
                  height: 10,
                  background: PORT_COLORS[inp.port_type],
                  border: '2px solid #19191E',
                }}
              />
              <span className="text-[#A1A1AA]">{inp.label}</span>
            </div>
          ))}
        </div>

        <div className="flex flex-col items-end gap-2">
          {catalog.outputs.map((out) => (
            <div key={out.id} className="relative flex items-center gap-1.5 pr-1">
              <span className="text-[#D4D4DC]">{out.label}</span>
              <Handle
                type="source"
                position={Position.Right}
                id={out.id}
                style={{
                  right: -17,
                  width: 10,
                  height: 10,
                  background: PORT_COLORS[out.port_type],
                  border: '2px solid #19191E',
                }}
              />
            </div>
          ))}
        </div>
      </div>

      {/* Inline Parameter Controls (nodrag so sliders/inputs work effortlessly!) */}
      <div className="nodrag space-y-2 border-t border-[#23232B] px-3 py-2 text-[11px]">
        {catalog.type === 'board_spec' && (
          <div className="space-y-1.5">
            <div className="grid grid-cols-2 gap-1.5">
              <label className="flex items-center justify-between rounded bg-[#121215] px-2 py-1">
                <span className="text-[#8E8E98]">W</span>
                <input
                  type="number"
                  value={Number(params.width_mm ?? 75)}
                  onChange={(e) => onUpdateParam(id, 'width_mm', Number(e.target.value) || 56)}
                  className="w-12 bg-transparent text-right font-mono text-[#F2F2F5] focus:outline-none"
                />
              </label>
              <label className="flex items-center justify-between rounded bg-[#121215] px-2 py-1">
                <span className="text-[#8E8E98]">H</span>
                <input
                  type="number"
                  value={Number(params.height_mm ?? 100)}
                  onChange={(e) => onUpdateParam(id, 'height_mm', Number(e.target.value) || 100)}
                  className="w-12 bg-transparent text-right font-mono text-[#F2F2F5] focus:outline-none"
                />
              </label>
            </div>
            <label className="flex cursor-pointer items-center justify-between text-[#A1A1AA]">
              <span>质心挂孔</span>
              <input
                type="checkbox"
                checked={Boolean(params.add_lanyard_hole)}
                onChange={(e) => onUpdateParam(id, 'add_lanyard_hole', e.target.checked)}
                className="accent-[#F2F2F5]"
              />
            </label>
          </div>
        )}

        {catalog.type === 'image_source' && (
          <div className="space-y-1.5">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) onUploadForNode(id, f);
                e.target.value = '';
              }}
            />
            <div className="flex items-center justify-between gap-1.5">
              <span className="truncate font-mono text-[10px] text-[#8E8E98]">
                {String(params.path || '').split('/').pop()}
              </span>
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="shrink-0 cursor-pointer rounded border border-[#32323D] bg-[#22222A] px-2 py-0.5 text-[11px] text-[#F2F2F5] hover:bg-[#2C2C36]"
              >
                换图
              </button>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[#8E8E98]">缩放</span>
              <input
                type="range"
                min={0.7}
                max={1.45}
                step={0.05}
                value={Number(params.art_scale ?? 1.0)}
                onChange={(e) => onUpdateParam(id, 'art_scale', Number(e.target.value))}
                className="studio-range flex-1"
              />
              <span className="w-8 text-right font-mono text-[10px]">
                {Math.round(Number(params.art_scale ?? 1.0) * 100)}%
              </span>
            </div>
          </div>
        )}

        {catalog.type === 'lineart_extract' && (
          <div className="flex items-center gap-2">
            <span className="text-[#8E8E98]">线宽</span>
            <input
              type="range"
              min={0.7}
              max={1.8}
              step={0.1}
              value={Number(params.line_weight ?? 1.0)}
              onChange={(e) => onUpdateParam(id, 'line_weight', Number(e.target.value))}
              className="studio-range flex-1"
            />
            <span className="w-7 text-right font-mono">
              {Number(params.line_weight ?? 1.0).toFixed(1)}
            </span>
          </div>
        )}

        {catalog.type === 'shadow_extract' && (
          <div className="flex items-center gap-2">
            <span className="text-[#8E8E98]">压黑</span>
            <input
              type="range"
              min={0}
              max={115}
              step={2}
              value={Number(params.shadow_depth ?? 64)}
              onChange={(e) => onUpdateParam(id, 'shadow_depth', Number(e.target.value))}
              className="studio-range flex-1"
            />
            <span className="w-6 text-right font-mono">{Number(params.shadow_depth ?? 64)}</span>
          </div>
        )}

        {catalog.type === 'text_mask' && (
          <div className="space-y-1.5">
            <input
              type="text"
              value={String(params.text ?? 'END-01')}
              onChange={(e) => onUpdateParam(id, 'text', e.target.value)}
              className="w-full rounded border border-[#30303A] bg-[#121215] px-2 py-1 font-mono text-[11px] text-[#F2F2F5] focus:border-[#52525E] focus:outline-none"
            />
            <div className="flex items-center justify-between gap-2">
              <label className="flex cursor-pointer items-center gap-1 text-[#A1A1AA]">
                <input
                  type="checkbox"
                  checked={Boolean(params.vertical)}
                  onChange={(e) => onUpdateParam(id, 'vertical', e.target.checked)}
                  className="accent-[#F2F2F5]"
                />
                <span>竖排</span>
              </label>
              <div className="flex items-center gap-1">
                <span className="text-[#8E8E98]">字号</span>
                <input
                  type="range"
                  min={3.5}
                  max={16}
                  step={0.5}
                  value={Number(params.font_size_mm ?? 6.5)}
                  onChange={(e) => onUpdateParam(id, 'font_size_mm', Number(e.target.value))}
                  className="studio-range w-16"
                />
              </div>
            </div>
          </div>
        )}

        {catalog.type === 'mask_boolean' && (
          <div className="grid grid-cols-4 gap-1">
            {(['OR', 'SUB', 'AND', 'INV'] as const).map((op) => (
              <button
                key={op}
                type="button"
                onClick={() => onUpdateParam(id, 'op', op)}
                className={`cursor-pointer rounded py-1 font-mono text-[11px] ${
                  String(params.op || 'OR').toUpperCase() === op
                    ? 'bg-[#E5BE4B] font-semibold text-[#141416]'
                    : 'bg-[#121215] text-[#A1A1AA] hover:text-white'
                }`}
              >
                {op}
              </button>
            ))}
          </div>
        )}

        {catalog.type === 'layer_composer' && (
          <div className="space-y-1.5">
            <select
              value={String(params.mode ?? 'custom_masks')}
              onChange={(e) => onUpdateParam(id, 'mode', e.target.value)}
              className="w-full rounded border border-[#30303A] bg-[#121215] px-2 py-1 text-[11px] text-[#F2F2F5] focus:outline-none"
            >
              <option value="custom_masks">纯节点掩膜组装</option>
              <option value="auto_tritone">AI 三色直出 + 叠加金</option>
              <option value="five_tone">五阶物理色阶</option>
              <option value="translucent">0.8mm 赛博透光</option>
              <option value="white_color_silk">白油全彩丝印</option>
              <option value="halftone">沉金半调网点</option>
            </select>
            <label className="flex cursor-pointer items-center justify-between text-[#A1A1AA]">
              <span>黑白反相</span>
              <input
                type="checkbox"
                checked={Boolean(params.invert_bw)}
                onChange={(e) => onUpdateParam(id, 'invert_bw', e.target.checked)}
                className="accent-[#F2F2F5]"
              />
            </label>
          </div>
        )}

        {catalog.type === 'nfc_coil' && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <span className="text-[#A1A1AA]">匝数</span>
              <input
                type="range"
                min={3}
                max={7}
                step={1}
                value={Number(params.turns ?? 5)}
                onChange={(e) => onUpdateParam(id, 'turns', Number(e.target.value))}
                className="studio-range flex-1"
              />
              <span className="font-mono text-violet-300">{Number(params.turns ?? 5)}T</span>
            </div>
            <label className="flex cursor-pointer items-center justify-between text-[#A1A1AA]">
              <span>线圈露 24K 沉金</span>
              <input
                type="checkbox"
                checked={params.expose_gold_coil !== false}
                onChange={(e) => onUpdateParam(id, 'expose_gold_coil', e.target.checked)}
                className="accent-violet-400"
              />
            </label>
            {trace?.meta && (
              <div className="rounded bg-violet-500/10 px-2 py-1 font-mono text-[10px] text-violet-200">
                L={String(trace.meta.inductance_uh)}µH · f₀≈{String(trace.meta.resonant_mhz_50pf)}
                MHz
              </div>
            )}
          </div>
        )}

        {catalog.type === 'pcb_output' && (
          <div className="grid grid-cols-2 gap-1.5">
            <button
              type="button"
              disabled={data.isRunning}
              onClick={data.onRunDag}
              className="flex cursor-pointer items-center justify-center gap-1 rounded-md border border-[#34343F] bg-[#22222A] py-1.5 font-medium text-[#F2F2F5] hover:bg-[#2C2C36] disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              <span>运行预览</span>
            </button>
            <button
              type="button"
              disabled={data.isRunning}
              onClick={data.onBuildDag}
              className="flex cursor-pointer items-center justify-center gap-1 rounded-md bg-[#F2F2F5] py-1.5 font-medium text-[#141416] hover:bg-white disabled:opacity-50"
            >
              <ArrowUpRight className="h-3 w-3" />
              <span>构建 .eprj3</span>
            </button>
          </div>
        )}
      </div>

      {/* Live Intermediate Node Output Thumbnail */}
      {trace?.preview_url && (
        <div className="border-t border-[#23232B] bg-[#121215] p-2">
          <img
            src={trace.preview_url}
            alt={catalog.title}
            draggable={false}
            className="mx-auto max-h-28 w-full rounded object-contain"
          />
        </div>
      )}

      {trace?.error && (
        <div className="border-t border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-[10px] text-rose-200">
          {trace.error}
        </div>
      )}
    </div>
  );
});
DagNodeCard.displayName = 'DagNodeCard';

interface WorkflowCanvasProps {
  frontPath: string;
  backPath: string | null;
  onSyncDagResult: (payload: {
    layers: LayerUrls;
    summary: GeometrySummary;
    auditScore: number;
    presetId: CraftPresetId;
    widthMm: number;
    heightMm: number;
    hasBack: boolean;
  }) => void;
  onSyncDagBuild: (buildRes: BuildResponse) => void;
}

export const WorkflowCanvas: React.FC<WorkflowCanvasProps> = ({
  frontPath,
  backPath,
  onSyncDagResult,
  onSyncDagBuild,
}) => {
  const [catalog, setCatalog] = useState<CatalogEntry[]>([]);
  const [templates, setTemplates] = useState<Record<string, WireGraph>>({});
  const [activeTemplateId, setActiveTemplateId] = useState<string>('dual_enig_eyes');
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<DagNodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [traces, setTraces] = useState<Record<string, NodeTrace>>({});
  const [isRunning, setIsRunning] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [nlPrompt, setNlPrompt] = useState('');
  const [nlBusy, setNlBusy] = useState(false);
  const [hwTelemetry, setHwTelemetry] = useState<Record<string, unknown> | null>(null);
  const importJsonRef = useRef<HTMLInputElement>(null);

  const catalogMap = useMemo(() => {
    const m: Record<string, CatalogEntry> = {};
    for (const c of catalog) m[c.type] = c;
    return m;
  }, [catalog]);

  // Serialize ReactFlow state -> backend WireGraph
  const serializeGraph = useCallback(
    (curNodes: Node<DagNodeData>[], curEdges: Edge[]): WireGraph => ({
      id: activeTemplateId,
      name: templates[activeTemplateId]?.name || 'LCEDA-Art2PCB DAG',
      description: templates[activeTemplateId]?.description || '',
      nodes: curNodes.map((n) => ({
        id: n.id,
        type: n.data.nodeType,
        label: n.data.title,
        position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
        params: n.data.params,
      })),
      edges: curEdges.map((e) => ({
        id: e.id,
        source: e.source,
        source_handle: e.sourceHandle || 'out',
        target: e.target,
        target_handle: e.targetHandle || 'in',
      })),
    }),
    [activeTemplateId, templates]
  );

  const nodesRef = useRef(nodes);
  const edgesRef = useRef(edges);
  nodesRef.current = nodes;
  edgesRef.current = edges;

  const executeDag = useCallback(
    async (buildEprj3 = false, customGraph?: WireGraph) => {
      const graph = customGraph || serializeGraph(nodesRef.current, edgesRef.current);
      if (graph.nodes.length === 0) return;
      setIsRunning(true);
      try {
        const resp = await fetch('/api/workflow/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ graph, build_eprj3: buildEprj3 }),
        });
        const data = await resp.json();
        const nextTraces: Record<string, NodeTrace> = {};
        for (const tr of (data.traces || []) as NodeTrace[]) {
          nextTraces[tr.node_id] = tr;
        }
        setTraces(nextTraces);
        setHwTelemetry(data.hardware_telemetry || null);

        if (!data.ok) {
          toast.error(data.error || '工作流执行中断，请检查红色报错节点的连线');
          return;
        }

        if (data.layers && data.summary) {
          onSyncDagResult({
            layers: data.layers,
            summary: data.summary,
            auditScore: data.audit?.score ?? 100,
            presetId: (data.spec?.preset_id || 'black_gold_enig') as CraftPresetId,
            widthMm: data.spec?.board?.width_mm ?? 75,
            heightMm: data.spec?.board?.height_mm ?? 100,
            hasBack: Boolean(data.layers.back_cutout),
          });
        }
        if (buildEprj3 && data.build) {
          onSyncDagBuild({
            ok: Boolean(data.build.ok),
            build_id: data.build.build_id || data.run_id,
            project_dir: data.build.project_dir || null,
            format_valid: Boolean(data.build.format_valid),
            drc_errors: data.build.drc_errors ?? 0,
            geometry_summary: data.summary,
            audit_front: data.audit ? { score: data.audit.score, passed: data.audit.passed } : null,
            zip_url: data.build.zip_url || null,
            checklist_markdown: data.build.checklist_markdown || '',
            notes: data.build.notes || [],
          });
          toast.success(`DAG 已编译原生 .eprj3（DRC = ${data.build.drc_errors ?? 0}）`);
        } else {
          toast.success(
            data.hardware_telemetry
              ? `DAG 执行完成（含 NFC ${data.hardware_telemetry.inductance_uh}µH），已同步 3D/2D 视图`
              : 'DAG 拓扑执行完成，已同步至 3D 影棚与 2D 检视'
          );
        }
      } catch {
        toast.error('DAG 执行服务连接失败');
      } finally {
        setIsRunning(false);
      }
    },
    [serializeGraph, onSyncDagResult, onSyncDagBuild]
  );

  const handleUpdateParam = useCallback(
    (nodeId: string, key: string, value: unknown) => {
      setNodes((nds) =>
        nds.map((n) =>
          n.id === nodeId
            ? { ...n, data: { ...n.data, params: { ...n.data.params, [key]: value } } }
            : n
        )
      );
    },
    [setNodes]
  );

  const handleDeleteNode = useCallback(
    (nodeId: string) => {
      setNodes((nds) => nds.filter((n) => n.id !== nodeId));
      setEdges((eds) => eds.filter((e) => e.source !== nodeId && e.target !== nodeId));
    },
    [setNodes, setEdges]
  );

  const handleUploadForNode = useCallback(
    async (nodeId: string, file: File) => {
      const fd = new FormData();
      fd.append('file', file);
      const resp = await fetch('/api/upload', { method: 'POST', body: fd });
      if (!resp.ok) return;
      const data = await resp.json();
      handleUpdateParam(nodeId, 'path', data.path);
      toast.success(`节点已载入画稿「${file.name}」`);
    },
    [handleUpdateParam]
  );

  const loadWireGraph = useCallback(
    (wg: WireGraph, catMap: Record<string, CatalogEntry>) => {
      const rfNodes: Node<DagNodeData>[] = wg.nodes
        .filter((wn) => Boolean(catMap[wn.type]))
        .map((wn) => ({
          id: wn.id,
          type: 'dagNode',
          position: wn.position,
          data: {
            nodeType: wn.type,
            title: wn.label || catMap[wn.type].title,
            catalog: catMap[wn.type],
            params: { ...catMap[wn.type].default_params, ...wn.params },
            onUpdateParam: handleUpdateParam,
            onDeleteNode: handleDeleteNode,
            onUploadForNode: handleUploadForNode,
            onRunDag: () => void executeDag(false),
            onBuildDag: () => void executeDag(true),
            isRunning: false,
          },
        }));

      const rfEdges: Edge[] = wg.edges.map((we) => {
        const srcNode = wg.nodes.find((n) => n.id === we.source);
        const srcCat = srcNode ? catMap[srcNode.type] : undefined;
        const port = srcCat?.outputs.find((o) => o.id === we.source_handle);
        const color = port ? PORT_COLORS[port.port_type] : '#A1A1AA';
        return {
          id: we.id,
          source: we.source,
          sourceHandle: we.source_handle,
          target: we.target,
          targetHandle: we.target_handle,
          animated: true,
          style: { stroke: color, strokeWidth: 2 },
        };
      });
      setNodes(rfNodes);
      setEdges(rfEdges);
      setTraces({});
      setHwTelemetry(null);
    },
    [setNodes, setEdges, handleUpdateParam, handleDeleteNode, handleUploadForNode, executeDag]
  );

  // Sync live traces & running state into ReactFlow node data
  useEffect(() => {
    setNodes((nds) =>
      nds.map((n) => ({
        ...n,
        data: {
          ...n.data,
          trace: traces[n.id],
          isRunning,
          onRunDag: () => void executeDag(false),
          onBuildDag: () => void executeDag(true),
        },
      }))
    );
  }, [traces, isRunning, setNodes, executeDag]);

  // Fetch node catalog & 4 flagship templates on mount
  useEffect(() => {
    const q = new URLSearchParams({ front_path: frontPath });
    if (backPath) q.set('back_path', backPath);
    fetch(`/api/workflow/catalog?${q.toString()}`)
      .then((r) => r.json())
      .then((data) => {
        if (!data.ok) return;
        const list = (data.nodes || []) as CatalogEntry[];
        const map: Record<string, CatalogEntry> = {};
        for (const c of list) map[c.type] = c;
        setCatalog(list);
        setTemplates(data.templates || {});
        const first = data.templates?.dual_enig_eyes || Object.values(data.templates || {})[0];
        if (first) {
          setActiveTemplateId(first.id);
          loadWireGraph(first, map);
        }
      })
      .catch(() => {
        /* ignore */
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const isValidConnection = useCallback(
    (conn: Edge | Connection) => {
      if (!conn.source || !conn.target || conn.source === conn.target) return false;
      const srcN = nodesRef.current.find((n) => n.id === conn.source);
      const tgtN = nodesRef.current.find((n) => n.id === conn.target);
      if (!srcN || !tgtN) return false;
      const srcPort = srcN.data.catalog.outputs.find((o) => o.id === conn.sourceHandle);
      const tgtPort = tgtN.data.catalog.inputs.find((i) => i.id === conn.targetHandle);
      return Boolean(srcPort && tgtPort && srcPort.port_type === tgtPort.port_type);
    },
    []
  );

  const onConnect = useCallback(
    (conn: Connection) => {
      if (!isValidConnection(conn)) {
        toast.warning('端口类型不匹配：请连接相同颜色的端口');
        return;
      }
      const srcN = nodesRef.current.find((n) => n.id === conn.source);
      const srcPort = srcN?.data.catalog.outputs.find((o) => o.id === conn.sourceHandle);
      const color = srcPort ? PORT_COLORS[srcPort.port_type] : '#A1A1AA';
      setEdges((eds) =>
        addEdge(
          {
            ...conn,
            animated: true,
            style: { stroke: color, strokeWidth: 2 },
          },
          eds.filter(
            (e) => !(e.target === conn.target && e.targetHandle === conn.targetHandle)
          )
        )
      );
    },
    [isValidConnection, setEdges]
  );

  const spawnNode = (entry: CatalogEntry) => {
    const nid = `n_${entry.type}_${Date.now().toString(36).slice(-4)}`;
    const newNode: Node<DagNodeData> = {
      id: nid,
      type: 'dagNode',
      position: { x: 420 + Math.round(Math.random() * 140), y: 120 + Math.round(Math.random() * 160) },
      data: {
        nodeType: entry.type,
        title: entry.title,
        catalog: entry,
        params: { ...entry.default_params },
        onUpdateParam: handleUpdateParam,
        onDeleteNode: handleDeleteNode,
        onUploadForNode: handleUploadForNode,
        onRunDag: () => void executeDag(false),
        onBuildDag: () => void executeDag(true),
        isRunning,
      },
    };
    setNodes((nds) => [...nds, newNode]);
    setAddMenuOpen(false);
    toast(`已添加节点「${entry.title}」`);
  };

  const handleNlCompile = async () => {
    const q = nlPrompt.trim();
    if (!q) return;
    setNlBusy(true);
    try {
      const curGraph = serializeGraph(nodesRef.current, edgesRef.current);
      const resp = await fetch('/api/workflow/nl_edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          instruction: q,
          graph: curGraph,
          front_path: frontPath,
          back_path: backPath,
        }),
      });
      const data = await resp.json();
      if (data.ok && data.graph) {
        loadWireGraph(data.graph, catalogMap);
        setNlPrompt('');
        toast.success((data.actions || []).join('；'));
        void executeDag(false, data.graph);
      }
    } catch {
      toast.error('自然语言编排请求失败');
    } finally {
      setNlBusy(false);
    }
  };

  const handleExportJson = () => {
    const wg = serializeGraph(nodesRef.current, edgesRef.current);
    const blob = new Blob([JSON.stringify(wg, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${wg.id || 'workflow'}.art2pcb.json`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success('已导出 .art2pcb.json 工作流配方');
  };

  const handleImportJson = async (file: File) => {
    try {
      const parsed = JSON.parse(await file.text()) as WireGraph;
      if (!Array.isArray(parsed.nodes) || !Array.isArray(parsed.edges)) {
        toast.error('配方 JSON 格式无效');
        return;
      }
      loadWireGraph(parsed, catalogMap);
      toast.success(`已载入工作流配方「${parsed.name || file.name}」`);
    } catch {
      toast.error('JSON 解析失败');
    }
  };

  const nodeTypes = useMemo(() => ({ dagNode: DagNodeCard }), []);

  const groupedCatalog = useMemo(() => {
    const groups: Record<string, { label: string; items: CatalogEntry[] }> = {};
    for (const c of catalog) {
      if (!groups[c.category]) groups[c.category] = { label: c.category_label, items: [] };
      groups[c.category].items.push(c);
    }
    return Object.values(groups);
  }, [catalog]);

  return (
    <div className="relative flex flex-1 flex-col overflow-hidden bg-[#121215]">
      {/* Top Executable DAG Studio Bar */}
      <div className="z-20 flex flex-wrap items-center justify-between gap-2 border-b border-[#26262B] bg-[#18181B] px-4 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {/* Template Selector */}
          <select
            value={activeTemplateId}
            onChange={(e) => {
              const id = e.target.value;
              const tpl = templates[id];
              if (tpl) {
                setActiveTemplateId(id);
                loadWireGraph(tpl, catalogMap);
                toast(`已切换工作流模板「${tpl.name}」`);
              }
            }}
            aria-label="选择旗舰工作流模板"
            className="cursor-pointer rounded-lg border border-[#303039] bg-[#121214] px-2.5 py-1.5 text-[12px] text-[#F2F2F5] focus:border-[#52525E] focus:outline-none"
          >
            {Object.values(templates).map((t) => (
              <option key={t.id} value={t.id}>
                模板：{t.name}
              </option>
            ))}
          </select>

          {/* Add Node Dropdown */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setAddMenuOpen((v) => !v)}
              className="flex cursor-pointer items-center gap-1 rounded-lg border border-[#303039] bg-[#202026] px-2.5 py-1.5 text-[12px] text-[#F2F2F5] hover:bg-[#2A2A32]"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>节点库</span>
            </button>
            {addMenuOpen && (
              <div className="absolute top-10 left-0 z-50 max-h-[420px] w-72 overflow-y-auto rounded-xl border border-[#32323D] bg-[#19191E] p-3 shadow-2xl">
                {groupedCatalog.map((grp) => (
                  <div key={grp.label} className="mb-3 last:mb-0">
                    <div className="mb-1.5 text-[11px] font-medium text-[#8E8E98]">
                      {grp.label}
                    </div>
                    <div className="space-y-1">
                      {grp.items.map((item) => (
                        <button
                          key={item.type}
                          type="button"
                          onClick={() => spawnNode(item)}
                          className="w-full cursor-pointer rounded-lg border border-[#26262E] bg-[#131317] px-2.5 py-1.5 text-left hover:border-[#4A4A58] hover:bg-[#1E1E25]"
                        >
                          <div className="text-[12px] font-medium text-[#F2F2F5]">{item.title}</div>
                          <div className="text-[10px] text-[#8E8E98]">{item.description}</div>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <input
            ref={importJsonRef}
            type="file"
            accept=".json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleImportJson(f);
              e.target.value = '';
            }}
          />
          <button
            type="button"
            onClick={() => importJsonRef.current?.click()}
            title="导入 .art2pcb.json 配方"
            className="flex cursor-pointer items-center gap-1 rounded-lg border border-[#2E2E37] bg-[#141417] px-2.5 py-1.5 text-[12px] text-[#A1A1AA] hover:text-white"
          >
            <Upload className="h-3.5 w-3.5" />
            <span>导入</span>
          </button>
          <button
            type="button"
            onClick={handleExportJson}
            title="导出 .art2pcb.json 配方"
            className="flex cursor-pointer items-center gap-1 rounded-lg border border-[#2E2E37] bg-[#141417] px-2.5 py-1.5 text-[12px] text-[#A1A1AA] hover:text-white"
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出</span>
          </button>
        </div>

        {/* Center/Right: Natural-Language AI DAG Compiler + Run/Build CTAs */}
        <div className="flex flex-1 items-center justify-end gap-2">
          <div className="flex max-w-md flex-1 items-center gap-1.5 rounded-lg border border-[#2E2E37] bg-[#121214] px-2.5 py-1">
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#E5BE4B]" />
            <input
              type="text"
              value={nlPrompt}
              onChange={(e) => setNlPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void handleNlCompile();
              }}
              placeholder="AI 编排：如「加个背面 NFC 线圈」「加沉金字 END-01」「暗部调到 45」"
              className="min-w-0 flex-1 bg-transparent text-[12px] text-[#F2F2F5] placeholder-[#64646E] focus:outline-none"
            />
            <button
              type="button"
              disabled={nlBusy || !nlPrompt.trim()}
              onClick={() => void handleNlCompile()}
              className="flex shrink-0 cursor-pointer items-center gap-1 rounded bg-[#282832] px-2 py-0.5 text-[11px] text-[#F2F2F5] hover:bg-[#353542] disabled:opacity-40"
            >
              {nlBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wand2 className="h-3 w-3" />}
              <span>编排</span>
            </button>
          </div>

          <button
            type="button"
            disabled={isRunning}
            onClick={() => void executeDag(false)}
            className="flex shrink-0 cursor-pointer items-center gap-1.5 rounded-lg bg-[#F2F2F5] px-3 py-1.5 text-[12px] font-medium text-[#141416] hover:bg-white disabled:opacity-50"
          >
            {isRunning ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            <span>运行 DAG</span>
          </button>
        </div>
      </div>

      {/* Interactive ReactFlow Typed DAG Canvas */}
      <div className="relative flex-1">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          isValidConnection={isValidConnection}
          deleteKeyCode={['Backspace', 'Delete']}
          fitView
          fitViewOptions={{ padding: 0.22 }}
          proOptions={{ hideAttribution: true }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#272730" />
          <Controls
            showInteractive={false}
            className="!border-[#2E2E37] !bg-[#18181C] [&>button]:!border-[#2E2E37] [&>button]:!bg-[#18181C] [&>button]:!text-[#A1A1AA]"
          />
        </ReactFlow>

        {/* Bottom Legend + Hardware Telemetry Pill */}
        <div className="pointer-events-none absolute right-4 bottom-4 left-14 z-10 flex items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-[#2A2A32] bg-[#18181C]/92 px-3 py-1.5 text-[11px] text-[#A1A1AA] backdrop-blur-md">
            {(
              [
                ['board', '板卡规格'],
                ['image', '图像'],
                ['mask', '二值掩膜'],
                ['stack', '物理三层'],
                ['hardware', '硬件扩展'],
              ] as const
            ).map(([k, lbl]) => (
              <span key={k} className="flex items-center gap-1.5">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: PORT_COLORS[k] }}
                />
                <span>{lbl}</span>
              </span>
            ))}
            <span className="text-[#52525B]">· 选中连线按 Delete 可断开重连</span>
          </div>

          {hwTelemetry && (
            <div className="flex items-center gap-2 rounded-lg border border-violet-500/40 bg-violet-950/75 px-3 py-1.5 font-mono text-[11px] text-violet-200 backdrop-blur-md">
              <Cpu className="h-3.5 w-3.5 text-violet-300" />
              <span>
                NFC {String(hwTelemetry.chip)} · {String(hwTelemetry.turns)}T · L=
                {String(hwTelemetry.inductance_uh)}µH · f₀≈{String(hwTelemetry.resonant_mhz_50pf)}
                MHz
              </span>
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            </div>
          )}

          {Object.values(traces).some((t) => t.status === 'error') && (
            <div className="flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/80 px-3 py-1.5 text-[11px] text-rose-200">
              <AlertCircle className="h-3.5 w-3.5" />
              <span>存在未连接或报错节点</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
