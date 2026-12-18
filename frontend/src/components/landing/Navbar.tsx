import React, { useEffect, useState } from 'react'
import { Link } from 'react-router'
import {
  ArrowUpRightIcon,
  MenuIcon,
  MoonIcon,
  SunIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { Separator } from '@/components/ui/separator'
import { BrandGlyph, ScrollProgressIndicator } from '../patterns/GraphPatterns'
import { useAuth } from '../../lib/auth'

const NAV_LINKS = [
  { href: '#pipeline', label: 'How it works' },
  { href: '#intelligence', label: 'Meet Rustin' },
  { href: '#vault', label: 'Agent Vault' },
  { href: '#walkthrough', label: 'Tutorial' },
  { href: '#deep-research', label: 'Deep Research' },
  { href: '#faq', label: 'FAQ' },
]

interface NavbarProps {
  themeMode?: 'dark' | 'light'
  onToggleTheme?: (e: React.MouseEvent<HTMLButtonElement>) => void
}

export function Navbar({
  themeMode = 'dark',
  onToggleTheme,
}: NavbarProps): React.ReactElement {
  const { user } = useAuth()
  const [isScrolled, setIsScrolled] = useState(false)

  useEffect(() => {
    const onScroll = (): void => {
      setIsScrolled(window.scrollY > 24)
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  return (
    <header
      className={`pt-safe sticky top-0 z-50 transition-colors duration-150 ${isScrolled
        ? 'border-b border-border/80 bg-background/95'
        : 'border-b border-transparent bg-transparent'
        }`}
    >
      <ScrollProgressIndicator />
      <div className="container flex min-h-16 items-center justify-between gap-2 sm:min-h-18 sm:gap-4">
        <Link
          to="/"
          className="inline-flex min-w-0 items-center gap-2.5 text-foreground no-underline sm:gap-3"
          aria-label="CosmoGraph Home"
        >
          <BrandGlyph size={28} />
          <span className="truncate text-sm font-semibold tracking-tight text-foreground sm:text-[15px]">
            CosmoGraph
          </span>
        </Link>

        <nav className="hidden lg:block" aria-label="Primary Navigation">
          <ul className="flex items-center gap-7 list-none m-0 p-0">
            {NAV_LINKS.map((item) => (
              <li key={item.href}>
                <a
                  href={item.href}
                  className="text-sm text-muted-foreground no-underline transition-colors hover:text-foreground"
                >
                  {item.label}
                </a>
              </li>
            ))}
            <li>
              <a
                href="https://github.com/niranjan-op/The-Brain"
                target="_blank"
                rel="noreferrer"
                className="text-sm text-muted-foreground no-underline transition-colors hover:text-foreground"
              >
                GitHub
              </a>
            </li>
          </ul>
        </nav>

        <div className="flex items-center gap-3">
          {onToggleTheme && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={onToggleTheme}
              aria-label={
                themeMode === 'dark'
                  ? 'Switch landing page to light mode'
                  : 'Switch landing page to dark mode'
              }
              title={
                themeMode === 'dark'
                  ? 'Switch to light mode'
                  : 'Switch to dark mode'
              }
            >
              {themeMode === 'dark' ? <SunIcon /> : <MoonIcon />}
            </Button>
          )}
          {user ? (
            <Button asChild size="pill" className="hidden sm:inline-flex">
              <Link to="/projects">
                Open workspace
                <span
                  aria-hidden="true"
                  className="inline-flex size-8 items-center justify-center rounded-full bg-primary-foreground text-primary"
                >
                  <ArrowUpRightIcon />
                </span>
              </Link>
            </Button>
          ) : (
            <>
              <Button
                asChild
                variant="ghost"
                size="sm"
                className="hidden sm:inline-flex text-muted-foreground hover:text-foreground"
              >
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild size="pill" className="hidden sm:inline-flex">
                <Link to="/signup">
                  Get started
                  <span
                    aria-hidden="true"
                    className="inline-flex size-8 items-center justify-center rounded-full bg-primary-foreground text-primary"
                  >
                    <ArrowUpRightIcon />
                  </span>
                </Link>
              </Button>
            </>
          )}

          {/* Mobile Drawer via shadcn Sheet */}
          <Sheet>
            <SheetTrigger asChild>
              <Button
                variant="outline"
                size="icon"
                className="lg:hidden border-border/80 bg-card"
                aria-label="Open navigation menu"
              >
                <MenuIcon />
              </Button>
            </SheetTrigger>
            <SheetContent
              side="right"
              data-landing-theme={themeMode}
              className="w-[min(20rem,88dvw)] max-w-[88dvw] border-border/80 bg-popover"
            >
              <SheetHeader className="text-left">
                <SheetTitle className="flex items-center gap-2.5 text-base font-semibold">
                  <BrandGlyph size={24} />
                  <span>CosmoGraph</span>
                </SheetTitle>
                <SheetDescription className="text-xs text-muted-foreground">
                  Discovery Canvas, cited knowledge base, 2D/3D decision graph, and Markdown vaults.
                </SheetDescription>
              </SheetHeader>
              <Separator className="bg-border/70" />
              <nav aria-label="Mobile Navigation" className="overflow-y-auto px-4 pt-2">
                <ul className="m-0 flex list-none flex-col gap-1 p-0">
                  {NAV_LINKS.map((item) => (
                    <li key={item.href}>
                      <SheetClose asChild>
                        <a
                          href={item.href}
                          className="flex min-h-11 items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium text-foreground no-underline transition-colors hover:bg-muted"
                        >
                          <span>{item.label}</span>
                        </a>
                      </SheetClose>
                    </li>
                  ))}
                  <li>
                    <SheetClose asChild>
                      <a
                        href="https://github.com/niranjan-op/The-Brain"
                        target="_blank"
                        rel="noreferrer"
                        className="flex min-h-11 items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium text-foreground no-underline transition-colors hover:bg-muted"
                      >
                        <span>GitHub Repository</span>
                      </a>
                    </SheetClose>
                  </li>
                </ul>
              </nav>
              <div className="mt-auto flex flex-col gap-2.5 p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
                {!user && (
                  <SheetClose asChild>
                    <Button asChild variant="outline" className="h-11 w-full">
                      <Link to="/login">Sign in</Link>
                    </Button>
                  </SheetClose>
                )}
                <SheetClose asChild>
                  <Button asChild size="pill" className="w-full justify-between">
                    <Link to={user ? '/projects' : '/signup'}>
                      <span>{user ? 'Open workspace' : 'Start a project'}</span>
                      <span
                        aria-hidden="true"
                        className="inline-flex size-8 items-center justify-center rounded-full bg-primary-foreground text-primary"
                      >
                        <ArrowUpRightIcon />
                      </span>
                    </Link>
                  </Button>
                </SheetClose>
              </div>
            </SheetContent>
          </Sheet>
        </div>
      </div>
    </header>
  )
}
