import React, { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import {
  BellIcon,
  CheckIcon,
  InboxIcon,
  RefreshCwIcon,
  XIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  acceptMyInviteApi,
  declineMyInviteApi,
  fetchMyPendingInvitesApi,
  getEffectiveIdToken,
  type PendingUserInviteApiRecord,
} from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'

interface InviteNotificationsPopoverProps {
  theme: 'dark' | 'light'
  onInviteAccepted?: (projectUuid: string) => void | Promise<void>
  className?: string
}

const POLL_INTERVAL_MS = 45_000

export function InviteNotificationsPopover({
  theme,
  onInviteAccepted,
  className,
}: InviteNotificationsPopoverProps): React.ReactElement | null {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [invites, setInvites] = useState<PendingUserInviteApiRecord[]>([])
  const [loading, setLoading] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const idToken = user ? getEffectiveIdToken(user.idToken) : ''

  const loadInvites = useCallback(
    async (silent = true) => {
      if (!idToken) return
      if (!silent) setLoading(true)
      try {
        const rows = await fetchMyPendingInvitesApi(idToken)
        setInvites(rows)
        if (!silent) setError(null)
      } catch (err) {
        if (!silent) {
          setError(err instanceof Error ? err.message : 'Failed to load invitations')
        }
      } finally {
        if (!silent) setLoading(false)
      }
    },
    [idToken],
  )

  useEffect(() => {
    if (!idToken) return
    void loadInvites(true)

    const onFocus = () => {
      if (document.visibilityState === 'visible') {
        void loadInvites(true)
      }
    }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onFocus)
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        void loadInvites(true)
      }
    }, POLL_INTERVAL_MS)

    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onFocus)
      window.clearInterval(timer)
    }
  }, [idToken, loadInvites])

  if (!user || !idToken) return null

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    if (nextOpen) {
      setError(null)
      void loadInvites(false)
    }
  }

  const handleAccept = async (inv: PendingUserInviteApiRecord) => {
    setBusyId(inv.invite_uuid)
    setError(null)
    try {
      const res = await acceptMyInviteApi(idToken, inv.invite_uuid)
      setInvites((prev) => prev.filter((item) => item.invite_uuid !== inv.invite_uuid))
      setOpen(false)
      await onInviteAccepted?.(res.project_uuid)
      navigate(`/projects/${res.project_uuid}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not accept invitation')
    } finally {
      setBusyId(null)
    }
  }

  const handleDecline = async (inv: PendingUserInviteApiRecord) => {
    setBusyId(inv.invite_uuid)
    setError(null)
    try {
      await declineMyInviteApi(idToken, inv.invite_uuid)
      setInvites((prev) => prev.filter((item) => item.invite_uuid !== inv.invite_uuid))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not decline invitation')
    } finally {
      setBusyId(null)
    }
  }

  const count = invites.length

  return (
    <DropdownMenu open={open} onOpenChange={handleOpenChange}>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={
            count > 0
              ? `Notifications (${count} pending invitation${count === 1 ? '' : 's'})`
              : 'Notifications'
          }
          title={
            count > 0
              ? `${count} pending project invitation${count === 1 ? '' : 's'}`
              : 'Notifications'
          }
          data-testid="kc-notifications-trigger"
          className={cn(
            'relative rounded-lg text-foreground/80 hover:bg-card hover:text-foreground',
            className,
          )}
        >
          <BellIcon className="size-4" />
          {count > 0 && (
            <span
              data-testid="kc-notifications-dot"
              aria-hidden="true"
              className="absolute right-1.5 top-1.5 flex size-2"
            >
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-red-500 opacity-70 motion-reduce:hidden" />
              <span className="relative inline-flex size-2 rounded-full bg-red-500 ring-2 ring-background" />
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>

      <DropdownMenuContent
        align="end"
        sideOffset={8}
        data-workspace-theme={theme}
        className="w-[min(22rem,calc(100vw-1.5rem))] rounded-xl border border-border bg-card p-0 text-foreground shadow-elevated"
      >
        <div className="flex items-center justify-between border-b border-border/80 px-3.5 py-2.5">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold tracking-tight text-foreground">
              Notifications
            </span>
            {count > 0 && (
              <Badge
                variant="secondary"
                className="h-5 rounded-full bg-red-500/15 px-1.5 text-[11px] font-semibold tabular-nums text-red-500"
              >
                {count}
              </Badge>
            )}
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            disabled={loading}
            onClick={() => void loadInvites(false)}
            aria-label="Refresh notifications"
            className="text-foreground/70 hover:text-foreground"
          >
            <RefreshCwIcon className={cn('size-3.5', loading && 'animate-spin')} />
          </Button>
        </div>

        {error && (
          <div className="border-b border-destructive/30 bg-destructive/10 px-3.5 py-2 text-xs font-medium text-destructive">
            {error}
          </div>
        )}

        <div className="max-h-80 overflow-y-auto p-2">
          {loading && count === 0 ? (
            <div className="flex items-center justify-center py-8 text-xs text-muted-foreground">
              Checking invitations…
            </div>
          ) : count === 0 ? (
            <div className="flex flex-col items-center gap-1.5 px-4 py-8 text-center">
              <InboxIcon className="size-5 text-muted-foreground/70" />
              <p className="text-xs font-medium text-foreground/85">No pending invitations</p>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                Workspace invitations sent to your email will appear here.
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {invites.map((inv) => {
                const busy = busyId === inv.invite_uuid
                return (
                  <div
                    key={inv.invite_uuid}
                    className="flex flex-col gap-2.5 rounded-lg border border-border/80 bg-muted/25 p-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                        <span className="truncate text-sm font-semibold text-foreground">
                          {inv.project_name}
                        </span>
                        <span className="text-xs text-foreground/75">
                          Invited by{' '}
                          <span className="font-medium text-foreground">
                            {inv.inviter_name || inv.inviter_email || 'Workspace owner'}
                          </span>
                        </span>
                        {inv.expires_at && (
                          <span className="text-[11px] text-muted-foreground">
                            Expires {new Date(inv.expires_at).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                      <Badge
                        variant="outline"
                        className="shrink-0 px-2 py-0.5 text-[11px] font-medium"
                      >
                        {inv.role === 'edit' ? 'Editor' : 'Viewer'}
                      </Badge>
                    </div>
                    <div className="flex items-center justify-end gap-1.5">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleDecline(inv)}
                        className="h-7 gap-1 px-2.5 text-xs"
                      >
                        <XIcon className="size-3" />
                        Decline
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleAccept(inv)}
                        className="h-7 gap-1 px-2.5 text-xs"
                      >
                        <CheckIcon className="size-3" />
                        {busy ? 'Joining…' : 'Accept'}
                      </Button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
