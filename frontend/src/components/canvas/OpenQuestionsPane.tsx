import React, { useCallback, useId, useMemo, useState } from 'react'
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  CheckIcon,
  HelpCircleIcon,
  LayersIcon,
  SendIcon,
  SparklesIcon,
  Trash2Icon,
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
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '../ui/empty'
import { Input } from '../ui/input'
import { Separator } from '../ui/separator'
import { ToggleGroup, ToggleGroupItem } from '../ui/toggle-group'
import { cn } from '@/lib/utils'
import type { DiscoveryQuestion } from './types'

interface QuestionDraft {
  selectedOptionIds: string[]
  otherText: string
}

export interface OpenQuestionsPaneProps {
  questions: DiscoveryQuestion[]
  activeBoardUuid?: string | null
  activeBoardTitle?: string | null
  disabled?: boolean
  onAnswerQuestions: (formattedAnswer: string, answeredIds: string[]) => void
  onDismissQuestion: (questionId: string) => void
  onDismissAll: () => void
}

function formatSingleOrBatchAnswers(
  targets: DiscoveryQuestion[],
  drafts: Record<string, QuestionDraft>,
): { text: string; ids: string[] } {
  const lines: string[] = []
  const ids: string[] = []
  for (const q of targets) {
    const draft = drafts[q.id]
    const labels: string[] = []
    if (draft?.selectedOptionIds?.length) {
      for (const optId of draft.selectedOptionIds) {
        const opt = q.options.find((o) => o.id === optId)
        if (opt) labels.push(opt.label)
      }
    }
    const custom = (draft?.otherText || '').trim()
    if (custom && !labels.includes(custom)) {
      labels.push(custom)
    }
    if (labels.length > 0) {
      lines.push(`- **${q.prompt}** → ${labels.join('; ')}`)
      ids.push(q.id)
    }
  }
  return { text: lines.join('\n'), ids }
}

function hasDraftAnswer(draft: QuestionDraft | undefined): boolean {
  if (!draft) return false
  return draft.selectedOptionIds.length > 0 || draft.otherText.trim().length > 0
}

export function OpenQuestionsPane({
  questions,
  activeBoardUuid = null,
  activeBoardTitle = null,
  disabled = false,
  onAnswerQuestions,
  onDismissQuestion,
  onDismissAll,
}: OpenQuestionsPaneProps): React.ReactElement {
  const [scope, setScope] = useState<'all' | 'board'>('all')
  const [selectedQuestionId, setSelectedQuestionId] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<Record<string, QuestionDraft>>({})
  const otherInputId = useId()

  const hasMultiBoardQuestions = useMemo(() => {
    const ids = new Set(questions.map((q) => q.board_uuid).filter(Boolean))
    return ids.size > 1 || (Boolean(activeBoardUuid) && questions.some((q) => q.board_uuid && q.board_uuid !== activeBoardUuid))
  }, [activeBoardUuid, questions])

  const visibleQuestions = useMemo(() => {
    if (scope === 'board' && activeBoardUuid) {
      return questions.filter((q) => !q.board_uuid || q.board_uuid === activeBoardUuid)
    }
    return questions
  }, [activeBoardUuid, questions, scope])

  const activeIndex = useMemo(() => {
    if (visibleQuestions.length === 0) return -1
    if (selectedQuestionId) {
      const found = visibleQuestions.findIndex((q) => q.id === selectedQuestionId)
      if (found >= 0) return found
    }
    return 0
  }, [selectedQuestionId, visibleQuestions])

  const current: DiscoveryQuestion | null =
    activeIndex >= 0 ? visibleQuestions[activeIndex] ?? null : null

  const currentDraft: QuestionDraft = current
    ? drafts[current.id] ?? { selectedOptionIds: [], otherText: '' }
    : { selectedOptionIds: [], otherText: '' }

  const readyQuestionList = useMemo(
    () => visibleQuestions.filter((q) => hasDraftAnswer(drafts[q.id])),
    [drafts, visibleQuestions],
  )

  const toggleOption = useCallback(
    (optionId: string) => {
      if (!current || disabled) return
      setDrafts((prev) => {
        const existing = prev[current.id] ?? { selectedOptionIds: [], otherText: '' }
        const already = existing.selectedOptionIds.includes(optionId)
        const nextIds = current.multi_select
          ? already
            ? existing.selectedOptionIds.filter((id) => id !== optionId)
            : [...existing.selectedOptionIds, optionId]
          : already
            ? []
            : [optionId]
        return {
          ...prev,
          [current.id]: {
            selectedOptionIds: nextIds,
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
            selectedOptionIds: !current.multi_select && value.trim() ? [] : existing.selectedOptionIds,
            otherText: value,
          },
        }
      })
    },
    [current, disabled],
  )

  const stepBy = useCallback(
    (delta: number) => {
      if (visibleQuestions.length <= 1 || activeIndex < 0) return
      const nextIdx = (activeIndex + delta + visibleQuestions.length) % visibleQuestions.length
      setSelectedQuestionId(visibleQuestions[nextIdx].id)
    },
    [activeIndex, visibleQuestions],
  )

  const handleSubmitCurrent = useCallback(() => {
    if (!current || disabled) return
    const { text, ids } = formatSingleOrBatchAnswers([current], drafts)
    if (!text || ids.length === 0) return
    // Advance selection to the next remaining question before submitting
    const nextQ =
      visibleQuestions[activeIndex + 1] ||
      visibleQuestions[activeIndex - 1] ||
      null
    setSelectedQuestionId(nextQ ? nextQ.id : null)
    setDrafts((prev) => {
      const copy = { ...prev }
      delete copy[current.id]
      return copy
    })
    onAnswerQuestions(text, ids)
  }, [activeIndex, current, disabled, drafts, onAnswerQuestions, visibleQuestions])

  const handleSubmitAllReady = useCallback(() => {
    if (readyQuestionList.length === 0 || disabled) return
    const { text, ids } = formatSingleOrBatchAnswers(readyQuestionList, drafts)
    if (!text || ids.length === 0) return
    const idSet = new Set(ids)
    const remaining = visibleQuestions.find((q) => !idSet.has(q.id))
    setSelectedQuestionId(remaining ? remaining.id : null)
    setDrafts((prev) => {
      const copy = { ...prev }
      for (const id of ids) delete copy[id]
      return copy
    })
    onAnswerQuestions(text, ids)
  }, [disabled, drafts, onAnswerQuestions, readyQuestionList, visibleQuestions])

  const handleDismissCurrent = useCallback(() => {
    if (!current || disabled) return
    const nextQ =
      visibleQuestions[activeIndex + 1] ||
      visibleQuestions[activeIndex - 1] ||
      null
    setSelectedQuestionId(nextQ ? nextQ.id : null)
    setDrafts((prev) => {
      const copy = { ...prev }
      delete copy[current.id]
      return copy
    })
    onDismissQuestion(current.id)
  }, [activeIndex, current, disabled, onDismissQuestion, visibleQuestions])

  if (questions.length === 0) {
    return (
      <div
        data-testid="kc-canvas-questions-empty"
        className="flex min-h-0 flex-1 items-center justify-center p-6"
      >
        <Empty className="border border-dashed border-border/80 bg-card/40 py-10">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <CheckCircle2Icon aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle className="text-sm">All caught up</EmptyTitle>
            <EmptyDescription className="text-xs">
              Open questions from the Discovery agent collect here so you can answer them one by one whenever you&apos;re ready—without interrupting your chat.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      </div>
    )
  }

  const currentHasAnswer = hasDraftAnswer(currentDraft)

  return (
    <div
      data-testid="kc-canvas-questions-pane"
      className="flex min-h-0 flex-1 flex-col overflow-hidden"
    >
      {/* Queue Header Bar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/70 bg-muted/25 px-3.5 py-2">
        <div className="flex items-center gap-2">
          <Badge variant="secondary" className="gap-1 px-2 py-0.5 text-xs font-medium tabular-nums">
            <HelpCircleIcon className="size-3 text-primary" aria-hidden="true" />
            <span>
              {visibleQuestions.length} open {visibleQuestions.length === 1 ? 'question' : 'questions'}
            </span>
          </Badge>
          {hasMultiBoardQuestions && activeBoardUuid && (
            <ToggleGroup
              type="single"
              variant="outline"
              size="sm"
              spacing={0}
              value={scope}
              onValueChange={(val) => {
                if (val === 'all' || val === 'board') {
                  setScope(val)
                  setSelectedQuestionId(null)
                }
              }}
              aria-label="Filter open questions by board"
            >
              <ToggleGroupItem value="all" className="h-6 px-2 text-[11px]">
                All
              </ToggleGroupItem>
              <ToggleGroupItem value="board" className="h-6 px-2 text-[11px]">
                {activeBoardTitle ? activeBoardTitle.slice(0, 14) : 'This board'}
              </ToggleGroupItem>
            </ToggleGroup>
          )}
        </div>

        <Button
          type="button"
          variant="ghost"
          size="xs"
          disabled={disabled}
          onClick={onDismissAll}
          data-testid="kc-canvas-questions-clear-all"
          className="h-6 px-2 text-[11px] text-muted-foreground hover:text-destructive"
        >
          <Trash2Icon data-icon="inline-start" />
          <span>Clear all</span>
        </Button>
      </div>

      {/* Scrollable Queue List + Focused One-by-One Answer Card */}
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-3.5 py-3">
        {visibleQuestions.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border/80 bg-muted/20 p-4 text-center text-xs text-muted-foreground">
            No open questions on this board. Switch filter to &ldquo;All&rdquo; to view questions on other boards.
          </div>
        ) : (
          <>
            {/* Compact Queue Strip to jump to any piled-up question */}
            {visibleQuestions.length > 1 && (
              <div
                role="listbox"
                aria-label="Open questions queue"
                className="flex max-h-36 flex-col gap-1 overflow-y-auto rounded-lg border border-border/75 bg-muted/20 p-1.5"
              >
                {visibleQuestions.map((q, idx) => {
                  const isCurrent = current?.id === q.id
                  const isDrafted = hasDraftAnswer(drafts[q.id])
                  return (
                    <button
                      key={q.id}
                      type="button"
                      role="option"
                      aria-selected={isCurrent}
                      onClick={() => setSelectedQuestionId(q.id)}
                      className={cn(
                        'flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                        isCurrent
                          ? 'bg-background font-medium text-foreground shadow-2xs ring-1 ring-primary/40'
                          : 'text-muted-foreground hover:bg-background/60 hover:text-foreground',
                      )}
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                          {idx + 1}.
                        </span>
                        <span className="truncate">{q.prompt}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1.5">
                        {q.board_title && (
                          <Badge variant="outline" className="h-4 max-w-24 truncate px-1 text-[10px] font-normal">
                            {q.board_title}
                          </Badge>
                        )}
                        {isDrafted && (
                          <CheckCircle2Icon
                            className="size-3.5 shrink-0 text-primary"
                            aria-label="Answer drafted"
                          />
                        )}
                      </span>
                    </button>
                  )
                })}
              </div>
            )}

            {/* Focused Active Question Card */}
            {current && (
              <Card
                size="sm"
                data-testid="kc-canvas-active-question-card"
                className="border-border/85 bg-card shadow-none"
              >
                <CardHeader className="gap-1.5 pb-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <Badge variant="outline" className="h-5 px-1.5 font-mono text-[10px] tabular-nums">
                        {activeIndex + 1} / {visibleQuestions.length}
                      </Badge>
                      {current.board_title && (
                        <Badge variant="secondary" className="h-5 max-w-40 gap-1 truncate px-1.5 text-[10px] font-normal">
                          <LayersIcon className="size-2.5 shrink-0" aria-hidden="true" />
                          <span className="truncate">{current.board_title}</span>
                        </Badge>
                      )}
                      {current.multi_select && (
                        <span className="text-[11px] text-muted-foreground">Select any</span>
                      )}
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      disabled={disabled}
                      onClick={handleDismissCurrent}
                      aria-label={`Dismiss question: ${current.prompt}`}
                      title="Dismiss this question"
                      className="size-6 shrink-0 text-muted-foreground hover:text-destructive"
                    >
                      <XIcon />
                    </Button>
                  </div>
                  <CardTitle className="text-sm font-semibold leading-snug text-foreground">
                    {current.prompt}
                  </CardTitle>
                  <CardDescription className="text-xs">
                    Choose an option or write your own answer below, then send it right away or queue more.
                  </CardDescription>
                </CardHeader>

                <CardContent className="flex flex-col gap-2 pt-0">
                  {current.options.map((opt) => {
                    const selected = currentDraft.selectedOptionIds.includes(opt.id)
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        disabled={disabled}
                        aria-pressed={selected}
                        onClick={() => toggleOption(opt.id)}
                        className={cn(
                          'flex w-full items-start gap-2.5 rounded-lg border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60',
                          selected
                            ? 'border-primary bg-primary/8 text-foreground'
                            : 'border-border/80 bg-background/60 text-foreground hover:border-border hover:bg-muted/45',
                        )}
                      >
                        <span
                          aria-hidden="true"
                          className={cn(
                            'mt-0.5 flex size-4 shrink-0 items-center justify-center rounded border text-[10px]',
                            current.multi_select ? 'rounded-sm' : 'rounded-full',
                            selected
                              ? 'border-primary bg-primary text-primary-foreground'
                              : 'border-muted-foreground/45 bg-background',
                          )}
                        >
                          {selected && <CheckIcon className="size-3" />}
                        </span>
                        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span className="flex flex-wrap items-center gap-1.5 text-xs font-medium leading-snug">
                            <span>{opt.label}</span>
                            {opt.recommended && (
                              <Badge
                                variant="secondary"
                                className="h-4 gap-1 px-1.5 text-[10px] font-medium text-primary"
                              >
                                <SparklesIcon className="size-2.5" aria-hidden="true" />
                                <span>Recommended</span>
                              </Badge>
                            )}
                          </span>
                          {opt.description && (
                            <span className="text-[11px] leading-relaxed text-muted-foreground">
                              {opt.description}
                            </span>
                          )}
                        </span>
                      </button>
                    )
                  })}

                  {current.allow_other !== false && (
                    <div className="pt-1">
                      <label htmlFor={otherInputId} className="sr-only">
                        Custom answer for {current.prompt}
                      </label>
                      <Input
                        id={otherInputId}
                        value={currentDraft.otherText}
                        disabled={disabled}
                        onChange={(e) => updateOtherText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && currentHasAnswer) {
                            e.preventDefault()
                            handleSubmitCurrent()
                          }
                        }}
                        placeholder={current.other_placeholder || 'Or type your own answer…'}
                        className="h-8 text-xs"
                      />
                    </div>
                  )}
                </CardContent>

                <Separator className="opacity-70" />

                <CardFooter className="flex flex-wrap items-center justify-between gap-2 pt-2.5">
                  <div className="flex items-center gap-1">
                    {visibleQuestions.length > 1 && (
                      <>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={disabled}
                          onClick={() => stepBy(-1)}
                          aria-label="Previous open question"
                          className="h-7 px-2 text-xs"
                        >
                          <ArrowLeftIcon data-icon="inline-start" />
                          <span>Prev</span>
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={disabled}
                          onClick={() => stepBy(1)}
                          aria-label="Next open question"
                          className="h-7 px-2 text-xs"
                        >
                          <span>Next</span>
                          <ArrowRightIcon data-icon="inline-end" />
                        </Button>
                      </>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5">
                    {readyQuestionList.length > 1 && (
                      <Button
                        type="button"
                        variant="outline"
                        size="xs"
                        disabled={disabled}
                        onClick={handleSubmitAllReady}
                        data-testid="kc-canvas-submit-batch-answers-btn"
                        className="h-7 px-2.5 text-xs"
                      >
                        <SendIcon data-icon="inline-start" />
                        <span>Send {readyQuestionList.length} answers</span>
                      </Button>
                    )}
                    <Button
                      type="button"
                      size="xs"
                      disabled={disabled || !currentHasAnswer}
                      onClick={handleSubmitCurrent}
                      data-testid="kc-canvas-submit-single-answer-btn"
                      className="h-7 px-2.5 text-xs"
                    >
                      <SendIcon data-icon="inline-start" />
                      <span>Answer</span>
                    </Button>
                  </div>
                </CardFooter>
              </Card>
            )}
          </>
        )}
      </div>
    </div>
  )
}
