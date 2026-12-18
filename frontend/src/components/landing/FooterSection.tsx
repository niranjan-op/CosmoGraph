import React from 'react'
import { Link } from 'react-router'
import { ArrowUpRightIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardTitle,
} from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { BrandGlyph, PatternRadialHalftone } from '../patterns/GraphPatterns'
import { CopyButton } from '../shared/CopyButton'
import { LastUpdatedBadge } from '../shared/LastUpdatedBadge'
import { useAuth } from '../../lib/auth'

export function FooterSection(): React.ReactElement {
  const { user } = useAuth()

  return (
    <>
      <section className="py-16 md:py-24">
        <div className="container">
          <Card className="relative overflow-hidden rounded-3xl border border-border bg-card/85 py-14 text-center backdrop-blur-2xl shadow-2xl">
            <PatternRadialHalftone className="closing-halftone" />
            <CardContent className="relative z-10 mx-auto flex max-w-2xl flex-col items-center gap-4 px-6">
              <CardTitle className="text-3xl font-semibold tracking-tight text-foreground sm:text-5xl">
                Sketch your system, check your sources, and hand off clean context.
              </CardTitle>
              <CardDescription className="text-base text-muted-foreground sm:text-lg">
                Draw diagrams on Discovery Canvas, ask questions backed by your
                documents, browse the 2D/3D graph, and export a Markdown vault
                for your coding agent.
              </CardDescription>
              <div className="mt-2 flex flex-wrap items-center justify-center gap-3.5">
                <Button asChild size="pill">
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
                  className="border-border bg-card/70 pr-4 text-foreground backdrop-blur-md hover:bg-muted"
                >
                  <Link to={user ? '/canvas/new' : '/signup'}>
                    <span>Try Discovery Canvas</span>
                  </Link>
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      </section>

      <footer className="border-t border-border bg-card/80 py-14 backdrop-blur-xl">
        <div className="container">
          <div className="grid grid-cols-1 gap-10 md:grid-cols-12">
            <div className="flex flex-col gap-3 md:col-span-6">
              <Link
                to="/"
                className="inline-flex items-center gap-3 text-foreground no-underline"
              >
                <BrandGlyph size={26} />
                <span className="text-base font-semibold tracking-tight">
                  CosmoGraph
                </span>
              </Link>
              <p className="max-w-md text-sm text-muted-foreground">
                A workspace for drawing system diagrams, checking answers against
                exact source pages, browsing decision graphs, and exporting
                Markdown vaults.
              </p>
              <div className="mt-1 inline-flex w-full min-w-0 max-w-full items-center justify-between gap-2 rounded-lg border border-border bg-muted/40 px-3 py-1.5 font-mono text-xs text-muted-foreground sm:w-fit">
                <span className="min-w-0 truncate">
                  git clone https://github.com/niranjan-op/The-Brain.git
                </span>
                <CopyButton
                  value="git clone https://github.com/niranjan-op/The-Brain.git"
                  ariaLabel="Copy git clone command"
                />
              </div>
            </div>

            <nav
              className="flex flex-col gap-2.5 md:col-span-3"
              aria-label="Landing Page Sections"
            >
              <h3 className="text-xs font-semibold tracking-wide text-foreground">
                Explore
              </h3>
              <ul className="flex flex-col gap-1 list-none p-0 m-0 text-sm text-muted-foreground sm:gap-2">
                <li>
                  <a
                    href="#pipeline"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    How it works
                  </a>
                </li>
                <li>
                  <a
                    href="#intelligence"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Meet Rustin
                  </a>
                </li>
                <li>
                  <a
                    href="#vault"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Agent Vault
                  </a>
                </li>
                <li>
                  <a
                    href="#walkthrough"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Tutorial
                  </a>
                </li>
                <li>
                  <a
                    href="#deep-research"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Deep Research
                  </a>
                </li>
                <li>
                  <a
                    href="#faq"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    FAQ
                  </a>
                </li>
              </ul>
            </nav>

            <nav
              className="flex flex-col gap-2.5 md:col-span-3"
              aria-label="Application Routes"
            >
              <h3 className="text-xs font-semibold tracking-wide text-foreground">
                Product
              </h3>
              <ul className="flex flex-col gap-1 list-none p-0 m-0 text-sm text-muted-foreground sm:gap-2">
                <li>
                  <Link
                    to="/login"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Sign in
                  </Link>
                </li>
                <li>
                  <Link
                    to="/projects"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Projects workspace
                  </Link>
                </li>
                <li>
                  <Link
                    to="/canvas/new"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    Discovery Canvas
                  </Link>
                </li>
                <li>
                  <a
                    href="https://github.com/niranjan-op/The-Brain"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    GitHub Repository
                  </a>
                </li>
                <li>
                  <a
                    href="https://github.com/niranjan-op/The-Brain/blob/main/LICENSE"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-block py-1.5 no-underline transition-colors hover:text-foreground sm:py-0"
                  >
                    MIT License
                  </a>
                </li>
              </ul>
            </nav>
          </div>

          <Separator className="my-8 bg-border" />

          <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-muted-foreground">
            <span>MIT License · &copy; 2026 Niranjan Gadgil</span>
            <div className="flex flex-wrap items-center gap-4">
              <LastUpdatedBadge />
              <span>Cited answers · Human-approved graph changes</span>
            </div>
          </div>
        </div>
      </footer>
    </>
  )
}
