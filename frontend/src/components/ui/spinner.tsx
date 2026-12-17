import { cn } from '@/lib/utils'

function Spinner({ className, ...props }: React.ComponentProps<'svg'>) {
  return (
    <svg
      data-slot="spinner"
      role="status"
      aria-label="Loading"
      viewBox="0 0 24 24"
      fill="none"
      className={cn('size-4 shrink-0', className)}
      {...props}
    >
      <circle
        cx="12"
        cy="12"
        r="9"
        stroke="currentColor"
        strokeOpacity="0.18"
        strokeWidth="2"
      />
      <g className="kc-spinner-arc">
        <path
          d="M12 3a9 9 0 0 1 8.485 6"
          stroke="currentColor"
          strokeWidth="2.1"
          strokeLinecap="round"
        />
        <circle cx="20.485" cy="9" r="1.5" fill="currentColor" />
      </g>
      <circle
        cx="12"
        cy="12"
        r="2"
        fill="currentColor"
        className="kc-spinner-core"
      />
    </svg>
  )
}

export { Spinner }
