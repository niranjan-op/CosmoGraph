import { useEffect, useId, useState, type RefObject } from "react"

import { cn } from "@/lib/utils"

export type BeamAnchor = "center" | "right" | "left" | "top" | "bottom"

export interface AnimatedBeamProps {
  className?: string
  containerRef: RefObject<HTMLElement | null>
  fromRef: RefObject<HTMLElement | null>
  toRef: RefObject<HTMLElement | null>
  fromAnchor?: BeamAnchor
  toAnchor?: BeamAnchor
  curvature?: number
  reverse?: boolean
  pathColor?: string
  pathWidth?: number
  pathOpacity?: number
  gradientStartColor?: string
  gradientStopColor?: string
  delay?: number
  duration?: number
  repeat?: number
  repeatDelay?: number
  startXOffset?: number
  startYOffset?: number
  endXOffset?: number
  endYOffset?: number
  showArrow?: boolean
}

function getAnchorPoint(
  rect: DOMRect,
  containerRect: DOMRect,
  anchor: BeamAnchor
): { x: number; y: number } {
  const left = rect.left - containerRect.left
  const top = rect.top - containerRect.top
  switch (anchor) {
    case "right":
      return { x: left + rect.width, y: top + rect.height / 2 }
    case "left":
      return { x: left, y: top + rect.height / 2 }
    case "top":
      return { x: left + rect.width / 2, y: top }
    case "bottom":
      return { x: left + rect.width / 2, y: top + rect.height }
    case "center":
    default:
      return { x: left + rect.width / 2, y: top + rect.height / 2 }
  }
}

export const AnimatedBeam: React.FC<AnimatedBeamProps> = ({
  className,
  containerRef,
  fromRef,
  toRef,
  fromAnchor = "right",
  toAnchor = "left",
  curvature = 0,
  reverse = false,
  duration = 3.6,
  delay = 0,
  pathColor = "var(--border-subtle, rgba(148, 163, 184, 0.45))",
  pathWidth = 2.2,
  pathOpacity = 0.75,
  gradientStartColor = "var(--aurora-cyan, #2fd6ff)",
  gradientStopColor = "var(--aurora-violet, #8b3dff)",
  repeat = Infinity,
  startXOffset = 0,
  startYOffset = 0,
  endXOffset = 0,
  endYOffset = 0,
  showArrow = true,
}) => {
  const id = useId()
  const [pathD, setPathD] = useState("")
  const [arrowTransform, setArrowTransform] = useState<string | null>(null)
  const [svgDimensions, setSvgDimensions] = useState({ width: 0, height: 0 })
  const [endpoints, setEndpoints] = useState<{
    startX: number
    startY: number
    endX: number
    endY: number
  } | null>(null)
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false
  )

  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)")
    const onChange = () => setReducedMotion(mq.matches)
    mq.addEventListener("change", onChange)
    return () => mq.removeEventListener("change", onChange)
  }, [])

  useEffect(() => {
    const updatePath = () => {
      if (containerRef.current && fromRef.current && toRef.current) {
        const containerRect = containerRef.current.getBoundingClientRect()
        const rectA = fromRef.current.getBoundingClientRect()
        const rectB = toRef.current.getBoundingClientRect()

        const svgWidth = containerRect.width
        const svgHeight = containerRect.height
        setSvgDimensions({ width: svgWidth, height: svgHeight })

        const ptA = getAnchorPoint(rectA, containerRect, fromAnchor)
        const ptB = getAnchorPoint(rectB, containerRect, toAnchor)

        const startX = ptA.x + startXOffset
        const startY = ptA.y + startYOffset
        const endX = ptB.x + endXOffset
        const endY = ptB.y + endYOffset

        setEndpoints({ startX, startY, endX, endY })

        const controlX = (startX + endX) / 2
        const controlY = (startY + endY) / 2 - curvature
        const d = `M ${startX},${startY} Q ${controlX},${controlY} ${endX},${endY}`
        setPathD(d)

        // Place directional arrowhead slightly toward destination (t = 0.62)
        const t = 0.62
        const omt = 1 - t
        const arrowX =
          omt * omt * startX + 2 * omt * t * controlX + t * t * endX
        const arrowY =
          omt * omt * startY + 2 * omt * t * controlY + t * t * endY
        const tx = 2 * omt * (controlX - startX) + 2 * t * (endX - controlX)
        const ty = 2 * omt * (controlY - startY) + 2 * t * (endY - controlY)
        const angleDeg = (Math.atan2(ty, tx) * 180) / Math.PI
        setArrowTransform(`translate(${arrowX}, ${arrowY}) rotate(${angleDeg})`)
      }
    }

    const resizeObserver = new ResizeObserver(() => {
      updatePath()
    })

    if (containerRef.current) {
      resizeObserver.observe(containerRef.current)
    }

    updatePath()

    return () => {
      resizeObserver.disconnect()
    }
  }, [
    containerRef,
    fromRef,
    toRef,
    fromAnchor,
    toAnchor,
    curvature,
    reverse,
    startXOffset,
    startYOffset,
    endXOffset,
    endYOffset,
  ])

  const dx = endpoints ? endpoints.endX - endpoints.startX : 100
  const dy = endpoints ? endpoints.endY - endpoints.startY : 0
  const sx = endpoints?.startX ?? 0
  const ex = endpoints?.endX ?? 100
  const sy = endpoints?.startY ?? 0
  const ey = endpoints?.endY ?? 0

  const coords = reverse
    ? {
        x1: [ex + dx * 0.3, sx - dx * 0.4],
        x2: [ex, sx - dx * 0.6],
        y1: [ey + dy * 0.3, sy - dy * 0.4],
        y2: [ey, sy - dy * 0.6],
      }
    : {
        x1: [sx - dx * 0.3, ex + dx * 0.4],
        x2: [sx, ex + dx * 0.6],
        y1: [sy - dy * 0.3, ey + dy * 0.4],
        y2: [sy, ey + dy * 0.6],
      }

  const repeatCount = repeat === Infinity ? "indefinite" : String(repeat)
  const durStr = `${duration}s`
  const beginStr = `${delay}s`

  return (
    <svg
      fill="none"
      width={svgDimensions.width}
      height={svgDimensions.height}
      xmlns="http://www.w3.org/2000/svg"
      className={cn(
        "pointer-events-none absolute top-0 left-0 z-20 transform-gpu stroke-2",
        className
      )}
      viewBox={`0 0 ${svgDimensions.width} ${svgDimensions.height}`}
    >
      {/* Background connector path */}
      <path
        d={pathD}
        stroke={pathColor}
        strokeWidth={pathWidth}
        strokeOpacity={pathOpacity}
        strokeLinecap="round"
      />

      {/* Luminous neon beam glow layer */}
      <path
        d={pathD}
        strokeWidth={pathWidth + 3.2}
        stroke={`url(#${id})`}
        strokeOpacity="0.75"
        strokeLinecap="round"
        className="filter blur-[2px]"
      />

      {/* Focused bright core beam */}
      <path
        d={pathD}
        strokeWidth={pathWidth + 0.8}
        stroke={`url(#${id})`}
        strokeOpacity="1"
        strokeLinecap="round"
      />

      {/* Directional arrowhead */}
      {showArrow && arrowTransform && (
        <g transform={arrowTransform}>
          <path
            d="M -7 -6 L 7 0 L -7 6 Z"
            fill={gradientStartColor}
            opacity={0.65}
            className="filter blur-[3px]"
          >
            {!reducedMotion && (
              <>
                <animate
                  attributeName="opacity"
                  values="0.35;0.95;0.35"
                  dur="2.2s"
                  begin={beginStr}
                  repeatCount="indefinite"
                />
                <animateTransform
                  attributeName="transform"
                  type="scale"
                  values="0.95;1.25;0.95"
                  dur="2.2s"
                  begin={beginStr}
                  repeatCount="indefinite"
                />
              </>
            )}
          </path>
          <path
            d="M -6 -5 L 6 0 L -6 5 Z"
            fill={gradientStartColor}
            stroke="var(--background)"
            strokeWidth="0.9"
          >
            {!reducedMotion && (
              <animate
                attributeName="fill"
                values={`${gradientStartColor};${gradientStopColor};#38bdf8;#14f194;${gradientStartColor}`}
                dur="2.6s"
                begin={beginStr}
                repeatCount="indefinite"
              />
            )}
          </path>
        </g>
      )}

      <defs>
        <linearGradient
          id={id}
          gradientUnits="userSpaceOnUse"
          x1={sx}
          x2={ex}
          y1={sy}
          y2={ey}
        >
          {!reducedMotion && (
            <>
              <animate
                attributeName="x1"
                values={`${coords.x1[0]};${coords.x1[1]}`}
                dur={durStr}
                begin={beginStr}
                repeatCount={repeatCount}
                calcMode="spline"
                keyTimes="0;1"
                keySplines="0.16 1 0.3 1"
              />
              <animate
                attributeName="x2"
                values={`${coords.x2[0]};${coords.x2[1]}`}
                dur={durStr}
                begin={beginStr}
                repeatCount={repeatCount}
                calcMode="spline"
                keyTimes="0;1"
                keySplines="0.16 1 0.3 1"
              />
              <animate
                attributeName="y1"
                values={`${coords.y1[0]};${coords.y1[1]}`}
                dur={durStr}
                begin={beginStr}
                repeatCount={repeatCount}
                calcMode="spline"
                keyTimes="0;1"
                keySplines="0.16 1 0.3 1"
              />
              <animate
                attributeName="y2"
                values={`${coords.y2[0]};${coords.y2[1]}`}
                dur={durStr}
                begin={beginStr}
                repeatCount={repeatCount}
                calcMode="spline"
                keyTimes="0;1"
                keySplines="0.16 1 0.3 1"
              />
            </>
          )}
          <stop stopColor={gradientStartColor} stopOpacity="0" />
          <stop stopColor={gradientStartColor} stopOpacity="1" />
          <stop offset="35%" stopColor="#38bdf8" stopOpacity="1" />
          <stop offset="70%" stopColor={gradientStopColor} stopOpacity="1" />
          <stop offset="100%" stopColor={gradientStopColor} stopOpacity="0" />
        </linearGradient>
      </defs>
    </svg>
  )
}
