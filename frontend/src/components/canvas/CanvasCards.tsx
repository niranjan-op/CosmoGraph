import React from 'react'
import {
  ArchiveIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  CompassIcon,
  ExternalLinkIcon,
  PaletteIcon,
  ScaleIcon,
  SkipForwardIcon,
  SparklesIcon,
} from 'lucide-react'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../ui/card'
import { cn } from '@/lib/utils'
import type { CanvasCard, CanvasPhase } from './types'

export interface CanvasCardViewProps {
  card: CanvasCard
  busy?: boolean
  onAdopt: (cardId: string, optionId?: string) => void
  onSkip: (cardId: string) => void
  onSwitchPhase: (phase: CanvasPhase) => void
  onOpenVault: () => void
}

export function CanvasCardView({
  card,
  busy = false,
  onAdopt,
  onSkip,
  onSwitchPhase,
  onOpenVault,
}: CanvasCardViewProps): React.ReactElement {
  const isResolved = card.status === 'adopted' || card.status === 'skipped'

  if (card.kind === 'phase_transition') {
    const target = card.target_phase || 'system_design'
    return (
      <Card size="sm" className="border-primary/40">
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <SparklesIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            <span>{card.title}</span>
          </CardTitle>
          <CardAction>
            <Badge variant="secondary">Phase Check</Badge>
          </CardAction>
          {card.summary && <CardDescription className="text-xs">{card.summary}</CardDescription>}
        </CardHeader>
        {card.highlights && card.highlights.length > 0 && (
          <CardContent className="flex flex-col gap-1.5">
            {card.highlights.slice(0, 5).map((h, i) => (
              <div key={i} className="flex items-start gap-1.5 text-xs text-foreground">
                <CheckCircle2Icon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
                <span>{h}</span>
              </div>
            ))}
          </CardContent>
        )}
        <CardFooter>
          <Button type="button" size="sm" onClick={() => onSwitchPhase(target)}>
            <span>{target === 'system_design' ? 'Move to System Design' : 'Back to Inception'}</span>
            <ArrowRightIcon data-icon="inline-end" />
          </Button>
        </CardFooter>
      </Card>
    )
  }

  if (card.kind === 'vault_ready') {
    return (
      <Card size="sm" className="border-primary/40">
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <ArchiveIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            <span>{card.title}</span>
          </CardTitle>
          {card.summary && <CardDescription className="text-xs">{card.summary}</CardDescription>}
        </CardHeader>
        {card.highlights && card.highlights.length > 0 && (
          <CardContent className="flex flex-col gap-1.5">
            {card.highlights.slice(0, 5).map((h, i) => (
              <div key={i} className="flex items-start gap-1.5 text-xs text-foreground">
                <CheckCircle2Icon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
                <span>{h}</span>
              </div>
            ))}
          </CardContent>
        )}
        <CardFooter>
          <Button type="button" size="sm" onClick={onOpenVault}>
            <ArchiveIcon data-icon="inline-start" />
            <span>Generate Project Vault</span>
          </Button>
        </CardFooter>
      </Card>
    )
  }

  if (card.kind === 'analogy') {
    return (
      <Card size="sm">
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <CompassIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            <span>{card.title}</span>
          </CardTitle>
          {card.reference_product && (
            <CardAction>
              <Badge variant="secondary">{card.reference_product}</Badge>
            </CardAction>
          )}
          {card.summary && <CardDescription className="text-xs">{card.summary}</CardDescription>}
        </CardHeader>

        {card.analogy_options && card.analogy_options.length > 0 && (
          <CardContent className="flex flex-col gap-2">
            {card.analogy_options.map((opt) => {
              const selected = card.status === 'adopted' && card.chosen_option_id === opt.id
              return (
                <div
                  key={opt.id}
                  className={cn(
                    'flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-xs',
                    selected ? 'border-primary/50 bg-primary/10' : 'border-border bg-muted/30',
                  )}
                >
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-foreground">
                        {opt.label}
                        {opt.reference_product ? (
                          <span className="ml-1 font-normal text-muted-foreground">
                            ({opt.reference_product})
                          </span>
                        ) : null}
                      </span>
                      {opt.recommended && (
                        <Badge
                          variant="secondary"
                          className="border-cyan-500/35 bg-cyan-500/12 px-1.5 py-0 text-[10px] font-medium text-cyan-700 dark:text-cyan-300"
                        >
                          Recommended
                        </Badge>
                      )}
                    </div>
                    {opt.description && (
                      <span className="text-[11px] text-muted-foreground">{opt.description}</span>
                    )}
                  </div>
                  <Button
                    type="button"
                    size="xs"
                    variant={selected ? 'default' : 'outline'}
                    disabled={busy || isResolved}
                    onClick={() => onAdopt(card.card_id, opt.id)}
                  >
                    {selected ? 'Chosen' : 'Pick'}
                  </Button>
                </div>
              )
            })}
          </CardContent>
        )}

        {!isResolved && (
          <CardFooter className="justify-end">
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={busy}
              onClick={() => onSkip(card.card_id)}
            >
              <SkipForwardIcon data-icon="inline-start" />
              Skip
            </Button>
          </CardFooter>
        )}
      </Card>
    )
  }

  if (card.kind === 'tradeoff') {
    return (
      <Card size="sm">
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <ScaleIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            <span>{card.title}</span>
          </CardTitle>
          {card.category && (
            <CardAction>
              <Badge variant="outline">{card.category}</Badge>
            </CardAction>
          )}
          {card.summary && <CardDescription className="text-xs">{card.summary}</CardDescription>}
        </CardHeader>

        <CardContent className="flex flex-col gap-2">
          {(card.tradeoff_options || []).map((opt) => {
            const chosen = card.status === 'adopted' && card.chosen_option_id === opt.id
            return (
              <div
                key={opt.id}
                className={cn(
                  'flex flex-col gap-1.5 rounded-lg border p-2.5 text-xs',
                  chosen ? 'border-primary/50 bg-primary/10' : 'border-border bg-muted/30',
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <span className="font-medium text-foreground">{opt.name}</span>
                    {opt.recommended && <Badge variant="secondary">Recommended</Badge>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {opt.cost_tier && (
                      <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                        {opt.cost_tier}
                      </span>
                    )}
                    <Button
                      type="button"
                      size="xs"
                      variant={chosen ? 'default' : 'outline'}
                      disabled={busy || isResolved}
                      onClick={() => onAdopt(card.card_id, opt.id)}
                    >
                      {chosen ? 'Adopted' : 'Adopt'}
                    </Button>
                  </div>
                </div>
                {opt.pros.length > 0 && (
                  <p className="text-[11px] text-foreground/90">
                    <span className="font-semibold text-primary">+</span> {opt.pros.join(' · ')}
                  </p>
                )}
                {opt.cons.length > 0 && (
                  <p className="text-[11px] text-muted-foreground">
                    <span className="font-semibold">−</span> {opt.cons.join(' · ')}
                  </p>
                )}
              </div>
            )
          })}
        </CardContent>

        {!isResolved && (
          <CardFooter className="justify-end">
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={busy}
              onClick={() => onSkip(card.card_id)}
            >
              <SkipForwardIcon data-icon="inline-start" />
              Skip
            </Button>
          </CardFooter>
        )}
      </Card>
    )
  }

  return (
    <Card
      size="sm"
      className={cn(
        card.status === 'adopted' && 'border-primary/50 bg-primary/5',
        card.status === 'skipped' && 'opacity-70',
      )}
    >
      <CardHeader>
        <CardTitle className="flex items-center gap-1.5">
          <PaletteIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
          <span>{card.title}</span>
        </CardTitle>
        {card.source_library && (
          <CardAction>
            <Badge variant="secondary">{card.source_library}</Badge>
          </CardAction>
        )}
        {(card.why_it_fits || card.summary) && (
          <CardDescription className="text-xs leading-relaxed">
            {card.why_it_fits || card.summary}
          </CardDescription>
        )}
      </CardHeader>

      <CardFooter className="justify-between gap-2">
        {card.url ? (
          <Button asChild variant="link" size="xs" className="px-0">
            <a href={card.url} target="_blank" rel="noopener noreferrer">
              <span>Open reference</span>
              <ExternalLinkIcon data-icon="inline-end" />
            </a>
          </Button>
        ) : (
          <span />
        )}

        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="xs"
            disabled={busy || isResolved}
            onClick={() => onSkip(card.card_id)}
          >
            {card.status === 'skipped' ? 'Skipped' : 'Skip'}
          </Button>
          <Button
            type="button"
            size="xs"
            variant={card.status === 'adopted' ? 'default' : 'outline'}
            disabled={busy || isResolved}
            onClick={() => onAdopt(card.card_id)}
          >
            {card.status === 'adopted' ? 'Adopted' : 'Adopt'}
          </Button>
        </div>
      </CardFooter>
    </Card>
  )
}
