/// <reference types="node" />
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  DEFAULT_WORKSPACE_PANE_LAYOUT,
  filterAndSortGraphEntities,
  formatRelativeChatTime,
  normalizeWorkspacePaneLayout,
  summarizeEntityTypes,
} from './workspaceHelpers.ts'

describe('workspaceHelpers', () => {
  it('normalizes valid 3-pane layouts and falls back on out-of-bounds layouts', () => {
    assert.deepEqual(normalizeWorkspacePaneLayout([32, 42, 26]), [32, 42, 26])
    assert.deepEqual(normalizeWorkspacePaneLayout([60, 88, 52]), [30, 44, 26])
    assert.deepEqual(
      normalizeWorkspacePaneLayout([5, 90, 5]),
      [20, 60, 20],
    )
    assert.deepEqual(
      normalizeWorkspacePaneLayout([0, 100, 0]),
      DEFAULT_WORKSPACE_PANE_LAYOUT,
    )
    assert.deepEqual(
      normalizeWorkspacePaneLayout([50, 10, 40]),
      DEFAULT_WORKSPACE_PANE_LAYOUT,
    )
    assert.deepEqual(
      normalizeWorkspacePaneLayout([30, 70]),
      DEFAULT_WORKSPACE_PANE_LAYOUT,
    )
  })

  it('formats relative chat timestamps cleanly', () => {
    const now = Date.UTC(2026, 11, 17, 12, 0, 0)
    assert.equal(formatRelativeChatTime(null, now), '')
    assert.equal(formatRelativeChatTime('not-a-date', now), '')
    assert.equal(formatRelativeChatTime('2026-12-17T11:59:40Z', now), 'Just now')
    assert.equal(formatRelativeChatTime('2026-12-17T11:45:00Z', now), '15m ago')
    assert.equal(formatRelativeChatTime('2026-12-17T09:00:00Z', now), '3h ago')
    assert.equal(formatRelativeChatTime('2026-12-14T12:00:00Z', now), '3d ago')
    assert.equal(formatRelativeChatTime('2026-11-01T12:00:00Z', now), 'Nov 1')
    assert.equal(formatRelativeChatTime('2025-11-01T12:00:00Z', now), 'Nov 1, 2025')
  })

  it('summarizes entity types by descending count then alphabetically', () => {
    const summary = summarizeEntityTypes([
      { type: 'Concept' },
      { type: 'Decision' },
      { type: 'Concept' },
      { type: 'Alternative' },
      { type: 'Decision' },
      { type: 'Question' },
    ], 3)
    assert.deepEqual(summary, [
      { type: 'Concept', count: 2 },
      { type: 'Decision', count: 2 },
      { type: 'Alternative', count: 1 },
    ])
  })

  it('filters and sorts graph entities by degree then name', () => {
    const nodes = [
      { id: '1', name: 'Beta Auth', type: 'Decision', degree: 2, summary: 'OAuth flow' },
      { id: '2', name: 'Alpha Cache', type: 'Decision', degree: 5, summary: 'Redis TTL' },
      { id: '3', name: 'Vector Index', type: 'System', degree: 5, summary: 'pgvector HNSW' },
    ]

    assert.deepEqual(
      filterAndSortGraphEntities(nodes, '', 'all').map((n) => n.id),
      ['2', '3', '1'],
    )
    assert.deepEqual(
      filterAndSortGraphEntities(nodes, 'redis', 'Decision').map((n) => n.id),
      ['2'],
    )
    assert.deepEqual(
      filterAndSortGraphEntities(nodes, '', 'System').map((n) => n.id),
      ['3'],
    )
  })
})
