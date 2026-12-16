import type {
  BuiltKnowledgeGraph,
  ColorMode,
  GraphNode,
  GraphThemePalette,
} from './types.ts';

export interface ColorMaps {
  sourceDocIndex: Map<string, number>;
  entityTypeIndex: Map<string, number>;
  hasNamedSourceDocs: boolean;
}

export interface SpriteEntry {
  canvas: HTMLCanvasElement;
  logicalSize: number;
}

const MAX_CACHE_ENTRIES = 480;

export const DEPTH_BUCKET_OPACITIES = [0.4, 0.52, 0.65, 0.78, 0.9, 1.0] as const;

const DARK_PALETTE: GraphThemePalette = {
  isDark: true,
  canvasBg: '#070614',
  dotGridColor: 'rgba(142, 197, 255, 0.10)',
  cardBg: '#0b071e',
  border: 'rgba(211, 184, 255, 0.16)',
  text: '#f6f7ff',
  textMuted: '#b8b3d6',
  textFaint: '#767194',
  edgeBase: 'rgba(142, 197, 255, 0.24)',
  edgeHighlight: '#38bdf8',
  haloActive: '#38bdf8',
  haloHover: '#c084fc',
  haloMatch: '#fbbf24',
  shadowCoreHex: '#06080e',
  clusterPalette: [
    '#38BDF8',
    '#2DD4BF',
    '#FBBF24',
    '#818CF8',
    '#C084FC',
    '#FB7185',
    '#60A5FA',
    '#34D399',
  ],
};

const LIGHT_PALETTE: GraphThemePalette = {
  isDark: false,
  canvasBg: '#f8f9fc',
  dotGridColor: 'rgba(15, 23, 42, 0.08)',
  cardBg: '#ffffff',
  border: 'rgba(15, 23, 42, 0.12)',
  text: '#0f172a',
  textMuted: '#475569',
  textFaint: '#94a3b8',
  edgeBase: 'rgba(51, 65, 85, 0.22)',
  edgeHighlight: '#0284c7',
  haloActive: '#0284c7',
  haloHover: '#7c3aed',
  haloMatch: '#d97706',
  shadowCoreHex: '#1a2233',
  clusterPalette: [
    '#0284C7',
    '#0D9488',
    '#D97706',
    '#4F46E5',
    '#9333EA',
    '#E11D48',
    '#2563EB',
    '#059669',
  ],
};

/**
 * Returns the CosmoGraph knowledge-graph color palette for the active theme.
 */
export function getGraphThemePalette(theme: 'dark' | 'light'): GraphThemePalette {
  return theme === 'light' ? LIGHT_PALETTE : DARK_PALETTE;
}

function parseHexRgb(hex: string): [number, number, number] {
  const clean = hex.trim().replace(/^#/, '');
  if (clean.length === 3) {
    const r = Number.parseInt(clean[0] + clean[0], 16);
    const g = Number.parseInt(clean[1] + clean[1], 16);
    const b = Number.parseInt(clean[2] + clean[2], 16);
    return [
      Number.isNaN(r) ? 0 : r,
      Number.isNaN(g) ? 0 : g,
      Number.isNaN(b) ? 0 : b,
    ];
  }
  const r = Number.parseInt(clean.slice(0, 2), 16);
  const g = Number.parseInt(clean.slice(2, 4), 16);
  const b = Number.parseInt(clean.slice(4, 6), 16);
  return [
    Number.isNaN(r) ? 0 : r,
    Number.isNaN(g) ? 0 : g,
    Number.isNaN(b) ? 0 : b,
  ];
}

function toHexByte(value: number): string {
  const clamped = Math.max(0, Math.min(255, Math.round(value)));
  return clamped.toString(16).padStart(2, '0');
}

/**
 * Linearly blends two `#rrggbb` (or `#rgb`) hex colors with `t` clamped to `[0, 1]`.
 */
export function blendHex(hexA: string, hexB: string, t: number): string {
  const ratio = Number.isFinite(t) ? Math.max(0, Math.min(1, t)) : 0;
  const [r1, g1, b1] = parseHexRgb(hexA);
  const [r2, g2, b2] = parseHexRgb(hexB);
  const r = r1 + (r2 - r1) * ratio;
  const g = g1 + (g2 - g1) * ratio;
  const b = b1 + (b2 - b1) * ratio;
  return `#${toHexByte(r)}${toHexByte(g)}${toHexByte(b)}`;
}

/**
 * Converts a hex color into an `rgba(r, g, b, a)` CSS color string.
 */
export function hexToRgba(hex: string, alpha: number): string {
  const [r, g, b] = parseHexRgb(hex);
  const a = Number.isFinite(alpha) ? Math.max(0, Math.min(1, alpha)) : 1;
  return `rgba(${r}, ${g}, ${b}, ${a.toFixed(3)})`;
}

/**
 * Builds deterministic index lookup maps from a built graph for semantic color modes.
 */
export function buildColorMaps(graph: BuiltKnowledgeGraph): ColorMaps {
  const sourceDocIndex = new Map<string, number>();
  for (let i = 0; i < graph.sourceDocOrder.length; i++) {
    sourceDocIndex.set(graph.sourceDocOrder[i], i);
  }

  const entityTypeIndex = new Map<string, number>();
  for (let i = 0; i < graph.entityTypeOrder.length; i++) {
    entityTypeIndex.set(graph.entityTypeOrder[i], i);
  }

  return {
    sourceDocIndex,
    entityTypeIndex,
    hasNamedSourceDocs: graph.sourceDocOrder.length > 0,
  };
}

/**
 * Resolves a node's fill color under the active semantic `ColorMode`.
 */
export function resolveNodeColor(
  node: GraphNode,
  colorMode: ColorMode,
  palette: GraphThemePalette,
  colorMaps: ColorMaps,
): string {
  const swatches = palette.clusterPalette;
  switch (colorMode) {
    case 'hierarchy':
      return node.tier === 0
        ? swatches[2]
        : node.tier === 1
          ? swatches[1]
          : node.tier === 2
            ? swatches[3]
            : palette.textFaint;
    case 'type': {
      const idx = colorMaps.entityTypeIndex.get(node.type);
      return idx !== undefined
        ? swatches[idx % swatches.length]
        : swatches[0];
    }
    case 'source': {
      if (node.primarySourceDocId !== null) {
        const idx = colorMaps.sourceDocIndex.get(node.primarySourceDocId);
        if (idx !== undefined) {
          return swatches[idx % swatches.length];
        }
      }
      return colorMaps.hasNamedSourceDocs ? palette.textFaint : swatches[0];
    }
    case 'topics':
      return node.community >= 0
        ? swatches[node.community % swatches.length]
        : palette.textFaint;
  }
}

function createOffscreenCanvas(
  logicalSize: number,
  dpr: number,
): { canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D } | null {
  if (typeof document === 'undefined') {
    return null;
  }
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.ceil(logicalSize * dpr));
  canvas.height = Math.max(1, Math.ceil(logicalSize * dpr));
  const ctx = canvas.getContext('2d');
  if (!ctx) {
    return null;
  }
  return { canvas, ctx };
}

function render2DNodeSprite(
  r: number,
  fillHex: string,
  palette: GraphThemePalette,
  dpr: number,
): SpriteEntry | null {
  const pad = 3;
  const logicalSize = (r + pad) * 2;
  const surface = createOffscreenCanvas(logicalSize, dpr);
  if (!surface) return null;

  const { canvas, ctx } = surface;
  const center = logicalSize / 2;

  ctx.save();
  ctx.scale(dpr, dpr);

  ctx.beginPath();
  ctx.arc(center, center, r, 0, Math.PI * 2);
  ctx.fillStyle = fillHex;
  ctx.fill();

  ctx.lineWidth = 1.5;
  ctx.strokeStyle = palette.cardBg;
  ctx.stroke();

  ctx.restore();
  return { canvas, logicalSize };
}

function drawMatteCeramicSphere(
  ctx: CanvasRenderingContext2D,
  center: number,
  r: number,
  fillHex: string,
  depthAlpha: number,
  palette: GraphThemePalette,
): void {
  const isDark = palette.isDark;

  // 1. Offset soft drop shadow (+0.24r, +0.34r)
  ctx.save();
  const shadowOpacity = (isDark ? 0.5 : 0.24) * (0.55 + 0.45 * depthAlpha);
  ctx.shadowColor = hexToRgba(palette.shadowCoreHex, shadowOpacity);
  ctx.shadowBlur = Math.max(1.5, 0.22 * r);
  ctx.shadowOffsetX = 0.24 * r;
  ctx.shadowOffsetY = 0.34 * r;
  ctx.beginPath();
  ctx.arc(center, center, r * 0.96, 0, Math.PI * 2);
  ctx.fillStyle = hexToRgba(palette.shadowCoreHex, isDark ? 0.45 : 0.18);
  ctx.fill();
  ctx.restore();

  // 2. Clipped matte-ceramic spherical shading layers
  ctx.save();
  ctx.beginPath();
  ctx.arc(center, center, r, 0, Math.PI * 2);
  ctx.clip();

  // Base core-shadow -> midtone -> upper-left diffuse highlight
  const diffuseHighlight = blendHex(fillHex, '#ffffff', isDark ? 0.42 : 0.48);
  const bodyShadow = blendHex(fillHex, palette.shadowCoreHex, isDark ? 0.52 : 0.38);
  const deepCore = blendHex(fillHex, palette.shadowCoreHex, isDark ? 0.8 : 0.64);

  const baseGrad = ctx.createRadialGradient(
    center - 0.32 * r,
    center - 0.34 * r,
    0.05 * r,
    center + 0.04 * r,
    center + 0.06 * r,
    1.08 * r,
  );
  baseGrad.addColorStop(0, diffuseHighlight);
  baseGrad.addColorStop(0.36, fillHex);
  baseGrad.addColorStop(0.76, bodyShadow);
  baseGrad.addColorStop(1, deepCore);

  ctx.fillStyle = baseGrad;
  ctx.fillRect(center - r - 1, center - r - 1, (r + 1) * 2, (r + 1) * 2);

  // Subtle lower-right rim bounce light
  const rimColor = blendHex(fillHex, '#ffffff', 0.36);
  const rimGrad = ctx.createRadialGradient(
    center + 0.52 * r,
    center + 0.54 * r,
    0.04 * r,
    center + 0.45 * r,
    center + 0.48 * r,
    0.72 * r,
  );
  rimGrad.addColorStop(0, hexToRgba(rimColor, isDark ? 0.22 : 0.28));
  rimGrad.addColorStop(0.65, hexToRgba(rimColor, 0.06));
  rimGrad.addColorStop(1, hexToRgba(rimColor, 0));

  ctx.fillStyle = rimGrad;
  ctx.fillRect(center - r - 1, center - r - 1, (r + 1) * 2, (r + 1) * 2);

  // Crisp upper-left specular catchlight (0.72 white blend)
  const specColor = blendHex(fillHex, '#ffffff', 0.72);
  const specGrad = ctx.createRadialGradient(
    center - 0.33 * r,
    center - 0.35 * r,
    0,
    center - 0.31 * r,
    center - 0.33 * r,
    0.42 * r,
  );
  specGrad.addColorStop(0, hexToRgba(specColor, isDark ? 0.8 : 0.86));
  specGrad.addColorStop(0.45, hexToRgba(specColor, 0.24));
  specGrad.addColorStop(1, hexToRgba(specColor, 0));

  ctx.fillStyle = specGrad;
  ctx.fillRect(center - r - 1, center - r - 1, (r + 1) * 2, (r + 1) * 2);

  ctx.restore();

  // Subtle perimeter grounding line
  ctx.save();
  ctx.beginPath();
  ctx.arc(center, center, r - 0.35, 0, Math.PI * 2);
  ctx.lineWidth = 0.75;
  ctx.strokeStyle = hexToRgba(palette.shadowCoreHex, isDark ? 0.34 : 0.16);
  ctx.stroke();
  ctx.restore();
}

function render3DNodeSprite(
  r: number,
  fillHex: string,
  depthBucket: number,
  palette: GraphThemePalette,
  dpr: number,
): SpriteEntry | null {
  const pad = Math.max(7, Math.ceil(0.58 * r));
  const logicalSize = (r + pad) * 2;
  const center = logicalSize / 2;
  const depthAlpha = DEPTH_BUCKET_OPACITIES[depthBucket] ?? 1.0;
  const blurPx = depthBucket === 0 ? 0.85 : depthBucket === 1 ? 0.38 : 0;

  // Composite via scratch canvas whenever alpha < 1 or optical DoF blur applies
  // so internal shading layers do not let the drop shadow bleed through the sphere.
  if (blurPx > 0 || depthAlpha < 1) {
    const scratch = createOffscreenCanvas(logicalSize, dpr);
    const finalSurface = createOffscreenCanvas(logicalSize, dpr);
    if (!scratch || !finalSurface) return null;

    scratch.ctx.save();
    scratch.ctx.scale(dpr, dpr);
    drawMatteCeramicSphere(scratch.ctx, center, r, fillHex, depthAlpha, palette);
    scratch.ctx.restore();

    const { canvas, ctx } = finalSurface;
    ctx.save();
    ctx.globalAlpha = depthAlpha;
    if (blurPx > 0 && 'filter' in ctx) {
      try {
        ctx.filter = `blur(${(blurPx * dpr).toFixed(2)}px)`;
      } catch {
        // Ignore unsupported filter runtimes and fall back to crisp alpha compositing.
      }
    }
    ctx.drawImage(scratch.canvas, 0, 0);
    ctx.restore();
    return { canvas, logicalSize };
  }

  const surface = createOffscreenCanvas(logicalSize, dpr);
  if (!surface) return null;

  const { canvas, ctx } = surface;
  ctx.save();
  ctx.scale(dpr, dpr);
  drawMatteCeramicSphere(ctx, center, r, fillHex, depthAlpha, palette);
  ctx.restore();
  return { canvas, logicalSize };
}

function renderHaloSprite(
  r: number,
  colorHex: string,
  dpr: number,
): SpriteEntry | null {
  const pad = Math.max(10, Math.ceil(r * 0.9));
  const logicalSize = (r + pad) * 2;
  const surface = createOffscreenCanvas(logicalSize, dpr);
  if (!surface) return null;

  const { canvas, ctx } = surface;
  const center = logicalSize / 2;
  const outerR = r + pad * 0.88;

  ctx.save();
  ctx.scale(dpr, dpr);

  const grad = ctx.createRadialGradient(
    center,
    center,
    Math.max(1, r * 0.5),
    center,
    center,
    outerR,
  );
  grad.addColorStop(0, hexToRgba(colorHex, 0.08));
  grad.addColorStop(0.45, hexToRgba(colorHex, 0.36));
  grad.addColorStop(0.75, hexToRgba(colorHex, 0.14));
  grad.addColorStop(1, hexToRgba(colorHex, 0));

  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(center, center, outerR, 0, Math.PI * 2);
  ctx.fill();

  ctx.beginPath();
  ctx.arc(center, center, r + 2.5, 0, Math.PI * 2);
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = hexToRgba(colorHex, 0.82);
  ctx.stroke();

  ctx.restore();
  return { canvas, logicalSize };
}

/**
 * Offscreen HiDPI Canvas sprite cache with LRU eviction (480 entry cap).
 * Generates 2D anti-aliased discs, 3D matte-ceramic lit spheres with depth
 * opacity/DoF blur, and selection/hover halos.
 */
export class SpriteCache {
  private readonly cache: Map<string, SpriteEntry>;
  private readonly maxEntries: number;

  constructor(maxEntries = MAX_CACHE_ENTRIES) {
    this.cache = new Map<string, SpriteEntry>();
    this.maxEntries = Math.max(1, maxEntries);
  }

  getNodeSprite(
    radiusPx: number,
    fillHex: string,
    shaded3d: boolean,
    depthBucket: number,
    palette: GraphThemePalette,
    dpr: number,
  ): SpriteEntry | null {
    if (typeof document === 'undefined') {
      return null;
    }

    const r = Math.max(3, Math.round(radiusPx * 2) / 2);
    const bucket = shaded3d ? Math.max(0, Math.min(5, Math.round(depthBucket))) : 5;
    const safeDpr = Math.max(1, Math.min(3, Math.round(dpr * 2) / 2));
    const key = `n|${shaded3d ? '3' : '2'}|${r}|${fillHex}|${bucket}|${palette.isDark ? 'd' : 'l'}|${safeDpr}`;

    const cached = this.getLru(key);
    if (cached) return cached;

    const created = shaded3d
      ? render3DNodeSprite(r, fillHex, bucket, palette, safeDpr)
      : render2DNodeSprite(r, fillHex, palette, safeDpr);
    if (created) {
      this.setLru(key, created);
    }
    return created;
  }

  getHaloSprite(
    radiusPx: number,
    colorHex: string,
    dpr: number,
  ): SpriteEntry | null {
    if (typeof document === 'undefined') {
      return null;
    }

    const r = Math.max(4, Math.round(radiusPx * 2) / 2);
    const safeDpr = Math.max(1, Math.min(3, Math.round(dpr * 2) / 2));
    const key = `h|${r}|${colorHex}|${safeDpr}`;

    const cached = this.getLru(key);
    if (cached) return cached;

    const created = renderHaloSprite(r, colorHex, safeDpr);
    if (created) {
      this.setLru(key, created);
    }
    return created;
  }

  clear(): void {
    this.cache.clear();
  }

  private getLru(key: string): SpriteEntry | undefined {
    const entry = this.cache.get(key);
    if (!entry) return undefined;
    this.cache.delete(key);
    this.cache.set(key, entry);
    return entry;
  }

  private setLru(key: string, entry: SpriteEntry): void {
    if (this.cache.has(key)) {
      this.cache.delete(key);
    } else if (this.cache.size >= this.maxEntries) {
      const oldestKey = this.cache.keys().next().value;
      if (oldestKey !== undefined) {
        this.cache.delete(oldestKey);
      }
    }
    this.cache.set(key, entry);
  }
}
