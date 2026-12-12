const vectorCache = new WeakMap<object, unknown[]>()
let sharedMeasureContext: CanvasRenderingContext2D | null | undefined

export function measureContext() {
  if (sharedMeasureContext !== undefined) return sharedMeasureContext
  sharedMeasureContext =
    typeof document !== 'undefined' ? document.createElement('canvas').getContext('2d') : null
  return sharedMeasureContext
}

export function niceTicks(low: number, high: number, count = 5): number[] {
  const span = high - low
  if (!Number.isFinite(span) || span <= 0) return Number.isFinite(low) ? [low] : []
  const rough = span / count
  const pow = 10 ** Math.floor(Math.log10(rough))
  const fraction = rough / pow
  const nice = fraction <= 1.5 ? 1 : fraction <= 3 ? 2 : fraction <= 7 ? 5 : 10
  const step = nice * pow
  const start = Math.ceil(low / step) * step
  const ticks: number[] = []
  for (let val = start; val <= high + step * 1e-6; val += step) {
    ticks.push(Number(val.toPrecision(12)))
  }
  return ticks.length >= 2
    ? ticks
    : Array.from({ length: 6 }, (_, i) => low + ((high - low) * i) / 5)
}

/** Plotly 6 transports NumPy vectors as little-endian base64 typed arrays. */
export function spectrumVector(value: unknown): unknown[] | undefined {
  if (Array.isArray(value)) return value
  if (!value || typeof value !== 'object') return
  const cached = vectorCache.get(value)
  if (cached) return cached
  const encoded = value as { dtype?: string; bdata?: string }
  if (!encoded.dtype || !encoded.bdata) return
  const readers: Record<string, [number, (data: DataView, offset: number) => number]> = {
    f8: [8, (data, offset) => data.getFloat64(offset, true)],
    f4: [4, (data, offset) => data.getFloat32(offset, true)],
    i4: [4, (data, offset) => data.getInt32(offset, true)],
    u4: [4, (data, offset) => data.getUint32(offset, true)],
    i2: [2, (data, offset) => data.getInt16(offset, true)],
    u2: [2, (data, offset) => data.getUint16(offset, true)],
    i1: [1, (data, offset) => data.getInt8(offset)],
    u1: [1, (data, offset) => data.getUint8(offset)],
  }
  const reader = readers[encoded.dtype.replace(/^[<=>]/, '')]
  if (!reader) return
  const decoded = atob(encoded.bdata)
  const bytes = Uint8Array.from(decoded, (character) => character.charCodeAt(0))
  if (bytes.length % reader[0]) return
  const data = new DataView(bytes.buffer)
  const result = Array.from({ length: bytes.length / reader[0] }, (_, index) =>
    reader[1](data, index * reader[0]),
  )
  vectorCache.set(value, result)
  return result
}
