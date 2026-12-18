import React from 'react'
import { Link } from 'react-router'
import { ArrowUpRightIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '../../lib/auth'

export function HeroSection(): React.ReactElement {
  const { user } = useAuth()

  return (
    <section className="relative flex min-h-[calc(100dvh-4.5rem)] items-center justify-center overflow-hidden pt-12 pb-10 sm:pt-20">
      <div className="container">
        <div className="mx-auto flex max-w-4xl flex-col items-center justify-center gap-6 text-center">
          <h1 className="max-w-[16ch] text-[clamp(2.125rem,1.25rem+4vw,5rem)] leading-[1.06] font-semibold tracking-[-0.035em] text-foreground">
            Keep your project specs, diagrams, and decisions in one place.
          </h1>

          <p className="max-w-[54ch] text-base leading-relaxed sm:text-xl">
            <span className="font-semibold text-foreground">
              Draw flows on Discovery Canvas, upload your docs, and inspect decisions in a 2D or 3D graph.
            </span>{' '}
            <span className="text-muted-foreground">
              Ask Rustin questions with page-level citations, run Deep Research, and export a Markdown vault for coding agents.
            </span>
          </p>

          <div className="flex w-full flex-col items-stretch justify-center gap-3 pt-2 sm:w-auto sm:flex-row sm:flex-wrap sm:items-center sm:gap-4">
            <Button asChild size="pill" className="w-full justify-center sm:w-auto">
              <Link to={user ? '/projects' : '/signup'}>
                <span>
                  {user ? 'Open workspace' : 'Start a project'}
                </span>
                <span
                  aria-hidden="true"
                  className="inline-flex size-8 items-center justify-center rounded-full bg-primary-foreground text-primary"
                >
                  <ArrowUpRightIcon />
                </span>
              </Link>
            </Button>

            <Button
              asChild
              variant="outline"
              size="pill"
              className="w-full justify-center border-border bg-card/70 pr-5 text-foreground backdrop-blur-md hover:bg-muted sm:w-auto"
            >
              <Link to={user ? '/canvas/new' : '/signup'}>
                <span>Try Discovery Canvas</span>
              </Link>
            </Button>
          </div>
        </div>
      </div>
    </section>
  )
}
