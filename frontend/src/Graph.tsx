import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ReactFlow,
  getViewportForBounds,
  useReactFlow,
  useStore,
  ControlButton,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
} from "@xyflow/react";
import { Bot, Workflow, Maximize2, Minimize2, Scan } from "lucide-react";
import "@xyflow/react/dist/style.css";
import type { Item } from "./types";
import { graphLayout } from "./domain";
import { Badge, Empty } from "./ui";
export const graphLabels = {
  "controls.ariaLabel": "流程图控制",
  "controls.zoomIn.ariaLabel": "放大",
  "controls.zoomOut.ariaLabel": "缩小",
  "controls.fitView.ariaLabel": "居中显示全部步骤",
  "minimap.ariaLabel": "流程缩略图",
};
// A native dialog or details section can still be hidden when React Flow mounts.
// The read-only graph does not echo node measurements through onNodesChange.
export function FitCanvas({
  signature,
  onReady,
}: {
  signature: string;
  onReady?: (key: string) => void;
}) {
  const element = useStore((s) => s.domNode);
  const dimensions = useStore((s) =>
    Array.from(s.nodeLookup.values(), (n) =>
      n.measured?.width && n.measured?.height
        ? n.id + ":" + n.measured.width + "x" + n.measured.height
        : "?",
    ).join("|"),
  );
  const { getNodes, getNodesBounds, setViewport } = useReactFlow();
  const center = useCallback(async () => {
    if (
      !element?.isConnected ||
      element.clientWidth < 2 ||
      element.clientHeight < 2
    )
      return false;
    const nodes = getNodes();
    if (!nodes.length) return false;
    const bounds = getNodesBounds(nodes);
    if (!bounds.width || !bounds.height) return false;
    const margin =
      nodes[0]?.data.vertical && element.clientHeight > 240 ? 36 : 0;
    const viewport = getViewportForBounds(
      bounds,
      element.clientWidth,
      element.clientHeight - margin * 2,
      0.04,
      1.12,
      0.12,
    );
    return setViewport({ ...viewport, y: viewport.y + margin });
  }, [element, getNodes, getNodesBounds, setViewport]);
  useEffect(() => {
    if (!element || !dimensions || dimensions.includes("?")) return;
    let frame = 0,
      active = true;
    const fit = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        void center().then((ok) => {
          if (active && ok) onReady?.(signature);
        });
      });
    };
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => {
      active = false;
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [signature, element, dimensions, center, onReady]);
  return (
    <Controls showInteractive={false} showFitView={false}>
      <ControlButton
        className="react-flow__controls-fitview"
        aria-label="居中显示全部步骤"
        title="居中显示全部步骤"
        onClick={() => void center()}
      >
        <Scan />
      </ControlButton>
    </Controls>
  );
}

function AgentNode({ data }: any) {
  const step = data.delivery ? "最终交付" : "步骤 " + data.sequence;
  const label = data.label || data.name || step;
  const reference = data.node_id || data.id;
  if (data.vertical) {
    return (
      <div
        className="agent-node is-compact"
        title={[label, data.description, reference].filter(Boolean).join("\n")}
      >
        <Handle type="target" position={Position.Top} />
        <small>
          {step}
          {data.reusedFromAttempt
            ? ` · 复用第 ${data.reusedFromAttempt} 轮`
            : ""}
        </small>
        <strong>{label}</strong>
        {data.status && <Badge status={data.status} />}
        <Handle type="source" position={Position.Bottom} />
      </div>
    );
  }
  return (
    <div className="agent-node">
      <Handle type="target" position={Position.Left} />
      <div className="node-head">
        <span className="node-icon">
          <Bot size={20} />
        </span>
        <div>
          <small>{data.agentName || data.role || "任务步骤"}</small>
          <strong title={label}>{label}</strong>
        </div>
      </div>
      <p title={data.description || data.goal}>
        {data.description ||
          (data.agent_id
            ? `版本 ${data.agent_version || "发布时冻结"}`
            : data.goal || data.name || "按任务要求处理")}
      </p>
      <div className="node-foot">
        {data.status ? (
          <Badge status={data.status} />
        ) : (
          <span>
            {data.depends_on?.length
              ? "依赖 " + data.depends_on.length + " 步"
              : "起点"}
          </span>
        )}
        <span title={reference}>
          {data.reusedFromAttempt
            ? `复用第 ${data.reusedFromAttempt} 轮 · `
            : ""}
          {step}
        </span>
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { agent: AgentNode };
export default function Graph({
  nodes,
  agents = [],
  onNode,
}: {
  nodes: Item[];
  agents?: Item[];
  onNode?: (item: Item) => void;
}) {
  const wrapper = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [vertical, setVertical] = useState(false);
  const present = nodes.length > 0;
  useEffect(() => {
    const element = wrapper.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0)
        setVertical(entry.contentRect.width < 620);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [present]);
  const prepared = useMemo(() => {
    const layout = graphLayout(nodes, vertical),
      ids = new Set(layout.map((n) => n.graphId));
    return {
      nodes: layout.map((n, index) => ({
        id: n.graphId,
        type: "agent",
        position: n.position,
        data: {
          ...n,
          vertical,
          sequence: index + 1,
          agentName: agents.find((a) => a.id === n.agent_id)?.name,
        },
      })),
      edges: layout.flatMap((n) =>
        (n.depends_on || [])
          .filter((id: string) => ids.has(id))
          .map((id: string) => ({
            id: `${id}-${n.graphId}`,
            source: id,
            target: n.graphId,
            type: "smoothstep",
            animated: n.status === "running",
          })),
      ),
    };
  }, [nodes, agents, vertical]);
  const signature = JSON.stringify(
    prepared.nodes.map((n) => [n.id, n.position.x, n.position.y, vertical]),
  );
  if (!nodes.length)
    return (
      <Empty
        title="尚未生成执行图"
        description="任务进入规划后，这里显示已持久化的节点、依赖与绑定版本。"
      />
    );
  return (
    <div ref={wrapper} className={"graph" + (expanded ? " is-expanded" : "")}>
      <div className="graph-caption">
        <Workflow size={15} /> {onNode ? "点击步骤查看详情" : "任务流程图"}
      </div>
      <button
        className="graph-expand"
        title={expanded ? "收起画布" : "展开画布"}
        aria-label={expanded ? "收起画布" : "展开画布"}
        type="button"
        onClick={() => setExpanded(!expanded)}
      >
        {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
      </button>
      <ReactFlow
        nodes={prepared.nodes}
        edges={prepared.edges}
        nodeTypes={nodeTypes}
        colorMode="light"
        ariaLabelConfig={graphLabels}
        nodesDraggable={false}
        nodesConnectable={false}
        onNodeClick={(_, node) => onNode?.(node.data)}
        minZoom={0.04}
        maxZoom={1.5}
        proOptions={{ hideAttribution: false }}
      >
        <Background gap={24} size={1} />
        <FitCanvas signature={signature} />
        {nodes.length > 5 && !vertical && (
          <MiniMap
            pannable
            zoomable
            nodeColor="#4b9f8f"
            maskColor="#f6f7fbc9"
          />
        )}
      </ReactFlow>
    </div>
  );
}
