import type { Figure } from '../api/types'

/** Store complete axis ranges after Plotly applies zoom, pan or reset. */
export function readViewport(layout: Record<string, unknown>) {
  const result: Record<string, unknown> = {}
  for (const [name, value] of Object.entries(layout)) {
    if (/^[xy]axis\d*$/.test(name) && value && typeof value === 'object') {
      const axis = value as { range?: unknown[]; autorange?: boolean | string }
      if (axis.range?.length === 2) result[`${name}.range`] = [...axis.range]
      if (axis.autorange !== undefined) result[`${name}.autorange`] = axis.autorange
    } else if (/^scene\d*$/.test(name) && value && typeof value === 'object') {
      const camera = (value as { camera?: unknown }).camera
      if (camera) result[`${name}.camera`] = JSON.parse(JSON.stringify(camera))
    }
  }
  return result
}

export function applyViewport(figure: Figure, viewport: Record<string, unknown>, freeze = false) {
  // Accept legacy incremental viewport records saved by older projects.
  for (const [key, value] of Object.entries(viewport)) {
    const match = /^([xy]axis\d*)\.range(?:\[(\d)\])?$/.exec(key)
    if (match) {
      const axis = (figure.layout[match[1]!] ??= {}) as Record<string, unknown>
      if (match[2] === undefined) axis.range = value
      else ((axis.range ??= []) as unknown[])[Number(match[2])] = value
      if (freeze || viewport[`${match[1]}.autorange`] !== true) axis.autorange = false
    }
  }
  for (const [key, value] of Object.entries(viewport)) {
    if (key.endsWith('.autorange')) {
      const name = key.split('.')[0]!
      const axis = (figure.layout[name] ??= {}) as Record<string, unknown>
      axis.autorange = freeze && axis.range ? false : value
      if (axis.autorange === true) delete axis.range
    } else if (/^scene\d*\.camera$/.test(key)) {
      const name = key.split('.')[0]!
      figure.layout[name] = { ...(figure.layout[name] as object), camera: value }
    }
  }
  return figure
}

/** Plotly emits two index updates for an axis in the same event. Publish complete bounds only. */
export function mergeRelayout(
  viewport: Record<string, unknown>,
  event: Record<string, unknown>,
  previous: Record<string, unknown>,
  numeric = false,
) {
  const ranges = new Map<string, unknown[]>()
  const bound = (value: unknown) =>
    typeof value === 'number'
      ? Number.isFinite(value)
      : !numeric && typeof value === 'string' && value.length > 0
  const valid = (value: unknown): value is unknown[] =>
    Array.isArray(value) && value.length === 2 && bound(value[0]) && bound(value[1])
  for (const [key, value] of Object.entries(event)) {
    const match = /^([xy]axis\d*)\.(range|autorange)(?:\[([01])\])?$/.exec(key)
    if (!match) continue
    const [_, axis, property, index] = match
    if (property === 'autorange') {
      if (typeof value === 'boolean' || typeof value === 'string') viewport[key] = value
      continue
    }
    const name = `${axis}.range`
    if (index === undefined) {
      if (valid(value)) ranges.set(name, [...value])
      continue
    }
    const baseline = viewport[name] ?? previous[name]
    const range = ranges.get(name) ?? (valid(baseline) ? [...baseline] : [])
    range[Number(index)] = value
    ranges.set(name, range)
  }
  for (const [key, range] of ranges) {
    if (valid(range)) {
      viewport[key] = range
      const autorange = key.replace(/\.range$/, '.autorange')
      if (!(autorange in event)) viewport[autorange] = false
    }
  }
  return viewport
}
