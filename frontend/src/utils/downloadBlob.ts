/** Trigger a browser download of a file received from the API. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

/** A title as a file name without extension; Hebrew and accents are kept. */
export function toFilename(title: string | null, fallback: string): string {
  const name = (title ?? '').replace(/[^\p{L}\p{M}\p{N} _-]+/gu, ' ').replace(/\s+/g, ' ').trim()
  return name.slice(0, 120).trim() || fallback
}
