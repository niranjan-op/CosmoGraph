import React, { Suspense, lazy, useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router'
import { CookieBanner } from './components/shared/CookieBanner'
import { FloatingContactWidget } from './components/shared/FloatingContactWidget'
import { PageLoadingSkeleton } from './components/shared/PageLoadingSkeleton'
import { ScrollToTopButton } from './components/shared/ScrollToTopButton'
import {
  SiteSearchModal,
  SiteSearchProvider,
} from './components/shared/SiteSearchModal'
import { SkipToContent } from './components/shared/SkipToContent'
import { AuthProvider } from './lib/auth'
import { SystemShutdownProvider, useSystemShutdown } from './lib/shutdown'
import { DailyShutdownPage } from './pages/DailyShutdownPage'
import { LandingPage } from './pages/LandingPage'
import { LoginPage } from './pages/LoginPage'
import { ProjectsPage } from './pages/ProjectsPage'

const ProjectWorkspacePage = lazy(() =>
  import('./pages/ProjectWorkspacePage').then((mod) => ({
    default: mod.ProjectWorkspacePage,
  })),
)

const KnowledgeBasePage = lazy(() =>
  import('./pages/KnowledgeBasePage').then((mod) => ({
    default: mod.KnowledgeBasePage,
  })),
)

const DiscoveryCanvasPage = lazy(() =>
  import('./pages/DiscoveryCanvasPage').then((mod) => ({
    default: mod.DiscoveryCanvasPage,
  })),
)

const BoardsDashboardPage = lazy(() =>
  import('./pages/BoardsDashboardPage').then((mod) => ({
    default: mod.BoardsDashboardPage,
  })),
)

const AcceptInvitePage = lazy(() =>
  import('./pages/AcceptInvitePage').then((mod) => ({
    default: mod.AcceptInvitePage,
  })),
)

const ProfilePage = lazy(() =>
  import('./pages/ProfilePage').then((mod) => ({
    default: mod.ProfilePage,
  })),
)

function TitleSync(): null {
  const location = useLocation()

  useEffect(() => {
    const p = location.pathname
    if (p === '/') {
      document.title =
        'CosmoGraph | Discovery Canvas, Cited Knowledge Graph & Agent Vaults'
    } else if (p === '/login') {
      document.title = 'Sign In | CosmoGraph'
    } else if (p === '/signup') {
      document.title = 'Create Account | CosmoGraph'
    } else if (p === '/projects') {
      document.title = 'Project Workspaces | CosmoGraph'
    } else if (p === '/profile') {
      document.title = 'Profile & Settings | CosmoGraph'
    } else if (p === '/boards' || p.endsWith('/boards')) {
      document.title = 'Boards Studio | CosmoGraph'
    } else if (p === '/canvas/new' || p.endsWith('/canvas')) {
      document.title = 'Discovery Canvas | CosmoGraph'
    } else if (p.endsWith('/knowledge-base')) {
      document.title = 'Project Knowledge Base | CosmoGraph'
    } else if (p.startsWith('/invites/')) {
      document.title = 'Workspace Invitation | CosmoGraph'
    } else if (p.startsWith('/projects/')) {
      document.title = 'Workspace | CosmoGraph'
    }
  }, [location.pathname, location.search])

  return null
}

function GlobalFloatingChrome(): React.ReactElement {
  const location = useLocation()
  const isWorkspaceChatRoute =
    /^\/projects\/[^/]+$/.test(location.pathname) ||
    location.pathname === '/canvas/new' ||
    /^\/projects\/[^/]+\/canvas$/.test(location.pathname)

  return (
    <>
      <CookieBanner compactTopOnMobile={isWorkspaceChatRoute} />
      {!isWorkspaceChatRoute && (
        <div
          data-print-hide="true"
          className="fixed bottom-[max(1rem,env(safe-area-inset-bottom))] right-4 z-40 flex flex-col items-end gap-2.5"
        >
          <ScrollToTopButton />
        </div>
      )}
    </>
  )
}

function ShutdownGate({ children }: { children: React.ReactNode }): React.ReactElement {
  const { shutdownInfo, checking, recheckStatus } = useSystemShutdown()

  useEffect(() => {
    if (shutdownInfo) {
      document.title = 'Resting Until Tomorrow | CosmoGraph'
    }
  }, [shutdownInfo])

  if (shutdownInfo) {
    return (
      <DailyShutdownPage
        key={shutdownInfo.resets_at}
        info={shutdownInfo}
        checking={checking}
        onRecheck={recheckStatus}
      />
    )
  }

  return <>{children}</>
}

export function App(): React.ReactElement {
  return (
    <SystemShutdownProvider>
      <ShutdownGate>
        <AuthProvider>
          <BrowserRouter>
            <SiteSearchProvider>
              <SkipToContent />
              <TitleSync />
              <Suspense fallback={<PageLoadingSkeleton />}>
                <Routes>
                  <Route path="/" element={<LandingPage />} />
                  <Route path="/login" element={<LoginPage initialMode="login" />} />
                  <Route
                    path="/signup"
                    element={<LoginPage initialMode="signup" />}
                  />
                  <Route path="/projects" element={<ProjectsPage />} />
                  <Route path="/profile" element={<ProfilePage />} />
                  <Route path="/boards" element={<BoardsDashboardPage />} />
                  <Route path="/invites/:token" element={<AcceptInvitePage />} />
                  <Route path="/canvas/new" element={<DiscoveryCanvasPage />} />
                  <Route
                    path="/projects/:projectId"
                    element={<ProjectWorkspacePage />}
                  />
                  <Route
                    path="/projects/:projectId/canvas"
                    element={<DiscoveryCanvasPage />}
                  />
                  <Route
                    path="/projects/:projectId/boards"
                    element={<BoardsDashboardPage />}
                  />
                  <Route
                    path="/projects/:projectId/knowledge-base"
                    element={<KnowledgeBasePage />}
                  />
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </Suspense>
              <SiteSearchModal />
              <FloatingContactWidget />
              <GlobalFloatingChrome />
            </SiteSearchProvider>
          </BrowserRouter>
        </AuthProvider>
      </ShutdownGate>
    </SystemShutdownProvider>
  )
}

export default App
