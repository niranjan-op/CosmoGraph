"""Curated free UI/design inspiration catalog + optional live web search helper."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.modules.usage.budget import AppShutdownError
from src.kc.modules.usage.service import QuotaExceededError
from src.kc.modules.websearch.service import (
    WebSearchRestrictedError,
    route_and_execute_web_search,
)

logger = logging.getLogger(__name__)

CURATED_UI_INSPIRATION: list[dict[str, Any]] = [
    {
        "title": "shadcn/ui Blocks — Application & Dashboard Shells",
        "source_library": "shadcn/ui",
        "url": "https://ui.shadcn.com/blocks",
        "category": "dashboard",
        "tags": ["dashboard", "sidebar", "layout", "navigation", "table", "admin", "saas"],
        "why_it_fits": "Copy-pasteable, accessible React + Tailwind blocks (sidebars, data tables, auth, settings) with zero lock-in.",
    },
    {
        "title": "shadcn/ui Charts (Recharts wrappers)",
        "source_library": "shadcn/ui",
        "url": "https://ui.shadcn.com/charts",
        "category": "charts",
        "tags": ["charts", "analytics", "metrics", "dashboard", "visualization"],
        "why_it_fits": "Theme-matched area, bar, radial, and line charts ready for executive and operational metrics.",
    },
    {
        "title": "Origin UI — High-Craft Forms, Inputs & Micro-Patterns",
        "source_library": "Origin UI",
        "url": "https://originui.com/",
        "category": "forms",
        "tags": ["forms", "inputs", "buttons", "auth", "onboarding", "search", "filters"],
        "why_it_fits": "Hundreds of free, copy-ready Tailwind + React UI primitives for polished forms, filters, and steppers.",
    },
    {
        "title": "Magic UI — Landing Pages, Bento Grids & Subtle Motion",
        "source_library": "Magic UI",
        "url": "https://magicui.design/docs/components",
        "category": "landing",
        "tags": ["landing", "hero", "bento", "marketing", "pricing", "showcase"],
        "why_it_fits": "Free animated components and bento layouts built on Tailwind + Framer Motion for crisp product showcases.",
    },
    {
        "title": "Aceternity UI — Interactive Cards & Showcase Layouts",
        "source_library": "Aceternity UI",
        "url": "https://ui.aceternity.com/components",
        "category": "landing",
        "tags": ["landing", "cards", "showcase", "hero", "timeline"],
        "why_it_fits": "Free expressive React + Tailwind components for timelines, comparison cards, and interactive showcases.",
    },
    {
        "title": "Tremor — Data-Heavy Analytics & KPI Dashboards",
        "source_library": "Tremor",
        "url": "https://tremor.so/docs/getting-started/installation",
        "category": "analytics",
        "tags": ["analytics", "kpi", "dashboard", "charts", "table", "finance"],
        "why_it_fits": "Open-source dashboard components tailored for KPI cards, trackers, sparklines, and dense metrics.",
    },
    {
        "title": "Radix UI Primitives — Accessible Unstyled Building Blocks",
        "source_library": "Radix UI",
        "url": "https://www.radix-ui.com/primitives",
        "category": "primitives",
        "tags": ["accessibility", "dialog", "popover", "dropdown", "tabs", "forms"],
        "why_it_fits": "Keyboard-accessible dialogs, menus, tabs, and popovers underpinning shadcn/ui.",
    },
    {
        "title": "Excalidraw — Embedded Collaborative Whiteboard",
        "source_library": "Excalidraw",
        "url": "https://docs.excalidraw.com/docs/@excalidraw/excalidraw/integration",
        "category": "canvas",
        "tags": ["canvas", "whiteboard", "diagram", "drawing", "collaboration"],
        "why_it_fits": "MIT-licensed React canvas for freehand sketching, wireframes, and interactive diagrams.",
    },
    {
        "title": "Cal.com Open Source Scheduling UI Patterns",
        "source_library": "Cal.com OSS",
        "url": "https://cal.com/",
        "category": "booking",
        "tags": ["booking", "calendar", "scheduling", "marketplace", "slots"],
        "why_it_fits": "Reference pattern for availability pickers, timezone handling, and instant vs. approval booking flows.",
    },
    {
        "title": "Land-book — Curated Real-World Web Design Gallery",
        "source_library": "Land-book",
        "url": "https://land-book.com/",
        "category": "gallery",
        "tags": ["inspiration", "landing", "saas", "ecommerce", "portfolio", "visual"],
        "why_it_fits": "Great place for users to browse live production websites for layout, typography, and color inspiration.",
    },
]


def search_curated_inspiration(
    query: str,
    *,
    tags: list[str] | None = None,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Rank curated free UI libraries & reference patterns by keyword and tag overlap."""
    clean_q = (query or "").strip().lower()
    terms = {tok for tok in clean_q.replace("/", " ").replace("-", " ").split() if len(tok) > 1}
    tag_set = {t.strip().lower() for t in (tags or []) if t and t.strip()}

    scored: list[tuple[int, dict[str, Any]]] = []
    for item in CURATED_UI_INSPIRATION:
        item_tags = {str(t).lower() for t in item["tags"]}
        haystack = " ".join(
            [
                str(item["title"]).lower(),
                str(item["source_library"]).lower(),
                str(item["category"]).lower(),
                str(item["why_it_fits"]).lower(),
                " ".join(item_tags),
            ]
        )
        score = 0
        for t in tag_set:
            if t in item_tags:
                score += 4
            elif t in haystack:
                score += 2
        for term in terms:
            if term in item_tags:
                score += 3
            elif term in haystack:
                score += 1
        scored.append((score, dict(item)))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["title"]))
    # Always return top matches (even if score == 0, return general foundational UI kits)
    return [item for _score, item in scored[: max(1, min(limit, 8))]]


async def search_inspiration_and_examples(
    *,
    session: AsyncSession | None,
    user_uuid: str,
    project_uuid: str,
    query: str,
    tags: list[str] | None = None,
    include_web: bool = True,
    mode: str = "managed",
    serp_api_key: str | None = None,
    search_limits_override: dict[str, int] | None = None,
    limit: int = 4,
) -> dict[str, Any]:
    """Search curated UI components plus optional live web search for real-world product/design examples."""
    curated = search_curated_inspiration(query, tags=tags, limit=limit)
    web_results: list[dict[str, Any]] = []
    web_status = "skipped"

    if include_web and session is not None and query.strip():
        try:
            res = await route_and_execute_web_search(
                session=session,
                user_uuid=user_uuid,
                project_uuid=project_uuid,
                query=query.strip(),
                mode="byok" if mode == "byok" else "managed",
                serp_api_key=serp_api_key,
                search_limits_override=search_limits_override,
            )
            raw_items = list(res.get("results") or [])
            for item in raw_items[:limit]:
                if isinstance(item, dict) and item.get("url"):
                    web_results.append(
                        {
                            "title": str(item.get("title") or item.get("url")),
                            "url": str(item.get("url")),
                            "snippet": str(item.get("snippet") or item.get("content") or "")[:240],
                            "source": str(res.get("source") or "web"),
                        }
                    )
            web_status = "ok"
        except (WebSearchRestrictedError, QuotaExceededError, AppShutdownError) as exc:
            web_status = f"unavailable:{type(exc).__name__}"
        except Exception as exc:  # noqa: BLE001
            logger.debug("Canvas web inspiration search degraded gracefully: %s", exc)
            web_status = "error"

    return {
        "curated": curated,
        "web_results": web_results,
        "web_status": web_status,
    }
