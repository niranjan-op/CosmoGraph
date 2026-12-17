import {
  DEPTH_BUCKET_OPACITIES,
  SpriteCache,
  blendHex,
  hexToRgba,
  resolveNodeColor,
} from './spriteCache.ts';
import type { ColorMaps } from './spriteCache.ts';
import type {
  CameraState,
  ColorMode,
  GraphEdge,
  GraphNode,
  GraphThemePalette,
} from './types.ts';

export const FOV_3D = 720;
export const NEAR_CLAMP_3D = 140;
export const DEFAULT_YAW_3D = 0;
export const DEFAULT_PITCH_3D = 1.32;
export const MAX_PITCH_3D = 1.48;
export const MIN_ZOOM = 0.25;
export const MAX_ZOOM = 3.5;
export const VIEWPORT_MARGIN = 90;

const GOLDEN_RATIO_CONJUGATE = 0.6180339887498949;
const AMBIENT_AMPLITUDE_PX = 2.0;
const LABEL_MAX_CHARS = 22;
const POP_IN_DURATION_SEC = 0.45;
const POP_IN_START_SCALE = 1.45;
const CANVAS_FONT_FAMILY =
  "'Geist Variable', 'Geist', ui-sans-serif, system-ui, sans-serif";

export interface ProjectedPoint {
  sx: number;
  sy: number;
  zCam: number;
  persp: number;
}

export interface ProjectedNode {
  node: GraphNode;
  sx: number;
  sy: number;
  zCam: number;
  persp: number;
  screenRadius: number;
  depthBucket: number;
}

export interface LabelPlacement {
  node: GraphNode;
  text: string;
  x: number;
  y: number;
  box: [number, number, number, number];
  priority: boolean;
  depthBucket: number;
}

export interface LabelPlacementOptions {
  hoveredId: string | null;
  selectedId: string | null;
  filterMatchIds: Set<string>;
  focusNeighborIds: Set<string>;
  zoom: number;
  width: number;
  height: number;
}

export interface RenderFrameState {
  width: number;
  height: number;
  dpr: number;
  nodes: GraphNode[];
  directedEdges: GraphEdge[];
  camera: CameraState;
  mode3d: boolean;
  colorMode: ColorMode;
  colorMaps: ColorMaps;
  palette: GraphThemePalette;
  spriteCache: SpriteCache;
  hoveredId: string | null;
  selectedId: string | null;
  filterMatchIds: Set<string>;
  timeSec: number;
  ambientMotion: boolean;
  popInTimes?: Map<string, number>;
}

function clamp(value: number, min: number, max: number): number {
  return value < min ? min : value > max ? max : value;
}

function compareStrings(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

function boxesOverlap(
  b1: [number, number, number, number],
  b2: [number, number, number, number],
): boolean {
  return !(b1[2] < b2[0] || b1[0] > b2[2] || b1[3] < b2[1] || b1[1] > b2[3]);
}

function hashNodeId(nodeId: string): number {
  let hash = 2166136261;
  for (let i = 0; i < nodeId.length; i++) {
    hash ^= nodeId.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

/**
 * Projects a 3D world coordinate `(x, y, z)` through Y-yaw then X-pitch rotation
 * and perspective foreshortening with a safe near-plane clamp.
 */
export function projectPoint3D(
  x: number,
  y: number,
  z: number,
  camera: CameraState,
  cx: number,
  cy: number,
): ProjectedPoint {
  const cosY = Math.cos(camera.yaw);
  const sinY = Math.sin(camera.yaw);
  const cosP = Math.cos(camera.pitch);
  const sinP = Math.sin(camera.pitch);

  const x1 = x * cosY + z * sinY;
  const z1 = -x * sinY + z * cosY;
  const y2 = y * cosP - z1 * sinP;
  const z2 = y * sinP + z1 * cosP;

  const persp = FOV_3D / Math.max(NEAR_CLAMP_3D, FOV_3D + z2);
  const sx = cx + camera.panX + x1 * camera.zoom * persp;
  const sy = cy + camera.panY + y2 * camera.zoom * persp;

  return { sx, sy, zCam: z2, persp };
}

/**
 * Projects a 2D world coordinate `(x, y)` into canvas CSS-pixel coordinates.
 */
export function projectPoint2D(
  x: number,
  y: number,
  camera: CameraState,
  cx: number,
  cy: number,
): ProjectedPoint {
  return {
    sx: cx + camera.panX + x * camera.zoom,
    sy: cy + camera.panY + y * camera.zoom,
    zCam: 0,
    persp: 1,
  };
}

/**
 * Exact inverse of `R_x(pitch) * R_y(yaw)` for a screen-space delta `(dsx, dsy)`
 * in the camera view plane at depth `zCam`.
 */
export function unprojectDelta3D(
  dsx: number,
  dsy: number,
  zCam: number,
  camera: CameraState,
): { dx: number; dy: number; dz: number } {
  const persp = FOV_3D / Math.max(NEAR_CLAMP_3D, FOV_3D + zCam);
  const denom = Math.max(1e-6, camera.zoom * persp);

  const dx2 = dsx / denom;
  const dy2 = dsy / denom;

  const cosP = Math.cos(camera.pitch);
  const sinP = Math.sin(camera.pitch);
  const cosY = Math.cos(camera.yaw);
  const sinY = Math.sin(camera.yaw);

  // Apply R_x(-pitch) with dz2 = 0
  const dx1 = dx2;
  const dy1 = dy2 * cosP;
  const dz1 = -dy2 * sinP;

  // Apply R_y(-yaw)
  const dx = dx1 * cosY - dz1 * sinY;
  const dy = dy1;
  const dz = dx1 * sinY + dz1 * cosY;

  return { dx, dy, dz };
}

/**
 * Quantizes a perspective factor into 6 depth buckets (`0..5`, far to near).
 */
export function depthBucketForPersp(persp: number): number {
  if (!Number.isFinite(persp)) return 3;
  const t = clamp((persp - 0.56) / (1.22 - 0.56), 0, 1);
  return Math.min(5, Math.max(0, Math.round(t * 5)));
}

/**
 * Computes deterministic, bounded (`±2.0px`) ambient sinusoidal drift per node
 * using a golden-ratio phase derived from `nodeId`.
 */
export function computeAmbientOffset(
  nodeId: string,
  timeSec: number,
  mode3d: boolean,
): { dx: number; dy: number; dz: number } {
  const hash = hashNodeId(nodeId);
  const phase = ((hash * GOLDEN_RATIO_CONJUGATE) % 1) * Math.PI * 2;
  const dx = Math.sin(timeSec * 0.55 + phase) * AMBIENT_AMPLITUDE_PX;
  const dy = Math.cos(timeSec * 0.43 + phase * 1.37) * AMBIENT_AMPLITUDE_PX;
  const dz = mode3d
    ? Math.sin(timeSec * 0.37 + phase * 2.13) * AMBIENT_AMPLITUDE_PX
    : 0;
  return { dx, dy, dz };
}

/**
 * Depth-aware hit test selecting the frontmost node (`zCam` asc, `distSq` asc)
 * whose hit radius `Math.max(11, screenRadius + 6)` contains `(mx, my)`.
 */
export function pickNodeAt(
  projected: ProjectedNode[],
  mx: number,
  my: number,
): GraphNode | null {
  let bestNode: GraphNode | null = null;
  let bestZ = Infinity;
  let bestDistSq = Infinity;

  for (let i = 0; i < projected.length; i++) {
    const p = projected[i];
    const dx = mx - p.sx;
    const dy = my - p.sy;
    const hitR = Math.max(11, p.screenRadius + 6);
    const distSq = dx * dx + dy * dy;
    if (distSq > hitR * hitR) continue;

    if (
      p.zCam < bestZ ||
      (p.zCam === bestZ && distSq < bestDistSq)
    ) {
      bestNode = p.node;
      bestZ = p.zCam;
      bestDistSq = distSq;
    }
  }

  return bestNode;
}

function truncateLabel(name: string, maxChars: number): string {
  if (name.length <= maxChars) return name;
  return `${name.slice(0, maxChars - 1).trimEnd()}…`;
}

/**
 * Computes greedy, strictly non-overlapping screen-space label placements.
 * Hovered nodes always retain their full untruncated name.
 */
export function computeLabelPlacements(
  projected: ProjectedNode[],
  opts: LabelPlacementOptions,
): LabelPlacement[] {
  if (projected.length === 0) return [];

  interface Candidate {
    p: ProjectedNode;
    isHovered: boolean;
    isSelected: boolean;
    isFilterMatch: boolean;
    isFocusNeighbor: boolean;
    priority: boolean;
  }

  const candidates: Candidate[] = [];
  for (let i = 0; i < projected.length; i++) {
    const p = projected[i];
    const id = p.node.id;
    const isHovered = opts.hoveredId !== null && id === opts.hoveredId;
    const isSelected = opts.selectedId !== null && id === opts.selectedId;
    const isFilterMatch = opts.filterMatchIds.has(id);
    const isFocusNeighbor = opts.focusNeighborIds.has(id);
    const priority = isHovered || isSelected || isFilterMatch || isFocusNeighbor;

    if (!priority) {
      if (
        p.sx < -40 ||
        p.sx > opts.width + 40 ||
        p.sy < -20 ||
        p.sy > opts.height + 20
      ) {
        continue;
      }
      if (opts.zoom < 0.48 && p.node.tier > 0 && p.node.degree < 4) {
        continue;
      }
      if (opts.zoom < 0.72 && p.node.tier > 1 && p.node.degree < 2) {
        continue;
      }
    }

    candidates.push({
      p,
      isHovered,
      isSelected,
      isFilterMatch,
      isFocusNeighbor,
      priority,
    });
  }

  candidates.sort((a, b) => {
    if (a.isHovered !== b.isHovered) return a.isHovered ? -1 : 1;
    if (a.isSelected !== b.isSelected) return a.isSelected ? -1 : 1;
    if (a.isFilterMatch !== b.isFilterMatch) return a.isFilterMatch ? -1 : 1;
    if (a.isFocusNeighbor !== b.isFocusNeighbor) return a.isFocusNeighbor ? -1 : 1;
    if (a.p.node.degree !== b.p.node.degree) return b.p.node.degree - a.p.node.degree;
    if (a.p.zCam !== b.p.zCam) return a.p.zCam - b.p.zCam;
    return compareStrings(a.p.node.id, b.p.node.id);
  });

  const placed: LabelPlacement[] = [];

  for (let i = 0; i < candidates.length; i++) {
    const c = candidates[i];
    const text = c.isHovered
      ? c.p.node.name
      : truncateLabel(c.p.node.name, LABEL_MAX_CHARS);

    const x = c.p.sx;
    const y = c.p.sy + c.p.screenRadius + 13;
    const charWidth = c.priority ? 6.8 : 6.2;
    const textWidth = Math.max(24, text.length * charWidth);
    const halfW = textWidth / 2 + 6;
    const box: [number, number, number, number] = [
      x - halfW,
      y - 11,
      x + halfW,
      y + 5,
    ];

    if (
      !c.isHovered &&
      (box[2] < 0 || box[0] > opts.width || box[3] < 0 || box[1] > opts.height)
    ) {
      continue;
    }

    let collides = false;
    for (let j = 0; j < placed.length; j++) {
      if (boxesOverlap(box, placed[j].box)) {
        collides = true;
        break;
      }
    }
    if (collides) continue;

    placed.push({
      node: c.p.node,
      text,
      x,
      y,
      box,
      priority: c.priority,
      depthBucket: c.p.depthBucket,
    });
  }

  return placed;
}

/**
 * Computes a finite, clamped camera state fitting all supplied nodes comfortably
 * inside `(width, height)`, safely handling 0, 1, or degenerate overlapping nodes.
 */
export function computeFitCamera(
  nodes: GraphNode[],
  width: number,
  height: number,
  mode3d: boolean,
  yaw = DEFAULT_YAW_3D,
  pitch = DEFAULT_PITCH_3D,
): CameraState {
  const safeW = Number.isFinite(width) && width > 0 ? width : 800;
  const safeH = Number.isFinite(height) && height > 0 ? height : 600;
  const safeYaw = Number.isFinite(yaw) ? yaw : DEFAULT_YAW_3D;
  const safePitch = clamp(
    Number.isFinite(pitch) ? pitch : DEFAULT_PITCH_3D,
    -MAX_PITCH_3D,
    MAX_PITCH_3D,
  );

  if (nodes.length === 0) {
    return { panX: 0, panY: 0, zoom: 1, yaw: safeYaw, pitch: safePitch };
  }

  const identityCam: CameraState = {
    panX: 0,
    panY: 0,
    zoom: 1,
    yaw: safeYaw,
    pitch: safePitch,
  };

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;

  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i];
    const nx = Number.isFinite(node.x) ? node.x : 0;
    const ny = Number.isFinite(node.y) ? node.y : 0;
    const nz = Number.isFinite(node.z) ? node.z : 0;
    const nr = Number.isFinite(node.radius) ? node.radius : 6;

    const pt = mode3d
      ? projectPoint3D(nx, ny, nz, identityCam, 0, 0)
      : projectPoint2D(nx, ny, identityCam, 0, 0);

    const pad = nr * pt.persp + 12;
    if (pt.sx - pad < minX) minX = pt.sx - pad;
    if (pt.sx + pad > maxX) maxX = pt.sx + pad;
    if (pt.sy - pad < minY) minY = pt.sy - pad;
    if (pt.sy + pad > maxY) maxY = pt.sy + pad;
  }

  if (
    !Number.isFinite(minX) ||
    !Number.isFinite(maxX) ||
    !Number.isFinite(minY) ||
    !Number.isFinite(maxY)
  ) {
    return { panX: 0, panY: 0, zoom: 1, yaw: safeYaw, pitch: safePitch };
  }

  const spanX = maxX - minX;
  const spanY = maxY - minY;
  const midX = (minX + maxX) * 0.5;
  const midY = (minY + maxY) * 0.5;

  let zoom = 1;
  if (nodes.length > 1 && (spanX > 1e-3 || spanY > 1e-3)) {
    const usableW = Math.max(80, safeW * 0.78);
    const usableH = Math.max(80, safeH * 0.74);
    const rawZoom = Math.min(
      usableW / Math.max(spanX, 40),
      usableH / Math.max(spanY, 40),
    );
    zoom = clamp(Number.isFinite(rawZoom) ? rawZoom : 1, MIN_ZOOM, MAX_ZOOM);
  } else {
    zoom = clamp(1, MIN_ZOOM, MAX_ZOOM);
  }

  const panX = -midX * zoom;
  const panY = -midY * zoom;

  return {
    panX: Number.isFinite(panX) ? panX : 0,
    panY: Number.isFinite(panY) ? panY : 0,
    zoom,
    yaw: safeYaw,
    pitch: safePitch,
  };
}

function traceRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  radius: number,
): void {
  const r = Math.min(radius, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function drawDotMatrixBackdrop(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  camera: CameraState,
  palette: GraphThemePalette,
): void {
  ctx.fillStyle = palette.canvasBg;
  ctx.fillRect(0, 0, width, height);

  // Subtle technical dot-matrix grid tracking camera pan and zoom
  let spacing = 28 * clamp(camera.zoom, 0.55, 1.85);
  while (spacing < 18) spacing *= 2;
  while (spacing > 48) spacing /= 2;

  const offsetX = ((camera.panX * 0.45) % spacing + spacing) % spacing;
  const offsetY = ((camera.panY * 0.45) % spacing + spacing) % spacing;

  // Dots fade toward the viewport edges so the graph reads as a lit field
  // instead of a uniform sheet of texture.
  const midX = width * 0.5;
  const midY = height * 0.5;
  const maxDist = Math.hypot(midX, midY) || 1;
  const bandAlphas = [1, 0.55, 0.22];
  const prevAlpha = ctx.globalAlpha;
  ctx.fillStyle = palette.dotGridColor;
  for (let band = 0; band < bandAlphas.length; band++) {
    ctx.globalAlpha = prevAlpha * bandAlphas[band];
    for (let x = offsetX; x < width; x += spacing) {
      for (let y = offsetY; y < height; y += spacing) {
        const d = Math.hypot(x - midX, y - midY) / maxDist;
        const dotBand = d < 0.42 ? 0 : d < 0.72 ? 1 : 2;
        if (dotBand === band) ctx.fillRect(x, y, 1.35, 1.35);
      }
    }
  }
  ctx.globalAlpha = prevAlpha;
}

function drawEdgeArrowhead(
  ctx: CanvasRenderingContext2D,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  dstRadius: number,
  color: string,
): void {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.hypot(dx, dy);
  if (len < dstRadius + 10) return;

  const ux = dx / len;
  const uy = dy / len;
  const tipX = x2 - ux * (dstRadius + 3.5);
  const tipY = y2 - uy * (dstRadius + 3.5);
  const arrowLen = 7.5;
  const arrowHalfW = 3.4;

  const baseX = tipX - ux * arrowLen;
  const baseY = tipY - uy * arrowLen;
  const perpX = -uy * arrowHalfW;
  const perpY = ux * arrowHalfW;

  ctx.beginPath();
  ctx.moveTo(tipX, tipY);
  ctx.lineTo(baseX + perpX, baseY + perpY);
  ctx.lineTo(baseX - perpX, baseY - perpY);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}

function formatEdgeTypeLabel(edgeType: string): string {
  const cleaned = edgeType.replace(/_/g, ' ').trim();
  return cleaned.length > 20 ? `${cleaned.slice(0, 19).trimEnd()}…` : cleaned;
}

/**
 * Renders a full 2D or 3D knowledge-graph frame onto `ctx` and returns the
 * projected node descriptors for depth-aware pointer picking.
 */
export function renderGraphFrame(
  ctx: CanvasRenderingContext2D,
  state: RenderFrameState,
): ProjectedNode[] {
  const {
    width,
    height,
    dpr,
    nodes,
    directedEdges,
    camera,
    mode3d,
    colorMode,
    colorMaps,
    palette,
    spriteCache,
    hoveredId,
    selectedId,
    filterMatchIds,
    timeSec,
    ambientMotion,
    popInTimes,
  } = state;

  const safeDpr = Math.max(1, Number.isFinite(dpr) ? dpr : 1);
  const cx = width * 0.5;
  const cy = height * 0.5;

  ctx.save();
  ctx.setTransform(safeDpr, 0, 0, safeDpr, 0, 0);

  // 1. Technical dot-matrix backdrop
  drawDotMatrixBackdrop(ctx, width, height, camera, palette);

  // 2. Project all visible nodes
  const projected: ProjectedNode[] = [];
  const projectedById = new Map<string, ProjectedNode>();
  const zoomRadiusScale = Math.pow(clamp(camera.zoom, MIN_ZOOM, MAX_ZOOM), 0.72);

  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i];
    let wx = node.x;
    let wy = node.y;
    let wz = node.z;

    if (ambientMotion && !node.pinned) {
      const drift = computeAmbientOffset(node.id, timeSec, mode3d);
      wx += drift.dx;
      wy += drift.dy;
      wz += drift.dz;
    }

    const pt = mode3d
      ? projectPoint3D(wx, wy, wz, camera, cx, cy)
      : projectPoint2D(wx, wy, camera, cx, cy);

    const screenRadius = Math.max(
      2.5,
      node.radius * zoomRadiusScale * (mode3d ? pt.persp : 1),
    );
    const depthBucket = mode3d ? depthBucketForPersp(pt.persp) : 5;

    const entry: ProjectedNode = {
      node,
      sx: pt.sx,
      sy: pt.sy,
      zCam: pt.zCam,
      persp: pt.persp,
      screenRadius,
      depthBucket,
    };
    projected.push(entry);
    projectedById.set(node.id, entry);
  }

  const focusId = hoveredId ?? selectedId;
  const focusNeighborIds = new Set<string>();
  if (focusId !== null) {
    const focusProjected = projectedById.get(focusId);
    if (focusProjected) {
      for (const neighborId of focusProjected.node.neighbors) {
        focusNeighborIds.add(neighborId);
      }
    }
  }
  if (selectedId !== null && selectedId !== focusId) {
    const selectedProjected = projectedById.get(selectedId);
    if (selectedProjected) {
      for (const neighborId of selectedProjected.node.neighbors) {
        focusNeighborIds.add(neighborId);
      }
    }
  }

  // 3. Viewport-culled edges (back-to-front in 3D, atmospheric fog + focused highlights)
  interface EdgeRenderItem {
    edge: GraphEdge;
    src: ProjectedNode;
    dst: ProjectedNode;
    midZ: number;
    avgPersp: number;
    isIncident: boolean;
  }

  const backgroundEdges: EdgeRenderItem[] = [];
  const incidentEdges: EdgeRenderItem[] = [];
  const minBoundX = -VIEWPORT_MARGIN;
  const maxBoundX = width + VIEWPORT_MARGIN;
  const minBoundY = -VIEWPORT_MARGIN;
  const maxBoundY = height + VIEWPORT_MARGIN;

  for (let i = 0; i < directedEdges.length; i++) {
    const edge = directedEdges[i];
    const src = projectedById.get(edge.src);
    const dst = projectedById.get(edge.dst);
    if (!src || !dst) continue;

    if (
      (src.sx < minBoundX && dst.sx < minBoundX) ||
      (src.sx > maxBoundX && dst.sx > maxBoundX) ||
      (src.sy < minBoundY && dst.sy < minBoundY) ||
      (src.sy > maxBoundY && dst.sy > maxBoundY)
    ) {
      continue;
    }

    const isIncident =
      focusId !== null && (edge.src === focusId || edge.dst === focusId);
    const item: EdgeRenderItem = {
      edge,
      src,
      dst,
      midZ: (src.zCam + dst.zCam) * 0.5,
      avgPersp: (src.persp + dst.persp) * 0.5,
      isIncident,
    };
    if (isIncident) {
      incidentEdges.push(item);
    } else {
      backgroundEdges.push(item);
    }
  }

  if (mode3d) {
    backgroundEdges.sort((a, b) => b.midZ - a.midZ);
    incidentEdges.sort((a, b) => b.midZ - a.midZ);
  }

  // Draw non-incident edges with atmospheric depth fog
  const baseEdgeHex = palette.isDark ? '#8ec5ff' : '#334155';
  const hasFilter = filterMatchIds.size > 0;
  ctx.lineCap = 'round';

  for (let i = 0; i < backgroundEdges.length; i++) {
    const item = backgroundEdges[i];
    const bucket = mode3d ? depthBucketForPersp(item.avgPersp) : 5;
    const depthOpacity = DEPTH_BUCKET_OPACITIES[bucket] ?? 1.0;

    // Edges touching hubs carry more weight; leaf-to-leaf links recede.
    const edgeWeight = clamp(
      (item.src.node.degree + item.dst.node.degree) / 24,
      0,
      1,
    );
    let alpha = (palette.isDark ? 0.17 : 0.15) * (1 + 1.1 * edgeWeight) * depthOpacity;
    if (focusId !== null) {
      alpha *= 0.32;
    } else if (
      hasFilter &&
      !filterMatchIds.has(item.edge.src) &&
      !filterMatchIds.has(item.edge.dst)
    ) {
      alpha *= 0.48;
    }

    const strokeColor = mode3d
      ? hexToRgba(
          blendHex(palette.canvasBg, baseEdgeHex, 0.35 + 0.65 * depthOpacity),
          alpha,
        )
      : hexToRgba(baseEdgeHex, alpha);

    ctx.beginPath();
    ctx.moveTo(item.src.sx, item.src.sy);
    ctx.lineTo(item.dst.sx, item.dst.sy);
    ctx.lineWidth = clamp(
      (0.7 + 0.5 * Math.min(1.2, item.avgPersp)) * (0.9 + 0.5 * edgeWeight),
      0.7,
      1.6,
    );
    ctx.strokeStyle = strokeColor;
    ctx.stroke();
  }

  // Draw focused incident edges with directional arrowheads & relationship pills
  const highlightHex = hoveredId !== null ? palette.haloHover : palette.edgeHighlight;
  const placedEdgePillBoxes: Array<[number, number, number, number]> = [];

  for (let i = 0; i < incidentEdges.length; i++) {
    const item = incidentEdges[i];
    const bucket = mode3d ? depthBucketForPersp(item.avgPersp) : 5;
    const depthOpacity = DEPTH_BUCKET_OPACITIES[bucket] ?? 1.0;
    const edgeColor = hexToRgba(highlightHex, clamp(0.55 + 0.4 * depthOpacity, 0.55, 0.95));

    ctx.beginPath();
    ctx.moveTo(item.src.sx, item.src.sy);
    ctx.lineTo(item.dst.sx, item.dst.sy);
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = edgeColor;
    ctx.stroke();

    drawEdgeArrowhead(
      ctx,
      item.src.sx,
      item.src.sy,
      item.dst.sx,
      item.dst.sy,
      item.dst.screenRadius,
      edgeColor,
    );

    if (item.edge.type && incidentEdges.length <= 18) {
      const mx = (item.src.sx + item.dst.sx) * 0.5;
      const my = (item.src.sy + item.dst.sy) * 0.5;
      const segLen = Math.hypot(item.dst.sx - item.src.sx, item.dst.sy - item.src.sy);
      if (segLen >= 52) {
        const pillText = formatEdgeTypeLabel(item.edge.type);
        const pillW = Math.max(30, pillText.length * 5.6 + 12);
        const pillH = 16;
        const pillBox: [number, number, number, number] = [
          mx - pillW * 0.5,
          my - pillH * 0.5,
          mx + pillW * 0.5,
          my + pillH * 0.5,
        ];

        let overlaps = false;
        for (let j = 0; j < placedEdgePillBoxes.length; j++) {
          if (boxesOverlap(pillBox, placedEdgePillBoxes[j])) {
            overlaps = true;
            break;
          }
        }
        if (!overlaps) {
          placedEdgePillBoxes.push(pillBox);
          ctx.save();
          traceRoundedRect(ctx, pillBox[0], pillBox[1], pillW, pillH, 5);
          ctx.fillStyle = hexToRgba(palette.cardBg, palette.isDark ? 0.9 : 0.94);
          ctx.fill();
          ctx.lineWidth = 1;
          ctx.strokeStyle = hexToRgba(highlightHex, 0.45);
          ctx.stroke();

          ctx.font = `500 9.5px ${CANVAS_FONT_FAMILY}`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = palette.textMuted;
          ctx.fillText(pillText, mx, my + 0.5);
          ctx.restore();
        }
      }
    }
  }

  // 4. Painter's Z-sorted nodes (back-to-front: zCam desc)
  const drawOrder = [...projected].sort((a, b) => {
    if (a.zCam !== b.zCam) return b.zCam - a.zCam;
    return b.node.tier - a.node.tier;
  });

  for (let i = 0; i < drawOrder.length; i++) {
    const p = drawOrder[i];
    const cullPad = p.screenRadius + 32;
    if (
      p.sx + cullPad < minBoundX ||
      p.sx - cullPad > maxBoundX ||
      p.sy + cullPad < minBoundY ||
      p.sy - cullPad > maxBoundY
    ) {
      continue;
    }

    const id = p.node.id;
    const isHovered = hoveredId !== null && id === hoveredId;
    const isSelected = selectedId !== null && id === selectedId;
    const isFilterMatch = filterMatchIds.has(id);
    const isFocusRelated =
      focusId === null ||
      id === focusId ||
      isSelected ||
      focusNeighborIds.has(id);

    let popScale = 1;
    if (popInTimes) {
      const popStart = popInTimes.get(id);
      if (popStart !== undefined) {
        const elapsed = Math.max(0, timeSec - popStart);
        if (elapsed < POP_IN_DURATION_SEC) {
          const t = elapsed / POP_IN_DURATION_SEC;
          const eased = 1 - (1 - t) * (1 - t) * (1 - t);
          popScale = POP_IN_START_SCALE - (POP_IN_START_SCALE - 1) * eased;
        }
      }
    }

    let nodeAlpha = 1;
    if (!isFocusRelated) {
      nodeAlpha = 0.28;
    } else if (hasFilter && focusId === null && !isFilterMatch) {
      nodeAlpha = 0.45;
    }

    const drawRadius = p.screenRadius * popScale;

    // Halo behind hovered, selected, or search-matched node
    if (isHovered || isSelected || isFilterMatch) {
      const haloColor = isHovered
        ? palette.haloHover
        : isSelected
          ? palette.haloActive
          : palette.haloMatch;
      const haloSprite = spriteCache.getHaloSprite(drawRadius, haloColor, safeDpr);
      if (haloSprite) {
        ctx.save();
        ctx.globalAlpha = nodeAlpha;
        ctx.drawImage(
          haloSprite.canvas,
          p.sx - haloSprite.logicalSize * 0.5,
          p.sy - haloSprite.logicalSize * 0.5,
          haloSprite.logicalSize,
          haloSprite.logicalSize,
        );
        ctx.restore();
      }
    }

    const fillHex = resolveNodeColor(p.node, colorMode, palette, colorMaps);

    // Hubs get a fine orbit ring to anchor the visual hierarchy.
    if (p.node.tier === 0 && p.node.degree > 0 && drawRadius > 4) {
      ctx.save();
      ctx.globalAlpha = nodeAlpha * 0.55;
      ctx.beginPath();
      ctx.arc(p.sx, p.sy, drawRadius + 5, 0, Math.PI * 2);
      ctx.lineWidth = 1;
      ctx.strokeStyle = hexToRgba(fillHex, 0.65);
      ctx.stroke();
      ctx.restore();
    }
    const sprite = spriteCache.getNodeSprite(
      drawRadius,
      fillHex,
      mode3d,
      p.depthBucket,
      palette,
      safeDpr,
    );

    ctx.save();
    ctx.globalAlpha = nodeAlpha;
    if (sprite) {
      ctx.drawImage(
        sprite.canvas,
        p.sx - sprite.logicalSize * 0.5,
        p.sy - sprite.logicalSize * 0.5,
        sprite.logicalSize,
        sprite.logicalSize,
      );
    } else {
      ctx.beginPath();
      ctx.arc(p.sx, p.sy, drawRadius, 0, Math.PI * 2);
      ctx.fillStyle = fillHex;
      ctx.fill();
    }
    ctx.restore();
  }

  // 5. Greedy zero-overlap labels
  const placements = computeLabelPlacements(projected, {
    hoveredId,
    selectedId,
    filterMatchIds,
    focusNeighborIds,
    zoom: camera.zoom,
    width,
    height,
  });

  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';

  for (let i = 0; i < placements.length; i++) {
    const label = placements[i];
    const id = label.node.id;
    const isHovered = hoveredId !== null && id === hoveredId;
    const isSelected = selectedId !== null && id === selectedId;
    const isFocusRelated =
      focusId === null ||
      id === focusId ||
      isSelected ||
      focusNeighborIds.has(id);

    ctx.save();
    const isHubLabel = label.node.tier === 0;
    ctx.font = label.priority
      ? `600 11.5px ${CANVAS_FONT_FAMILY}`
      : isHubLabel
        ? `600 11px ${CANVAS_FONT_FAMILY}`
        : `500 10.5px ${CANVAS_FONT_FAMILY}`;

    const depthAlpha = mode3d
      ? 0.5 + 0.48 * (DEPTH_BUCKET_OPACITIES[label.depthBucket] ?? 1.0)
      : 0.92;
    let labelAlpha = label.priority ? 1 : depthAlpha;
    if (!isFocusRelated) {
      labelAlpha *= 0.32;
    }
    ctx.globalAlpha = labelAlpha;

    if (isHovered || isSelected) {
      const measured = ctx.measureText(label.text).width;
      const pillW = measured + 12;
      const pillH = 18;
      traceRoundedRect(ctx, label.x - pillW * 0.5, label.y - pillH * 0.5 - 1, pillW, pillH, 5);
      ctx.fillStyle = hexToRgba(palette.cardBg, palette.isDark ? 0.92 : 0.95);
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = hexToRgba(
        isHovered ? palette.haloHover : palette.haloActive,
        0.55,
      );
      ctx.stroke();

      ctx.fillStyle = palette.text;
      ctx.fillText(label.text, label.x, label.y - 0.5);
    } else {
      // Crisp text halo matching canvas background so labels stay readable over edges
      ctx.lineWidth = 3;
      ctx.lineJoin = 'round';
      ctx.strokeStyle = hexToRgba(palette.canvasBg, palette.isDark ? 0.85 : 0.9);
      ctx.strokeText(label.text, label.x, label.y);

      ctx.fillStyle = label.priority || isHubLabel ? palette.text : palette.textMuted;
      ctx.fillText(label.text, label.x, label.y);
    }
    ctx.restore();
  }

  ctx.restore();
  return projected;
}
