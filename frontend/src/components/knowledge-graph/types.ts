import type {
  ProjectGraphEvidenceRecord,
  ProjectGraphSourceDocRecord,
} from '../../lib/api.ts';

export type ColorMode = 'hierarchy' | 'type' | 'source' | 'topics';

export type NodeTier = 0 | 1 | 2 | 3;

export const TIER_NAMES = ['Hub', 'Bridge', 'Leaf', 'Orphan'] as const;

export const TIER_Y_TARGETS = [-125, -20, 72, 128] as const;

export interface ForceConfig {
  repelStrength: number;
  linkDistance: number;
  centerPull: number;
  hierarchyTiers: boolean;
}

export const DEFAULT_FORCE_CONFIG: ForceConfig = {
  repelStrength: 260,
  linkDistance: 112,
  centerPull: 0.06,
  hierarchyTiers: true,
};

export interface CameraState {
  panX: number;
  panY: number;
  zoom: number;
  yaw: number;
  pitch: number;
}

export const DEFAULT_CAMERA_2D: CameraState = {
  panX: 0,
  panY: 0,
  zoom: 1,
  yaw: 0,
  pitch: 1.32,
};

export interface GraphNode {
  id: string;
  name: string;
  type: string;
  role: string | null;
  layer: string | null;
  summary: string | null;
  text: string | null;
  aliases: string[];
  status: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  sourceDocs: ProjectGraphSourceDocRecord[];
  evidence: ProjectGraphEvidenceRecord[];
  primarySourceDocId: string | null;
  primarySourceDocName: string;
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
  fx?: number | null;
  fy?: number | null;
  fz?: number | null;
  degree: number;
  cluster: number;
  tier: NodeTier;
  community: number;
  radius: number;
  pinned: boolean;
  neighbors: Set<string>;
}

export interface GraphEdge {
  id: string;
  src: string;
  dst: string;
  type: string;
  kind: string | null;
  scope: string | null;
  aspects: string[];
  status: string | null;
}

export interface PhysicsLink {
  source: string | GraphNode;
  target: string | GraphNode;
  key: string;
}

export interface ColorGroupInfo {
  key: string;
  label: string;
  colorIndex: number;
  count: number;
  muted?: boolean;
}

export interface BuiltKnowledgeGraph {
  nodes: GraphNode[];
  nodeMap: Map<string, GraphNode>;
  directedEdges: GraphEdge[];
  physicsLinks: PhysicsLink[];
  componentCount: number;
  topicNames: Map<number, string>;
  sourceDocOrder: string[];
  entityTypeOrder: string[];
  chronologicalNodeIds: string[];
  totalNodes: number;
  totalEdges: number;
  truncated: boolean;
}

export interface SubgraphFilterOptions {
  query: string;
  hideOrphans: boolean;
  localGraph: boolean;
  selectedNodeId: string | null;
  timelapseLimit: number | null;
}

export interface VisibleSubgraph {
  nodes: GraphNode[];
  nodeIds: Set<string>;
  directedEdges: GraphEdge[];
  physicsLinks: PhysicsLink[];
  filterMatchIds: Set<string>;
  componentCount: number;
}

export interface GraphThemePalette {
  isDark: boolean;
  canvasBg: string;
  dotGridColor: string;
  cardBg: string;
  border: string;
  text: string;
  textMuted: string;
  textFaint: string;
  edgeBase: string;
  edgeHighlight: string;
  haloActive: string;
  haloHover: string;
  haloMatch: string;
  clusterPalette: readonly string[];
  shadowCoreHex: string;
}
