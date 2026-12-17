import React, { useCallback, useEffect, useId, useState } from 'react'
import {
  CheckCircle2Icon,
  CheckIcon,
  ChevronsRightIcon,
  MessageSquareTextIcon,
  PencilLineIcon,
  XIcon,
} from 'lucide-react'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../ui/card'
import { Input } from '../ui/input'
import { Textarea } from '../ui/textarea'
import { cn } from '@/lib/utils'
import type { DiscoveryQuestion } from './types'

export interface ParsedAnsweredQuestion {
  question: string
  answers: string[]
}

export interface ParsedHumanCanvasMessage {
  quotedLabels: string[]
  answeredQuestions: ParsedAnsweredQuestion[]
  userNote: string
  plainBody: string
}

const QA_LINE_RE = /^-\s*\*\*(.+?)\*\*\s*(?:→|->)\s*(.+)$/
const NOTE_LINE_RE = /^(?:-\s*)?\*\*(?:My notes|Additional thoughts|My suggestions?):\*\*\s*(.+)$/i
const QUOTED_LINE_RE = /^\[Quoted from diagram:\s*(.+?)\]$/i

export function parseAnsweredQuestionsMessage(content: string): ParsedHumanCanvasMessage {
  const lines = (content || '').split(/\r?\n/)
  const quotedLabels: string[] = []
  const answeredQuestions: ParsedAnsweredQuestion[] = []
  const noteParts: string[] = []
  const plainParts: string[] = []

  for (const rawLine of lines) {
    const trimmed = rawLine.trim()
    if (!trimmed) continue
    const quoteMatch = QUOTED_LINE_RE.exec(trimmed)
    if (quoteMatch) {
      for (const lbl of quoteMatch[1].split('·').map((s) => s.trim()).filter(Boolean)) {
        if (!quotedLabels.includes(lbl)) quotedLabels.push(lbl)
      }
      continue
    }
    const qaMatch = QA_LINE_RE.exec(trimmed)
    if (qaMatch) {
      const answers = qaMatch[2]
        .split(';')
        .map((s) => s.trim())
        .filter(Boolean)
      answeredQuestions.push({
        question: qaMatch[1].trim(),
        answers: answers.length > 0 ? answers : [qaMatch[2].trim()],
      })
      continue
    }
    const noteMatch = NOTE_LINE_RE.exec(trimmed)
    if (noteMatch) {
      noteParts.push(noteMatch[1].trim())
      continue
    }
    plainParts.push(rawLine)
  }

  return {
    quotedLabels,
    answeredQuestions,
    userNote: noteParts.join('\n').trim(),
    plainBody: plainParts.join('\n').trim(),
  }
}

export function AnsweredQuestionsCard({
  items,
  note,
  extraText,
}: {
  items: ParsedAnsweredQuestion[]
  note?: string
  extraText?: string
}): React.ReactElement {
  return (
    <Card
      size="sm"
      data-testid="kc-answered-questions-card"
      className="w-full max-w-[34rem] border-border/80 bg-muted/45 text-left shadow-none"
    >
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-1.5 text-xs font-semibold text-foreground/90">
          <CheckCircle2Icon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
          <span>Your choices</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2.5 pt-0">
        {items.map((item, idx) => (
          <div
            key={`${item.question}-${idx}`}
            className="flex flex-col gap-1.5 border-t border-border/50 pt-2 first:border-t-0 first:pt-0"
          >
            <p className="text-xs font-medium leading-snug text-muted-foreground">
              {item.question}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {item.answers.map((ans, aIdx) => (
                <Badge
                  key={`${ans}-${aIdx}`}
                  variant="secondary"
                  className="h-auto whitespace-normal rounded-md border border-border/70 bg-background/85 px-2 py-0.5 text-xs font-medium text-foreground"
                >
                  {ans}
                </Badge>
              ))}
            </div>
          </div>
        ))}
        {(note || extraText) && (
          <div className="flex items-start gap-2 rounded-lg border border-border/70 bg-background/70 px-2.5 py-2 text-xs text-foreground">
            <MessageSquareTextIcon
              className="mt-0.5 size-3.5 shrink-0 text-primary"
              aria-hidden="true"
            />
            <p className="whitespace-pre-wrap leading-relaxed">
              {[note, extraText].filter(Boolean).join('\n')}
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export interface QuestionAnswerDraft {
  selectedOptionIds: string[]
  otherText: string
}

export interface QuestionDeckCardProps {
  questions: DiscoveryQuestion[]
  disabled?: boolean
  onSubmitAnswers: (formattedAnswer: string) => void
  onSkipAll: () => void
  onDismiss: () => void
}

function expandOptionNumberReferences(
  rawText: string,
  options: DiscoveryQuestion['options'],
): string {
  const trimmed = rawText.trim()
  if (!trimmed || options.length === 0) return trimmed

  // Handle "all" / "all 4" / "all of them"
  if (/^all(\s+\d+|\s+of\s+(them|the\s+above))?$/i.test(trimmed)) {
    return options.map((o) => o.label).join('; ')
  }

  // Handle pure option-number selections like "2 and 3", "1, 2", "both 2 & 3", "options 1 and 4"
  if (/^(both\s+|options?\s+)?(\d+)(\s*(,|&|\+|and)\s*\d+)*$/i.test(trimmed)) {
    const nums = Array.from(trimmed.matchAll(/\d+/g))
      .map((m) => Number(m[0]))
      .filter((n) => Number.isInteger(n) && n >= 1 && n <= options.length)
    const unique = Array.from(new Set(nums))
    if (unique.length > 0) {
      return unique.map((n) => options[n - 1].label).join('; ')
    }
  }
  return trimmed
}

function formatQuestionDeckAnswers(
  questions: DiscoveryQuestion[],
  drafts: Record<string, QuestionAnswerDraft>,
  userSuggestion: string,
): string {
  const lines: string[] = []
  for (const q of questions) {
    const draft = drafts[q.id]
    const labels: string[] = []
    if (draft?.selectedOptionIds?.length) {
      for (const optId of draft.selectedOptionIds) {
        const opt = q.options.find((o) => o.id === optId)
        if (opt) labels.push(opt.label)
      }
    }
    const custom = expandOptionNumberReferences(draft?.otherText || '', q.options)
    if (custom && !labels.includes(custom)) {
      labels.push(custom)
    }
    if (labels.length > 0) {
      lines.push(`- **${q.prompt}** → ${labels.join('; ')}`)
    }
  }
  const cleanNote = userSuggestion.trim()
  if (cleanNote) {
    if (lines.length > 0) {
      lines.push(`- **My suggestions:** ${cleanNote}`)
    } else {
      return cleanNote
    }
  }
  return lines.length > 0
    ? lines.join('\n')
    : 'Go ahead with your recommended defaults for these questions.'
}

export function QuestionDeckCard({
  questions,
  disabled = false,
  onSubmitAnswers,
  onSkipAll,
  onDismiss,
}: QuestionDeckCardProps): React.ReactElement | null {
  const [stepIndex, setStepIndex] = useState(0)
  const [drafts, setDrafts] = useState<Record<string, QuestionAnswerDraft>>({})
  const [userSuggestion, setUserSuggestion] = useState('')
  const formHeadingId = useId()
  const otherInputId = useId()
  const suggestionInputId = useId()

  const safeIndex = Math.min(stepIndex, Math.max(0, questions.length - 1))
  const current = questions[safeIndex]

  const currentDraft: QuestionAnswerDraft = current
    ? drafts[current.id] ?? { selectedOptionIds: [], otherText: '' }
    : { selectedOptionIds: [], otherText: '' }

  const toggleOption = useCallback(
    (optionId: string) => {
      if (!current || disabled) return
      setDrafts((prev) => {
        const existing = prev[current.id] ?? { selectedOptionIds: [], otherText: '' }
        const already = existing.selectedOptionIds.includes(optionId)
        let nextIds: string[]
        if (current.multi_select) {
          nextIds = already
            ? existing.selectedOptionIds.filter((id) => id !== optionId)
            : [...existing.selectedOptionIds, optionId]
        } else {
          nextIds = already ? [] : [optionId]
        }
        return {
          ...prev,
          [current.id]: {
            selectedOptionIds: nextIds,
            // For exclusive single-select, choosing a numbered option clears custom "Other" text
            otherText: !current.multi_select && nextIds.length > 0 ? '' : existing.otherText,
          },
        }
      })
    },
    [current, disabled],
  )

  const updateOtherText = useCallback(
    (value: string) => {
      if (!current || disabled) return
      setDrafts((prev) => {
        const existing = prev[current.id] ?? { selectedOptionIds: [], otherText: '' }
        return {
          ...prev,
          [current.id]: {
            selectedOptionIds:
              !current.multi_select && value.trim().length > 0 ? [] : existing.selectedOptionIds,
            otherText: value,
          },
        }
      })
    },
    [current, disabled],
  )

  // Number key shortcuts (1-9) when focus is not inside a text control
  useEffect(() => {
    if (!current || disabled) return
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement | null)?.isContentEditable) {
        return
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const num = Number(e.key)
      if (Number.isInteger(num) && num >= 1 && num <= current.options.length) {
        e.preventDefault()
        toggleOption(current.options[num - 1].id)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [current, disabled, toggleOption])

  if (!current) return null

  const isLastStep = safeIndex >= questions.length - 1
  const hasCurrentSelection =
    currentDraft.selectedOptionIds.length > 0 || currentDraft.otherText.trim().length > 0
  const hasAnySelectionAcrossDeck =
    userSuggestion.trim().length > 0 ||
    questions.some((q) => {
      const d = drafts[q.id]
      return Boolean(d && (d.selectedOptionIds.length > 0 || d.otherText.trim().length > 0))
    })

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (disabled) return
    if (!isLastStep) {
      setStepIndex((i) => Math.min(questions.length - 1, i + 1))
      return
    }
    onSubmitAnswers(formatQuestionDeckAnswers(questions, drafts, userSuggestion))
  }

  return (
    <Card
      size="sm"
      data-testid="kc-question-deck-card"
      className="kc-fade-in-smooth border-border/90 bg-popover/95 shadow-elevated"
    >
      <form
        aria-labelledby={formHeadingId}
        onSubmit={handleFormSubmit}
        className="flex flex-col"
      >
        <CardHeader className="flex flex-row items-start justify-between gap-2 pb-2">
          <div className="flex min-w-0 flex-col gap-0.5">
            <CardTitle
              id={formHeadingId}
              className="text-[15px] font-semibold leading-snug tracking-tight text-foreground"
            >
              {current.prompt}
            </CardTitle>
            <CardDescription className="text-xs text-muted-foreground">
              {current.multi_select ? 'Select all that apply' : 'Choose one'}
            </CardDescription>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            disabled={disabled}
            onClick={onDismiss}
            aria-label="Close questions and type freely"
            title="Switch to freeform chat"
            className="shrink-0 text-muted-foreground hover:text-foreground"
          >
            <XIcon />
          </Button>
        </CardHeader>

        <CardContent className="flex flex-col gap-2 pt-1 pb-3">
          <fieldset className="flex flex-col gap-1.5 border-0 p-0">
            <legend className="sr-only">{current.prompt}</legend>

            {current.options.map((opt, idx) => {
              const selected = currentDraft.selectedOptionIds.includes(opt.id)
              return (
                <button
                  key={opt.id}
                  type="button"
                  role={current.multi_select ? 'checkbox' : 'radio'}
                  aria-checked={selected}
                  disabled={disabled}
                  onClick={() => toggleOption(opt.id)}
                  data-testid={`kc-question-opt-${idx + 1}`}
                  className={cn(
                    'group flex w-full items-center gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    selected
                      ? 'border-primary/60 bg-primary/10 text-foreground'
                      : opt.recommended
                        ? 'border-cyan-500/35 bg-cyan-500/[0.04] text-foreground hover:border-cyan-500/55 hover:bg-cyan-500/[0.08]'
                        : 'border-border/60 bg-card/60 text-foreground/90 hover:border-border hover:bg-muted/70',
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      'flex size-6 shrink-0 items-center justify-center rounded-md border text-xs font-medium tabular-nums transition-colors',
                      selected
                        ? 'border-primary bg-primary text-primary-foreground'
                        : opt.recommended
                          ? 'border-cyan-500/40 bg-cyan-500/12 text-cyan-700 dark:text-cyan-300'
                          : 'border-border bg-muted/80 text-muted-foreground group-hover:text-foreground',
                    )}
                  >
                    {idx + 1}
                  </span>
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-medium leading-snug">{opt.label}</span>
                      {opt.recommended && (
                        <Badge
                          variant="secondary"
                          data-testid={`kc-question-opt-recommended-${idx + 1}`}
                          className="border-cyan-500/35 bg-cyan-500/12 px-1.5 py-0 text-[10px] font-medium text-cyan-700 dark:text-cyan-300"
                        >
                          Recommended
                        </Badge>
                      )}
                    </div>
                    {opt.description && (
                      <span className="text-xs text-muted-foreground">{opt.description}</span>
                    )}
                  </div>
                  {selected && (
                    <CheckIcon
                      className="size-4 shrink-0 text-primary"
                      aria-hidden="true"
                    />
                  )}
                </button>
              )
            })}

            {/* Always include an editable "Other" blank text field */}
            <div
              className={cn(
                'flex items-center gap-2.5 rounded-lg border px-2.5 py-1.5 transition-colors focus-within:border-primary/60 focus-within:bg-primary/5',
                currentDraft.otherText.trim().length > 0
                  ? 'border-primary/60 bg-primary/10'
                  : 'border-border/60 bg-card/60 hover:border-border',
              )}
            >
              <label
                htmlFor={otherInputId}
                className={cn(
                  'flex size-6 shrink-0 cursor-text items-center justify-center rounded-md border transition-colors',
                  currentDraft.otherText.trim().length > 0
                    ? 'border-primary bg-primary text-primary-foreground'
                    : 'border-border bg-muted/80 text-muted-foreground',
                )}
              >
                <PencilLineIcon className="size-3.5" aria-hidden="true" />
                <span className="sr-only">Other custom answer</span>
              </label>
              <Input
                id={otherInputId}
                name={`question_other_${current.id}`}
                type="text"
                value={currentDraft.otherText}
                disabled={disabled}
                placeholder={current.other_placeholder || 'Something else...'}
                onChange={(e) => updateOtherText(e.target.value)}
                data-testid="kc-question-other-input"
                className="h-7 border-0 bg-transparent px-0 text-sm text-foreground shadow-none placeholder:text-muted-foreground/80 focus-visible:ring-0"
              />
            </div>
          </fieldset>

          {/* Dedicated space for the user's own ideas, overrides, or alternative suggestions */}
          <div className="flex flex-col gap-1 border-t border-border/50 pt-2">
            <label
              htmlFor={suggestionInputId}
              className="text-[11px] font-medium text-muted-foreground"
            >
              Add your own ideas, constraints, or changes (optional)
            </label>
            <Textarea
              id={suggestionInputId}
              value={userSuggestion}
              disabled={disabled}
              rows={2}
              onChange={(e) => setUserSuggestion(e.target.value)}
              placeholder="e.g. Skip bank sync for v1, copy Linear's command bar, or add a custom workflow..."
              data-testid="kc-question-user-suggestion-input"
              className="min-h-12 resize-none bg-background/70 text-xs"
            />
          </div>
        </CardContent>

        <CardFooter className="flex items-center justify-between gap-2 border-t border-border/60 pt-2.5">
          <div className="flex items-center gap-1.5" role="group" aria-label="Question progress">
            {questions.map((q, idx) => {
              const isCurrent = idx === safeIndex
              const d = drafts[q.id]
              const answered = Boolean(
                d && (d.selectedOptionIds.length > 0 || d.otherText.trim().length > 0),
              )
              return (
                <button
                  key={q.id}
                  type="button"
                  onClick={() => setStepIndex(idx)}
                  aria-label={`Question ${idx + 1} of ${questions.length}`}
                  aria-current={isCurrent ? 'step' : undefined}
                  className={cn(
                    'size-2 rounded-full transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    isCurrent
                      ? 'w-4 bg-foreground'
                      : answered
                        ? 'bg-primary'
                        : 'bg-muted-foreground/35 hover:bg-muted-foreground/60',
                  )}
                />
              )
            })}
          </div>

          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={disabled}
              onClick={onSkipAll}
              data-testid="kc-question-skip-all-btn"
              className="text-muted-foreground hover:text-foreground"
            >
              <ChevronsRightIcon data-icon="inline-start" />
              <span>Skip all</span>
            </Button>
            <Button
              type="submit"
              variant={hasCurrentSelection || (isLastStep && hasAnySelectionAcrossDeck) ? 'default' : 'secondary'}
              size="sm"
              disabled={disabled}
              data-testid="kc-question-next-btn"
            >
              <span>{isLastStep ? 'Submit' : 'Next'}</span>
            </Button>
          </div>
        </CardFooter>
      </form>
    </Card>
  )
}
