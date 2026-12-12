import type { EffortLevel } from './workspaceStore'

export type ModelSuiteId = 'nvidia' | 'gemini'

export interface CatalogModel {
  id: string
  label: string
  family: ModelSuiteId
  tier: 'light' | 'medium' | 'reasoning'
  badge: string
  usesDataForTraining: boolean
  supportsVision: boolean
}

export interface ResearchModelSuite {
  id: ModelSuiteId
  label: string
  providerLabel: string
  costBadge: string
  primaryModelId: string
  tiers: {
    light: string
    medium: string
    reasoning: string
  }
  warning: string
  usesDataForTraining: boolean
}

export const MODELS: readonly CatalogModel[] = [
  {
    id: 'nvidia/nemotron-3.5-lightning:free',
    label: 'Nemotron 3.5 Lightning',
    family: 'nvidia',
    tier: 'light',
    badge: 'Free · Fast',
    usesDataForTraining: true,
    supportsVision: false,
  },
  {
    id: 'nvidia/nemotron-3.5-super-vl:free',
    label: 'Nemotron 3.5 Super VL',
    family: 'nvidia',
    tier: 'medium',
    badge: 'Free · Vision',
    usesDataForTraining: true,
    supportsVision: true,
  },
  {
    id: 'nvidia/nemotron-3-ultra-550b-a55b:free',
    label: 'Nemotron 3 Ultra',
    family: 'nvidia',
    tier: 'reasoning',
    badge: 'Free · Reasoning',
    usesDataForTraining: true,
    supportsVision: false,
  },
] as const

const VISION_MODEL_HINTS = [
  'gemini',
  '-vl',
  'vl:',
  'vision',
  'gpt-4o',
  'gpt-4.1',
  'gpt-5',
  'claude-3',
  'claude-4',
  'claude-sonnet',
  'claude-opus',
  'pixtral',
  'llava',
] as const

export function modelSupportsVision(modelId: string | null | undefined): boolean {
  const clean = (modelId ?? '').trim()
  if (!clean) return false
  const found = MODELS.find((m) => m.id === clean)
  if (found) return found.supportsVision
  const low = clean.toLowerCase()
  return VISION_MODEL_HINTS.some((hint) => low.includes(hint))
}

export const RESEARCH_MODEL_SUITES: readonly ResearchModelSuite[] = [
  {
    id: 'nvidia',
    label: 'NVIDIA Suite',
    providerLabel: 'OpenRouter',
    costBadge: 'Free tier',
    primaryModelId: 'nvidia/nemotron-3-ultra-550b-a55b:free',
    tiers: {
      light: 'Nemotron 3.5 Lightning',
      medium: 'Nemotron 3.5 Super VL',
      reasoning: 'Nemotron 3 Ultra',
    },
    warning:
      'Shared free-tier limits (20 req/min, 50–1,000 req/day) may stall a long run; prompts on free models may be used for training.',
    usesDataForTraining: true,
  },
] as const

export const EFFORTS: { id: EffortLevel; label: string }[] = [
  { id: 'low', label: 'Low' },
  { id: 'medium', label: 'Medium' },
  { id: 'high', label: 'High' },
]

export function getResearchSuiteById(id: ModelSuiteId | null): ResearchModelSuite | null {
  if (!id) return null
  return RESEARCH_MODEL_SUITES.find((s) => s.id === id) ?? null
}
