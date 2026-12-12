/** Parse and validate comma/whitespace-separated reference m/z values. */
export function parseMassList(raw: unknown): number[] {
  if (Array.isArray(raw)) {
    return raw.map((item) => {
      const value = Number(item)
      if (!Number.isFinite(value) || value <= 0) {
        throw new Error(`参考离子 m/z 无效：${String(item)}`)
      }
      return value
    })
  }
  const text = String(raw ?? '').trim()
  if (!text) return []
  return text
    .split(/[,，\s]+/)
    .filter(Boolean)
    .map((token) => {
      const value = Number(token)
      if (!Number.isFinite(value) || value <= 0) {
        throw new Error(`参考离子 m/z 无效：${token}`)
      }
      return value
    })
}

/** Normalize extraction parameters before sending to backend parameter endpoints. */
export function normalizeExtractionParams(raw: Record<string, unknown>): Record<string, unknown> {
  const result = { ...raw }
  if ('reference_mz' in result) {
    result.reference_mz = parseMassList(result.reference_mz)
  }
  return result
}
