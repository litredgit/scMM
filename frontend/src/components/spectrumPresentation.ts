import type { Figure } from '../api/types'
import { applyViewport } from './plotViewport'

export interface SpectrumSettings {
  relative: boolean
  labels: boolean
  decimals: number
  threshold: number
  interaction: 'zoom' | 'pan'
  zoomBoth?: boolean
}

export function isMassSpectrum(figure: Figure) {
  const meta = figure.layout.meta as Record<string, unknown> | undefined
  if (meta?.scmm_spectrum === true) return true
  const axis = figure.layout.xaxis as { title?: string | { text?: string } } | undefined
  const title = typeof axis?.title === 'string' ? axis.title : axis?.title?.text
  return /^(?:(?:parent|overlap|fragment)\s+)?m\s*\/\s*z$/i.test(title?.trim() ?? '')
}

function timeAxisTitle(axis: Record<string, unknown> | undefined) {
  const title = axis?.title as { text?: string } | string | undefined
  return typeof title === 'string' ? title : (title?.text ?? '')
}
function isTimeAxis(axis: Record<string, unknown> | undefined) {
  return /^(?:RT|Time|Retention time)\s*\((?:s|min)(?:[;)]|$)/i.test(timeAxisTitle(axis))
}

export function isChromatogram(figure: Figure) {
  if (isMassSpectrum(figure)) return false
  const meta = figure.layout.meta as Record<string, unknown> | undefined
  if (typeof meta?.scmm_chromatogram === 'boolean') return meta.scmm_chromatogram
  return Object.entries(figure.layout).some(
    ([key, value]) =>
      /^xaxis\d*$/.test(key) &&
      /^(?:RT|Retention time)\s*\((?:s|min)(?:[;)]|$)/i.test(
        timeAxisTitle(value as Record<string, unknown>),
      ),
  )
}

const QUAL_CHROMATOGRAM_COLORS = ['#000000', '#c00000', '#0055aa', '#007a3d', '#b86814', '#6b2d8b']

function formatNL(value: number) {
  if (!Number.isFinite(value) || value <= 0) return ''
  return value.toExponential(2).replace(/e\+?/, 'E')
}

const QUAL_FONT = { family: 'Arial, Helvetica, sans-serif', size: 10, color: '#000000' }

function basePeakAnnotation(base: number) {
  const value = formatNL(base)
  if (!value) return
  return {
    xref: 'paper',
    yref: 'paper',
    x: 0.995,
    y: 0.99,
    xanchor: 'right',
    yanchor: 'top',
    text: `NL: ${value}`,
    showarrow: false,
    font: QUAL_FONT,
    bgcolor: 'rgba(255,255,255,0.82)',
  }
}

function withinRange(value: number, range: number[] | undefined) {
  if (range?.length !== 2) return true
  const [first, last] = range as [number, number]
  return value >= Math.min(first, last) && value <= Math.max(first, last)
}

function visibleTrace(trace: Record<string, unknown>) {
  return trace.visible !== false && trace.visible !== 'legendonly'
}

function qualAxis(base: Record<string, unknown> | undefined, extras: Record<string, unknown> = {}) {
  return {
    ...base,
    showline: true,
    linecolor: '#000000',
    linewidth: 1,
    mirror: false,
    ticks: 'outside',
    ticklen: 4,
    tickwidth: 1,
    tickcolor: '#000000',
    tickfont: QUAL_FONT,
    minor: {
      ticks: 'outside',
      ticklen: 2.5,
      tickwidth: 0.8,
      tickcolor: '#000000',
      showgrid: false,
    },
    showgrid: false,
    zeroline: false,
    ...extras,
  }
}

/** Plotly 6 transports NumPy vectors as little-endian base64 typed arrays. */
export function spectrumVector(value: unknown): unknown[] | undefined {
  if (Array.isArray(value)) return value
  if (!value || typeof value !== 'object') return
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
  return Array.from({ length: bytes.length / reader[0] }, (_, index) =>
    reader[1](data, index * reader[0]),
  )
}

/** Transform a disposable display copy. Source tables and the scientific inputs stay intact. */
export function spectrumPresentation(
  figure: Figure,
  settings: SpectrumSettings,
  width: number,
  height = 460,
  legend = 'right',
  viewport: Record<string, unknown> = {},
  freezeViewport = false,
) {
  if (!isMassSpectrum(figure)) {
    const traces = figure.data as Record<string, unknown>[]
    const timeReferences = new Set(
      Object.entries(figure.layout)
        .filter(
          ([key, value]) => /^xaxis\d*$/.test(key) && isTimeAxis(value as Record<string, unknown>),
        )
        .flatMap(([key, value]) => [
          key.replace('axis', ''),
          String((value as Record<string, unknown>).matches ?? ''),
        ]),
    )
    const meta = (figure.layout.meta ?? {}) as Record<string, unknown>
    if (!isChromatogram(figure))
      return freezeViewport ? applyViewport(figure, viewport, true) : figure
    for (const trace of traces) {
      for (const coordinate of ['x', 'y']) {
        const vector = spectrumVector(trace[coordinate])
        if (vector) trace[coordinate] = vector
      }
    }
    const yAxisKeys = [
      ...new Set(traces.map((trace) => String(trace.yaxis ?? 'y').replace('y', 'yaxis'))),
    ]
    if (!yAxisKeys.length) yAxisKeys.push('yaxis')
    let base = 0
    let hasNegative = false
    for (const trace of traces) {
      for (const y of (Array.isArray(trace.y) ? trace.y : []) as unknown[]) {
        if (typeof y === 'number' && Number.isFinite(y)) {
          if (y < 0) hasNegative = true
          base = Math.max(base, Math.abs(y))
        }
      }
    }
    const singlePanel = yAxisKeys.length === 1
    const relativeAllowed =
      singlePanel &&
      !hasNegative &&
      meta.intensity_missing !== true &&
      meta.relative_intensity_allowed !== false
    const relative = settings.relative && relativeAllowed
    if (typeof meta.nl_value === 'number' && meta.nl_value > 0) base = meta.nl_value
    const factor = relative && base > 0 ? 100 / base : 1
    const threshold = Number.isFinite(settings.threshold)
      ? Math.max(0, Math.min(100, settings.threshold))
      : 1
    let lineTraceIndex = 0
    const peaks: { x: number; y: number }[] = []
    const hasExplicitMarkers = traces.some(
      (trace) => visibleTrace(trace) && String(trace.mode ?? '').includes('markers'),
    )
    for (const trace of traces) {
      if (typeof trace.hovertemplate === 'string') {
        let template = trace.hovertemplate.replace(/%\{y(?::[^}]*)?\}/g, '%{y:.1e}')
        if (relative)
          template = template.replace(
            /\b(?:Mean )?[Ii]ntensity(?=\s*[:=])/g,
            'Relative Abundance (%)',
          )
        trace.hovertemplate = template
      }
      if (String(trace.mode ?? '').includes('lines')) {
        const existingLine = (trace.line ?? {}) as Record<string, unknown>
        trace.line = {
          color: QUAL_CHROMATOGRAM_COLORS[lineTraceIndex % QUAL_CHROMATOGRAM_COLORS.length],
          width: 1,
          ...existingLine,
        }
        lineTraceIndex++
        if (
          singlePanel &&
          !hasExplicitMarkers &&
          visibleTrace(trace) &&
          Array.isArray(trace.x) &&
          Array.isArray(trace.y)
        ) {
          const xs = trace.x as unknown[]
          const ys = trace.y as unknown[]
          for (let index = 1; index < ys.length - 1; index++) {
            const v = ys[index]
            const rt = xs[index]
            if (
              typeof v !== 'number' ||
              typeof rt !== 'number' ||
              !Number.isFinite(v) ||
              !Number.isFinite(rt) ||
              v <= 0 ||
              v < (base * threshold) / 100
            )
              continue
            const before = ys[index - 1]
            const after = ys[index + 1]
            if (
              (typeof before === 'number' && before > v) ||
              (typeof after === 'number' && after >= v)
            )
              continue
            peaks.push({ x: rt, y: v * factor })
          }
        }
      }
      if (relative && Array.isArray(trace.y)) {
        trace.y = trace.y.map((v) => (typeof v === 'number' && Number.isFinite(v) ? v * factor : v))
      }
    }
    for (const yKey of yAxisKeys) {
      const existing = figure.layout[yKey] as Record<string, unknown> | undefined
      const existingTitle = existing?.title as { text?: string } | string | undefined
      const titleText = typeof existingTitle === 'string' ? existingTitle : existingTitle?.text
      const panelTraces = traces.filter(
        (trace) => String(trace.yaxis ?? 'y').replace('y', 'yaxis') === yKey,
      )
      const panelNegative = panelTraces.some((trace) =>
        (Array.isArray(trace.y) ? trace.y : []).some((v) => typeof v === 'number' && v < 0),
      )
      figure.layout[yKey] = qualAxis(existing, {
        zeroline: panelNegative,
        ...(panelNegative ? { zerolinecolor: '#000000', zerolinewidth: 1 } : {}),
        title: {
          text: relative && yKey === 'yaxis' ? 'Relative Abundance (%)' : titleText || 'Intensity',
          font: { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' },
        },
        tickformat: relative && yKey === 'yaxis' ? '.0f' : '.1e',
        ...(relative && yKey === 'yaxis' ? { dtick: 20, range: [0, 108] } : {}),
      })
    }
    figure.layout.paper_bgcolor = '#ffffff'
    figure.layout.plot_bgcolor = '#ffffff'
    figure.layout.font = { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' }
    figure.layout.hovermode = 'closest'
    figure.layout.dragmode = settings.interaction
    figure.layout.meta = {
      ...meta,
      scmm_chromatogram: true,
      relative_intensity_allowed: relativeAllowed,
      spectrum_style: 'xcalibur_qual_browser',
      spectrum_display: { ...settings, relative, base_peak: base },
    }
    applyViewport(figure, viewport, freezeViewport)
    let primaryRange: number[] | undefined
    const primaryTimeDivisor = /\(min(?:[;)]|$)/i.test(
      timeAxisTitle(figure.layout.xaxis as Record<string, unknown>),
    )
      ? 1
      : 60
    for (const [key, value] of Object.entries(figure.layout)) {
      if (!/^xaxis\d*$/.test(key)) continue
      const axis = value as Record<string, unknown>
      const title = axis?.title as { text?: string } | string | undefined
      const text = typeof title === 'string' ? title : (title?.text ?? '')
      if (
        !isTimeAxis(axis) &&
        (text ||
          (!timeReferences.has(key.replace('axis', '')) &&
            !timeReferences.has(String(axis.matches ?? ''))))
      )
        continue
      const reference = key.replace('axis', '')
      const axisTraces = traces.filter((trace) => (trace.xaxis ?? 'x') === reference)
      let low = Infinity,
        high = -Infinity
      for (const trace of axisTraces) {
        for (const x of (Array.isArray(trace.x) ? trace.x : []) as unknown[]) {
          if (typeof x !== 'number' || !Number.isFinite(x)) continue
          low = Math.min(low, x)
          high = Math.max(high, x)
        }
      }
      const range = axis.range as number[] | undefined
      if (range && range.length === 2) {
        low = range[0]!
        high = range[1]!
      }
      if (key === 'xaxis' && Number.isFinite(low) && Number.isFinite(high))
        primaryRange = [low, high]
      const ticks = Number.isFinite(low)
        ? Array.from({ length: 6 }, (_, i) => low + ((high - low) * i) / 5)
        : []
      const tickDecimals = Math.min(
        6,
        Math.max(1, 1 - Math.floor(Math.log10(Math.max((high - low) / 300, 1e-6)))),
      )
      figure.layout[key] = qualAxis(axis, {
        title: {
          text: 'RT (min)',
          font: { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' },
        },
        tickmode: 'array',
        tickvals: ticks,
        ticktext: ticks.map((x) =>
          (x / (/\(min(?:[;)]|$)/i.test(text) ? 1 : 60)).toFixed(tickDecimals),
        ),
      })
    }
    const activeRange =
      ((figure.layout.xaxis as Record<string, unknown>)?.range as number[] | undefined) ??
      primaryRange
    const existingAnnotations = [
      ...((figure.layout.annotations ?? []) as Record<string, unknown>[]),
    ]
    const nl = basePeakAnnotation(meta.intensity_missing === true ? 0 : base)
    if (nl) existingAnnotations.push(nl)
    if (settings.labels && peaks.length) {
      const yRange = (figure.layout.yaxis as { range?: number[] } | undefined)?.range
      const targetPeaks = peaks.filter(
        (peak) => withinRange(peak.x, activeRange) && withinRange(peak.y, yRange),
      )
      const span =
        Array.isArray(activeRange) && activeRange.length === 2
          ? Math.max(activeRange[1]! - activeRange[0]!, Number.EPSILON)
          : Math.max(
              targetPeaks.reduce((top, p) => Math.max(top, p.x), -Infinity) -
                targetPeaks.reduce((bottom, p) => Math.min(bottom, p.x), Infinity),
              Number.EPSILON,
            )
      const selected: typeof peaks = []
      const distance = span * Math.min(0.15, 62 / Math.max(width, 320))
      for (const peak of [...targetPeaks].sort((a, b) => b.y - a.y)) {
        if (selected.length >= 20) break
        if (selected.some((other) => Math.abs(other.x - peak.x) < distance)) continue
        selected.push(peak)
      }
      existingAnnotations.push(
        ...selected.map((peak) => ({
          x: peak.x,
          y: peak.y,
          text: (peak.x / primaryTimeDivisor).toFixed(2),
          showarrow: false,
          yshift: 6,
          captureevents: !!meta.batch_spectrum,
          font: QUAL_FONT,
          xanchor: 'center',
          yanchor: 'bottom',
        })),
      )
    }
    figure.layout.annotations = existingAnnotations
    return figure
  }
  const decimals = 4
  const threshold = Number.isFinite(settings.threshold)
    ? Math.max(0, Math.min(100, settings.threshold))
    : 1
  const traces = figure.data as Record<string, unknown>[]
  for (const trace of traces) {
    if (typeof trace.hovertemplate === 'string')
      trace.hovertemplate = trace.hovertemplate
        .replace(/%\{y(?::[^}]*)?\}/g, '%{y:.1e}')
        .replace(/%\{x(?::[^}]*)?\}/g, '%{x:.4f}')
    for (const coordinate of ['x', 'y']) {
      const vector = spectrumVector(trace[coordinate])
      if (vector) trace[coordinate] = vector
    }
  }
  const meta = (figure.layout.meta ?? {}) as Record<string, unknown>
  const relative =
    settings.relative &&
    meta.intensity_missing !== true &&
    meta.relative_intensity_allowed !== false
  const observed = traces.filter(
    (trace) => (trace.meta as Record<string, unknown> | undefined)?.spectrum_role !== 'reference',
  )
  let traceBase = 0
  let hasNegative = false
  for (const trace of traces) {
    const ys = Array.isArray(trace.y) ? trace.y : []
    for (const y of ys) {
      if (typeof y === 'number' && Number.isFinite(y)) {
        if (y < 0) hasNegative = true
      }
    }
  }
  for (const trace of observed)
    for (const y of (Array.isArray(trace.y) ? trace.y : []) as unknown[])
      if (typeof y === 'number' && Number.isFinite(y)) traceBase = Math.max(traceBase, Math.abs(y))
  const nlBase =
    typeof meta.nl_value === 'number' && Number.isFinite(meta.nl_value) && meta.nl_value > 0
      ? meta.nl_value
      : traceBase
  const base = relative ? nlBase : traceBase
  const factor = relative && base > 0 ? 100 / base : 1
  const originalY = figure.layout.yaxis as Record<string, unknown> | undefined
  const xAxisKeys = Object.keys(figure.layout).filter((key) => /^xaxis\d*$/.test(key))
  const yAxisKeys = Object.keys(figure.layout).filter((key) => /^yaxis\d*$/.test(key))
  if (!xAxisKeys.includes('xaxis')) xAxisKeys.unshift('xaxis')
  if (!yAxisKeys.includes('yaxis')) yAxisKeys.unshift('yaxis')
  const styledAxes: Record<string, unknown> = {}
  for (const key of xAxisKeys) {
    const existing = figure.layout[key] as Record<string, unknown> | undefined
    const existingTitle = existing?.title as { text?: string } | string | undefined
    const titleText = typeof existingTitle === 'string' ? existingTitle : existingTitle?.text
    styledAxes[key] = qualAxis(existing, {
      tickformat: '.4f',
      title: {
        text: titleText || 'm/z',
        font: { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' },
      },
    })
  }
  for (const key of yAxisKeys) {
    const existing = figure.layout[key] as Record<string, unknown> | undefined
    const isPrimary = key === 'yaxis'
    const existingTitle = existing?.title as { text?: string } | string | undefined
    const titleText = typeof existingTitle === 'string' ? existingTitle : existingTitle?.text
    styledAxes[key] = qualAxis(existing, {
      zeroline: hasNegative,
      ...(hasNegative ? { zerolinecolor: '#000000', zerolinewidth: 1 } : {}),
      ...(isPrimary
        ? {
            title: {
              text: relative ? 'Relative Abundance (%)' : titleText || 'Intensity',
              font: { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' },
            },
          }
        : {}),
      tickformat: relative ? '.0f' : '.1e',
      ...(relative && !hasNegative ? { dtick: 20 } : {}),
    })
  }
  figure.layout = {
    ...figure.layout,
    paper_bgcolor: '#ffffff',
    plot_bgcolor: '#ffffff',
    font: { family: 'Arial, Helvetica, sans-serif', size: 11, color: '#000000' },
    hovermode: 'closest',
    dragmode: settings.interaction,
    ...styledAxes,
    meta: {
      ...meta,
      scmm_spectrum: true,
      spectrum_style: 'xcalibur_qual_browser',
      spectrum_display: { ...settings, relative, base_peak: nlBase },
    },
  }
  if (relative && Array.isArray(originalY?.range))
    (figure.layout.yaxis as Record<string, unknown>).range = originalY.range.map(
      (value: unknown) => (typeof value === 'number' ? value * factor : value),
    )
  else if (relative && !hasNegative && !originalY?.range) {
    let upper = 108
    for (const trace of traces) {
      if ((trace.meta as Record<string, unknown> | undefined)?.spectrum_role !== 'reference')
        continue
      for (const value of spectrumVector(trace.y) ?? []) {
        if (typeof value === 'number' && Number.isFinite(value))
          upper = Math.max(upper, value * factor * 1.08)
      }
    }
    ;(figure.layout.yaxis as Record<string, unknown>).range = [0, upper]
  } else if (relative && hasNegative && !originalY?.range)
    (figure.layout.yaxis as Record<string, unknown>).range = [-108, 108]
  const labelsProvided = traces.some(
    (trace) =>
      visibleTrace(trace) && String(trace.mode).includes('text') && Array.isArray(trace.text),
  )
  const panels = new Map<
    string,
    { xref: string; yref: string; peaks: { x: number; y: number }[] }
  >()
  const textLabels: { x: number; y: number; text: string; priority: number; font: unknown }[] = []
  for (const trace of traces) {
    const y = (trace.y ?? []) as unknown[]
    const x = (trace.x ?? []) as unknown[]
    if (!Array.isArray(y) || !Array.isArray(x)) continue
    const sourceText = trace.text as unknown[] | undefined
    if (relative && typeof trace.hovertemplate === 'string')
      trace.hovertemplate = trace.hovertemplate.replace(
        /\b(?:Mean )?[Ii]ntensity(?=\s*[:=])/g,
        'Relative Abundance (%)',
      )
    if (visibleTrace(trace) && sourceText && String(trace.mode).includes('text')) {
      const role = (trace.meta as Record<string, unknown> | undefined)?.annotation_role
      const priority =
        role === 'selected' || trace.name === 'Selected peak'
          ? 2
          : ['isotope', 'adduct'].includes(String(role)) ||
              ['Isotope', 'Adduct'].includes(String(trace.name))
            ? 1
            : 0
      for (let index = 0; index < sourceText.length; index++) {
        const text = sourceText[index],
          value = y[index],
          mass = x[index]
        if (
          !settings.labels ||
          !text ||
          typeof mass !== 'number' ||
          typeof value !== 'number' ||
          !Number.isFinite(mass) ||
          !Number.isFinite(value)
        )
          continue
        if (!priority && Math.abs(value) < (base * threshold) / 100) continue
        const display =
          (trace.meta as Record<string, unknown> | undefined)?.label_kind === 'mz'
            ? String(text).replace(/^[\d.]+(?=<br>|$)/, mass.toFixed(decimals))
            : String(text)
        textLabels.push({
          x: mass,
          y: value * factor,
          text: display,
          priority,
          font: trace.textfont,
        })
      }
      // Pixel offsets belong to annotations; traces retain their complete peak and hover data.
      trace.mode = String(trace.mode).replace(/\+?text\+?/, '') || 'markers'
    }
    const observedLine =
      String(trace.mode).includes('lines') &&
      (trace.meta as Record<string, unknown> | undefined)?.spectrum_role !== 'reference'
    if (observedLine) {
      trace.line = { color: '#000000', width: 1, ...(trace.line as object) }
    }
    if (observedLine && visibleTrace(trace)) {
      const xref = String(trace.xaxis ?? 'x')
      const yref = String(trace.yaxis ?? 'y')
      const key = `${xref}:${yref}`
      const panel = panels.get(key) ?? { xref, yref, peaks: [] }
      panels.set(key, panel)
      for (let index = 0; index < y.length; index++) {
        const v = y[index],
          mass = x[index]
        if (
          typeof v !== 'number' ||
          typeof mass !== 'number' ||
          !Number.isFinite(v) ||
          !Number.isFinite(mass) ||
          v <= 0 ||
          v < (base * threshold) / 100
        )
          continue
        const before = y[index - 1],
          after = y[index + 1]
        if ((typeof before === 'number' && before > v) || (typeof after === 'number' && after >= v))
          continue
        panel.peaks.push({ x: mass, y: v * factor })
      }
    }
    if (relative)
      trace.y = y.map((v) => (typeof v === 'number' && Number.isFinite(v) ? v * factor : v))
  }
  const existingAnnotations = (figure.layout.annotations ?? []) as Record<string, unknown>[]
  figure.layout.annotations = existingAnnotations.map((annotation) => ({
    ...annotation,
    ...(relative &&
    (!annotation.yref || annotation.yref === 'y') &&
    typeof annotation.y === 'number'
      ? { y: annotation.y * factor }
      : {}),
  }))
  if (relative)
    figure.layout.shapes = ((figure.layout.shapes ?? []) as Record<string, unknown>[]).map(
      (shape) => ({
        ...shape,
        ...(!shape.yref || shape.yref === 'y'
          ? Object.fromEntries(
              ['y0', 'y1']
                .filter((key) => typeof shape[key] === 'number')
                .map((key) => [key, Number(shape[key]) * factor]),
            )
          : {}),
      }),
    )
  applyViewport(figure, viewport, freezeViewport)
  const nl = basePeakAnnotation(meta.intensity_missing === true ? 0 : nlBase)
  const annotations = figure.layout.annotations as Record<string, unknown>[]
  if (nl) annotations.push(nl)
  const nlLabelText = nl?.text
  if (textLabels.length) {
    const outsideLegend = legend === 'right'
    const narrow = width < 680
    const rightMargin = outsideLegend && !narrow ? Math.min(260, Math.max(120, width * 0.24)) : 35
    const plotWidth = Math.max(80, width - 65 - rightMargin)
    const title = figure.layout.title as { text?: string } | string | undefined
    const titleText = typeof title === 'string' ? title : (title?.text ?? '')
    const titleLines = narrow
      ? Math.ceil(titleText.length / Math.max(12, Math.floor((width - 35) / 7.5)))
      : 1
    const plotHeight = Math.max(
      120,
      height - 40 - Math.max(0, titleLines - 1) * 16 - (outsideLegend && narrow ? 130 : 55),
    )
    let xMin = Infinity,
      xMax = -Infinity,
      yMin = 0,
      yMax = 0
    for (const trace of traces) {
      for (const value of Array.isArray(trace.x) ? trace.x : []) {
        if (typeof value !== 'number' || !Number.isFinite(value)) continue
        xMin = Math.min(xMin, value)
        xMax = Math.max(xMax, value)
      }
      for (const value of Array.isArray(trace.y) ? trace.y : []) {
        if (typeof value !== 'number' || !Number.isFinite(value)) continue
        yMin = Math.min(yMin, value)
        yMax = Math.max(yMax, value)
      }
    }
    if (!Number.isFinite(xMin) || !Number.isFinite(xMax)) return figure
    const xPadding = Math.max(xMax - xMin, 1) * 0.06
    const yPadding = Math.max(yMax - yMin, 1) * 0.12
    const xAxis = figure.layout.xaxis as Record<string, unknown>
    const yAxis = figure.layout.yaxis as Record<string, unknown>
    // Stable display limits make pixel label placement independent of annotation autoranging.
    const xRange = (xAxis.range as number[] | undefined) ?? [xMin - xPadding, xMax + xPadding]
    const yRange = (yAxis.range as number[] | undefined) ?? [
      yMin < 0 ? yMin - yPadding : 0,
      yMax + yPadding,
    ]
    Object.assign(xAxis, { range: xRange, autorange: false })
    Object.assign(yAxis, { range: yRange, autorange: false })
    ;[xMin, xMax] = [xRange[0]!, xRange[1]!]
    ;[yMin, yMax] = [yRange[0]!, yRange[1]!]
    const xSpan = Math.max(xMax - xMin, Number.EPSILON)
    const ySpan = Math.max(yMax - yMin, Number.EPSILON)
    const measured = document.createElement('canvas').getContext('2d')
    type LabelBox = { left: number; right: number; top: number; bottom: number }
    const boxes: LabelBox[] = []
    if (nlLabelText) {
      const nlWidth = Math.max(70, nlLabelText.length * 7 + 10)
      boxes.push({ left: Math.max(0, plotWidth - nlWidth), right: plotWidth, top: 0, bottom: 22 })
    }
    let ordinary = 0
    for (const label of textLabels.sort((a, b) => b.priority - a.priority || b.y - a.y)) {
      if (!label.priority && ordinary >= 30) continue
      const font = label.font as { size?: number; family?: string } | undefined
      const fontSize = font?.size ?? 10
      if (measured) measured.font = `${fontSize}px ${font?.family ?? 'Arial, sans-serif'}`
      const lines = label.text.split(/<br\s*\/?\s*>/i)
      const boxWidth = Math.min(
        plotWidth - 4,
        Math.max(
          ...lines.map(
            (line) =>
              measured?.measureText(line.replace(/<[^>]*>/g, '')).width ??
              line.length * fontSize * 0.6,
          ),
        ) + 8,
      )
      const boxHeight = Math.min(plotHeight, lines.length * fontSize * 1.3 + 6)
      const peakX = ((label.x - xMin) / xSpan) * plotWidth
      const peakY = plotHeight - ((label.y - yMin) / ySpan) * plotHeight
      if (peakX < 0 || peakX > plotWidth || peakY < 0 || peakY > plotHeight) continue
      const centerX = Math.max(boxWidth / 2 + 2, Math.min(plotWidth - boxWidth / 2 - 2, peakX))
      const bottom = Math.max(boxHeight, Math.min(plotHeight - 2, peakY - 10))
      let placement: LabelBox | undefined
      for (let displacement = 0; displacement <= plotHeight; displacement += 16) {
        for (const direction of [1, -1]) {
          const candidateBottom = bottom + displacement * direction
          if (candidateBottom > plotHeight - 2 || candidateBottom - boxHeight < 0) continue
          const candidate = {
            left: centerX - boxWidth / 2,
            right: centerX + boxWidth / 2,
            top: candidateBottom - boxHeight,
            bottom: candidateBottom,
          }
          if (
            boxes.every(
              (box) =>
                candidate.right + 5 < box.left ||
                candidate.left > box.right + 5 ||
                candidate.bottom + 12 < box.top ||
                candidate.top > box.bottom + 12,
            )
          ) {
            placement = candidate
            break
          }
        }
        if (placement) break
      }
      if (!placement) continue
      boxes.push(placement)
      if (!label.priority) ordinary++
      const displaced =
        Math.abs(centerX - peakX) > 2 || Math.abs(placement.bottom - (peakY - 10)) > 2
      ;(figure.layout.annotations as Record<string, unknown>[]).push({
        x: label.x,
        y: label.y,
        text: label.text,
        showarrow: displaced,
        ...(displaced
          ? {
              arrowhead: 0,
              arrowwidth: 0.5,
              arrowcolor: '#888888',
              ax: centerX - peakX,
              ay: placement.bottom - peakY,
            }
          : { yshift: 5 }),
        font: label.font ?? QUAL_FONT,
        xanchor: 'center',
        yanchor: 'bottom',
        captureevents: !!meta.batch_spectrum,
      })
    }
  }
  if (settings.labels && !labelsProvided) {
    const panelWidth = width / Math.max(1, xAxisKeys.length)
    for (const { xref, yref, peaks } of panels.values()) {
      const x = figure.layout[xref.replace('x', 'xaxis')] as { range?: number[] } | undefined
      const y = figure.layout[yref.replace('y', 'yaxis')] as { range?: number[] } | undefined
      const visible = peaks.filter(({ x: mass, y: intensity }) => {
        return withinRange(mass, x?.range) && withinRange(intensity, y?.range)
      })
      if (!visible.length) continue
      const span =
        x?.range?.length === 2
          ? Math.abs(x.range[1]! - x.range[0]!)
          : visible.reduce((top, peak) => Math.max(top, peak.x), -Infinity) -
            visible.reduce((bottom, peak) => Math.min(bottom, peak.x), Infinity)
      const distance = span * Math.min(0.15, 68 / Math.max(panelWidth, 320))
      const selected: typeof peaks = []
      for (const peak of visible.sort((a, b) => b.y - a.y)) {
        if (selected.length >= 35) break
        if (selected.some((other) => Math.abs(other.x - peak.x) <= distance)) continue
        selected.push(peak)
      }
      annotations.push(
        ...selected.map((peak) => ({
          ...peak,
          xref,
          yref,
          text: peak.x.toFixed(decimals),
          showarrow: false,
          yshift: 6,
          captureevents: !!meta.batch_spectrum,
          font: QUAL_FONT,
          xanchor: 'center',
          yanchor: 'bottom',
        })),
      )
    }
  }
  return figure
}
