import {
  MAX_PITCH_3D,
  MAX_ZOOM,
  MIN_ZOOM,
  pickNodeAt,
  unprojectDelta3D,
} from './canvasRenderer.ts';
import type { ProjectedNode } from './canvasRenderer.ts';
import type { KnowledgeGraphPhysics } from './physicsEngine.ts';
import type { CameraState, GraphNode } from './types.ts';

const DRAG_THRESHOLD_PX = 4;
const ORBIT_RAD_PER_PX = 0.0065;
const FLICK_WINDOW_MS = 80;
const MAX_FLICK_RAD_PER_SEC = 14;
const DELTA_LINE_PX = 16;
const DELTA_PAGE_PX = 400;
const ZOOM_EXP_SENSITIVITY = 0.0016;
const WHEEL_YAW_STEP = 0.24;
const WHEEL_PITCH_STEP = 0.16;
const KEY_YAW_STEP = 0.18;
const KEY_PITCH_STEP = 0.14;

export interface OrbitInertia {
  vyaw: number;
  vpitch: number;
}

export interface InteractionHooks {
  getMode3D: () => boolean;
  getCamera: () => CameraState;
  getTargetCamera: () => CameraState;
  setTargetCamera: (next: Partial<CameraState>) => void;
  setCameraImmediate: (next: Partial<CameraState>) => void;
  getProjectedNodes: () => ProjectedNode[];
  getPhysics: () => KnowledgeGraphPhysics;
  getOrbitInertia: () => OrbitInertia;
  setOrbitInertia: (vyaw: number, vpitch: number) => void;
  getAutoSpin: () => boolean;
  setAutoSpin: (enabled: boolean) => void;
  setPointerActive: (active: boolean) => void;
  setHoveredNodeId: (id: string | null) => void;
  onSelectNode: (node: GraphNode | null) => void;
  onActivity: () => void;
  isReducedMotion: () => boolean;
}

type DragState =
  | {
      kind: 'node';
      pointerId: number;
      node: GraphNode;
      zCam: number;
      startX: number;
      startY: number;
      lastX: number;
      lastY: number;
      moved: boolean;
    }
  | {
      kind: 'pan';
      pointerId: number;
      startX: number;
      startY: number;
      lastX: number;
      lastY: number;
      moved: boolean;
    }
  | {
      kind: 'orbit';
      pointerId: number;
      startX: number;
      startY: number;
      lastX: number;
      lastY: number;
      lastMoveTime: number;
      vyaw: number;
      vpitch: number;
      moved: boolean;
    };

function clamp(value: number, min: number, max: number): number {
  return value < min ? min : value > max ? max : value;
}

function getCanvasPoint(
  canvas: HTMLCanvasElement,
  clientX: number,
  clientY: number,
): { mx: number; my: number; cx: number; cy: number } {
  const rect = canvas.getBoundingClientRect();
  return {
    mx: clientX - rect.left,
    my: clientY - rect.top,
    cx: rect.width * 0.5,
    cy: rect.height * 0.5,
  };
}

function trySetPointerCapture(
  canvas: HTMLCanvasElement,
  pointerId: number,
): void {
  try {
    canvas.setPointerCapture?.(pointerId);
  } catch {
    // Synthetic or detached events may not support pointer capture
  }
}

function tryReleasePointerCapture(
  canvas: HTMLCanvasElement,
  pointerId: number,
): void {
  try {
    if (canvas.hasPointerCapture?.(pointerId)) {
      canvas.releasePointerCapture(pointerId);
    }
  } catch {
    // Ignore if capture was already released
  }
}

function applyTargetCamera(
  hooks: InteractionHooks,
  next: Partial<CameraState>,
): void {
  hooks.setTargetCamera(next);
  if (hooks.isReducedMotion()) {
    hooks.setCameraImmediate(next);
  }
}

function applyPanDelta(
  hooks: InteractionHooks,
  dx: number,
  dy: number,
): void {
  const cam = hooks.getCamera();
  const next = {
    panX: cam.panX + dx,
    panY: cam.panY + dy,
  };
  hooks.setCameraImmediate(next);
  hooks.setTargetCamera(next);
}

function applyCursorAnchoredZoom(
  hooks: InteractionHooks,
  mx: number,
  my: number,
  cx: number,
  cy: number,
  dy: number,
): void {
  const target = hooks.getTargetCamera();
  const currentZoom =
    Number.isFinite(target.zoom) && target.zoom > 0 ? target.zoom : 1;
  const zoomFactor = Math.exp(-dy * ZOOM_EXP_SENSITIVITY);
  const nextZoom = clamp(currentZoom * zoomFactor, MIN_ZOOM, MAX_ZOOM);
  const ratio = nextZoom / currentZoom;

  const nextPanX = target.panX + (mx - cx - target.panX) * (1 - ratio);
  const nextPanY = target.panY + (my - cy - target.panY) * (1 - ratio);

  applyTargetCamera(hooks, {
    zoom: nextZoom,
    panX: nextPanX,
    panY: nextPanY,
  });
}

function updateHoverCursor(
  canvas: HTMLCanvasElement,
  hooks: InteractionHooks,
  mx: number,
  my: number,
): void {
  const hit = pickNodeAt(hooks.getProjectedNodes(), mx, my);
  hooks.setHoveredNodeId(hit ? hit.id : null);
  canvas.style.cursor = hit ? 'pointer' : 'grab';
}

/**
 * Attaches 2D/3D pointer, wheel, contextmenu, and keyboard interactions to
 * the knowledge-graph canvas and returns a cleanup teardown callback.
 */
export function attachGraphInteractions(
  canvas: HTMLCanvasElement,
  hooks: InteractionHooks,
): () => void {
  let drag: DragState | null = null;
  canvas.style.cursor = 'grab';

  const onPointerDown = (e: PointerEvent): void => {
    if (drag !== null) return;

    const { mx, my } = getCanvasPoint(canvas, e.clientX, e.clientY);

    if (e.button === 2 || (e.button === 0 && e.shiftKey)) {
      drag = {
        kind: 'pan',
        pointerId: e.pointerId,
        startX: mx,
        startY: my,
        lastX: mx,
        lastY: my,
        moved: false,
      };
      hooks.setPointerActive(true);
      hooks.onActivity();
      canvas.style.cursor = 'grabbing';
      trySetPointerCapture(canvas, e.pointerId);
      return;
    }

    if (e.button !== 0) return;

    const projected = hooks.getProjectedNodes();
    const hit = pickNodeAt(projected, mx, my);

    if (hit) {
      const projectedHit = projected.find((p) => p.node.id === hit.id);
      const zCam = projectedHit ? projectedHit.zCam : 0;
      drag = {
        kind: 'node',
        pointerId: e.pointerId,
        node: hit,
        zCam,
        startX: mx,
        startY: my,
        lastX: mx,
        lastY: my,
        moved: false,
      };
      hooks.setPointerActive(true);
      hooks.onActivity();
      canvas.style.cursor = 'grabbing';
      trySetPointerCapture(canvas, e.pointerId);
      return;
    }

    if (hooks.getMode3D()) {
      hooks.setOrbitInertia(0, 0);
      drag = {
        kind: 'orbit',
        pointerId: e.pointerId,
        startX: mx,
        startY: my,
        lastX: mx,
        lastY: my,
        lastMoveTime: performance.now(),
        vyaw: 0,
        vpitch: 0,
        moved: false,
      };
    } else {
      drag = {
        kind: 'pan',
        pointerId: e.pointerId,
        startX: mx,
        startY: my,
        lastX: mx,
        lastY: my,
        moved: false,
      };
    }

    hooks.setPointerActive(true);
    hooks.onActivity();
    canvas.style.cursor = 'grabbing';
    trySetPointerCapture(canvas, e.pointerId);
  };

  const onPointerMove = (e: PointerEvent): void => {
    const { mx, my } = getCanvasPoint(canvas, e.clientX, e.clientY);

    if (drag === null) {
      updateHoverCursor(canvas, hooks, mx, my);
      return;
    }

    if (e.pointerId !== drag.pointerId) return;

    if (drag.kind === 'node') {
      const physics = hooks.getPhysics();
      const mode3d = hooks.getMode3D();

      if (!drag.moved) {
        if (Math.hypot(mx - drag.startX, my - drag.startY) <= DRAG_THRESHOLD_PX) {
          return;
        }
        drag.moved = true;
        physics.reheat(Math.max(physics.getAlpha(), 0.35), 0.3);
      }

      const dsx = mx - drag.lastX;
      const dsy = my - drag.lastY;
      const cam = hooks.getCamera();

      if (mode3d) {
        const { dx, dy, dz } = unprojectDelta3D(dsx, dsy, drag.zCam, cam);
        physics.pinNode(
          drag.node.id,
          drag.node.x + dx,
          drag.node.y + dy,
          drag.node.z + dz,
        );
      } else {
        const safeZoom = Math.max(1e-6, cam.zoom);
        physics.pinNode(
          drag.node.id,
          drag.node.x + dsx / safeZoom,
          drag.node.y + dsy / safeZoom,
        );
      }

      drag.lastX = mx;
      drag.lastY = my;
      hooks.onActivity();
      return;
    }

    if (drag.kind === 'pan') {
      if (
        !drag.moved &&
        Math.hypot(mx - drag.startX, my - drag.startY) > DRAG_THRESHOLD_PX
      ) {
        drag.moved = true;
      }

      const dx = mx - drag.lastX;
      const dy = my - drag.lastY;
      if (dx !== 0 || dy !== 0) {
        applyPanDelta(hooks, dx, dy);
        hooks.onActivity();
      }

      drag.lastX = mx;
      drag.lastY = my;
      return;
    }

    // 3D orbit drag
    if (
      !drag.moved &&
      Math.hypot(mx - drag.startX, my - drag.startY) > DRAG_THRESHOLD_PX
    ) {
      drag.moved = true;
    }

    const dsx = mx - drag.lastX;
    const dsy = my - drag.lastY;
    const now = performance.now();
    const elapsedMs = now - drag.lastMoveTime;

    if (dsx !== 0 || dsy !== 0) {
      const dyaw = dsx * ORBIT_RAD_PER_PX;
      const dpitch = dsy * ORBIT_RAD_PER_PX;
      const cam = hooks.getCamera();
      const yaw = cam.yaw + dyaw;
      const pitch = clamp(cam.pitch + dpitch, -MAX_PITCH_3D, MAX_PITCH_3D);

      hooks.setCameraImmediate({ yaw, pitch });
      hooks.setTargetCamera({ yaw, pitch });

      const dtSec = clamp(elapsedMs / 1000, 0.008, 0.1);
      const instVyaw = clamp(
        dyaw / dtSec,
        -MAX_FLICK_RAD_PER_SEC,
        MAX_FLICK_RAD_PER_SEC,
      );
      const instVpitch = clamp(
        dpitch / dtSec,
        -MAX_FLICK_RAD_PER_SEC,
        MAX_FLICK_RAD_PER_SEC,
      );

      if (elapsedMs > FLICK_WINDOW_MS) {
        drag.vyaw = instVyaw;
        drag.vpitch = instVpitch;
      } else {
        drag.vyaw = drag.vyaw * 0.45 + instVyaw * 0.55;
        drag.vpitch = drag.vpitch * 0.45 + instVpitch * 0.55;
      }

      drag.lastMoveTime = now;
      hooks.onActivity();
    }

    drag.lastX = mx;
    drag.lastY = my;
  };

  const finishDrag = (e: PointerEvent, cancelled: boolean): void => {
    if (drag === null || e.pointerId !== drag.pointerId) return;

    const activeDrag = drag;
    drag = null;
    tryReleasePointerCapture(canvas, e.pointerId);
    hooks.setPointerActive(false);

    if (activeDrag.kind === 'node') {
      if (activeDrag.moved) {
        const physics = hooks.getPhysics();
        physics.unpinNode(activeDrag.node.id);
        physics.reheat(Math.max(physics.getAlpha(), 0.25), 0);
      } else if (!cancelled) {
        hooks.onSelectNode(activeDrag.node);
      }
    } else if (activeDrag.kind === 'orbit') {
      const withinFlickWindow =
        !cancelled &&
        activeDrag.moved &&
        performance.now() - activeDrag.lastMoveTime <= FLICK_WINDOW_MS;

      if (withinFlickWindow && !hooks.isReducedMotion()) {
        hooks.setOrbitInertia(activeDrag.vyaw, activeDrag.vpitch);
      } else {
        hooks.setOrbitInertia(0, 0);
      }
    }

    hooks.onActivity();
    const { mx, my } = getCanvasPoint(canvas, e.clientX, e.clientY);
    updateHoverCursor(canvas, hooks, mx, my);
  };

  const onPointerUp = (e: PointerEvent): void => {
    finishDrag(e, false);
  };

  const onPointerCancel = (e: PointerEvent): void => {
    finishDrag(e, true);
  };

  const onPointerLeave = (): void => {
    if (drag !== null) return;
    hooks.setHoveredNodeId(null);
    hooks.setPointerActive(false);
    canvas.style.cursor = 'grab';
  };

  const onContextMenu = (e: MouseEvent): void => {
    e.preventDefault();
  };

  const onWheel = (e: WheelEvent): void => {
    e.preventDefault();

    const scale =
      e.deltaMode === 1
        ? DELTA_LINE_PX
        : e.deltaMode === 2
          ? DELTA_PAGE_PX
          : 1;
    const dx = (Number.isFinite(e.deltaX) ? e.deltaX : 0) * scale;
    const dy = (Number.isFinite(e.deltaY) ? e.deltaY : 0) * scale;
    const { mx, my, cx, cy } = getCanvasPoint(canvas, e.clientX, e.clientY);

    if (hooks.getMode3D()) {
      const horizontalSwipe =
        Math.abs(dx) > Math.abs(dy) * 1.35 && Math.abs(dx) > 2 && !e.ctrlKey;

      if (e.shiftKey || horizontalSwipe) {
        const delta = e.shiftKey
          ? Math.abs(dx) > Math.abs(dy)
            ? dx
            : dy
          : dx;
        const target = hooks.getTargetCamera();
        applyTargetCamera(hooks, {
          yaw: target.yaw + (-delta / 120) * WHEEL_YAW_STEP,
        });
      } else if (e.altKey) {
        const target = hooks.getTargetCamera();
        applyTargetCamera(hooks, {
          pitch: clamp(
            target.pitch - (-dy / 120) * WHEEL_PITCH_STEP,
            -MAX_PITCH_3D,
            MAX_PITCH_3D,
          ),
        });
      } else {
        applyCursorAnchoredZoom(hooks, mx, my, cx, cy, dy);
      }
    } else {
      applyCursorAnchoredZoom(hooks, mx, my, cx, cy, dy);
    }

    hooks.onActivity();
  };

  const onKeyDown = (e: KeyboardEvent): void => {
    if (!hooks.getMode3D()) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;

    const target = hooks.getTargetCamera();

    switch (e.key) {
      case 'ArrowLeft':
        e.preventDefault();
        applyTargetCamera(hooks, { yaw: target.yaw - KEY_YAW_STEP });
        hooks.onActivity();
        return;
      case 'ArrowRight':
        e.preventDefault();
        applyTargetCamera(hooks, { yaw: target.yaw + KEY_YAW_STEP });
        hooks.onActivity();
        return;
      case 'ArrowUp':
        e.preventDefault();
        applyTargetCamera(hooks, {
          pitch: clamp(
            target.pitch - KEY_PITCH_STEP,
            -MAX_PITCH_3D,
            MAX_PITCH_3D,
          ),
        });
        hooks.onActivity();
        return;
      case 'ArrowDown':
        e.preventDefault();
        applyTargetCamera(hooks, {
          pitch: clamp(
            target.pitch + KEY_PITCH_STEP,
            -MAX_PITCH_3D,
            MAX_PITCH_3D,
          ),
        });
        hooks.onActivity();
        return;
      default:
        break;
    }

    if (e.code === 'Space') {
      e.preventDefault();
      if (!e.repeat && !hooks.isReducedMotion()) {
        hooks.setAutoSpin(!hooks.getAutoSpin());
        hooks.onActivity();
      }
    }
  };

  canvas.addEventListener('pointerdown', onPointerDown);
  canvas.addEventListener('pointermove', onPointerMove);
  canvas.addEventListener('pointerup', onPointerUp);
  canvas.addEventListener('pointercancel', onPointerCancel);
  canvas.addEventListener('pointerleave', onPointerLeave);
  canvas.addEventListener('contextmenu', onContextMenu);
  canvas.addEventListener('wheel', onWheel, { passive: false });
  canvas.addEventListener('keydown', onKeyDown);

  return () => {
    canvas.removeEventListener('pointerdown', onPointerDown);
    canvas.removeEventListener('pointermove', onPointerMove);
    canvas.removeEventListener('pointerup', onPointerUp);
    canvas.removeEventListener('pointercancel', onPointerCancel);
    canvas.removeEventListener('pointerleave', onPointerLeave);
    canvas.removeEventListener('contextmenu', onContextMenu);
    canvas.removeEventListener('wheel', onWheel);
    canvas.removeEventListener('keydown', onKeyDown);

    if (drag !== null) {
      if (drag.kind === 'node' && drag.moved) {
        hooks.getPhysics().unpinNode(drag.node.id);
      }
      tryReleasePointerCapture(canvas, drag.pointerId);
      hooks.setPointerActive(false);
      drag = null;
    }

    canvas.style.cursor = '';
  };
}
