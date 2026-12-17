import React, { useEffect, useState } from 'react'
import { LayersIcon, RotateCcwIcon } from 'lucide-react'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Field, FieldLabel } from '../ui/field'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import {
  fetchModelCatalogApi,
  fetchModelSetsApi,
  resetModelSetApi,
  updateModelSetApi,
  type ModelCatalogResponse,
  type ModelSetsResponse,
  type ModelTierMap,
  type ModelTierName,
  type ResearchModelSet,
} from '../../lib/api'
import { MODELS } from '../../lib/modelCatalog'
import { cn } from '../../lib/utils'

const DEFAULT_NVIDIA_IDS = MODELS.filter((m) => m.family === 'nvidia').map((m) => m.id)
const DEFAULT_LOCAL_CATALOG: ModelCatalogResponse = {
  nvidia: {
    light: DEFAULT_NVIDIA_IDS,
    medium: DEFAULT_NVIDIA_IDS,
    reasoning: DEFAULT_NVIDIA_IDS,
  },
  gemini: { light: [], medium: [], reasoning: [] },
}
const DEFAULT_LOCAL_SETS: ModelSetsResponse = {
  nvidia: {
    light: MODELS.find((m) => m.tier === 'light')?.id || DEFAULT_NVIDIA_IDS[0] || '',
    medium: MODELS.find((m) => m.tier === 'medium')?.id || DEFAULT_NVIDIA_IDS[0] || '',
    reasoning: MODELS.find((m) => m.tier === 'reasoning')?.id || DEFAULT_NVIDIA_IDS[0] || '',
  },
  gemini: { light: '', medium: '', reasoning: '' },
}

let cachedModelCatalog: ModelCatalogResponse | null = null
let cachedModelSets: ModelSetsResponse | null = null

const TIER_META: Array<{ key: ModelTierName; label: string; hint: string }> = [
  {
    key: 'light',
    label: 'Light tier',
    hint: 'Plan QA checks, citation verification, summaries, titles',
  },
  {
    key: 'medium',
    label: 'Medium tier',
    hint: 'Parallel sub-agent research tasks',
  },
  {
    key: 'reasoning',
    label: 'Reasoning tier',
    hint: 'Clarification, planning, wave assessment, report synthesis',
  },
]

const SET_META: Array<{ id: ResearchModelSet; title: string; subtitle: string }> = [
  {
    id: 'nvidia',
    title: 'NVIDIA Suite (OpenRouter)',
    subtitle: 'Free-tier OpenRouter models · shared rate limits',
  },
]

function formatModelOptionLabel(modelId: string): string {
  const known = MODELS.find((m) => m.id === modelId)
  return known ? `${known.label} (${modelId})` : modelId
}

export interface ModelTiersSettingsProps {
  theme: 'light' | 'dark'
  idToken: string | null
  active: boolean
  onModelSetsUpdated?: (sets: ModelSetsResponse) => void
}

export function ModelTiersSettings({
  theme,
  idToken,
  active,
  onModelSetsUpdated,
}: ModelTiersSettingsProps): React.ReactElement {
  const [catalog, setCatalog] = useState<ModelCatalogResponse>(
    () => cachedModelCatalog ?? DEFAULT_LOCAL_CATALOG,
  )
  const [drafts, setDrafts] = useState<ModelSetsResponse>(
    () => cachedModelSets ?? DEFAULT_LOCAL_SETS,
  )
  const [busySet, setBusySet] = useState<ResearchModelSet | null>(null)
  const [messages, setMessages] = useState<
    Partial<Record<ResearchModelSet, { kind: 'ok' | 'err'; text: string }>>
  >({})
  const [loadError, setLoadError] = useState<string | null>(null)

  useEffect(() => {
    if (!active || !idToken) return
    let cancelled = false
    void Promise.all([fetchModelCatalogApi(idToken), fetchModelSetsApi(idToken)])
      .then(([cat, sets]) => {
        if (cancelled) return
        cachedModelCatalog = cat
        cachedModelSets = sets
        setCatalog(cat)
        setDrafts(sets)
        setLoadError(null)
        onModelSetsUpdated?.(sets)
      })
      .catch((err) => {
        if (!cancelled && !cachedModelSets) {
          setLoadError(
            err instanceof Error ? err.message : 'Failed to sync saved model tier settings.',
          )
        }
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, idToken])

  const handleSelectModel = (
    setName: ResearchModelSet,
    tier: ModelTierName,
    modelId: string,
  ) => {
    setDrafts((prev) => {
      if (!prev) return prev
      return {
        ...prev,
        [setName]: {
          ...prev[setName],
          [tier]: modelId,
        },
      }
    })
    setMessages((prev) => ({ ...prev, [setName]: undefined }))
  }

  const handleSaveSet = async (setName: ResearchModelSet) => {
    if (!idToken || !drafts) return
    setBusySet(setName)
    setMessages((prev) => ({ ...prev, [setName]: undefined }))
    try {
      const updated: ModelTierMap = await updateModelSetApi(
        idToken,
        setName,
        drafts[setName],
      )
      const nextAll: ModelSetsResponse = { ...drafts, [setName]: updated }
      cachedModelSets = nextAll
      setDrafts(nextAll)
      onModelSetsUpdated?.(nextAll)
      setMessages((prev) => ({
        ...prev,
        [setName]: { kind: 'ok', text: 'Saved model tier assignments.' },
      }))
    } catch (err) {
      setMessages((prev) => ({
        ...prev,
        [setName]: {
          kind: 'err',
          text: err instanceof Error ? err.message : 'Failed to save model tiers.',
        },
      }))
    } finally {
      setBusySet(null)
    }
  }

  const handleResetSet = async (setName: ResearchModelSet) => {
    if (!idToken) return
    setBusySet(setName)
    setMessages((prev) => ({ ...prev, [setName]: undefined }))
    try {
      await resetModelSetApi(idToken, setName)
      const fresh = await fetchModelSetsApi(idToken)
      cachedModelSets = fresh
      setDrafts(fresh)
      onModelSetsUpdated?.(fresh)
      setMessages((prev) => ({
        ...prev,
        [setName]: { kind: 'ok', text: 'Reset to default tier assignments.' },
      }))
    } catch (err) {
      setMessages((prev) => ({
        ...prev,
        [setName]: {
          kind: 'err',
          text: err instanceof Error ? err.message : 'Failed to reset model tiers.',
        },
      }))
    } finally {
      setBusySet(null)
    }
  }

  if (!idToken) {
    return (
      <p className="py-4 text-sm text-muted-foreground">
        Sign in to view and customize Deep Research model tiers.
      </p>
    )
  }

  return (
    <div data-testid="kc-model-tiers-settings" className="flex flex-col gap-5">
      {loadError && (
        <div role="alert" className="rounded-xl border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
          {loadError}
        </div>
      )}
      <div className="flex items-start gap-2.5 rounded-xl border border-border bg-muted/25 px-3.5 py-3 text-xs leading-relaxed text-foreground/85">
        <LayersIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        <span>
          Deep Research assigns each step to a fixed tier (Light, Medium, or Reasoning) by policy. You can choose which allowlisted model fills each tier within a suite.
        </span>
      </div>

      {SET_META.map((setInfo) => {
        const tierMap = drafts[setInfo.id]
        const setCatalog = catalog[setInfo.id]
        const isBusy = busySet === setInfo.id
        const msg = messages[setInfo.id]

        return (
          <section
            key={setInfo.id}
            data-testid={`kc-model-set-card-${setInfo.id}`}
            className="flex flex-col gap-4 rounded-xl border border-border bg-muted/15 p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-col gap-0.5">
                <h3 className="text-sm font-semibold text-foreground">
                  {setInfo.title}
                </h3>
                <p className="text-xs text-muted-foreground">{setInfo.subtitle}</p>
              </div>
              <Badge variant="outline" className="font-mono text-[10px] uppercase">
                {setInfo.id}
              </Badge>
            </div>

            <div className="flex flex-col gap-3">
              {TIER_META.map((tier) => {
                const options = Array.from(
                  new Set([
                    ...(setCatalog?.[tier.key] ?? []),
                    ...(tierMap?.[tier.key] ? [tierMap[tier.key]] : []),
                  ]),
                )
                return (
                  <Field key={`${setInfo.id}-${tier.key}`} className="gap-1.5">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <FieldLabel
                        htmlFor={`tier-${setInfo.id}-${tier.key}`}
                        className="text-xs font-medium text-foreground"
                      >
                        {tier.label}
                      </FieldLabel>
                      <span className="text-[11px] text-muted-foreground">
                        {tier.hint}
                      </span>
                    </div>
                    <Select
                      value={tierMap?.[tier.key] ?? ''}
                      disabled={isBusy}
                      onValueChange={(val) =>
                        handleSelectModel(setInfo.id, tier.key, val)
                      }
                    >
                      <SelectTrigger
                        id={`tier-${setInfo.id}-${tier.key}`}
                        data-testid={`kc-tier-select-${setInfo.id}-${tier.key}`}
                        className="w-full text-xs"
                      >
                        <SelectValue placeholder="Choose a model..." />
                      </SelectTrigger>
                      <SelectContent data-workspace-theme={theme}>
                        <SelectGroup>
                          {options.map((modelId) => (
                            <SelectItem key={modelId} value={modelId} className="text-xs">
                              {formatModelOptionLabel(modelId)}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                  </Field>
                )
              })}
            </div>

            {msg && (
              <p
                role="status"
                data-testid={`kc-model-set-msg-${setInfo.id}`}
                className={cn(
                  'text-xs font-medium',
                  msg.kind === 'ok' ? 'text-primary' : 'text-destructive',
                )}
              >
                {msg.text}
              </p>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-3">
              <Button
                type="button"
                variant="outline"
                size="xs"
                data-testid={`kc-model-set-reset-${setInfo.id}`}
                disabled={isBusy}
                onClick={() => void handleResetSet(setInfo.id)}
                className="h-8 text-xs"
              >
                <RotateCcwIcon data-icon="inline-start" aria-hidden="true" />
                Reset to defaults
              </Button>
              <Button
                type="button"
                size="xs"
                data-testid={`kc-model-set-save-${setInfo.id}`}
                disabled={isBusy}
                onClick={() => void handleSaveSet(setInfo.id)}
                className="h-8 text-xs"
              >
                {isBusy ? 'Saving...' : `Save ${setInfo.id.toUpperCase()} tiers`}
              </Button>
            </div>
          </section>
        )
      })}
    </div>
  )
}
