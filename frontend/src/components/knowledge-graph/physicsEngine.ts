import {
  forceLink,
  forceManyBody,
  forceSimulation,
} from 'd3-force-3d';
import type {
  Force3D,
  ForceLink3D,
  ForceManyBody3D,
  ForceSimulation3D,
  SimulationLinkDatum3D,
} from 'd3-force-3d';
import {
  DEFAULT_FORCE_CONFIG,
  TIER_Y_TARGETS,
} from './types.ts';
import type {
  ForceConfig,
  GraphNode,
  PhysicsLink,
} from './types.ts';

export const ALPHA_MIN = 0.001;
export const ALPHA_DECAY = 0.018;
export const VELOCITY_DECAY = 0.34;
export const COLLIDE_PADDING = 24;
export const MAX_VELOCITY = 48;
export const THETA = 0.8;
export const DISTANCE_MIN = 15;
export const LINK_STIFFNESS_NUMERATOR = 0.42;
export const ORPHAN_CENTER_RATIO = 0.046 / 0.06;
export const TIER_PULL_STRENGTH = 0.095;

const COLLIDE_CELL_SIZE = 56;
const COLLIDE_STRENGTH = 0.38;
const CHARGE_3D_MULTIPLIER = 1.45;
const REHEAT_ALPHA = 0.55;
const WARMUP_ALPHA = 0.78;
const REBLOOM_ALPHA = 0.85;
const REBLOOM_SPEED = 6.0;
const VELOCITY_JITTER_EPSILON = 1e-4;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const CELL_HASH_BOUND = 16384;
const CELL_HASH_STRIDE = 32768;

type ClonedLink = SimulationLinkDatum3D<GraphNode>;

function getEndpointId(endpoint: string | GraphNode): string {
  return typeof endpoint === 'string' ? endpoint : endpoint.id;
}

function getCellKey(cx: number, cy: number, cz: number): number | string {
  if (
    cx >= -CELL_HASH_BOUND &&
    cx < CELL_HASH_BOUND &&
    cy >= -CELL_HASH_BOUND &&
    cy < CELL_HASH_BOUND &&
    cz >= -CELL_HASH_BOUND &&
    cz < CELL_HASH_BOUND
  ) {
    return (
      ((cx + CELL_HASH_BOUND) * CELL_HASH_STRIDE + (cy + CELL_HASH_BOUND)) *
        CELL_HASH_STRIDE +
      (cz + CELL_HASH_BOUND)
    );
  }
  return `${cx},${cy},${cz}`;
}

/**
 * Deterministic 2D/3D force physics engine wrapping `d3-force-3d`.
 * Stops the internal d3-timer so an external requestAnimationFrame loop
 * drives `tick()` deterministically.
 */
export class KnowledgeGraphPhysics {
  private config: ForceConfig;
  private mode3d: boolean;
  private nodes: GraphNode[] = [];
  private nodeMap: Map<string, GraphNode> = new Map();
  private simulation: ForceSimulation3D<GraphNode>;
  private chargeForce: ForceManyBody3D<GraphNode>;
  private linkForce: ForceLink3D<GraphNode, ClonedLink>;

  constructor(
    initialConfig: Partial<ForceConfig> = DEFAULT_FORCE_CONFIG,
    mode3d = false,
  ) {
    this.config = { ...DEFAULT_FORCE_CONFIG, ...initialConfig };
    this.mode3d = mode3d;

    this.chargeForce = forceManyBody<GraphNode>()
      .theta(THETA)
      .distanceMin(DISTANCE_MIN);

    this.linkForce = forceLink<GraphNode, ClonedLink>([]).id((d) => d.id);

    this.simulation = forceSimulation<GraphNode>([], this.mode3d ? 3 : 2)
      .alphaMin(ALPHA_MIN)
      .alphaDecay(ALPHA_DECAY)
      .velocityDecay(VELOCITY_DECAY)
      .force('charge', this.chargeForce)
      .force('link', this.linkForce)
      .force('collide', this.createCollideForce())
      .force('centerGravity', this.createCenterGravityForce());

    this.simulation.stop();
    this.applyChargeConfig();
    this.applyLinkConfig();
  }

  /**
   * Replaces the active simulation nodes and links, cloning link endpoints so
   * `d3-force-3d` never mutates caller `PhysicsLink` objects.
   */
  setGraph(nodes: GraphNode[], links: PhysicsLink[]): void {
    this.nodes = nodes;
    this.nodeMap = new Map(nodes.map((node) => [node.id, node]));

    const clonedLinks: ClonedLink[] = [];
    for (const link of links) {
      const source = getEndpointId(link.source);
      const target = getEndpointId(link.target);
      if (this.nodeMap.has(source) && this.nodeMap.has(target)) {
        clonedLinks.push({ source, target });
      }
    }

    this.simulation.numDimensions(this.mode3d ? 3 : 2);
    this.simulation.nodes(nodes);
    this.linkForce.links(clonedLinks);
    this.applyChargeConfig();
    this.applyLinkConfig();
    this.simulation.alpha(1).alphaTarget(0);
    this.simulation.stop();
  }

  /**
   * Switches between 2D and 3D simulation modes while preserving existing `z`
   * coordinates when returning to 2D.
   */
  setMode3D(mode3d: boolean): void {
    if (this.mode3d === mode3d) return;
    this.mode3d = mode3d;
    if (!mode3d) {
      for (const node of this.nodes) {
        node.vz = 0;
      }
    }
    this.simulation.numDimensions(mode3d ? 3 : 2);
    this.applyChargeConfig();
    this.simulation.alpha(Math.max(this.simulation.alpha(), REHEAT_ALPHA));
  }

  /**
   * Updates force configuration live and optionally reheats the simulation.
   */
  updateConfig(partial: Partial<ForceConfig>, reheat = true): void {
    this.config = { ...this.config, ...partial };
    this.applyChargeConfig();
    this.applyLinkConfig();
    if (reheat) {
      this.simulation.alpha(Math.max(this.simulation.alpha(), REHEAT_ALPHA));
    }
  }

  /**
   * Synchronously steps up to `maxTicks` within `budgetMs`, then sets `alpha`
   * to `0.78` for live bloom animation.
   */
  warmup(maxTicks = 25, budgetMs = 25): number {
    const start = performance.now();
    let executed = 0;

    for (let i = 0; i < maxTicks; i++) {
      if (budgetMs <= 0 || (i > 0 && performance.now() - start >= budgetMs)) {
        break;
      }
      this.simulation.tick(1);
      this.clampVelocities();
      executed++;
    }

    this.simulation.alpha(WARMUP_ALPHA);
    return executed;
  }

  /**
   * Advances the simulation by a single step, returning `0` once cooled below
   * `ALPHA_MIN`.
   */
  tick(): number {
    if (this.simulation.alpha() <= ALPHA_MIN) {
      this.simulation.alpha(0);
      return 0;
    }

    this.simulation.tick(1);
    this.clampVelocities();

    const alpha = this.simulation.alpha();
    if (alpha <= ALPHA_MIN) {
      this.simulation.alpha(0);
      return 0;
    }
    return alpha;
  }

  reheat(alpha = WARMUP_ALPHA, alphaTarget = 0): void {
    this.simulation.alpha(alpha).alphaTarget(alphaTarget);
  }

  /**
   * Injects outward radial velocity kicks (`6.0 px/tick`) to all non-pinned
   * nodes and raises `alpha` to `0.85`.
   */
  rebloom(): void {
    const total = Math.max(1, this.nodes.length);

    for (let i = 0; i < this.nodes.length; i++) {
      const node = this.nodes[i];
      if (node.pinned) continue;

      if (this.mode3d) {
        const len = Math.hypot(node.x, node.y, node.z);
        if (len > 1e-6) {
          node.vx += (node.x / len) * REBLOOM_SPEED;
          node.vy += (node.y / len) * REBLOOM_SPEED;
          node.vz += (node.z / len) * REBLOOM_SPEED;
        } else {
          const angle = i * GOLDEN_ANGLE;
          const uz = 1 - (2 * (i + 0.5)) / total;
          const rXY = Math.sqrt(Math.max(0, 1 - uz * uz));
          node.vx += rXY * Math.cos(angle) * REBLOOM_SPEED;
          node.vy += rXY * Math.sin(angle) * REBLOOM_SPEED;
          node.vz += uz * REBLOOM_SPEED;
        }
      } else {
        const len = Math.hypot(node.x, node.y);
        if (len > 1e-6) {
          node.vx += (node.x / len) * REBLOOM_SPEED;
          node.vy += (node.y / len) * REBLOOM_SPEED;
        } else {
          const angle = i * GOLDEN_ANGLE;
          node.vx += Math.cos(angle) * REBLOOM_SPEED;
          node.vy += Math.sin(angle) * REBLOOM_SPEED;
        }
      }
    }

    this.simulation.alpha(REBLOOM_ALPHA);
  }

  pinNode(id: string, x: number, y: number, z?: number): void {
    const node = this.nodeMap.get(id);
    if (!node) return;
    node.pinned = true;
    node.fx = x;
    node.fy = y;
    node.x = x;
    node.y = y;
    if (z !== undefined) {
      node.fz = z;
      node.z = z;
    }
    node.vx = 0;
    node.vy = 0;
    node.vz = 0;
  }

  unpinNode(id: string): void {
    const node = this.nodeMap.get(id);
    if (!node) return;
    node.pinned = false;
    node.fx = null;
    node.fy = null;
    node.fz = null;
  }

  getAlpha(): number {
    return this.simulation.alpha();
  }

  getConfig(): ForceConfig {
    return { ...this.config };
  }

  isMode3D(): boolean {
    return this.mode3d;
  }

  private applyChargeConfig(): void {
    const strength =
      -this.config.repelStrength * (this.mode3d ? CHARGE_3D_MULTIPLIER : 1.0);
    this.chargeForce.strength(() => strength);
  }

  private applyLinkConfig(): void {
    this.linkForce
      .distance((link) => {
        const s = link.source as GraphNode;
        const t = link.target as GraphNode;
        return this.config.linkDistance + Math.min(64, 2.4 * (s.degree + t.degree));
      })
      .strength((link) => {
        const s = link.source as GraphNode;
        const t = link.target as GraphNode;
        return LINK_STIFFNESS_NUMERATOR / Math.max(1, Math.min(s.degree, t.degree));
      });
  }

  private clampVelocities(): void {
    const maxSq = MAX_VELOCITY * MAX_VELOCITY;

    for (const node of this.nodes) {
      if (node.pinned) {
        node.vx = 0;
        node.vy = 0;
        node.vz = 0;
        continue;
      }

      const speedSq = this.mode3d
        ? node.vx * node.vx + node.vy * node.vy + node.vz * node.vz
        : node.vx * node.vx + node.vy * node.vy;

      if (speedSq > maxSq) {
        const scale = MAX_VELOCITY / Math.sqrt(speedSq);
        node.vx *= scale;
        node.vy *= scale;
        if (this.mode3d) {
          node.vz *= scale;
        }
      }

      if (Math.abs(node.vx) < VELOCITY_JITTER_EPSILON) node.vx = 0;
      if (Math.abs(node.vy) < VELOCITY_JITTER_EPSILON) node.vy = 0;
      if (this.mode3d && Math.abs(node.vz) < VELOCITY_JITTER_EPSILON) {
        node.vz = 0;
      }
    }
  }

  private createCollideForce(): Force3D<GraphNode> {
    let simNodes: GraphNode[] = [];

    const force: Force3D<GraphNode> = (alpha: number) => {
      const n = simNodes.length;
      if (n < 2 || alpha <= 0) return;

      const is3d = this.mode3d;
      const grid = new Map<number | string, number[]>();

      for (let i = 0; i < n; i++) {
        const node = simNodes[i];
        const cx = Math.floor(node.x / COLLIDE_CELL_SIZE);
        const cy = Math.floor(node.y / COLLIDE_CELL_SIZE);
        const cz = is3d ? Math.floor(node.z / COLLIDE_CELL_SIZE) : 0;
        const key = getCellKey(cx, cy, cz);
        let bucket = grid.get(key);
        if (!bucket) {
          bucket = [];
          grid.set(key, bucket);
        }
        bucket.push(i);
      }

      const dzMin = is3d ? -1 : 0;
      const dzMax = is3d ? 1 : 0;

      for (let i = 0; i < n; i++) {
        const u = simNodes[i];
        const cx = Math.floor(u.x / COLLIDE_CELL_SIZE);
        const cy = Math.floor(u.y / COLLIDE_CELL_SIZE);
        const cz = is3d ? Math.floor(u.z / COLLIDE_CELL_SIZE) : 0;
        const uPinned = u.pinned || u.fx != null;

        for (let ox = -1; ox <= 1; ox++) {
          for (let oy = -1; oy <= 1; oy++) {
            for (let oz = dzMin; oz <= dzMax; oz++) {
              const bucket = grid.get(getCellKey(cx + ox, cy + oy, cz + oz));
              if (!bucket) continue;

              for (let k = 0; k < bucket.length; k++) {
                const j = bucket[k];
                if (j <= i) continue;

                const v = simNodes[j];
                const vPinned = v.pinned || v.fx != null;
                if (uPinned && vPinned) continue;

                const minDist = u.radius + v.radius + COLLIDE_PADDING;
                const dx = v.x - u.x;
                const dy = v.y - u.y;
                const dz = is3d ? v.z - u.z : 0;
                const distSq = dx * dx + dy * dy + dz * dz;

                if (distSq >= minDist * minDist) continue;

                let dist: number;
                let nx: number;
                let ny: number;
                let nz: number;

                if (distSq < 1e-9) {
                  const angle = ((i * 7 + j * 13) % 360) * (Math.PI / 180);
                  nx = Math.cos(angle);
                  ny = Math.sin(angle);
                  nz = 0;
                  dist = 1e-4;
                } else {
                  dist = Math.sqrt(distSq);
                  nx = dx / dist;
                  ny = dy / dist;
                  nz = dz / dist;
                }

                const impulse = (minDist - dist) * COLLIDE_STRENGTH * alpha;

                if (!uPinned && !vPinned) {
                  const half = 0.5 * impulse;
                  u.vx -= nx * half;
                  u.vy -= ny * half;
                  v.vx += nx * half;
                  v.vy += ny * half;
                  if (is3d) {
                    u.vz -= nz * half;
                    v.vz += nz * half;
                  }
                } else if (!uPinned) {
                  u.vx -= nx * impulse;
                  u.vy -= ny * impulse;
                  if (is3d) {
                    u.vz -= nz * impulse;
                  }
                } else {
                  v.vx += nx * impulse;
                  v.vy += ny * impulse;
                  if (is3d) {
                    v.vz += nz * impulse;
                  }
                }
              }
            }
          }
        }
      }
    };

    force.initialize = (nodes: GraphNode[]) => {
      simNodes = nodes;
    };

    return force;
  }

  private createCenterGravityForce(): Force3D<GraphNode> {
    let simNodes: GraphNode[] = [];

    const force: Force3D<GraphNode> = (alpha: number) => {
      if (simNodes.length === 0 || alpha <= 0) return;

      const useTiers = this.mode3d && this.config.hierarchyTiers;

      for (let i = 0; i < simNodes.length; i++) {
        const node = simNodes[i];
        if (node.pinned) continue;

        const g =
          node.degree === 0
            ? this.config.centerPull * ORPHAN_CENTER_RATIO
            : this.config.centerPull;
        const pull = g * alpha;

        if (node.fx == null) {
          node.vx -= node.x * pull;
        }
        if (node.fy == null) {
          if (useTiers) {
            const targetY = TIER_Y_TARGETS[node.tier];
            node.vy += (targetY - node.y) * TIER_PULL_STRENGTH * alpha;
          } else {
            node.vy -= node.y * pull;
          }
        }
        if (this.mode3d && node.fz == null) {
          node.vz -= node.z * pull;
        }
      }
    };

    force.initialize = (nodes: GraphNode[]) => {
      simNodes = nodes;
    };

    return force;
  }
}
