import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowUpIcon,
  CheckCircle2Icon,
  FileTextIcon,
  GlobeIcon,
  KeyRoundIcon,
  PaperclipIcon,
  XIcon,
} from 'lucide-react'
import type { StagedAttachment } from '../chat/ChatComposer'
import { PasswordInput } from '../shared/PasswordInput'
import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '../ui/attachment'
import { Button } from '../ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '../ui/card'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from '../ui/input-group'
import { Spinner } from '../ui/spinner'
import { extractClipboardFiles } from '@/lib/clipboard'
import { API_KEY_TTL_DAYS } from '@/lib/workspaceStore'

export interface BlankCanvasPromptProps {
  promptInput: string
  onPromptInputChange: (val: string) => void
  stagedAttachments: StagedAttachment[]
  onUploadFiles: (files: FileList | File[] | null) => void
  onRemoveAttachment: (id: string) => void
  extractingAttachment?: boolean
  submitting: boolean
  webSearchEnabled: boolean
  onToggleWebSearch: () => void
  hasSerpApiKey: boolean
  onSaveSerpApiKey: (key: string) => void
  onOpenKeysSettings: () => void
  onSubmit: () => void
  onDismissToCanvas?: () => void
}

const STARTER_IDEAS = [
  'On-demand local tutoring marketplace with live booking and session notes',
  'Client portal & milestone invoicing tool for freelance design studios',
  'Team habit & reading tracker with weekly accountability streaks',
]

export function BlankCanvasPrompt({
  promptInput,
  onPromptInputChange,
  stagedAttachments,
  onUploadFiles,
  onRemoveAttachment,
  extractingAttachment = false,
  submitting,
  webSearchEnabled,
  onToggleWebSearch,
  hasSerpApiKey,
  onSaveSerpApiKey,
  onOpenKeysSettings,
  onSubmit,
  onDismissToCanvas,
}: BlankCanvasPromptProps): React.ReactElement {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [inlineSerpKey, setInlineSerpKey] = useState('')

  const handleSaveInlineKey = (): void => {
    const clean = inlineSerpKey.trim()
    if (!clean) return
    onSaveSerpApiKey(clean)
    setInlineSerpKey('')
  }

  // Capture Ctrl+V image/file pastes while the opening prompt is active so Excalidraw behind it
  // never steals pasted screenshots or blocks pasting into the prompt.
  useEffect(() => {
    const handleWindowPaste = (e: ClipboardEvent): void => {
      if (submitting || extractingAttachment) return
      const pastedFiles = extractClipboardFiles(e.clipboardData)
      if (pastedFiles.length === 0) return
      e.preventDefault()
      e.stopImmediatePropagation()
      onUploadFiles(pastedFiles)
    }
    window.addEventListener('paste', handleWindowPaste, true)
    return () => {
      window.removeEventListener('paste', handleWindowPaste, true)
    }
  }, [extractingAttachment, onUploadFiles, submitting])

  const handleTextareaPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>): void => {
    e.stopPropagation()
    const pastedFiles = extractClipboardFiles(e.clipboardData)
    if (pastedFiles.length > 0) {
      e.preventDefault()
      onUploadFiles(pastedFiles)
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!submitting && (promptInput.trim() || stagedAttachments.length > 0)) {
        onSubmit()
      }
    }
  }

  return (
    <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center p-4">
      <Card
        data-testid="kc-blank-canvas-prompt"
        onPaste={(e) => e.stopPropagation()}
        className="pointer-events-auto w-full max-w-xl bg-card/95 shadow-lg backdrop-blur-md"
      >
        <CardHeader>
          <CardTitle className="text-xl font-semibold tracking-tight sm:text-2xl">
            What do you want to build?
          </CardTitle>
          <CardDescription className="leading-relaxed">
            Share a rough idea — even a single sentence. We will clarify features together,
            sketch flows side by side on the canvas, explore architecture &amp; UI inspiration,
            and generate your Project State Vault.
          </CardDescription>
          {onDismissToCanvas && (
            <CardAction>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onDismissToCanvas}
              >
                Draw first
              </Button>
            </CardAction>
          )}
        </CardHeader>

        <CardContent className="flex flex-col gap-3">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            tabIndex={-1}
            aria-hidden="true"
            className="sr-only"
            onChange={(e) => {
              onUploadFiles(e.target.files)
              e.target.value = ''
            }}
          />

          {stagedAttachments.length > 0 && (
            <AttachmentGroup>
              {stagedAttachments.map((att) => (
                <Attachment
                  key={att.id}
                  size="xs"
                  state={extractingAttachment ? 'processing' : 'done'}
                >
                  <AttachmentMedia variant={att.image_data_url ? 'image' : 'icon'}>
                    {att.image_data_url ? (
                      <img src={att.image_data_url} alt={att.name} />
                    ) : (
                      <FileTextIcon />
                    )}
                  </AttachmentMedia>
                  <AttachmentContent>
                    <AttachmentTitle className="max-w-40 truncate">{att.name}</AttachmentTitle>
                  </AttachmentContent>
                  <AttachmentActions>
                    <AttachmentAction
                      aria-label={`Remove ${att.name}`}
                      onClick={() => onRemoveAttachment(att.id)}
                    >
                      <XIcon />
                    </AttachmentAction>
                  </AttachmentActions>
                </Attachment>
              ))}
            </AttachmentGroup>
          )}

          <InputGroup className="bg-background">
            <InputGroupTextarea
              value={promptInput}
              onChange={(e) => onPromptInputChange(e.target.value)}
              onKeyDown={handleKeyDown}
              onPaste={handleTextareaPaste}
              placeholder="e.g. A marketplace where pet owners book trusted local walkers — paste screenshots (Ctrl+V) or attach a brief..."
              rows={3}
              disabled={submitting}
              autoFocus
              data-testid="kc-blank-canvas-input"
            />
            <InputGroupAddon align="block-end" className="justify-between">
              <div className="flex items-center gap-1">
                <InputGroupButton
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={submitting || extractingAttachment}
                >
                  {extractingAttachment ? (
                    <Spinner data-icon="inline-start" />
                  ) : (
                    <PaperclipIcon data-icon="inline-start" />
                  )}
                  <span>Attach</span>
                </InputGroupButton>
                <InputGroupButton
                  type="button"
                  variant={webSearchEnabled ? 'secondary' : 'ghost'}
                  size="sm"
                  onClick={onToggleWebSearch}
                  disabled={submitting}
                  aria-pressed={webSearchEnabled}
                  data-testid="kc-blank-canvas-web-toggle"
                >
                  <GlobeIcon data-icon="inline-start" />
                  <span>{webSearchEnabled ? 'Web Research On' : 'Web Research Off'}</span>
                </InputGroupButton>
              </div>

              <Button
                type="button"
                size="sm"
                disabled={submitting || (!promptInput.trim() && stagedAttachments.length === 0)}
                onClick={onSubmit}
                data-testid="kc-blank-canvas-submit"
              >
                {submitting ? (
                  <>
                    <Spinner data-icon="inline-start" />
                    <span>Starting…</span>
                  </>
                ) : (
                  <>
                    <span>Start Discovery</span>
                    <ArrowUpIcon data-icon="inline-end" />
                  </>
                )}
              </Button>
            </InputGroupAddon>
          </InputGroup>

          {webSearchEnabled && !hasSerpApiKey ? (
            <div
              data-testid="kc-blank-canvas-serp-setup"
              className="flex flex-col gap-2 rounded-xl border border-amber-500/35 bg-amber-500/8 px-3 py-2.5"
            >
              <div className="flex items-start gap-2 text-xs text-foreground">
                <KeyRoundIcon className="mt-0.5 size-3.5 shrink-0 text-amber-500" aria-hidden="true" />
                <div className="min-w-0 flex-1 leading-relaxed">
                  <span className="font-medium">Add your SerpApi key before starting</span> so the agent can research live reference apps &amp; best practices. Saved locally in this browser for {API_KEY_TTL_DAYS} days.
                </div>
              </div>
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1">
                  <PasswordInput
                    id="kc-blank-serp-key"
                    value={inlineSerpKey}
                    onChange={(e) => setInlineSerpKey(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        handleSaveInlineKey()
                      }
                    }}
                    placeholder="Paste SerpApi key..."
                    autoComplete="off"
                    showLabel="Show SerpApi key"
                    hideLabel="Hide SerpApi key"
                  />
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={!inlineSerpKey.trim()}
                  onClick={handleSaveInlineKey}
                  data-testid="kc-blank-serp-save-btn"
                >
                  Save Key
                </Button>
              </div>
            </div>
          ) : webSearchEnabled && hasSerpApiKey ? (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-muted/30 px-3 py-1.5 text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <CheckCircle2Icon className="size-3.5 text-emerald-500" aria-hidden="true" />
                <span>SerpApi key saved locally — live web research ready</span>
              </span>
              <Button
                type="button"
                variant="link"
                size="xs"
                onClick={onOpenKeysSettings}
                className="h-auto px-0 py-0 text-xs"
              >
                Manage key
              </Button>
            </div>
          ) : null}

          <div className="flex flex-wrap gap-1.5">
            {STARTER_IDEAS.map((idea) => (
              <Button
                key={idea}
                type="button"
                variant="outline"
                size="xs"
                disabled={submitting}
                onClick={() => onPromptInputChange(idea)}
                className="h-auto py-1.5 text-left font-normal whitespace-normal text-muted-foreground hover:text-foreground"
              >
                {idea}
              </Button>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
