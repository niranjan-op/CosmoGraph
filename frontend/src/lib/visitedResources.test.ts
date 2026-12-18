/// <reference types="node" />
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  collectCanvasVisitedResources,
  collectWorkspaceVisitedResources,
} from './visitedResources.ts'
import type { WorkspaceMessage } from './workspaceStore.ts'

describe('visitedResources collection & deduplication', () => {
  it('merges workspace visited_resources, citations, trace URLs, and markdown links cleanly', () => {
    const messages: WorkspaceMessage[] = [
      {
        message_uuid: 'm-1',
        convo_uuid: 'c-1',
        user_uuid: null,
        content: 'See [Docs Guide](https://docs.example.com/guide) for details.',
        type: 'ai',
        status: 'answered',
        mode: 'managed',
        model: 'test-model',
        effort: 'medium',
        research_mode: 'web',
        input_tokens: 10,
        output_tokens: 20,
        source_scope: [],
        citations: [
          {
            citation_id: 'cit-1',
            source_kind: 'chunk',
            source_id: 'chunk-1',
            doc_uuid: 'doc-1',
            filename: 'architecture.pdf',
            heading_path: 'Auth Flow',
            page_label: 'p. 4, ¶ 2',
            page_start: 4,
            para_start: 2,
            excerpt: 'PKCE prevents authorization code interception.',
            rank: 1,
            score: 'Verified',
          },
        ],
        visited_resources: [
          {
            id: 'https://docs.example.com/guide',
            kind: 'web',
            title: 'Example Docs Guide',
            url: 'https://docs.example.com/guide',
            excerpt: 'Step-by-step docs.',
            status: 'fetched',
            source: 'fetch',
          },
          {
            id: 'https://medium.com/blocked-post',
            kind: 'web',
            title: 'https://medium.com/blocked-post',
            url: 'https://medium.com/blocked-post',
            status: 'blocked',
            http_status: 403,
            error: 'HTTP 403 (Forbidden) fetching https://medium.com/blocked-post',
          },
          {
            id: 'node-1',
            kind: 'graph',
            title: 'OAuth 2.1 Decision',
            subtitle: 'Decision · Why',
            status: 'examined',
          },
        ],
        trace_steps: [],
        created_at: '2026-12-18T00:00:00Z',
      },
    ]

    const collected = collectWorkspaceVisitedResources(messages)
    assert.equal(collected.length, 4)
    const docsGuide = collected.find((r) => r.url === 'https://docs.example.com/guide')
    assert.equal(docsGuide?.cited, true)
    assert.equal(docsGuide?.status, 'cited')
    assert.equal(docsGuide?.title, 'Example Docs Guide')

    const blocked = collected.find((r) => r.url === 'https://medium.com/blocked-post')
    assert.equal(blocked?.status, 'blocked')
    assert.equal(blocked?.http_status, 403)
  })

  it('collects canvas visited resources from state, markdown replies, and inspiration cards', () => {
    const res = collectCanvasVisitedResources(
      [
        {
          id: 'https://medium.com/blocked',
          kind: 'web',
          title: 'https://medium.com/blocked',
          url: 'https://medium.com/blocked',
          status: 'blocked',
          http_status: 403,
          error: 'HTTP 403 (Forbidden)',
        },
      ],
      [
        {
          message_uuid: 'cm-1',
          convo_uuid: 'c-1',
          user_uuid: null,
          content: 'Reviewed [Docs](https://docs.example.com/ref).',
          type: 'ai',
          status: 'answered',
          mode: 'managed',
          model: 'test',
          input_tokens: 1,
          output_tokens: 1,
        },
      ],
      [],
    )
    assert.equal(res.length, 2)
    assert.equal(res.find((r) => r.url === 'https://docs.example.com/ref')?.status, 'cited')
    assert.equal(res.find((r) => r.url === 'https://medium.com/blocked')?.status, 'blocked')
  })
})
