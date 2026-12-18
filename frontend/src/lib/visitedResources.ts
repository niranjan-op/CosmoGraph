import type { CanvasCard, CanvasMessageRecord, CanvasVisitedResource } from '@/components/canvas/types'
import type { ResearchRunLiveState, VisitedResourceItem, WorkspaceMessage } from '@/lib/workspaceStore'

const MARKDOWN_LINK_RE = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g
const RAW_URL_RE = /https?:\/\/[^\s<>"'\])]+/gi

const STATUS_PRIORITY: Record<string, number> = {
  cited: 5,
  fetched: 4,
  examined: 3,
  blocked: 2,
  found: 1,
  prompt: 0,
}

function mergeVisitedItem(
  existing: VisitedResourceItem | undefined,
  incoming: VisitedResourceItem,
): VisitedResourceItem {
  if (!existing) return incoming
  const existingScore = STATUS_PRIORITY[existing.status || ''] ?? 0
  const incomingScore = STATUS_PRIORITY[incoming.status || ''] ?? 0
  const existingHasTitle = Boolean(existing.title && existing.title !== existing.url)
  const incomingHasTitle = Boolean(incoming.title && incoming.title !== incoming.url)
  const resolvedTitle = existingHasTitle
    ? existing.title
    : incomingHasTitle
      ? incoming.title
      : existing.title || incoming.title
  return {
    ...existing,
    ...incoming,
    title: resolvedTitle,
    excerpt: incoming.excerpt || existing.excerpt,
    subtitle: incoming.subtitle || existing.subtitle,
    doc_uuid: incoming.doc_uuid ?? existing.doc_uuid,
    page_start: incoming.page_start ?? existing.page_start,
    para_start: incoming.para_start ?? existing.para_start,
    cited: Boolean(existing.cited || incoming.cited),
    status: incomingScore >= existingScore ? incoming.status : existing.status,
    http_status: incoming.http_status ?? existing.http_status,
    error: incoming.error || existing.error,
  }
}

function extractMarkdownLinks(text: string): Array<{ title: string; url: string }> {
  const out: Array<{ title: string; url: string }> = []
  if (!text) return out
  for (const match of text.matchAll(MARKDOWN_LINK_RE)) {
    const title = (match[1] || '').trim()
    const url = (match[2] || '').replace(/[.,;:!?]+$/, '').trim()
    if (url) out.push({ title, url })
  }
  return out
}

function upsertItem(
  map: Map<string, VisitedResourceItem>,
  item: VisitedResourceItem,
): void {
  const key = `${item.kind}:${item.url || item.id}`
  map.set(key, mergeVisitedItem(map.get(key), item))
}

export function collectWorkspaceVisitedResources(
  messages: WorkspaceMessage[],
  researchRunsByUuid?: Record<string, ResearchRunLiveState>,
): VisitedResourceItem[] {
  const byKey = new Map<string, VisitedResourceItem>()

  // Walk newest-first so most recently referred items appear at the top.
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i]
    if (msg.type !== 'ai') continue

    for (const vr of msg.visited_resources || []) {
      upsertItem(byKey, { ...vr, message_uuid: vr.message_uuid || msg.message_uuid })
    }

    for (const cit of msg.citations || []) {
      if (cit.source_kind === 'user') continue
      const isUrl = cit.source_kind === 'url'
      const kind: VisitedResourceItem['kind'] = isUrl
        ? 'web'
        : cit.source_kind === 'node'
          ? 'graph'
          : 'document'
      upsertItem(byKey, {
        id: cit.source_id,
        kind,
        title: cit.filename || cit.source_id,
        url: isUrl ? cit.source_id : null,
        doc_uuid: cit.doc_uuid ?? null,
        subtitle: isUrl
          ? null
          : `${cit.heading_path}${cit.page_label ? ` · ${cit.page_label}` : ''}`,
        page_label: cit.page_label,
        page_start: cit.page_start ?? null,
        page_end: cit.page_end ?? null,
        para_start: cit.para_start ?? null,
        para_end: cit.para_end ?? null,
        excerpt: cit.excerpt,
        status: 'cited',
        cited: true,
        message_uuid: msg.message_uuid,
      })
    }

    for (const link of extractMarkdownLinks(msg.content || '')) {
      upsertItem(byKey, {
        id: link.url,
        kind: 'web',
        title: link.title || link.url,
        url: link.url,
        status: 'cited',
        cited: true,
        message_uuid: msg.message_uuid,
      })
    }

    for (const step of msg.trace_steps || []) {
      if (step.kind !== 'web_search') continue
      const rawText = `${step.description || ''} ${step.output || ''}`
      for (const rawMatch of rawText.match(RAW_URL_RE) || []) {
        const cleanedUrl = rawMatch.replace(/[.,;:!?]+$/, '')
        if (!cleanedUrl) continue
        upsertItem(byKey, {
          id: cleanedUrl,
          kind: 'web',
          title: cleanedUrl,
          url: cleanedUrl,
          status: step.status === 'error' ? 'blocked' : 'found',
          error: step.status === 'error' ? step.description || step.output || step.title : null,
          message_uuid: msg.message_uuid,
        })
      }
    }

    if (msg.research_run_uuid && researchRunsByUuid?.[msg.research_run_uuid]) {
      const runState = researchRunsByUuid[msg.research_run_uuid]
      for (const ev of runState.run.report?.citations || []) {
        if (ev.type === 'user') continue
        const isUrl = ev.type === 'url'
        const kind: VisitedResourceItem['kind'] = isUrl
          ? 'web'
          : ev.type === 'node'
            ? 'graph'
            : 'document'
        upsertItem(byKey, {
          id: isUrl && ev.url ? ev.url : ev.id,
          kind,
          title: ev.title || ev.url || ev.id,
          url: isUrl ? ev.url || ev.id : null,
          doc_uuid: ev.doc_uuid ?? null,
          page_start: ev.page ?? null,
          page_label: ev.page ? `p. ${ev.page}` : undefined,
          excerpt: (ev.text || '').slice(0, 320),
          status: 'cited',
          cited: true,
          message_uuid: msg.message_uuid,
        })
      }
    }
  }

  return Array.from(byKey.values())
}

export function collectCanvasVisitedResources(
  persistedVisited: CanvasVisitedResource[] | undefined,
  messages: CanvasMessageRecord[],
  cards: CanvasCard[],
): VisitedResourceItem[] {
  const byKey = new Map<string, VisitedResourceItem>()

  // Newest entries come last in state.visited_resources; iterate reverse so newest sits first.
  const list = persistedVisited || []
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const item = list[i]
    upsertItem(byKey, {
      id: item.id,
      kind: item.kind,
      title: item.title,
      url: item.url ?? null,
      doc_uuid: item.doc_uuid ?? null,
      subtitle: item.subtitle ?? null,
      excerpt: item.excerpt ?? null,
      status: item.status || (item.kind === 'web' ? 'fetched' : 'examined'),
      http_status: item.http_status ?? null,
      error: item.error ?? null,
      message_uuid: item.message_uuid ?? null,
    })
  }

  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i]
    if (msg.type !== 'ai') continue
    for (const link of extractMarkdownLinks(msg.content || '')) {
      upsertItem(byKey, {
        id: link.url,
        kind: 'web',
        title: link.title || link.url,
        url: link.url,
        status: 'cited',
        cited: true,
        message_uuid: msg.message_uuid,
      })
    }
  }

  for (let i = cards.length - 1; i >= 0; i -= 1) {
    const card = cards[i]
    if (card.url) {
      upsertItem(byKey, {
        id: card.url,
        kind: 'web',
        title: card.title || card.url,
        url: card.url,
        excerpt: card.summary,
        status: 'cited',
        cited: true,
        message_uuid: card.message_uuid ?? null,
      })
    }
  }

  return Array.from(byKey.values())
}
