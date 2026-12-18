import React, { useCallback, useEffect, useState } from 'react'
import {
  CheckCircle2Icon,
  CrownIcon,
  Link2Icon,
  LogOutIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  Trash2Icon,
  UserPlusIcon,
} from 'lucide-react'
import { ConfirmDialog } from '@/components/shared/ConfirmDialog'
import { CopyButton } from '@/components/shared/CopyButton'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  createProjectInviteApi,
  deleteProjectInviteApi,
  fetchProjectAccessApi,
  leaveProjectApi,
  removeProjectMemberApi,
  resendProjectInviteApi,
  transferProjectOwnershipApi,
  updateProjectInviteRoleApi,
  updateProjectMemberRoleApi,
  type ProjectAccessApiRecord,
  type ProjectInviteApiRecord,
  type ProjectMemberApiRecord,
} from '@/lib/api'
import type { InviteRole, MemberRole } from '@/lib/workspaceStore'

interface ManageAccessDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  theme: 'dark' | 'light'
  idToken: string | null
  projectId: string
  projectName: string
  fallbackRole?: MemberRole
  onAccessChanged?: (access: ProjectAccessApiRecord) => void
  onLeftProject?: () => void
}

const ROLE_DESCRIPTIONS: Record<MemberRole, string> = {
  owner: 'Full access — manage members, roles, invites, content, and workspace deletion.',
  edit: 'Editor access — upload sources, chat, edit canvas boards, graph, and run research.',
  view: 'Read-only access — view sources, conversations, canvas, graph, and export files.',
}

function roleLabel(role: MemberRole | InviteRole): string {
  if (role === 'owner') return 'Owner'
  return role === 'edit' ? 'Editor' : 'Viewer'
}

export function ManageAccessDialog({
  open,
  onOpenChange,
  theme,
  idToken,
  projectId,
  projectName,
  fallbackRole = 'owner',
  onAccessChanged,
  onLeftProject,
}: ManageAccessDialogProps): React.ReactElement {
  const [access, setAccess] = useState<ProjectAccessApiRecord | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<InviteRole>('edit')
  const [submitting, setSubmitting] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [freshInviteLink, setFreshInviteLink] = useState<{
    email: string
    url: string
    emailSent: boolean
  } | null>(null)
  const [confirmAction, setConfirmAction] = useState<
    | { kind: 'remove_member'; member: ProjectMemberApiRecord }
    | { kind: 'revoke_invite'; invite: ProjectInviteApiRecord }
    | { kind: 'transfer_owner'; member: ProjectMemberApiRecord }
    | { kind: 'leave_project' }
    | null
  >(null)

  const effectiveRole: MemberRole = access?.caller_role ?? fallbackRole
  const isOwner = effectiveRole === 'owner'

  const loadAccess = useCallback(async () => {
    if (!idToken || !projectId) return
    setLoading(true)
    setError(null)
    try {
      const data = await fetchProjectAccessApi(idToken, projectId)
      setAccess(data)
      onAccessChanged?.(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load project access')
    } finally {
      setLoading(false)
    }
  }, [idToken, onAccessChanged, projectId])

  useEffect(() => {
    if (open) {
      setFreshInviteLink(null)
      setError(null)
      void loadAccess()
    }
  }, [open, loadAccess])

  const handleInviteSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!idToken || !isOwner) return
    const trimmed = inviteEmail.trim().toLowerCase()
    if (!trimmed || !trimmed.includes('@')) {
      setError('Enter a valid collaborator email address.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const created = await createProjectInviteApi(idToken, projectId, trimmed, inviteRole)
      setInviteEmail('')
      if (created.invite_url) {
        setFreshInviteLink({
          email: created.email,
          url: created.invite_url,
          emailSent: created.delivery?.status === 'sent',
        })
      }
      await loadAccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create invitation')
    } finally {
      setSubmitting(false)
    }
  }

  const handleChangeMemberRole = async (member: ProjectMemberApiRecord, nextRole: InviteRole) => {
    if (!idToken || !isOwner || member.role === nextRole) return
    setBusyId(`member:${member.user_uuid}`)
    setError(null)
    try {
      await updateProjectMemberRoleApi(idToken, projectId, member.user_uuid, nextRole)
      await loadAccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update role')
    } finally {
      setBusyId(null)
    }
  }

  const handleChangeInviteRole = async (invite: ProjectInviteApiRecord, nextRole: InviteRole) => {
    if (!idToken || !isOwner || invite.role === nextRole) return
    setBusyId(`invite:${invite.invite_uuid}`)
    setError(null)
    try {
      await updateProjectInviteRoleApi(idToken, projectId, invite.invite_uuid, nextRole)
      await loadAccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update invite role')
    } finally {
      setBusyId(null)
    }
  }

  const handleResendInvite = async (invite: ProjectInviteApiRecord) => {
    if (!idToken || !isOwner) return
    setBusyId(`resend:${invite.invite_uuid}`)
    setError(null)
    try {
      const updated = await resendProjectInviteApi(idToken, projectId, invite.invite_uuid)
      if (updated.invite_url) {
        setFreshInviteLink({
          email: updated.email,
          url: updated.invite_url,
          emailSent: updated.delivery?.status === 'sent',
        })
      }
      await loadAccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to refresh invite link')
    } finally {
      setBusyId(null)
    }
  }

  const executeConfirmedAction = async () => {
    if (!confirmAction || !idToken) return
    const action = confirmAction
    setConfirmAction(null)
    setError(null)
    try {
      if (action.kind === 'remove_member') {
        setBusyId(`member:${action.member.user_uuid}`)
        await removeProjectMemberApi(idToken, projectId, action.member.user_uuid)
        await loadAccess()
      } else if (action.kind === 'revoke_invite') {
        setBusyId(`invite:${action.invite.invite_uuid}`)
        await deleteProjectInviteApi(idToken, projectId, action.invite.invite_uuid)
        await loadAccess()
      } else if (action.kind === 'transfer_owner') {
        setBusyId(`member:${action.member.user_uuid}`)
        await transferProjectOwnershipApi(idToken, projectId, action.member.user_uuid)
        await loadAccess()
      } else if (action.kind === 'leave_project') {
        setBusyId('leave')
        await leaveProjectApi(idToken, projectId)
        onOpenChange(false)
        onLeftProject?.()
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed')
    } finally {
      setBusyId(null)
    }
  }

  const seatsUsed = access?.seats_used ?? 1
  const maxMembers = access?.max_members ?? 4
  const members = access?.members ?? []
  const invites = access?.invites ?? []
  const atCapacity = seatsUsed >= maxMembers

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent
          data-workspace-theme={theme}
          className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-xl"
        >
          <DialogHeader className="gap-1.5">
            <DialogTitle className="flex items-center gap-2 text-lg font-semibold tracking-tight text-foreground">
              <span>Manage Access</span>
              <Badge variant="secondary" className="px-2 py-0.5 text-xs font-medium">
                {roleLabel(effectiveRole)}
              </Badge>
            </DialogTitle>
            <DialogDescription className="text-sm leading-relaxed text-foreground/80">
              {ROLE_DESCRIPTIONS[effectiveRole]}
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col gap-5">
            {/* Owner-only Invite Form */}
            {isOwner && (
              <form onSubmit={handleInviteSubmit} className="flex flex-col gap-3">
                <FieldGroup>
                  <Field className="gap-2">
                    <FieldLabel
                      htmlFor="manage-access-invite-email"
                      className="text-sm font-medium text-foreground"
                    >
                      Invite Collaborator by Email
                    </FieldLabel>
                    <div className="flex flex-col gap-2 sm:flex-row">
                      <Input
                        id="manage-access-invite-email"
                        type="email"
                        placeholder="teammate@company.com"
                        value={inviteEmail}
                        onChange={(e) => {
                          setInviteEmail(e.target.value)
                          if (error) setError(null)
                        }}
                        disabled={submitting || atCapacity}
                        className="h-9 flex-1 text-sm text-foreground placeholder:text-foreground/50"
                      />
                      <div className="flex items-center gap-2">
                        <Select
                          value={inviteRole}
                          onValueChange={(v) => setInviteRole(v as InviteRole)}
                          disabled={submitting || atCapacity}
                        >
                          <SelectTrigger
                            className="h-9 w-full text-sm font-medium text-foreground sm:w-28"
                            aria-label="Invite role"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent data-workspace-theme={theme}>
                            <SelectGroup>
                              <SelectItem value="edit">Editor</SelectItem>
                              <SelectItem value="view">Viewer</SelectItem>
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                        <Button
                          type="submit"
                          size="sm"
                          disabled={submitting || atCapacity || !inviteEmail.trim()}
                          className="h-9 shrink-0 px-3.5 text-sm font-medium"
                        >
                          <UserPlusIcon data-icon="inline-start" />
                          {submitting ? 'Inviting…' : 'Invite'}
                        </Button>
                      </div>
                    </div>
                    {atCapacity && (
                      <p className="text-xs text-muted-foreground">
                        All {maxMembers} seats are in use. Revoke a pending invite or remove a member to invite someone else.
                      </p>
                    )}
                  </Field>
                </FieldGroup>
              </form>
            )}

            {/* Freshly generated copyable invite link banner */}
            {freshInviteLink && (
              <div className="flex flex-col gap-2 rounded-xl border border-primary/35 bg-primary/8 p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-medium text-foreground">
                    <CheckCircle2Icon className="size-4 shrink-0 text-primary" />
                    <span>
                      Invitation ready for <strong className="font-semibold">{freshInviteLink.email}</strong>
                    </span>
                  </div>
                  <Badge variant="outline" className="shrink-0 text-[11px]">
                    {freshInviteLink.emailSent ? 'Email sent' : 'In-app + Link'}
                  </Badge>
                </div>
                <p className="text-xs leading-relaxed text-foreground/75">
                  They will see this invite automatically when signed in with{' '}
                  <span className="font-medium text-foreground">{freshInviteLink.email}</span>, or you can copy and send this private invite link directly:
                </p>
                <div className="flex items-center gap-2">
                  <Input
                    readOnly
                    value={freshInviteLink.url}
                    aria-label="Private invitation link"
                    className="h-8 flex-1 bg-background/80 font-mono text-xs text-foreground"
                    onFocus={(e) => e.currentTarget.select()}
                  />
                  <CopyButton
                    value={freshInviteLink.url}
                    label="Copy link"
                    copiedLabel="Copied"
                    showLabel
                  />
                </div>
              </div>
            )}

            {error && (
              <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive">
                {error}
              </p>
            )}

            {/* Active Members */}
            <div className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-foreground/80">
                  Members ({members.length})
                </span>
                <span className="text-xs font-medium tabular-nums text-foreground/75">
                  {seatsUsed} of {maxMembers} seats used
                </span>
              </div>
              <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/25 p-2.5">
                {loading && members.length === 0 ? (
                  <p className="px-2 py-3 text-center text-xs text-muted-foreground">
                    Loading workspace members…
                  </p>
                ) : (
                  members.map((member) => {
                    const rowBusy = busyId === `member:${member.user_uuid}`
                    return (
                      <div
                        key={member.user_uuid}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border/70 bg-card px-3.5 py-2.5"
                      >
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-sm font-medium text-foreground">
                              {member.display_name || member.email}
                            </span>
                            {member.is_self && (
                              <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                                You
                              </Badge>
                            )}
                          </div>
                          <span className="truncate text-xs text-foreground/70">{member.email}</span>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          {member.role === 'owner' ? (
                            <Badge
                              variant="secondary"
                              className="gap-1 px-2.5 py-0.5 text-xs font-medium text-foreground"
                            >
                              <CrownIcon className="size-3 text-primary" />
                              Owner
                            </Badge>
                          ) : isOwner ? (
                            <>
                              <Select
                                value={member.role}
                                disabled={rowBusy}
                                onValueChange={(v) =>
                                  void handleChangeMemberRole(member, v as InviteRole)
                                }
                              >
                                <SelectTrigger
                                  className="h-8 w-24 text-xs font-medium text-foreground"
                                  aria-label={`Role for ${member.email}`}
                                >
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent data-workspace-theme={theme}>
                                  <SelectGroup>
                                    <SelectItem value="edit">Editor</SelectItem>
                                    <SelectItem value="view">Viewer</SelectItem>
                                  </SelectGroup>
                                </SelectContent>
                              </Select>
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon-xs"
                                disabled={rowBusy}
                                title={`Transfer ownership to ${member.email}`}
                                aria-label={`Transfer ownership to ${member.email}`}
                                onClick={() => setConfirmAction({ kind: 'transfer_owner', member })}
                                className="text-foreground/70 hover:text-primary"
                              >
                                <CrownIcon />
                              </Button>
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon-xs"
                                disabled={rowBusy}
                                title={`Remove ${member.email}`}
                                aria-label={`Remove ${member.email}`}
                                onClick={() => setConfirmAction({ kind: 'remove_member', member })}
                                className="text-foreground/70 hover:text-destructive"
                              >
                                <Trash2Icon />
                              </Button>
                            </>
                          ) : (
                            <Badge variant="outline" className="px-2.5 py-0.5 text-xs font-medium">
                              {roleLabel(member.role)}
                            </Badge>
                          )}
                        </div>
                      </div>
                    )
                  })
                )}
              </div>
            </div>

            {/* Pending Invitations (Owner view) */}
            {isOwner && invites.length > 0 && (
              <div className="flex flex-col gap-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-foreground/80">
                  Pending Invitations ({invites.length})
                </span>
                <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/25 p-2.5">
                  {invites.map((inv) => {
                    const rowBusy =
                      busyId === `invite:${inv.invite_uuid}` ||
                      busyId === `resend:${inv.invite_uuid}`
                    const expired = Boolean(inv.is_expired || inv.status === 'expired')
                    return (
                      <div
                        key={inv.invite_uuid}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border/70 bg-card px-3.5 py-2.5"
                      >
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span className="truncate text-sm font-medium text-foreground">
                            {inv.email}
                          </span>
                          <span className="text-xs text-foreground/70">
                            {expired ? (
                              <span className="font-medium text-amber-500">Expired — resend to renew</span>
                            ) : inv.expires_at ? (
                              `Pending · expires ${new Date(inv.expires_at).toLocaleDateString()}`
                            ) : (
                              'Pending invite'
                            )}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {!expired && (
                            <Select
                              value={inv.role}
                              disabled={rowBusy}
                              onValueChange={(v) =>
                                void handleChangeInviteRole(inv, v as InviteRole)
                              }
                            >
                              <SelectTrigger
                                className="h-8 w-24 text-xs font-medium text-foreground"
                                aria-label={`Pending role for ${inv.email}`}
                              >
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent data-workspace-theme={theme}>
                                <SelectGroup>
                                  <SelectItem value="edit">Editor</SelectItem>
                                  <SelectItem value="view">Viewer</SelectItem>
                                </SelectGroup>
                              </SelectContent>
                            </Select>
                          )}
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={rowBusy}
                            onClick={() => void handleResendInvite(inv)}
                            className="h-8 gap-1 px-2 text-xs"
                            title="Generate a fresh invite link and reset expiry"
                          >
                            {busyId === `resend:${inv.invite_uuid}` ? (
                              <RefreshCwIcon className="size-3.5 animate-spin" />
                            ) : (
                              <Link2Icon className="size-3.5" />
                            )}
                            <span>{expired ? 'Renew' : 'New Link'}</span>
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            disabled={rowBusy}
                            onClick={() => setConfirmAction({ kind: 'revoke_invite', invite: inv })}
                            aria-label={`Revoke invite for ${inv.email}`}
                            className="text-foreground/70 hover:text-destructive"
                          >
                            <Trash2Icon />
                          </Button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Role Legend */}
            <div className="flex items-start gap-2 rounded-lg border border-border/70 bg-muted/20 px-3 py-2.5 text-xs text-foreground/75">
              <ShieldCheckIcon className="mt-0.5 size-4 shrink-0 text-primary" />
              <div className="flex flex-col gap-0.5 leading-relaxed">
                <span>
                  <strong className="font-medium text-foreground">Owner:</strong> manages members, roles, invites, and deletion.
                </span>
                <span>
                  <strong className="font-medium text-foreground">Editor:</strong> uploads docs, chats, edits canvas/graph, and runs research.
                </span>
                <span>
                  <strong className="font-medium text-foreground">Viewer:</strong> read-only access with export downloads.
                </span>
              </div>
            </div>
          </div>

          <DialogFooter className="flex-row items-center justify-between gap-2 sm:justify-between">
            <div>
              {!isOwner && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busyId === 'leave'}
                  onClick={() => setConfirmAction({ kind: 'leave_project' })}
                  className="text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                >
                  <LogOutIcon data-icon="inline-start" />
                  Leave Project
                </Button>
              )}
            </div>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              className="text-sm font-medium"
            >
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={confirmAction !== null}
        onOpenChange={(next) => {
          if (!next) setConfirmAction(null)
        }}
        theme={theme}
        variant={confirmAction?.kind !== 'transfer_owner' ? 'destructive' : 'default'}
        title={
          confirmAction?.kind === 'remove_member'
            ? `Remove ${confirmAction.member.email}?`
            : confirmAction?.kind === 'revoke_invite'
              ? `Revoke invitation for ${confirmAction.invite.email}?`
              : confirmAction?.kind === 'transfer_owner'
                ? `Transfer ownership to ${confirmAction.member.email}?`
                : `Leave "${projectName}"?`
        }
        description={
          confirmAction?.kind === 'remove_member'
            ? 'They will immediately lose access to this workspace, its documents, boards, and shared conversations.'
            : confirmAction?.kind === 'revoke_invite'
              ? 'Their pending invitation and shareable link will stop working immediately.'
              : confirmAction?.kind === 'transfer_owner'
                ? 'They will become the workspace Owner and your role will change to Editor. Only the new Owner can transfer ownership back.'
                : 'You will lose access to this workspace unless an Owner invites you again.'
        }
        confirmLabel={
          confirmAction?.kind === 'remove_member'
            ? 'Remove Member'
            : confirmAction?.kind === 'revoke_invite'
              ? 'Revoke Invite'
              : confirmAction?.kind === 'transfer_owner'
                ? 'Transfer Ownership'
                : 'Leave Project'
        }
        onConfirm={() => void executeConfirmedAction()}
      />
    </>
  )
}
