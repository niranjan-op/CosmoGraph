declare module 'd3-force-3d' {
  export interface SimulationNodeDatum3D {
    index?: number;
    x?: number;
    y?: number;
    z?: number;
    vx?: number;
    vy?: number;
    vz?: number;
    fx?: number | null;
    fy?: number | null;
    fz?: number | null;
  }

  export interface SimulationLinkDatum3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > {
    source: string | number | Node;
    target: string | number | Node;
    index?: number;
  }

  export type ForceAccessor3D<Datum, Value> = (
    datum: Datum,
    index: number,
    data: Datum[],
  ) => Value;

  export interface Force3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > {
    (alpha: number): void;
    initialize?: (
      nodes: Node[],
      random?: () => number,
      numDimensions?: number,
    ) => void;
  }

  export interface ForceSimulation3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > {
    numDimensions(): 1 | 2 | 3;
    numDimensions(dimensions: 2 | 3): this;
    alpha(): number;
    alpha(alpha: number): this;
    alphaMin(): number;
    alphaMin(min: number): this;
    alphaDecay(): number;
    alphaDecay(decay: number): this;
    alphaTarget(): number;
    alphaTarget(target: number): this;
    velocityDecay(): number;
    velocityDecay(decay: number): this;
    nodes(): Node[];
    nodes(nodes: Node[]): this;
    force(name: string): Force3D<Node> | undefined;
    force(name: string, force: Force3D<Node> | null): this;
    tick(iterations?: number): this;
    stop(): this;
    restart(): this;
    find(x: number, y?: number, z?: number, radius?: number): Node | undefined;
    on(
      typenames: string,
      listener: ((this: ForceSimulation3D<Node>) => void) | null,
    ): this;
  }

  export interface ForceManyBody3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > extends Force3D<Node> {
    strength(): number | ForceAccessor3D<Node, number>;
    strength(strength: number | ForceAccessor3D<Node, number>): this;
    distanceMin(): number;
    distanceMin(distance: number): this;
    distanceMax(): number;
    distanceMax(distance: number): this;
    theta(): number;
    theta(theta: number): this;
  }

  export interface ForceLink3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
    Link extends SimulationLinkDatum3D<Node> = SimulationLinkDatum3D<Node>,
  > extends Force3D<Node> {
    links(): Link[];
    links(links: Link[]): this;
    id(): ForceAccessor3D<Node, string | number>;
    id(id: ForceAccessor3D<Node, string | number>): this;
    iterations(): number;
    iterations(iterations: number): this;
    strength(): number | ForceAccessor3D<Link, number>;
    strength(strength: number | ForceAccessor3D<Link, number>): this;
    distance(): number | ForceAccessor3D<Link, number>;
    distance(distance: number | ForceAccessor3D<Link, number>): this;
  }

  export interface ForceCenter3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > extends Force3D<Node> {
    x(): number;
    x(x: number): this;
    y(): number;
    y(y: number): this;
    z(): number;
    z(z: number): this;
    strength(): number;
    strength(strength: number): this;
  }

  export interface ForceCollide3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > extends Force3D<Node> {
    radius(): ForceAccessor3D<Node, number>;
    radius(radius: number | ForceAccessor3D<Node, number>): this;
    strength(): number;
    strength(strength: number): this;
    iterations(): number;
    iterations(iterations: number): this;
  }

  export interface ForcePosition3D<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  > extends Force3D<Node> {
    strength(): number | ForceAccessor3D<Node, number>;
    strength(strength: number | ForceAccessor3D<Node, number>): this;
    x(): number | ForceAccessor3D<Node, number>;
    x(x: number | ForceAccessor3D<Node, number>): this;
    y(): number | ForceAccessor3D<Node, number>;
    y(y: number | ForceAccessor3D<Node, number>): this;
    z(): number | ForceAccessor3D<Node, number>;
    z(z: number | ForceAccessor3D<Node, number>): this;
  }

  export function forceSimulation<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(nodes?: Node[], numDimensions?: 2 | 3): ForceSimulation3D<Node>;

  export function forceManyBody<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(): ForceManyBody3D<Node>;

  export function forceLink<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
    Link extends SimulationLinkDatum3D<Node> = SimulationLinkDatum3D<Node>,
  >(links?: Link[]): ForceLink3D<Node, Link>;

  export function forceCenter<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(x?: number, y?: number, z?: number): ForceCenter3D<Node>;

  export function forceCollide<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(radius?: number | ForceAccessor3D<Node, number>): ForceCollide3D<Node>;

  export function forceX<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(x?: number | ForceAccessor3D<Node, number>): ForcePosition3D<Node>;

  export function forceY<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(y?: number | ForceAccessor3D<Node, number>): ForcePosition3D<Node>;

  export function forceZ<
    Node extends SimulationNodeDatum3D = SimulationNodeDatum3D,
  >(z?: number | ForceAccessor3D<Node, number>): ForcePosition3D<Node>;
}
