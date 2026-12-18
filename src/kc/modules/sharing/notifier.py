"""Pluggable outbound email delivery pipeline for project invitations.

Active default (`INVITE_EMAIL_PROVIDER=none`) uses `NoopInviteNotifier` while in-app Pending
Invites and copyable tokenized invite links deliver invitations immediately. Switching
`INVITE_EMAIL_PROVIDER` to `resend` or `smtp` enables real email dispatch with zero code changes.
"""
from __future__ import annotations

import asyncio
import html
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Literal, Protocol

import httpx

from src.kc.core.config import settings
from src.kc.core.llm import scrub_secrets

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InviteEmailPayload:
    to_email: str
    project_name: str
    role: Literal["edit", "view"]
    inviter_name: str
    inviter_email: str
    invite_url: str
    expires_at_iso: str | None = None


@dataclass(frozen=True)
class DeliveryResult:
    provider: str
    status: Literal["skipped", "sent", "failed"]
    detail: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "provider": self.provider,
            "status": self.status,
            "detail": self.detail,
        }


class InviteNotifier(Protocol):
    async def send_invite(self, payload: InviteEmailPayload) -> DeliveryResult: ...


def _role_label(role: str) -> str:
    return "Editor" if role == "edit" else "Viewer"


def _render_email_bodies(payload: InviteEmailPayload) -> tuple[str, str, str]:
    role_lbl = _role_label(payload.role)
    inviter = payload.inviter_name or payload.inviter_email or "A teammate"
    subject = f"{inviter} invited you to {payload.project_name} on CosmoGraph"
    plain = (
        f"Hi,\n\n"
        f"{inviter} invited you to collaborate on \"{payload.project_name}\" "
        f"as a {role_lbl} on CosmoGraph.\n\n"
        f"Accept your invitation here:\n{payload.invite_url}\n\n"
        f"Sign in with {payload.to_email} to accept or decline this invitation.\n"
    )
    esc_inviter = html.escape(inviter)
    esc_project = html.escape(payload.project_name)
    esc_url = html.escape(payload.invite_url, quote=True)
    esc_email = html.escape(payload.to_email)
    html_body = (
        "<div style=\"font-family:Inter,system-ui,-apple-system,sans-serif;max-width:520px;"
        "margin:0 auto;padding:24px;color:#0f172a;line-height:1.55;\">"
        "<h2 style=\"margin:0 0 12px;font-size:18px;\">You're invited to collaborate</h2>"
        f"<p style=\"margin:0 0 16px;\"><strong>{esc_inviter}</strong> invited you to "
        f"<strong>{esc_project}</strong> as a <strong>{role_lbl}</strong>.</p>"
        f"<p style=\"margin:20px 0;\"><a href=\"{esc_url}\" "
        "style=\"display:inline-block;background:#0ea5e9;color:#ffffff;text-decoration:none;"
        "padding:10px 18px;border-radius:8px;font-weight:600;\">Review Invitation</a></p>"
        f"<p style=\"margin:16px 0 0;font-size:13px;color:#475569;\">"
        f"Sign in with <code>{esc_email}</code> to accept or decline.</p>"
        "</div>"
    )
    return subject, plain, html_body


class NoopInviteNotifier:
    """Default notifier when outbound email is not yet enabled."""

    async def send_invite(self, payload: InviteEmailPayload) -> DeliveryResult:
        return DeliveryResult(
            provider="none",
            status="skipped",
            detail="In-app inbox and shareable invite link active (email provider not configured)",
        )


class ResendInviteNotifier:
    """Dispatches invitation emails via Resend's HTTPS API."""

    def __init__(self, *, api_key: str, from_email: str) -> None:
        self._api_key = api_key
        self._from_email = from_email

    async def send_invite(self, payload: InviteEmailPayload) -> DeliveryResult:
        subject, plain, html_body = _render_email_bodies(payload)
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": self._from_email,
                        "to": [payload.to_email],
                        "subject": subject,
                        "text": plain,
                        "html": html_body,
                    },
                )
            if 200 <= resp.status_code < 300:
                return DeliveryResult(provider="resend", status="sent", detail=None)
            msg = scrub_secrets(resp.text[:240])
            logger.warning("Resend invite email failed (%s): %s", resp.status_code, msg)
            return DeliveryResult(provider="resend", status="failed", detail=f"HTTP {resp.status_code}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Resend invite email error: %s", scrub_secrets(str(exc)))
            return DeliveryResult(provider="resend", status="failed", detail="Email dispatch failed")


class SmtpInviteNotifier:
    """Dispatches invitation emails via standard SMTP (with optional STARTTLS)."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        from_email: str,
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = True,
    ) -> None:
        self._host = host
        self._port = port
        self._from_email = from_email
        self._username = username
        self._password = password
        self._use_tls = use_tls

    def _send_sync(self, payload: InviteEmailPayload) -> None:
        subject, plain, html_body = _render_email_bodies(payload)
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self._from_email
        msg["To"] = payload.to_email
        msg.set_content(plain)
        msg.add_alternative(html_body, subtype="html")
        with smtplib.SMTP(self._host, self._port, timeout=10) as smtp:
            if self._use_tls:
                smtp.starttls()
            if self._username and self._password:
                smtp.login(self._username, self._password)
            smtp.send_message(msg)

    async def send_invite(self, payload: InviteEmailPayload) -> DeliveryResult:
        try:
            await asyncio.to_thread(self._send_sync, payload)
            return DeliveryResult(provider="smtp", status="sent", detail=None)
        except Exception as exc:  # noqa: BLE001
            logger.warning("SMTP invite email error: %s", scrub_secrets(str(exc)))
            return DeliveryResult(provider="smtp", status="failed", detail="SMTP dispatch failed")


def get_invite_notifier() -> InviteNotifier:
    """Instantiate the configured invite email notifier from application settings."""
    provider = (settings.invite_email_provider or "none").strip().lower()
    if provider == "resend" and settings.resend_api_key:
        return ResendInviteNotifier(
            api_key=settings.resend_api_key,
            from_email=settings.invite_email_from,
        )
    if provider == "smtp" and settings.smtp_host:
        return SmtpInviteNotifier(
            host=settings.smtp_host,
            port=int(settings.smtp_port),
            from_email=settings.invite_email_from,
            username=settings.smtp_username,
            password=settings.smtp_password,
            use_tls=bool(settings.smtp_use_tls),
        )
    return NoopInviteNotifier()
