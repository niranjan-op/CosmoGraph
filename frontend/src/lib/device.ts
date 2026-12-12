const DEVICE_STORAGE_KEY = 'kc_device_id'

export function generateDeviceId(): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? `dev_${crypto.randomUUID()}`
    : `dev_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`
}

export function getDeviceId(): string {
  try {
    const existing = window.localStorage.getItem(DEVICE_STORAGE_KEY)
    if (existing && existing.trim().length >= 3) {
      return existing
    }
    const generated = generateDeviceId()
    window.localStorage.setItem(DEVICE_STORAGE_KEY, generated)
    return generated
  } catch {
    return 'dev_ephemeral_browser_session'
  }
}

export function setDeviceIdStorage(deviceId: string): string {
  const clean = deviceId.trim() || generateDeviceId()
  try {
    window.localStorage.setItem(DEVICE_STORAGE_KEY, clean)
  } catch {
    // ignore storage errors
  }
  return clean
}


