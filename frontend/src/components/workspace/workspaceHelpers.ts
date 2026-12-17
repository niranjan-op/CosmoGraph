export type WorkspacePaneLayout = [number, number, number]

export const DEFAULT_WORKSPACE_PANE_LAYOUT: WorkspacePaneLayout = [30, 44, 26]
export const MIN_LEFT_PANE_PERCENT = 20
export const MIN_CENTER_PANE_PERCENT = 32
export const MIN_RIGHT_PANE_PERCENT = 20

const PANE_LAYOUT_STORAGE_PREFIX = 'kc_workspace_pane_layout_v1'

export function getWorkspacePaneLayoutStorageKey(projectId?: string): string {
  return projectId
    ? `${PANE_LAYOUT_STORAGE_PREFIX}:${projectId}`
    : PANE_LAYOUT_STORAGE_PREFIX
}

export function normalizeWorkspacePaneLayout(
  sizes: ReadonlyArray<number>,
): WorkspacePaneLayout {
  if (sizes.length !== 3 || sizes.some((n) => !Number.isFinite(n) || n <= 0)) {
    return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
  }
  const [rawLeft, rawCenter, rawRight] = sizes
  const total = rawLeft + rawCenter + rawRight
  if (total <= 0) {
    return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
  }

  const left = Math.max(
    MIN_LEFT_PANE_PERCENT,
    Math.min(55, (rawLeft / total) * 100),
  )
  const right = Math.max(
    MIN_RIGHT_PANE_PERCENT,
    Math.min(50, (rawRight / total) * 100),
  )
  const center = 100 - left - right
  if (center < MIN_CENTER_PANE_PERCENT) {
    return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
  }

  const roundedLeft = Math.round(left * 10) / 10
  const roundedRight = Math.round(right * 10) / 10
  const roundedCenter = Math.round((100 - roundedLeft - roundedRight) * 10) / 10
  return [roundedLeft, roundedCenter, roundedRight]
}

export function loadWorkspacePaneLayout(storageKey: string): WorkspacePaneLayout {
  if (typeof window === 'undefined' || !window.localStorage) {
    return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
  }
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
    const numbers = parsed.map((val) => Number(val))
    return normalizeWorkspacePaneLayout(numbers)
  } catch {
    return [...DEFAULT_WORKSPACE_PANE_LAYOUT]
  }
}

export function saveWorkspacePaneLayout(
  storageKey: string,
  sizes: ReadonlyArray<number>,
): void {
  if (typeof window === 'undefined' || !window.localStorage) return
  if (sizes.length !== 3) return
  try {
    const normalized = normalizeWorkspacePaneLayout(sizes)
    window.localStorage.setItem(storageKey, JSON.stringify(normalized))
  } catch {
    // Ignore storage quota / private mode failures
  }
}

const shortDateFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
})

const shortDateWithYearFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
})

export function formatRelativeChatTime(
  iso: string | null | undefined,
  nowMs: number = Date.now(),
): string {
  if (!iso) return ''
  const parsedMs = Date.parse(iso)
  if (!Number.isFinite(parsedMs)) return ''

  const diffMs = Math.max(0, nowMs - parsedMs)
  const diffMin = Math.floor(diffMs / 60_000)
  if (diffMin < 1) return 'Just now'
  if (diffMin < 60) return `${diffMin}m ago`

  const diffHours = Math.floor(diffMin / 60)
  if (diffHours < 24) return `${diffHours}h ago`

  const diffDays = Math.floor(diffHours / 24)
  if (diffDays < 7) return `${diffDays}d ago`

  const date = new Date(parsedMs)
  const nowDate = new Date(nowMs)
  if (date.getUTCFullYear() === nowDate.getUTCFullYear()) {
    return shortDateFormatter.format(date)
  }
  return shortDateWithYearFormatter.format(date)
}

export interface EntityTypeSummary {
  type: string
  count: number
}

export function summarizeEntityTypes(
  nodes: ReadonlyArray<{ type: string }>,
  limit: number = 5,
): EntityTypeSummary[] {
  const counts = new Map<string, number>()
  for (const node of nodes) {
    const key = node.type.trim() || 'Entity'
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return Array.from(counts.entries())
    .map(([type, count]) => ({ type, count }))
    .sort((a, b) => b.count - a.count || a.type.localeCompare(b.type))
    .slice(0, Math.max(0, limit))
}

export interface SortableGraphEntity {
  id: string
  name: string
  type: string
  degree: number
  summary?: string | null
}

export function filterAndSortGraphEntities<T extends SortableGraphEntity>(
  nodes: ReadonlyArray<T>,
  query: string,
  typeFilter: string = 'all',
): T[] {
  const cleanQuery = query.trim().toLowerCase()
  const cleanType = typeFilter.trim()

  return nodes
    .filter((node) => {
      if (cleanType && cleanType !== 'all' && node.type !== cleanType) {
        return false
      }
      if (!cleanQuery) return true
      return (
        node.name.toLowerCase().includes(cleanQuery) ||
        node.type.toLowerCase().includes(cleanQuery) ||
        (node.summary ?? '').toLowerCase().includes(cleanQuery)
      )
    })
    .slice()
    .sort((a, b) => b.degree - a.degree || a.name.localeCompare(b.name))
}
