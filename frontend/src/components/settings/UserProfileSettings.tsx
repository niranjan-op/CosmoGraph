import React, { useEffect, useState } from 'react'
import { InfoIcon, PlusIcon, Trash2Icon, XIcon } from 'lucide-react'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '../ui/field'
import { Input } from '../ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import { GraphLoader } from '../shared/GraphLoader'
import { Skeleton } from '../ui/skeleton'
import {
  clearProfileApi,
  fetchProfileApi,
  updateProfileApi,
  type ExpertiseLevel,
  type UserProfileExpertise,
} from '../../lib/api'
import { cn } from '../../lib/utils'

const MAX_NAME_CHARS = 120
const MAX_PROFESSION_CHARS = 160
const MAX_INTERESTS = 20
const MAX_INTEREST_CHARS = 80
const MAX_EXPERTISE_ROWS = 20
const MAX_EXPERTISE_AREA_CHARS = 120

const EXPERTISE_LEVELS: { value: ExpertiseLevel; label: string }[] = [
  { value: 'beginner', label: 'Beginner' },
  { value: 'intermediate', label: 'Intermediate' },
  { value: 'advanced', label: 'Advanced' },
  { value: 'expert', label: 'Expert' },
]

export interface UserProfileSettingsProps {
  theme: 'light' | 'dark'
  idToken: string | null
  active: boolean
}

export function UserProfileSettings({
  theme,
  idToken,
  active,
}: UserProfileSettingsProps): React.ReactElement {
  const [loadedToken, setLoadedToken] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [name, setName] = useState('')
  const [profession, setProfession] = useState('')
  const [interests, setInterests] = useState<string[]>([])
  const [interestInput, setInterestInput] = useState('')
  const [expertise, setExpertise] = useState<UserProfileExpertise[]>([])
  const [statusMessage, setStatusMessage] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  const loading = active && Boolean(idToken) && loadedToken !== idToken

  useEffect(() => {
    if (!active || !idToken) return
    let cancelled = false
    void fetchProfileApi(idToken)
      .then((profile) => {
        if (cancelled) return
        setName(profile.name ?? '')
        setProfession(profile.profession ?? '')
        setInterests(Array.isArray(profile.interests) ? profile.interests : [])
        setExpertise(Array.isArray(profile.expertise) ? profile.expertise : [])
        setStatusMessage(null)
      })
      .catch((err) => {
        if (!cancelled) {
          setStatusMessage({
            kind: 'err',
            text: err instanceof Error ? err.message : 'Failed to load profile.',
          })
        }
      })
      .finally(() => {
        if (!cancelled) setLoadedToken(idToken)
      })
    return () => {
      cancelled = true
    }
  }, [active, idToken])

  const handleAddInterest = () => {
    const trimmed = interestInput.trim()
    if (!trimmed) return
    if (trimmed.length > MAX_INTEREST_CHARS) {
      setStatusMessage({
        kind: 'err',
        text: `Each interest must be at most ${MAX_INTEREST_CHARS} characters.`,
      })
      return
    }
    if (interests.length >= MAX_INTERESTS) {
      setStatusMessage({
        kind: 'err',
        text: `You can add at most ${MAX_INTERESTS} interests.`,
      })
      return
    }
    if (interests.some((i) => i.toLowerCase() === trimmed.toLowerCase())) {
      setInterestInput('')
      return
    }
    setInterests((prev) => [...prev, trimmed])
    setInterestInput('')
    setStatusMessage(null)
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!idToken) {
      setStatusMessage({ kind: 'err', text: 'Sign in to save your profile.' })
      return
    }
    const cleanName = name.trim()
    const cleanProf = profession.trim()
    if (cleanName.length > MAX_NAME_CHARS) {
      setStatusMessage({
        kind: 'err',
        text: `Name must be at most ${MAX_NAME_CHARS} characters.`,
      })
      return
    }
    if (cleanProf.length > MAX_PROFESSION_CHARS) {
      setStatusMessage({
        kind: 'err',
        text: `Profession must be at most ${MAX_PROFESSION_CHARS} characters.`,
      })
      return
    }

    // Include any pending typed interest automatically if valid
    const mergedInterests = [...interests]
    const pendingInterest = interestInput.trim()
    if (pendingInterest) {
      if (pendingInterest.length > MAX_INTEREST_CHARS) {
        setStatusMessage({
          kind: 'err',
          text: `Each interest must be at most ${MAX_INTEREST_CHARS} characters.`,
        })
        return
      }
      if (mergedInterests.length >= MAX_INTERESTS) {
        setStatusMessage({
          kind: 'err',
          text: `You can save at most ${MAX_INTERESTS} interests.`,
        })
        return
      }
      if (!mergedInterests.some((i) => i.toLowerCase() === pendingInterest.toLowerCase())) {
        mergedInterests.push(pendingInterest)
      }
    }

    const cleanedExpertise: UserProfileExpertise[] = []
    for (const row of expertise) {
      const area = row.area.trim()
      if (!area) continue
      if (area.length > MAX_EXPERTISE_AREA_CHARS) {
        setStatusMessage({
          kind: 'err',
          text: `Each expertise area must be at most ${MAX_EXPERTISE_AREA_CHARS} characters.`,
        })
        return
      }
      cleanedExpertise.push({ area, level: row.level })
    }

    if (cleanedExpertise.length > MAX_EXPERTISE_ROWS) {
      setStatusMessage({
        kind: 'err',
        text: `You can add at most ${MAX_EXPERTISE_ROWS} expertise areas.`,
      })
      return
    }

    setSaving(true)
    setStatusMessage(null)
    try {
      const saved = await updateProfileApi(idToken, {
        name: cleanName || null,
        profession: cleanProf || null,
        interests: mergedInterests,
        expertise: cleanedExpertise,
      })
      setName(saved.name ?? '')
      setProfession(saved.profession ?? '')
      setInterests(saved.interests ?? [])
      setInterestInput('')
      setExpertise(saved.expertise ?? [])
      setStatusMessage({ kind: 'ok', text: 'Profile saved.' })
    } catch (err) {
      setStatusMessage({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to save profile.',
      })
    } finally {
      setSaving(false)
    }
  }

  const handleClearProfile = async () => {
    if (!idToken) return
    setClearing(true)
    setStatusMessage(null)
    try {
      await clearProfileApi(idToken)
      setName('')
      setProfession('')
      setInterests([])
      setInterestInput('')
      setExpertise([])
      setStatusMessage({ kind: 'ok', text: 'Profile cleared.' })
    } catch (err) {
      setStatusMessage({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to clear profile.',
      })
    } finally {
      setClearing(false)
    }
  }

  if (loading) {
    return (
      <div className="flex flex-col gap-3 py-4">
        <GraphLoader variant="inline" label="Loading profile…" />
        <Skeleton className="h-12 w-full rounded-lg" />
        <Skeleton className="h-24 w-full rounded-lg" />
      </div>
    )
  }

  return (
    <form
      onSubmit={(e) => void handleSave(e)}
      data-testid="kc-profile-settings-form"
      className="flex flex-col gap-5"
    >
      {/* Consent Notice */}
      <div
        data-testid="kc-profile-consent-notice"
        className="flex items-start gap-2.5 rounded-xl border border-border bg-muted/25 px-3.5 py-3 text-xs leading-relaxed text-foreground/85"
      >
        <InfoIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        <span>
          Your profile is optional and used <strong className="font-semibold text-foreground">only to tailor explanation depth and terminology</strong>. It is never treated as factual evidence or shared publicly, and you can clear it anytime.
        </span>
      </div>

      <FieldGroup className="gap-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field className="gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <FieldLabel
                htmlFor="settings-profile-name"
                className="text-sm font-medium text-foreground"
              >
                Name
              </FieldLabel>
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                {name.length}/{MAX_NAME_CHARS}
              </span>
            </div>
            <Input
              id="settings-profile-name"
              data-testid="kc-profile-name-input"
              maxLength={MAX_NAME_CHARS}
              placeholder="e.g. Alex Rivera"
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                setStatusMessage(null)
              }}
              className="text-sm"
            />
          </Field>

          <Field className="gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <FieldLabel
                htmlFor="settings-profile-profession"
                className="text-sm font-medium text-foreground"
              >
                Profession / Role
              </FieldLabel>
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                {profession.length}/{MAX_PROFESSION_CHARS}
              </span>
            </div>
            <Input
              id="settings-profile-profession"
              data-testid="kc-profile-profession-input"
              maxLength={MAX_PROFESSION_CHARS}
              placeholder="e.g. Distributed systems engineer"
              value={profession}
              onChange={(e) => {
                setProfession(e.target.value)
                setStatusMessage(null)
              }}
              className="text-sm"
            />
          </Field>
        </div>

        {/* Interests (<= 20 items, <= 80 chars each) */}
        <Field className="gap-2">
          <div className="flex items-center justify-between gap-2">
            <FieldLabel
              htmlFor="settings-profile-interest-input"
              className="text-sm font-medium text-foreground"
            >
              Interests
            </FieldLabel>
            <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
              {interests.length}/{MAX_INTERESTS} · max {MAX_INTEREST_CHARS} chars each
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Input
              id="settings-profile-interest-input"
              data-testid="kc-profile-interest-input"
              maxLength={MAX_INTEREST_CHARS}
              disabled={interests.length >= MAX_INTERESTS}
              placeholder="Add an interest (press Enter or Add)..."
              value={interestInput}
              onChange={(e) => {
                setInterestInput(e.target.value)
                setStatusMessage(null)
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  handleAddInterest()
                }
              }}
              className="text-sm"
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="kc-profile-add-interest-btn"
              disabled={!interestInput.trim() || interests.length >= MAX_INTERESTS}
              onClick={handleAddInterest}
            >
              <PlusIcon data-icon="inline-start" aria-hidden="true" />
              Add
            </Button>
          </div>
          {interests.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1" data-testid="kc-profile-interests-list">
              {interests.map((item, idx) => (
                <Badge
                  key={`${item}-${idx}`}
                  variant="secondary"
                  className="flex items-center gap-1 py-1 pl-2.5 pr-1 text-xs"
                >
                  <span>{item}</span>
                  <button
                    type="button"
                    aria-label={`Remove interest ${item}`}
                    onClick={() => {
                      setInterests((prev) => prev.filter((_, i) => i !== idx))
                      setStatusMessage(null)
                    }}
                    className="inline-flex size-4 items-center justify-center rounded-full hover:bg-foreground/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <XIcon aria-hidden="true" className="size-3" />
                  </button>
                </Badge>
              ))}
            </div>
          )}
        </Field>

        {/* Expertise Rows (<= 20 rows, area <= 120 chars + level) */}
        <Field className="gap-2">
          <div className="flex items-center justify-between gap-2">
            <FieldLabel className="text-sm font-medium text-foreground">
              Expertise Areas
            </FieldLabel>
            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                {expertise.length}/{MAX_EXPERTISE_ROWS}
              </span>
              <Button
                type="button"
                variant="outline"
                size="xs"
                data-testid="kc-profile-add-expertise-btn"
                disabled={expertise.length >= MAX_EXPERTISE_ROWS}
                onClick={() => {
                  setExpertise((prev) => [
                    ...prev,
                    { area: '', level: 'intermediate' },
                  ])
                  setStatusMessage(null)
                }}
              >
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                Add area
              </Button>
            </div>
          </div>

          {expertise.length === 0 ? (
            <FieldDescription className="text-xs text-muted-foreground">
              Add topics with your self-rated level (beginner, intermediate, advanced, expert) so explanations skip basics you already know.
            </FieldDescription>
          ) : (
            <div className="flex flex-col gap-2" data-testid="kc-profile-expertise-list">
              {expertise.map((row, idx) => (
                <div
                  key={`exp-${idx}`}
                  className="flex flex-wrap items-center gap-2 sm:flex-nowrap"
                >
                  <Input
                    aria-label={`Expertise area ${idx + 1}`}
                    data-testid={`kc-profile-expertise-area-${idx}`}
                    maxLength={MAX_EXPERTISE_AREA_CHARS}
                    placeholder="e.g. PostgreSQL query tuning"
                    value={row.area}
                    onChange={(e) => {
                      const val = e.target.value
                      setExpertise((prev) =>
                        prev.map((item, i) =>
                          i === idx ? { ...item, area: val } : item,
                        ),
                      )
                      setStatusMessage(null)
                    }}
                    className="min-w-0 flex-1 text-sm"
                  />
                  <Select
                    value={row.level}
                    onValueChange={(val) => {
                      setExpertise((prev) =>
                        prev.map((item, i) =>
                          i === idx
                            ? { ...item, level: val as ExpertiseLevel }
                            : item,
                        ),
                      )
                      setStatusMessage(null)
                    }}
                  >
                    <SelectTrigger
                      aria-label={`Expertise level ${idx + 1}`}
                      data-testid={`kc-profile-expertise-level-${idx}`}
                      className="w-36 shrink-0 text-xs"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent data-workspace-theme={theme}>
                      {EXPERTISE_LEVELS.map((opt) => (
                        <SelectItem key={opt.value} value={opt.value} className="text-xs">
                          {opt.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Remove expertise row ${idx + 1}`}
                    onClick={() => {
                      setExpertise((prev) => prev.filter((_, i) => i !== idx))
                      setStatusMessage(null)
                    }}
                    className="shrink-0 text-muted-foreground hover:text-destructive"
                  >
                    <Trash2Icon aria-hidden="true" className="size-4" />
                  </Button>
                </div>
              ))}
            </div>
          )}
        </Field>
      </FieldGroup>

      {statusMessage && (
        <p
          role="status"
          data-testid="kc-profile-status-msg"
          className={cn(
            'text-sm font-medium',
            statusMessage.kind === 'ok' ? 'text-primary' : 'text-destructive',
          )}
        >
          {statusMessage.text}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-4">
        <Button
          type="button"
          variant="outline"
          size="sm"
          data-testid="kc-profile-clear-btn"
          disabled={clearing || saving}
          onClick={() => void handleClearProfile()}
          className="text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
        >
          {clearing ? 'Clearing...' : 'Clear profile'}
        </Button>
        <Button
          type="submit"
          size="sm"
          data-testid="kc-profile-save-btn"
          disabled={saving || clearing}
          className="text-sm font-medium"
        >
          {saving ? 'Saving...' : 'Save profile'}
        </Button>
      </div>
    </form>
  )
}
