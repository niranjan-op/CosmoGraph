/// <reference types="node" />
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { ProjectGraphNodeRecord, ProjectGraphRecord } from '../../lib/api.ts';
import { buildKnowledgeGraph, computeVisibleSubgraph } from './graphModel.ts';
import type { SubgraphFilterOptions } from './types.ts';

function makeNode(
  id: string,
  overrides: Partial<ProjectGraphNodeRecord> = {},
): ProjectGraphNodeRecord {
  return {
    node_uuid: id,
    type: 'Concept',
    role: null,
    layer: null,
    name: `Node ${id}`,
    summary: null,
    text: null,
    aliases: [],
    status: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    source_docs: [],
    evidence: [],
    ...overrides,
  };
}

function makeEdge(
  id: string,
  src: string,
  dst: string,
  type = 'RELATES_TO',
) {
  return {
    edge_uuid: id,
    src_node: src,
    dst_node: dst,
    type,
    kind: null,
    scope: null,
    aspects: [],
    status: null,
  };
}

const DEFAULT_FILTER_OPTS: SubgraphFilterOptions = {
  query: '',
  hideOrphans: false,
  localGraph: false,
  selectedNodeId: null,
  timelapseLimit: null,
};

describe('buildKnowledgeGraph', () => {
  it('handles an empty graph record', () => {
    const graph = buildKnowledgeGraph({ nodes: [], edges: [] });
    assert.equal(graph.nodes.length, 0);
    assert.equal(graph.nodeMap.size, 0);
    assert.equal(graph.directedEdges.length, 0);
    assert.equal(graph.physicsLinks.length, 0);
    assert.equal(graph.componentCount, 0);
    assert.equal(graph.topicNames.size, 0);
    assert.deepEqual(graph.sourceDocOrder, []);
    assert.deepEqual(graph.entityTypeOrder, []);
    assert.deepEqual(graph.chronologicalNodeIds, []);
    assert.equal(graph.totalNodes, 0);
    assert.equal(graph.totalEdges, 0);
    assert.equal(graph.truncated, false);
  });

  it('handles a single isolated node with zero edges', () => {
    const graph = buildKnowledgeGraph({
      nodes: [makeNode('solo', { name: '  Solo Entity  ' })],
      edges: [],
    });
    assert.equal(graph.nodes.length, 1);
    assert.equal(graph.componentCount, 0);
    const solo = graph.nodeMap.get('solo')!;
    assert.equal(solo.name, 'Solo Entity');
    assert.equal(solo.degree, 0);
    assert.equal(solo.tier, 3);
    assert.equal(solo.cluster, -1);
    assert.equal(solo.community, -1);
    assert.ok(Number.isFinite(solo.x) && Number.isFinite(solo.y) && Number.isFinite(solo.z));
  });

  it('deduplicates nodes by node_uuid and falls back to Untitled for blank names', () => {
    const record: ProjectGraphRecord = {
      nodes: [
        makeNode('a', { name: '' }),
        makeNode('a', { name: 'Duplicate Should Be Ignored' }),
        makeNode('b', { name: '   ' }),
        makeNode('c', { name: 'Alpha' }),
      ],
      edges: [],
      total_nodes: 10,
      total_edges: 20,
      truncated: true,
    };

    const graph = buildKnowledgeGraph(record);
    assert.equal(graph.nodes.length, 3);
    assert.equal(graph.nodeMap.get('a')?.name, 'Untitled');
    assert.equal(graph.nodeMap.get('b')?.name, 'Untitled');
    assert.equal(graph.nodeMap.get('c')?.name, 'Alpha');
    assert.equal(graph.totalNodes, 10);
    assert.equal(graph.totalEdges, 20);
    assert.equal(graph.truncated, true);
  });

  it('ignores self-loops and dangling edges while deduplicating physicsLinks and preserving directedEdges', () => {
    const record: ProjectGraphRecord = {
      nodes: [makeNode('a'), makeNode('b'), makeNode('c')],
      edges: [
        makeEdge('e-self', 'a', 'a'),
        makeEdge('e-dangling-1', 'a', 'missing'),
        makeEdge('e-dangling-2', 'missing', 'b'),
        makeEdge('e-ab-1', 'a', 'b', 'USES'),
        makeEdge('e-ba-1', 'b', 'a', 'USED_BY'),
        makeEdge('e-bc-1', 'b', 'c', 'LINKS'),
      ],
    };

    const graph = buildKnowledgeGraph(record);
    assert.equal(graph.directedEdges.length, 3);
    assert.equal(graph.physicsLinks.length, 2);

    const nodeA = graph.nodeMap.get('a')!;
    const nodeB = graph.nodeMap.get('b')!;
    const nodeC = graph.nodeMap.get('c')!;
    assert.equal(nodeA.degree, 1);
    assert.equal(nodeB.degree, 2);
    assert.equal(nodeC.degree, 1);
    assert.deepEqual([...nodeB.neighbors].sort(), ['a', 'c']);
  });

  it('assigns connected component clusters sorted by (-size, minId) and -1 for orphans', () => {
    const record: ProjectGraphRecord = {
      nodes: [
        makeNode('z1'),
        makeNode('z2'),
        makeNode('a1'),
        makeNode('a2'),
        makeNode('m1'),
        makeNode('m2'),
        makeNode('m3'),
        makeNode('orphan'),
      ],
      edges: [
        makeEdge('e1', 'z1', 'z2'),
        makeEdge('e2', 'a1', 'a2'),
        makeEdge('e3', 'm1', 'm2'),
        makeEdge('e4', 'm2', 'm3'),
      ],
    };

    const graph = buildKnowledgeGraph(record);
    assert.equal(graph.componentCount, 3);

    // Component of size 3 -> cluster 0
    assert.equal(graph.nodeMap.get('m1')?.cluster, 0);
    assert.equal(graph.nodeMap.get('m2')?.cluster, 0);
    assert.equal(graph.nodeMap.get('m3')?.cluster, 0);

    // Size 2 with minId 'a1' < 'z1' -> cluster 1 vs cluster 2
    assert.equal(graph.nodeMap.get('a1')?.cluster, 1);
    assert.equal(graph.nodeMap.get('a2')?.cluster, 1);
    assert.equal(graph.nodeMap.get('z1')?.cluster, 2);
    assert.equal(graph.nodeMap.get('z2')?.cluster, 2);

    // Degree-0 orphan -> cluster -1
    assert.equal(graph.nodeMap.get('orphan')?.cluster, -1);
  });

  it('computes 4-tier hierarchy, small-graph Hub promotion, and degree-scaled radii', () => {
    // Small star graph: 4 connected nodes where hub has degree 3 (< 4) -> promoted to Hub
    const starRecord: ProjectGraphRecord = {
      nodes: [
        makeNode('hub'),
        makeNode('l1'),
        makeNode('l2'),
        makeNode('l3'),
        makeNode('iso'),
      ],
      edges: [
        makeEdge('e1', 'hub', 'l1'),
        makeEdge('e2', 'hub', 'l2'),
        makeEdge('e3', 'hub', 'l3'),
      ],
    };

    const star = buildKnowledgeGraph(starRecord);
    const hub = star.nodeMap.get('hub')!;
    const leaf = star.nodeMap.get('l1')!;
    const iso = star.nodeMap.get('iso')!;

    assert.equal(hub.tier, 0);
    assert.equal(leaf.tier, 2);
    assert.equal(iso.tier, 3);

    // Hub radius is clamped up to at least 9.5 (and <= 14.5)
    const hubBase = Math.min(13.5, 4.5 + 2.1 * Math.sqrt(3));
    assert.equal(hub.radius, Math.min(14.5, Math.max(hubBase, 9.5)));
    assert.equal(leaf.radius, Math.min(13.5, 4.5 + 2.1 * Math.sqrt(1)));
    assert.equal(iso.radius, 4.5);

    // Larger graph with Hub (>=4), Bridge (>=2), Leaf (1), Orphan (0)
    const nodes = [
      makeNode('h1'),
      makeNode('b1'),
      makeNode('b2'),
      makeNode('l1'),
      makeNode('l2'),
      makeNode('l3'),
      makeNode('l4'),
      makeNode('o1'),
    ];
    const edges = [
      makeEdge('e1', 'h1', 'b1'),
      makeEdge('e2', 'h1', 'b2'),
      makeEdge('e3', 'h1', 'l1'),
      makeEdge('e4', 'h1', 'l2'),
      makeEdge('e5', 'b1', 'l3'),
      makeEdge('e6', 'b2', 'l4'),
    ];
    const big = buildKnowledgeGraph({ nodes, edges });
    assert.equal(big.nodeMap.get('h1')?.tier, 0);
    assert.equal(big.nodeMap.get('b1')?.tier, 1);
    assert.equal(big.nodeMap.get('l1')?.tier, 2);
    assert.equal(big.nodeMap.get('o1')?.tier, 3);
  });

  it('keeps two 5-node cliques linked through a central dense hub in distinct topic communities', () => {
    const cliqueA = ['a1', 'a2', 'a3', 'a4', 'a5'];
    const cliqueB = ['b1', 'b2', 'b3', 'b4', 'b5'];
    const nodes = [
      makeNode('hub', { name: 'Central Hub' }),
      ...cliqueA.map((id) => makeNode(id, { name: `Alpha ${id}` })),
      ...cliqueB.map((id) => makeNode(id, { name: `Beta ${id}` })),
      makeNode('orphan', { name: 'Lone' }),
    ];

    const edges = [];
    let edgeCounter = 0;
    for (let i = 0; i < cliqueA.length; i++) {
      for (let j = i + 1; j < cliqueA.length; j++) {
        edges.push(makeEdge(`ea-${edgeCounter++}`, cliqueA[i], cliqueA[j]));
      }
      edges.push(makeEdge(`eh-a-${i}`, 'hub', cliqueA[i]));
    }
    for (let i = 0; i < cliqueB.length; i++) {
      for (let j = i + 1; j < cliqueB.length; j++) {
        edges.push(makeEdge(`eb-${edgeCounter++}`, cliqueB[i], cliqueB[j]));
      }
      edges.push(makeEdge(`eh-b-${i}`, 'hub', cliqueB[i]));
    }

    const record: ProjectGraphRecord = { nodes, edges };
    const g1 = buildKnowledgeGraph(record);
    const g2 = buildKnowledgeGraph({
      nodes: [...record.nodes].reverse(),
      edges: [...record.edges].reverse(),
    });

    assert.equal(g1.nodeMap.get('orphan')?.community, -1);
    assert.equal(g1.nodeMap.get('hub')?.tier, 0);

    const communityA = g1.nodeMap.get('a1')!.community;
    const communityB = g1.nodeMap.get('b1')!.community;
    assert.ok(communityA >= 0);
    assert.ok(communityB >= 0);
    assert.notEqual(communityA, communityB);
    assert.ok(g1.topicNames.size >= 2);

    for (const id of cliqueA) {
      assert.equal(g1.nodeMap.get(id)?.community, communityA);
    }
    for (const id of cliqueB) {
      assert.equal(g1.nodeMap.get(id)?.community, communityB);
    }
    for (const node of g1.nodes) {
      assert.equal(node.community, g2.nodeMap.get(node.id)!.community);
    }
    for (const [commId, name] of g1.topicNames.entries()) {
      assert.ok(commId >= 0);
      assert.ok(name.length > 0);
    }
  });

  it('produces deterministic initial 3D placement without Math.random', () => {
    const record: ProjectGraphRecord = {
      nodes: [
        makeNode('c'),
        makeNode('a'),
        makeNode('b'),
        makeNode('d'),
        makeNode('e'),
      ],
      edges: [
        makeEdge('e1', 'a', 'b'),
        makeEdge('e2', 'c', 'd'),
      ],
    };

    const originalRandom = Math.random;
    Math.random = () => {
      throw new Error('Math.random must not be called during graph layout');
    };
    try {
      const g1 = buildKnowledgeGraph(record);
      const g2 = buildKnowledgeGraph({
        nodes: [...record.nodes].reverse(),
        edges: [...record.edges].reverse(),
      });

      for (const n1 of g1.nodes) {
        const n2 = g2.nodeMap.get(n1.id)!;
        assert.ok(Number.isFinite(n1.x) && Number.isFinite(n1.y) && Number.isFinite(n1.z));
        assert.equal(n1.x, n2.x);
        assert.equal(n1.y, n2.y);
        assert.equal(n1.z, n2.z);
      }
    } finally {
      Math.random = originalRandom;
    }
  });

  it('orders sourceDocOrder, entityTypeOrder, and chronologicalNodeIds deterministically', () => {
    const docA = { doc_uuid: 'doc-a', filename: 'alpha.pdf' };
    const docB = { doc_uuid: 'doc-b', filename: 'beta.pdf' };
    const docC = { doc_uuid: 'doc-c', filename: 'aardvark.pdf' };

    const record: ProjectGraphRecord = {
      nodes: [
        makeNode('n1', {
          type: 'Person',
          created_at: '2026-03-01T00:00:00Z',
          source_docs: [docA],
        }),
        makeNode('n2', {
          type: 'Concept',
          created_at: null,
          updated_at: '2026-01-15T00:00:00Z',
          source_docs: [docB],
        }),
        makeNode('n3', {
          type: 'Concept',
          created_at: '2026-02-01T00:00:00Z',
          source_docs: [docB],
        }),
        makeNode('n4', {
          type: 'Artifact',
          created_at: null,
          updated_at: null,
          source_docs: [docC],
        }),
        makeNode('n5', {
          type: 'Artifact',
          created_at: '2026-01-01T00:00:00Z',
          source_docs: [],
        }),
      ],
      edges: [],
    };

    const graph = buildKnowledgeGraph(record);
    assert.equal(graph.nodeMap.get('n5')?.primarySourceDocId, null);
    assert.equal(graph.nodeMap.get('n5')?.primarySourceDocName, 'Project Memory');

    // docB has count 2; docC ('aardvark.pdf') and docA ('alpha.pdf') both have count 1 -> sorted by filename asc
    assert.deepEqual(graph.sourceDocOrder, ['doc-b', 'doc-c', 'doc-a']);

    // Artifact (2) and Concept (2) tie -> sorted asc by type, then Person (1)
    assert.deepEqual(graph.entityTypeOrder, ['Artifact', 'Concept', 'Person']);

    // Chronological: n5 (2026-01-01), n2 (updated 2026-01-15), n3 (2026-02-01), n1 (2026-03-01), n4 ('9999')
    assert.deepEqual(graph.chronologicalNodeIds, ['n5', 'n2', 'n3', 'n1', 'n4']);
  });
});

describe('computeVisibleSubgraph', () => {
  const sampleRecord: ProjectGraphRecord = {
    nodes: [
      makeNode('n1', {
        name: 'Graph Engine',
        type: 'System',
        aliases: ['Physics'],
        created_at: '2026-01-01T00:00:00Z',
        source_docs: [{ doc_uuid: 'd1', filename: 'architecture.md' }],
      }),
      makeNode('n2', {
        name: 'Force Layout',
        type: 'Algorithm',
        created_at: '2026-01-02T00:00:00Z',
      }),
      makeNode('n3', {
        name: 'Canvas Renderer',
        type: 'Component',
        created_at: '2026-01-03T00:00:00Z',
      }),
      makeNode('n4', {
        name: 'Theme Palette',
        type: 'Style',
        created_at: '2026-01-04T00:00:00Z',
      }),
      makeNode('orphan1', {
        name: 'Isolated Note',
        type: 'Note',
        created_at: '2026-01-05T00:00:00Z',
      }),
    ],
    edges: [
      makeEdge('e12', 'n1', 'n2'),
      makeEdge('e23', 'n2', 'n3'),
      makeEdge('e34', 'n3', 'n4'),
    ],
  };

  it('returns all nodes and edges when no filters are active', () => {
    const graph = buildKnowledgeGraph(sampleRecord);
    const sub = computeVisibleSubgraph(graph, DEFAULT_FILTER_OPTS);
    assert.equal(sub.nodes.length, 5);
    assert.equal(sub.directedEdges.length, 3);
    assert.equal(sub.physicsLinks.length, 3);
    assert.equal(sub.filterMatchIds.size, 0);
    assert.equal(sub.componentCount, 1);
  });

  it('hides orphans except the currently selected orphan', () => {
    const graph = buildKnowledgeGraph(sampleRecord);
    const hidden = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      hideOrphans: true,
    });
    assert.equal(hidden.nodeIds.has('orphan1'), false);
    assert.equal(hidden.nodes.length, 4);

    const selectedOrphan = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      hideOrphans: true,
      selectedNodeId: 'orphan1',
    });
    assert.equal(selectedOrphan.nodeIds.has('orphan1'), true);
    assert.equal(selectedOrphan.nodes.length, 5);
  });

  it('restricts localGraph to 2-hop BFS neighborhood of selectedNodeId', () => {
    const graph = buildKnowledgeGraph(sampleRecord);
    // Chain: n1 - n2 - n3 - n4. From n1, 2-hop reaches n1, n2, n3 (not n4 or orphan1).
    const sub = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      localGraph: true,
      selectedNodeId: 'n1',
    });
    assert.deepEqual([...sub.nodeIds].sort(), ['n1', 'n2', 'n3']);
    assert.equal(sub.directedEdges.length, 2);
  });

  it('matches query against name, type, aliases, and primarySourceDocName and expands to 1-hop neighbors', () => {
    const graph = buildKnowledgeGraph(sampleRecord);

    // Match via alias 'Physics' on n1 -> expands to n1 + n2
    const byAlias = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      query: 'physics',
    });
    assert.deepEqual([...byAlias.filterMatchIds], ['n1']);
    assert.deepEqual([...byAlias.nodeIds].sort(), ['n1', 'n2']);

    // Match via primarySourceDocName 'architecture.md' -> n1 + n2
    const bySource = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      query: 'ARCHITECTURE',
    });
    assert.deepEqual([...bySource.filterMatchIds], ['n1']);
    assert.deepEqual([...bySource.nodeIds].sort(), ['n1', 'n2']);

    // Match via type 'Style' on n4 -> n4 + n3
    const byType = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      query: 'style',
    });
    assert.deepEqual([...byType.filterMatchIds], ['n4']);
    assert.deepEqual([...byType.nodeIds].sort(), ['n3', 'n4']);
  });

  it('applies timelapseLimit chronologically and handles mutated GraphNode physicsLinks', () => {
    const graph = buildKnowledgeGraph(sampleRecord);
    // Simulate d3-force-3d mutating physicsLinks source/target from string to GraphNode
    for (const link of graph.physicsLinks) {
      if (typeof link.source === 'string') {
        link.source = graph.nodeMap.get(link.source)!;
      }
      if (typeof link.target === 'string') {
        link.target = graph.nodeMap.get(link.target)!;
      }
    }

    const sub = computeVisibleSubgraph(graph, {
      ...DEFAULT_FILTER_OPTS,
      timelapseLimit: 2,
    });
    assert.deepEqual([...sub.nodeIds].sort(), ['n1', 'n2']);
    assert.equal(sub.directedEdges.length, 1);
    assert.equal(sub.physicsLinks.length, 1);
    assert.equal(sub.componentCount, 1);
  });
});
