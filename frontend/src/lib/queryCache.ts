/**
 * Lightweight in-memory Stale-While-Revalidate (SWR) cache and in-flight
 * request deduplicator for read-only API queries.
 *
 * - Coalesces simultaneous identical requests (e.g. StrictMode double-effects or
 *   parallel page/nav syncs) into a single network roundtrip.
 * - Lets pages hydrate synchronously from warm cache on navigation so route
 *   switches render instantaneously while revalidating quietly in the background.
 * - Tag-based invalidation clears affected entries immediately after any write.
 */

interface CacheEntry<T = unknown> {
  value: T
  storedAt: number
  staleAt: number
  expiresAt: number
  tags: Set<string>
}

const MAX_ENTRIES = 256
const memoryCache = new Map<string, CacheEntry>()
const inFlight = new Map<string, Promise<unknown>>()

function evictOverflow(): void {
  while (memoryCache.size > MAX_ENTRIES) {
    const oldestKey = memoryCache.keys().next().value
    if (oldestKey === undefined) break
    memoryCache.delete(oldestKey)
  }
}

/**
 * Synchronously read a cached value (even if stale, as long as it has not hard-expired)
 * so components can render immediately without a full-page loading splash.
 */
export function getCachedQuery<T>(key: string): T | null {
  const entry = memoryCache.get(key)
  if (!entry) return null
  if (Date.now() > entry.expiresAt) {
    memoryCache.delete(key)
    return null
  }
  return entry.value as T
}

export function isCachedQueryFresh(key: string): boolean {
  const entry = memoryCache.get(key)
  if (!entry) return false
  return Date.now() < entry.staleAt
}

export function setCachedQuery<T>(
  key: string,
  value: T,
  opts?: { staleMs?: number; maxAgeMs?: number; tags?: string[] },
): void {
  const now = Date.now()
  const staleMs = opts?.staleMs ?? 15_000
  const maxAgeMs = opts?.maxAgeMs ?? 5 * 60_000
  memoryCache.delete(key)
  memoryCache.set(key, {
    value,
    storedAt: now,
    staleAt: now + staleMs,
    expiresAt: now + Math.max(staleMs, maxAgeMs),
    tags: new Set((opts?.tags || []).filter(Boolean)),
  })
  evictOverflow()
}

/**
 * Deduplicate concurrent requests for `key` and optionally return a fresh cached
 * value without hitting the network when `allowFreshHit` is true.
 */
export async function fetchDedupedQuery<T>(
  key: string,
  fetcher: () => Promise<T>,
  opts?: {
    staleMs?: number
    maxAgeMs?: number
    tags?: string[]
    allowFreshHit?: boolean
  },
): Promise<T> {
  if (opts?.allowFreshHit && isCachedQueryFresh(key)) {
    const cached = getCachedQuery<T>(key)
    if (cached !== null) return cached
  }

  const existing = inFlight.get(key)
  if (existing) {
    return existing as Promise<T>
  }

  const promise = fetcher()
    .then((data) => {
      setCachedQuery(key, data, opts)
      return data
    })
    .finally(() => {
      if (inFlight.get(key) === promise) {
        inFlight.delete(key)
      }
    })

  inFlight.set(key, promise)
  return promise
}

export function invalidateQueryTag(tag: string): void {
  if (!tag) return
  for (const [k, entry] of memoryCache.entries()) {
    if (entry.tags.has(tag)) {
      memoryCache.delete(k)
    }
  }
}

export function invalidateQueryPrefix(prefix: string): void {
  if (!prefix) return
  for (const k of memoryCache.keys()) {
    if (k.startsWith(prefix)) {
      memoryCache.delete(k)
    }
  }
}

export function clearAllQueryCaches(): void {
  memoryCache.clear()
  inFlight.clear()
}

const PROJECT_UUID_RE =
  /\/projects\/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/
const PROJECT_UUID_QUERY_RE =
  /[?&]project_uuid=([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/

/**
 * Automatically invalidate relevant cached GET queries after any mutating HTTP call.
 */
export function invalidateCachesForMutationUrl(url: string): void {
  const m = PROJECT_UUID_RE.exec(url) ?? PROJECT_UUID_QUERY_RE.exec(url)
  if (m) {
    invalidateQueryTag(`project:${m[1]}`)
  }
  if (
    url.includes('/projects') ||
    url.includes('/upload') ||
    url.includes('/boards') ||
    url.includes('/canvas') ||
    url.includes('/invites') ||
    url.includes('/jobs')
  ) {
    invalidateQueryTag('global:projects')
    invalidateQueryTag('global:boards')
  }
}
