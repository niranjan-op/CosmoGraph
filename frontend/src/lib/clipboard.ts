/**
 * Extract pasted files (screenshots, images, documents) from a ClipboardEvent's DataTransfer.
 * Assigns a clean filename when the browser supplies an unnamed screenshot blob.
 */
export function extractClipboardFiles(clipboardData: DataTransfer | null | undefined): File[] {
  if (!clipboardData) return []
  const files: File[] = []
  const seen = new Set<string>()

  const pushFile = (raw: File | null) => {
    if (!raw) return
    const key = `${raw.name}:${raw.size}:${raw.type}`
    if (seen.has(key)) return
    seen.add(key)

    if (raw.name && raw.name.trim()) {
      files.push(raw)
      return
    }
    const ext = raw.type.startsWith('image/')
      ? raw.type.split('/')[1]?.replace(/[^a-z0-9]/gi, '') || 'png'
      : 'bin'
    const named = new File([raw], `pasted-${Date.now()}.${ext}`, {
      type: raw.type || 'image/png',
    })
    files.push(named)
  }

  if (clipboardData.items && clipboardData.items.length > 0) {
    for (const item of Array.from(clipboardData.items)) {
      if (item.kind === 'file') {
        pushFile(item.getAsFile())
      }
    }
  }
  if (files.length === 0 && clipboardData.files && clipboardData.files.length > 0) {
    for (const file of Array.from(clipboardData.files)) {
      pushFile(file)
    }
  }
  return files
}
