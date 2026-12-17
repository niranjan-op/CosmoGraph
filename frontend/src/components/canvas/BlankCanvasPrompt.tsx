import React, { useRef } from 'react'
import { ArrowUpIcon, FileTextIcon, PaperclipIcon, XIcon } from 'lucide-react'
import type { StagedAttachment } from '../chat/ChatComposer'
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

export interface BlankCanvasPromptProps {
  promptInput: string
  onPromptInputChange: (val: string) => void
  stagedAttachments: StagedAttachment[]
  onUploadFiles: (files: FileList | null) => void
  onRemoveAttachment: (id: string) => void
  extractingAttachment?: boolean
  submitting: boolean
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
  onSubmit,
  onDismissToCanvas,
}: BlankCanvasPromptProps): React.ReactElement {
  const fileInputRef = useRef<HTMLInputElement | null>(null)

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
              placeholder="e.g. A marketplace where pet owners book trusted local walkers with live walk updates..."
              rows={3}
              disabled={submitting}
              autoFocus
              data-testid="kc-blank-canvas-input"
            />
            <InputGroupAddon align="block-end" className="justify-between">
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
                <span>Attach sketch or brief</span>
              </InputGroupButton>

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
