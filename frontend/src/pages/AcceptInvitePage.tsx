import React, { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  ClockIcon,
  LogInIcon,
  LogOutIcon,
  ShieldCheckIcon,
  UsersIcon,
  XCircleIcon,
} from 'lucide-react'
import { BrandGlyph, PatternDotGrid } from '@/components/patterns/GraphPatterns'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Spinner } from '@/components/ui/spinner'
import {
  acceptInviteByTokenApi,
  declineInviteByTokenApi,
  fetchInviteTokenPreviewApi,
  getEffectiveIdToken,
  type InviteTokenPreviewApiRecord,
} from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { loadWorkspaceState } from '@/lib/workspaceStore'

export function AcceptInvitePage(): React.ReactElement {
  const { token = '' } = useParams<{ token: string }>()
  const navigate = useNavigate()
  const { user, loading: authLoading, signOutWorkspace } = useAuth()
  const theme = loadWorkspaceState().theme

  const [preview, setPreview] = useState<InviteTokenPreviewApiRecord | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [acting, setActing] = useState<'accept' | 'decline' | null>(null)
  const [declinedDone, setDeclinedDone] = useState(false)

  const idToken = user ? getEffectiveIdToken(user.idToken) : null

  const loadPreview = useCallback(async () => {
    if (!token.trim()) {
      setError('Invalid invitation link.')
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const data = await fetchInviteTokenPreviewApi(token.trim(), idToken)
      setPreview(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invitation link is invalid or expired.')
    } finally {
      setLoading(false)
    }
  }, [idToken, token])

  useEffect(() => {
    if (!authLoading) {
      void loadPreview()
    }
  }, [authLoading, loadPreview])

  const nextParam = encodeURIComponent(`/invites/${token}`)

  const handleAccept = async () => {
    if (!idToken || !token) return
    setActing('accept')
    setError(null)
    try {
      const res = await acceptInviteByTokenApi(idToken, token)
      navigate(`/projects/${res.project_uuid}`, { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not accept invitation')
    } finally {
      setActing(null)
    }
  }

  const handleDecline = async () => {
    if (!idToken || !token) return
    setActing('decline')
    setError(null)
    try {
      await declineInviteByTokenApi(idToken, token)
      setDeclinedDone(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not decline invitation')
    } finally {
      setActing(null)
    }
  }

  const handleSwitchAccount = async () => {
    await signOutWorkspace()
    navigate(`/login?next=${nextParam}`)
  }

  const roleLabel = preview?.role === 'edit' ? 'Editor' : 'Viewer'
  const roleSummary =
    preview?.role === 'edit'
      ? 'Upload documents, run chat & deep research, edit Discovery Canvas boards, and update the Knowledge Graph.'
      : 'Read-only access to documents, conversations, Discovery Canvas boards, Knowledge Graph, and file exports.'

  return (
    <div
      data-workspace-theme={theme}
      className="relative flex min-h-dvh flex-col items-center justify-center bg-background px-4 py-12 text-foreground"
    >
      <div className="pointer-events-none absolute inset-0 overflow-hidden opacity-35">
        <PatternDotGrid />
      </div>

      <div className="relative z-10 flex w-full max-w-md flex-col gap-5">
        <Link
          to="/"
          className="mx-auto inline-flex items-center gap-2.5 text-sm font-semibold tracking-tight text-foreground"
        >
          <BrandGlyph size={24} />
          <span>CosmoGraph</span>
        </Link>

        <Card className="border-border bg-card shadow-elevated">
          {loading || authLoading ? (
            <CardContent className="flex flex-col items-center gap-3 py-12">
              <Spinner className="size-6 text-primary" />
              <p className="text-sm text-muted-foreground">Verifying invitation…</p>
            </CardContent>
          ) : declinedDone ? (
            <>
              <CardHeader className="items-center text-center">
                <XCircleIcon className="mb-1 size-10 text-muted-foreground" />
                <CardTitle className="text-lg">Invitation Declined</CardTitle>
                <CardDescription>
                  You declined the invitation to <strong className="text-foreground">{preview?.project_name}</strong>.
                </CardDescription>
              </CardHeader>
              <CardFooter className="justify-center">
                <Button asChild variant="outline">
                  <Link to="/projects">Go to My Workspaces</Link>
                </Button>
              </CardFooter>
            </>
          ) : !preview ? (
            <>
              <CardHeader className="items-center text-center">
                <AlertTriangleIcon className="mb-1 size-10 text-destructive" />
                <CardTitle className="text-lg">Invitation Unavailable</CardTitle>
                <CardDescription>{error || 'This invitation link is invalid or no longer exists.'}</CardDescription>
              </CardHeader>
              <CardFooter className="justify-center">
                <Button asChild variant="outline">
                  <Link to={user ? '/projects' : '/'}>
                    {user ? 'Back to Workspaces' : 'Back to Home'}
                  </Link>
                </Button>
              </CardFooter>
            </>
          ) : preview.already_member ? (
            <>
              <CardHeader className="items-center text-center">
                <CheckCircle2Icon className="mb-1 size-10 text-primary" />
                <CardTitle className="text-lg">You Already Have Access</CardTitle>
                <CardDescription>
                  You are already a member of <strong className="text-foreground">{preview.project_name}</strong>.
                </CardDescription>
              </CardHeader>
              <CardFooter className="justify-center">
                <Button asChild>
                  <Link to={`/projects/${preview.project_uuid}`}>
                    Open Workspace
                    <ArrowRightIcon data-icon="inline-end" />
                  </Link>
                </Button>
              </CardFooter>
            </>
          ) : preview.status !== 'pending' ? (
            <>
              <CardHeader className="items-center text-center">
                <ClockIcon className="mb-1 size-10 text-amber-500" />
                <CardTitle className="text-lg capitalize">Invitation {preview.status}</CardTitle>
                <CardDescription>
                  This invitation to <strong className="text-foreground">{preview.project_name}</strong> is{' '}
                  {preview.status}. Ask the workspace owner to send a fresh invite link if you still need access.
                </CardDescription>
              </CardHeader>
              <CardFooter className="justify-center">
                <Button asChild variant="outline">
                  <Link to={user ? '/projects' : '/'}>
                    {user ? 'Back to Workspaces' : 'Back to Home'}
                  </Link>
                </Button>
              </CardFooter>
            </>
          ) : (
            <>
              <CardHeader className="gap-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="inline-flex items-center gap-1.5 text-xs font-medium text-primary">
                    <UsersIcon className="size-3.5" />
                    <span>Workspace Invitation</span>
                  </div>
                  <Badge variant="secondary" className="text-xs font-medium">
                    {roleLabel}
                  </Badge>
                </div>
                <CardTitle className="text-xl tracking-tight text-foreground">
                  {preview.project_name}
                </CardTitle>
                <CardDescription className="text-sm leading-relaxed text-foreground/80">
                  <strong className="font-medium text-foreground">{preview.inviter_name}</strong> invited{' '}
                  <span className="font-mono text-xs text-foreground">
                    {preview.invited_email || preview.invited_email_masked}
                  </span>{' '}
                  to join as <strong className="font-medium text-foreground">{roleLabel}</strong>.
                </CardDescription>
              </CardHeader>

              <CardContent className="flex flex-col gap-3">
                <div className="flex items-start gap-2.5 rounded-lg border border-border bg-muted/25 p-3 text-xs leading-relaxed text-foreground/80">
                  <ShieldCheckIcon className="mt-0.5 size-4 shrink-0 text-primary" />
                  <span>{roleSummary}</span>
                </div>

                {error && (
                  <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive">
                    {error}
                  </p>
                )}

                {user && preview.email_matches === false && (
                  <div className="flex flex-col gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-foreground">
                    <p className="leading-relaxed">
                      You are signed in as <strong className="font-semibold">{preview.signed_in_email || user.email}</strong>,
                      but this invitation was issued for{' '}
                      <span className="font-mono font-semibold">{preview.invited_email_masked}</span>.
                      Sign in with the invited email address to accept.
                    </p>
                  </div>
                )}
              </CardContent>

              <CardFooter className="flex flex-col gap-2.5">
                {!user ? (
                  <>
                    <Button asChild className="w-full">
                      <Link to={`/login?next=${nextParam}`}>
                        <LogInIcon data-icon="inline-start" />
                        Sign In to Accept
                      </Link>
                    </Button>
                    <Button asChild variant="outline" className="w-full">
                      <Link to={`/signup?next=${nextParam}`}>Create Account</Link>
                    </Button>
                  </>
                ) : preview.email_matches === false ? (
                  <Button
                    type="button"
                    variant="outline"
                    className="w-full"
                    onClick={() => void handleSwitchAccount()}
                  >
                    <LogOutIcon data-icon="inline-start" />
                    Switch Account
                  </Button>
                ) : (
                  <div className="flex w-full items-center gap-2.5">
                    <Button
                      type="button"
                      variant="outline"
                      disabled={acting !== null}
                      onClick={() => void handleDecline()}
                      className="flex-1"
                    >
                      {acting === 'decline' ? 'Declining…' : 'Decline'}
                    </Button>
                    <Button
                      type="button"
                      disabled={acting !== null}
                      onClick={() => void handleAccept()}
                      className="flex-1"
                    >
                      {acting === 'accept' ? 'Joining…' : 'Accept & Open'}
                    </Button>
                  </div>
                )}
              </CardFooter>
            </>
          )}
        </Card>
      </div>
    </div>
  )
}
