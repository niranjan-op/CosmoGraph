import React, { useEffect, useState } from 'react'
import { MoonIcon, SunIcon, Trash2Icon } from 'lucide-react'
import { ModelTiersSettings } from '../settings/ModelTiersSettings'
import { UserProfileSettings } from '../settings/UserProfileSettings'
import { PasswordInput } from '../shared/PasswordInput'
import { Button } from '../ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '../ui/field'
import { Input } from '../ui/input'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../ui/tabs'
import { ToggleGroup, ToggleGroupItem } from '../ui/toggle-group'
import { deleteProjectApi } from '@/lib/api'
import {
  API_KEY_TTL_DAYS,
  getLlmByokKey,
  getSerpApiKey,
  setLlmByokKey,
  setSerpApiKey,
  type ExecutionMode,
} from '@/lib/workspaceStore'

export interface CanvasSettingsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  initialTab?: 'general' | 'profile' | 'models' | 'keys'
  theme: 'light' | 'dark'
  onSetTheme: (next: 'light' | 'dark', event: React.MouseEvent<HTMLElement>) => void
  projectId: string | null
  projectName: string
  idToken: string | null
  executionMode: ExecutionMode
  onExecutionModeChange: (mode: ExecutionMode) => void
  onRenameProject: (nextName: string) => Promise<void>
  onDeletedProject: () => void
}

export function CanvasSettingsDialog({
  open,
  onOpenChange,
  initialTab = 'general',
  theme,
  onSetTheme,
  projectId,
  projectName,
  idToken,
  executionMode,
  onExecutionModeChange,
  onRenameProject,
  onDeletedProject,
}: CanvasSettingsDialogProps): React.ReactElement {
  const [tab, setTab] = useState<'general' | 'profile' | 'models' | 'keys'>(initialTab)
  const [nameDraft, setNameDraft] = useState(projectName)
  const [savingName, setSavingName] = useState(false)
  const [generalNote, setGeneralNote] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const [byokDraft, setByokDraft] = useState(() => getLlmByokKey() || '')
  const [serpDraft, setSerpDraft] = useState(() => getSerpApiKey() || '')
  const [keysNote, setKeysNote] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      setTab(initialTab)
      setNameDraft(projectName)
      setByokDraft(getLlmByokKey() || '')
      setSerpDraft(getSerpApiKey() || '')
      setGeneralNote(null)
      setKeysNote(null)
      setConfirmDelete(false)
    }
  }, [initialTab, open, projectName])

  const handleDialogOpenChange = (nextOpen: boolean): void => {
    if (!nextOpen) {
      setTab('general')
    }
    onOpenChange(nextOpen)
  }

  const handleSaveGeneral = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    const clean = nameDraft.trim()
    if (!clean || !projectId) return
    setSavingName(true)
    setGeneralNote(null)
    try {
      if (clean !== projectName) {
        await onRenameProject(clean)
      }
      setGeneralNote('Workspace settings saved.')
    } finally {
      setSavingName(false)
    }
  }

  const handleSaveKeys = (e: React.FormEvent): void => {
    e.preventDefault()
    const cleanByok = byokDraft.trim()
    const cleanSerp = serpDraft.trim()
    setLlmByokKey(cleanByok || null)
    setSerpApiKey(cleanSerp || null)
    if (cleanByok && executionMode === 'managed') {
      setKeysNote(`Keys saved in this browser for ${API_KEY_TTL_DAYS} days. Switch execution mode to BYOK in General to route turns through your LLM key.`)
    } else if (cleanByok || cleanSerp) {
      setKeysNote(`Keys saved locally in this browser for ${API_KEY_TTL_DAYS} days (never stored on our servers).`)
    } else {
      setKeysNote('Saved API keys cleared from this browser.')
    }
  }

  const handleDeleteWorkspace = async (): Promise<void> => {
    if (!projectId || !idToken) return
    setDeleting(true)
    try {
      await deleteProjectApi(idToken, projectId)
      onOpenChange(false)
      onDeletedProject()
    } finally {
      setDeleting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleDialogOpenChange}>
      <DialogContent
        data-workspace-theme={theme}
        className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-2xl"
      >
        <DialogHeader className="gap-1.5">
          <DialogTitle className="text-xl font-semibold tracking-tight text-foreground">
            Workspace Settings
          </DialogTitle>
          <DialogDescription className="text-sm leading-relaxed text-foreground/80">
            Manage workspace details, profile, model tiers, appearance, and session API keys.
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(val) => setTab(val as 'general' | 'profile' | 'models' | 'keys')}
          className="w-full"
        >
          <TabsList className="grid h-auto w-full grid-cols-4 gap-1 bg-muted/60 p-1">
            <TabsTrigger value="general" className="text-xs sm:text-sm">
              General
            </TabsTrigger>
            <TabsTrigger value="profile" className="text-xs sm:text-sm">
              Profile
            </TabsTrigger>
            <TabsTrigger value="models" className="text-xs sm:text-sm">
              Model Tiers
            </TabsTrigger>
            <TabsTrigger value="keys" className="text-xs sm:text-sm">
              API Keys
            </TabsTrigger>
          </TabsList>

          <TabsContent value="general" className="mt-4 flex flex-col gap-5">
            {projectId && (
              <form onSubmit={(e) => void handleSaveGeneral(e)} className="flex flex-col gap-4">
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="kc-canvas-settings-name">Workspace Name</FieldLabel>
                    <Input
                      id="kc-canvas-settings-name"
                      value={nameDraft}
                      onChange={(e) => setNameDraft(e.target.value)}
                      maxLength={120}
                      required
                    />
                  </Field>
                </FieldGroup>

                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-muted-foreground">{generalNote || ''}</span>
                  <Button type="submit" size="sm" disabled={savingName || !nameDraft.trim()}>
                    {savingName ? 'Saving…' : 'Save Changes'}
                  </Button>
                </div>
              </form>
            )}

            <div className="flex flex-col gap-2 border-t border-border/70 pt-4">
              <span className="text-sm font-medium text-foreground">Appearance</span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant={theme === 'light' ? 'default' : 'outline'}
                  onClick={(e) => onSetTheme('light', e)}
                >
                  <SunIcon data-icon="inline-start" />
                  Light
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant={theme === 'dark' ? 'default' : 'outline'}
                  onClick={(e) => onSetTheme('dark', e)}
                >
                  <MoonIcon data-icon="inline-start" />
                  Dark
                </Button>
              </div>
            </div>

            <div className="flex flex-col gap-2 border-t border-border/70 pt-4">
              <span className="text-sm font-medium text-foreground">Execution Mode</span>
              <ToggleGroup
                type="single"
                variant="outline"
                size="sm"
                spacing={0}
                value={executionMode}
                onValueChange={(val) => {
                  if (val === 'managed' || val === 'byok') {
                    onExecutionModeChange(val)
                  }
                }}
              >
                <ToggleGroupItem value="managed">Managed (Free Tier)</ToggleGroupItem>
                <ToggleGroupItem value="byok">BYOK (Your API Key)</ToggleGroupItem>
              </ToggleGroup>
              <p className="text-xs text-muted-foreground">
                BYOK uses the LLM key configured in the API Keys tab for this browser session.
              </p>
            </div>

            {projectId && idToken && (
              <div className="flex flex-col gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-medium text-destructive">Delete Workspace</p>
                    <p className="text-xs text-muted-foreground">
                      Permanently deletes this workspace, its boards, conversations, and graph nodes.
                    </p>
                  </div>
                  {!confirmDelete ? (
                    <Button
                      type="button"
                      variant="destructive"
                      size="sm"
                      onClick={() => setConfirmDelete(true)}
                    >
                      <Trash2Icon data-icon="inline-start" />
                      Delete
                    </Button>
                  ) : (
                    <div className="flex items-center gap-1.5">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setConfirmDelete(false)}
                      >
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        variant="destructive"
                        size="sm"
                        disabled={deleting}
                        onClick={() => void handleDeleteWorkspace()}
                      >
                        {deleting ? 'Deleting…' : 'Confirm Delete'}
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </TabsContent>

          <TabsContent value="profile" className="mt-4">
            <UserProfileSettings
              theme={theme}
              idToken={idToken}
              active={open && tab === 'profile'}
            />
          </TabsContent>

          <TabsContent value="models" className="mt-4">
            <ModelTiersSettings
              theme={theme}
              idToken={idToken}
              active={open && tab === 'models'}
            />
          </TabsContent>

          <TabsContent value="keys" className="mt-4">
            <form onSubmit={handleSaveKeys} className="flex flex-col gap-4">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="kc-canvas-byok-key">LLM API Key (OpenRouter / Gemini BYOK)</FieldLabel>
                  <PasswordInput
                    id="kc-canvas-byok-key"
                    value={byokDraft}
                    onChange={(e) => setByokDraft(e.target.value)}
                    placeholder="sk-or-... or AIza..."
                    autoComplete="off"
                  />
                  <FieldDescription>
                    Saved locally in this browser for {API_KEY_TTL_DAYS} days; never persisted in our server database.
                  </FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="kc-canvas-serp-key">SerpApi Key (Live Web Research)</FieldLabel>
                  <PasswordInput
                    id="kc-canvas-serp-key"
                    value={serpDraft}
                    onChange={(e) => setSerpDraft(e.target.value)}
                    placeholder="Paste your SerpApi key..."
                    autoComplete="off"
                  />
                  <FieldDescription>
                    Powers real-world app &amp; best-practice research in Discovery Canvas and Workspace chat. Saved in browser localStorage for {API_KEY_TTL_DAYS} days.
                  </FieldDescription>
                </Field>
              </FieldGroup>
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-muted-foreground">{keysNote || ''}</span>
                <div className="flex items-center gap-2">
                  {(byokDraft.trim() || serpDraft.trim()) && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setByokDraft('')
                        setSerpDraft('')
                        setLlmByokKey(null)
                        setSerpApiKey(null)
                        setKeysNote('Saved API keys cleared from this browser.')
                      }}
                    >
                      Clear Keys
                    </Button>
                  )}
                  <Button type="submit" size="sm">
                    Save Keys
                  </Button>
                </div>
              </div>
            </form>
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
