export function validateRequired(value: string, label: string): string | null {
  if (!value.trim()) {
    return `${label} is required.`
  }
  return null
}

export function validateEmail(value: string): string | null {
  const trimmed = value.trim()
  if (!trimmed) {
    return 'Email address is required.'
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
    return 'Enter an email address in the format you@example.com.'
  }
  return null
}

export function validatePassword(
  value: string,
  options: { minLength?: number; label?: string } = {},
): string | null {
  const label = options.label ?? 'Password'
  if (!value) {
    return `${label} is required.`
  }
  if (options.minLength && value.length < options.minLength) {
    return `${label} must be at least ${options.minLength} characters.`
  }
  return null
}

/**
 * Moves focus to the first invalid form control so screen readers announce its
 * error state immediately after a failed submit.
 */
export function focusFirstInvalidField(form: HTMLFormElement | null): void {
  if (!form) return
  const target = form.querySelector<HTMLElement>(
    '[aria-invalid="true"], :invalid',
  )
  target?.focus()
}
