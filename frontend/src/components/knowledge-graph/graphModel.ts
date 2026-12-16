import type { ProjectGraphRecord } from '../../lib/api.ts';
import type {
  BuiltKnowledgeGraph,
  GraphEdge,
  GraphNode,
  NodeTier,
  PhysicsLink,
  SubgraphFilterOptions,
  VisibleSubgraph,
} from './types.ts';

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const MAX_LABEL_PROP_ITERATIONS = 14;

function compareStrings(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

function getLinkEndpointId(endpoint: string | GraphNode): string {
  return typeof endpoint === 'string' ? endpoint : endpoint.id;
}

function assignConnectedComponents(
  nodes: GraphNode[],
  nodeMap: Map<string, GraphNode>,
): number {
  const visited = new Set<string>();
  const components: { members: GraphNode[]; minId: string }[] = [];

  for (const start of nodes) {
    if (start.degree === 0) {
      start.cluster = -1;
      continue;
    }
    if (visited.has(start.id)) continue;

    const queue: GraphNode[] = [start];
    visited.add(start.id);
    const members: GraphNode[] = [];
    let minId = start.id;

    for (let head = 0; head < queue.length; head++) {
      const current = queue[head];
      members.push(current);
      if (compareStrings(current.id, minId) < 0) {
        minId = current.id;
      }

      for (const neighborId of current.neighbors) {
        if (visited.has(neighborId)) continue;
        const neighbor = nodeMap.get(neighborId);
        if (!neighbor) continue;
        visited.add(neighborId);
        queue.push(neighbor);
      }
    }

    components.push({ members, minId });
  }

  components.sort(
    (a, b) => b.members.length - a.members.length || compareStrings(a.minId, b.minId),
  );

  for (let clusterIdx = 0; clusterIdx < components.length; clusterIdx++) {
    for (const member of components[clusterIdx].members) {
      member.cluster = clusterIdx;
    }
  }

  return components.length;
}

function assignTiersAndRadii(nodes: GraphNode[]): void {
  const connected = nodes.filter((node) => node.degree > 0);
  const sortedDegrees = connected.map((node) => node.degree).sort((a, b) => a - b);

  const hubCut =
    connected.length > 0
      ? Math.max(4, sortedDegrees[Math.floor(connected.length * 0.85)] ?? 4)
      : 4;
  const branchCut =
    connected.length > 0
      ? Math.max(2, sortedDegrees[Math.floor(connected.length * 0.45)] ?? 2)
      : 2;

  let hubCount = 0;
  for (const node of connected) {
    if (node.degree >= hubCut) {
      hubCount++;
    }
  }

  const maxDegree = sortedDegrees[sortedDegrees.length - 1] ?? 0;
  const promoteTopDegree = connected.length >= 4 && hubCount === 0 && maxDegree >= 2;

  for (const node of nodes) {
    let tier: NodeTier;
    if (node.degree === 0) {
      tier = 3;
    } else if (
      node.degree >= hubCut ||
      (promoteTopDegree && node.degree === maxDegree)
    ) {
      tier = 0;
    } else if (node.degree >= branchCut) {
      tier = 1;
    } else {
      tier = 2;
    }
    node.tier = tier;

    const base = Math.min(13.5, 4.5 + 2.1 * Math.sqrt(node.degree));
    node.radius = tier === 0 ? Math.min(14.5, Math.max(base, 9.5)) : base;
  }
}

function assignTopicCommunities(
  nodes: GraphNode[],
  nodeMap: Map<string, GraphNode>,
): Map<number, string> {
  const connected = nodes.filter((node) => node.degree > 0);
  const labels = new Map<string, string>();
  for (const node of connected) {
    labels.set(node.id, node.id);
  }

  const order = [...connected].sort(
    (a, b) => b.degree - a.degree || compareStrings(a.id, b.id),
  );

  for (let iter = 0; iter < MAX_LABEL_PROP_ITERATIONS; iter++) {
    let changed = false;

    for (const node of order) {
      const scores = new Map<string, number>();
      for (const neighborId of node.neighbors) {
        const neighbor = nodeMap.get(neighborId);
        const neighborLabel = labels.get(neighborId);
        if (!neighbor || neighborLabel === undefined) continue;
        const weight = 1 / Math.sqrt(Math.max(1, neighbor.degree));
        scores.set(neighborLabel, (scores.get(neighborLabel) ?? 0) + weight);
      }

      let bestLabel = labels.get(node.id)!;
      let bestScore = -1;
      for (const [candidateLabel, score] of scores) {
        if (
          score > bestScore ||
          (score === bestScore && compareStrings(candidateLabel, bestLabel) < 0)
        ) {
          bestScore = score;
          bestLabel = candidateLabel;
        }
      }

      if (bestLabel !== labels.get(node.id)) {
        labels.set(node.id, bestLabel);
        changed = true;
      }
    }

    if (!changed) break;
  }

  const groupsMap = new Map<string, GraphNode[]>();
  for (const node of connected) {
    const lbl = labels.get(node.id)!;
    let list = groupsMap.get(lbl);
    if (!list) {
      list = [];
      groupsMap.set(lbl, list);
    }
    list.push(node);
  }

  const groups = [...groupsMap.values()].map((members) => {
    let minId = members[0].id;
    let lead = members[0];
    for (const member of members) {
      if (compareStrings(member.id, minId) < 0) {
        minId = member.id;
      }
      if (
        member.degree > lead.degree ||
        (member.degree === lead.degree && compareStrings(member.id, lead.id) < 0)
      ) {
        lead = member;
      }
    }
    return { members, minId, leadName: lead.name };
  });

  groups.sort(
    (a, b) => b.members.length - a.members.length || compareStrings(a.minId, b.minId),
  );

  const topicNames = new Map<number, string>();
  for (let communityIdx = 0; communityIdx < groups.length; communityIdx++) {
    const group = groups[communityIdx];
    topicNames.set(communityIdx, group.leadName);
    for (const member of group.members) {
      member.community = communityIdx;
    }
  }

  for (const node of nodes) {
    if (node.degree === 0) {
      node.community = -1;
    }
  }

  return topicNames;
}

function assignInitialPositions(nodes: GraphNode[], componentCount: number): void {
  const total = nodes.length;
  if (total === 0) return;

  const spread = Math.max(240, 95 * Math.sqrt(Math.max(1, total)));
  const ordered = [...nodes].sort((a, b) => {
    const ca = a.cluster === -1 ? 1e9 : a.cluster;
    const cb = b.cluster === -1 ? 1e9 : b.cluster;
    return ca - cb || b.degree - a.degree || compareStrings(a.id, b.id);
  });

  for (let i = 0; i < ordered.length; i++) {
    const node = ordered[i];
    const r = spread * Math.sqrt((i + 0.5) / Math.max(1, total));
    const theta = i * GOLDEN_ANGLE;
    let x = r * Math.cos(theta);
    let y = r * Math.sin(theta);

    const uz = 1 - (2 * (i + 0.5)) / Math.max(1, total);
    let z = uz * (componentCount > 1 ? 0.26 : 0.48) * spread;

    if (componentCount > 1 && node.cluster >= 0) {
      const ringAngle = (2 * Math.PI * node.cluster) / componentCount;
      x += 0.35 * spread * Math.cos(ringAngle);
      y += 0.35 * spread * Math.sin(ringAngle);
      z += 0.1 * spread * Math.sin(ringAngle);
    }

    node.x = x;
    node.y = y;
    node.z = z;
  }
}

function buildOrderings(nodes: GraphNode[]): {
  sourceDocOrder: string[];
  entityTypeOrder: string[];
  chronologicalNodeIds: string[];
} {
  const docStats = new Map<string, { filename: string; count: number }>();
  const typeCounts = new Map<string, number>();

  for (const node of nodes) {
    if (node.primarySourceDocId !== null) {
      const existing = docStats.get(node.primarySourceDocId);
      if (existing) {
        existing.count++;
      } else {
        docStats.set(node.primarySourceDocId, {
          filename: node.primarySourceDocName,
          count: 1,
        });
      }
    }
    typeCounts.set(node.type, (typeCounts.get(node.type) ?? 0) + 1);
  }

  const sourceDocOrder = [...docStats.entries()]
    .sort(
      (a, b) =>
        b[1].count - a[1].count ||
        compareStrings(a[1].filename, b[1].filename) ||
        compareStrings(a[0], b[0]),
    )
    .map(([docId]) => docId);

  const entityTypeOrder = [...typeCounts.entries()]
    .sort((a, b) => b[1] - a[1] || compareStrings(a[0], b[0]))
    .map(([type]) => type);

  const chronologicalNodeIds = [...nodes]
    .sort((a, b) => {
      const ta = a.createdAt ?? a.updatedAt ?? '9999';
      const tb = b.createdAt ?? b.updatedAt ?? '9999';
      return compareStrings(ta, tb) || compareStrings(a.id, b.id);
    })
    .map((node) => node.id);

  return { sourceDocOrder, entityTypeOrder, chronologicalNodeIds };
}

/**
 * Transforms a raw backend project graph payload into a deterministic,
 * topology-analyzed structure with hierarchy tiers, topic communities,
 * connected components, and golden-angle initial 3D coordinates.
 */
export function buildKnowledgeGraph(record: ProjectGraphRecord): BuiltKnowledgeGraph {
  const nodes: GraphNode[] = [];
  const nodeMap = new Map<string, GraphNode>();

  for (const raw of record.nodes) {
    if (!raw.node_uuid || nodeMap.has(raw.node_uuid)) continue;

    const sourceDocs = Array.isArray(raw.source_docs) ? [...raw.source_docs] : [];
    const evidence = Array.isArray(raw.evidence) ? [...raw.evidence] : [];
    const primaryDoc = sourceDocs[0];
    const trimmedName = raw.name ? raw.name.trim() : '';

    const node: GraphNode = {
      id: raw.node_uuid,
      name: trimmedName || 'Untitled',
      type: raw.type,
      role: raw.role ?? null,
      layer: raw.layer ?? null,
      summary: raw.summary ?? null,
      text: raw.text ?? null,
      aliases: Array.isArray(raw.aliases) ? [...raw.aliases] : [],
      status: raw.status ?? null,
      createdAt: raw.created_at ?? null,
      updatedAt: raw.updated_at ?? null,
      sourceDocs,
      evidence,
      primarySourceDocId: primaryDoc?.doc_uuid ?? null,
      primarySourceDocName: primaryDoc?.filename ?? 'Project Memory',
      x: 0,
      y: 0,
      z: 0,
      vx: 0,
      vy: 0,
      vz: 0,
      degree: 0,
      cluster: -1,
      tier: 3,
      community: -1,
      radius: 4.5,
      pinned: false,
      neighbors: new Set<string>(),
    };

    nodes.push(node);
    nodeMap.set(node.id, node);
  }

  const directedEdges: GraphEdge[] = [];
  const physicsLinks: PhysicsLink[] = [];
  const seenUndirected = new Set<string>();

  for (const rawEdge of record.edges) {
    if (rawEdge.src_node === rawEdge.dst_node) continue;
    const srcNode = nodeMap.get(rawEdge.src_node);
    const dstNode = nodeMap.get(rawEdge.dst_node);
    if (!srcNode || !dstNode) continue;

    directedEdges.push({
      id: rawEdge.edge_uuid,
      src: rawEdge.src_node,
      dst: rawEdge.dst_node,
      type: rawEdge.type,
      kind: rawEdge.kind ?? null,
      scope: rawEdge.scope ?? null,
      aspects: Array.isArray(rawEdge.aspects) ? [...rawEdge.aspects] : [],
      status: rawEdge.status ?? null,
    });

    srcNode.neighbors.add(dstNode.id);
    dstNode.neighbors.add(srcNode.id);

    const a = compareStrings(srcNode.id, dstNode.id) < 0 ? srcNode.id : dstNode.id;
    const b = compareStrings(srcNode.id, dstNode.id) < 0 ? dstNode.id : srcNode.id;
    const key = `${a}\0${b}`;
    if (!seenUndirected.has(key)) {
      seenUndirected.add(key);
      physicsLinks.push({ source: a, target: b, key });
    }
  }

  for (const node of nodes) {
    node.degree = node.neighbors.size;
  }

  const componentCount = assignConnectedComponents(nodes, nodeMap);
  assignTiersAndRadii(nodes);
  const topicNames = assignTopicCommunities(nodes, nodeMap);
  assignInitialPositions(nodes, componentCount);
  const { sourceDocOrder, entityTypeOrder, chronologicalNodeIds } = buildOrderings(nodes);

  return {
    nodes,
    nodeMap,
    directedEdges,
    physicsLinks,
    componentCount,
    topicNames,
    sourceDocOrder,
    entityTypeOrder,
    chronologicalNodeIds,
    totalNodes: record.total_nodes ?? nodes.length,
    totalEdges: record.total_edges ?? directedEdges.length,
    truncated: record.truncated ?? false,
  };
}

function collectTwoHopNeighborhood(
  startId: string,
  candidateIds: Set<string>,
  nodeMap: Map<string, GraphNode>,
): Set<string> {
  const result = new Set<string>([startId]);
  let frontier: string[] = [startId];

  for (let hop = 0; hop < 2; hop++) {
    const nextFrontier: string[] = [];
    for (const currentId of frontier) {
      const node = nodeMap.get(currentId);
      if (!node) continue;
      for (const neighborId of node.neighbors) {
        if (!candidateIds.has(neighborId) || result.has(neighborId)) continue;
        result.add(neighborId);
        nextFrontier.push(neighborId);
      }
    }
    frontier = nextFrontier;
    if (frontier.length === 0) break;
  }

  return result;
}

function nodeMatchesQuery(node: GraphNode, lowerQuery: string): boolean {
  if (node.name.toLowerCase().includes(lowerQuery)) return true;
  if (node.type.toLowerCase().includes(lowerQuery)) return true;
  if (node.primarySourceDocName.toLowerCase().includes(lowerQuery)) return true;
  for (const alias of node.aliases) {
    if (alias.toLowerCase().includes(lowerQuery)) return true;
  }
  return false;
}

function countVisibleComponents(
  visibleIds: Set<string>,
  physicsLinks: PhysicsLink[],
): number {
  const adj = new Map<string, string[]>();
  for (const link of physicsLinks) {
    const s = getLinkEndpointId(link.source);
    const t = getLinkEndpointId(link.target);
    if (!visibleIds.has(s) || !visibleIds.has(t)) continue;
    let sList = adj.get(s);
    if (!sList) {
      sList = [];
      adj.set(s, sList);
    }
    sList.push(t);
    let tList = adj.get(t);
    if (!tList) {
      tList = [];
      adj.set(t, tList);
    }
    tList.push(s);
  }

  const visited = new Set<string>();
  let componentCount = 0;

  for (const startId of adj.keys()) {
    if (visited.has(startId)) continue;
    visited.add(startId);
    const queue: string[] = [startId];
    for (let head = 0; head < queue.length; head++) {
      const current = queue[head];
      const neighbors = adj.get(current);
      if (!neighbors) continue;
      for (const next of neighbors) {
        if (!visited.has(next)) {
          visited.add(next);
          queue.push(next);
        }
      }
    }
    if (queue.length >= 2) {
      componentCount++;
    }
  }

  return componentCount;
}

/**
 * Filters a built knowledge graph by timelapse horizon, local 2-hop focus,
 * orphan visibility, and search query (expanding matches to 1-hop context).
 */
export function computeVisibleSubgraph(
  graph: BuiltKnowledgeGraph,
  opts: SubgraphFilterOptions,
): VisibleSubgraph {
  let candidateIds: Set<string>;
  if (opts.timelapseLimit !== null && Number.isFinite(opts.timelapseLimit)) {
    const limit = Math.max(
      0,
      Math.min(Math.floor(opts.timelapseLimit), graph.chronologicalNodeIds.length),
    );
    candidateIds = new Set(graph.chronologicalNodeIds.slice(0, limit));
  } else {
    candidateIds = new Set(graph.nodeMap.keys());
  }

  if (opts.localGraph && opts.selectedNodeId && candidateIds.has(opts.selectedNodeId)) {
    candidateIds = collectTwoHopNeighborhood(
      opts.selectedNodeId,
      candidateIds,
      graph.nodeMap,
    );
  }

  if (opts.hideOrphans) {
    for (const id of [...candidateIds]) {
      const node = graph.nodeMap.get(id);
      if (node && node.degree === 0 && id !== opts.selectedNodeId) {
        candidateIds.delete(id);
      }
    }
  }

  const filterMatchIds = new Set<string>();
  const trimmedQuery = opts.query.trim().toLowerCase();
  let visibleIds: Set<string>;

  if (trimmedQuery.length > 0) {
    visibleIds = new Set<string>();
    for (const id of candidateIds) {
      const node = graph.nodeMap.get(id);
      if (!node || !nodeMatchesQuery(node, trimmedQuery)) continue;
      filterMatchIds.add(id);
      visibleIds.add(id);
      for (const neighborId of node.neighbors) {
        if (candidateIds.has(neighborId)) {
          visibleIds.add(neighborId);
        }
      }
    }
  } else {
    visibleIds = candidateIds;
  }

  const nodes = graph.nodes.filter((node) => visibleIds.has(node.id));
  const directedEdges = graph.directedEdges.filter(
    (edge) => visibleIds.has(edge.src) && visibleIds.has(edge.dst),
  );
  const physicsLinks = graph.physicsLinks.filter((link) => {
    const s = getLinkEndpointId(link.source);
    const t = getLinkEndpointId(link.target);
    return visibleIds.has(s) && visibleIds.has(t);
  });

  const componentCount = countVisibleComponents(visibleIds, physicsLinks);

  return {
    nodes,
    nodeIds: visibleIds,
    directedEdges,
    physicsLinks,
    filterMatchIds,
    componentCount,
  };
}
