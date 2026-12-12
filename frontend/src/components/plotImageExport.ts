import type { Figure } from '../api/types'
import { applyLegend } from './plotPresentation'
import { pngWithDpi, type ImageFormat } from './plotExport'
import { workspaceBlob } from '../api/workspaceDownload'

export type ExportSource = {
  workspace: string
  revision?: number
  isCurrent: () => boolean
}

export function figureIdentity(figure: Figure) {
  const metadata = (figure.layout.meta ?? {}) as Record<string, unknown>
  const keys = [
    'dataset_token',
    'result_name',
    'result_identity',
    'result_identity_valid',
    'sample_id',
    'input_identity',
    'annotation_source',
    'annotation_source_identity',
    'annotation_catalog_revision',
    'annotation_grouping_version',
    'lipid_version',
    'lipid_review_revision',
    'time_result_key',
    'time_result_identity',
    'time_plot_inputs',
    'method_result',
    'method_result_identity',
    'batch_spectrum',
    'candidate_annotation_version',
    'parameters',
  ]
  return Object.fromEntries(
    keys.filter((key) => Object.hasOwn(metadata, key)).map((key) => [key, metadata[key]]),
  )
}

export function exportFigureRequest(
  path: string,
  body: Record<string, unknown>,
  source: ExportSource,
  signal?: AbortSignal,
) {
  return workspaceBlob('/figures/' + path, { ...source, method: 'POST', body, signal })
}

export interface PlotImageExportParams {
  format: ImageFormat
  signal: AbortSignal
  plotly: (typeof import('plotly.js-strict-dist-min'))['default']
  requestSource: ExportSource
  orderedFigure: (
    viewport: Record<string, unknown>,
    forceFull: boolean,
    freezeViewport: boolean,
    visibility: (boolean | string)[],
    width: number,
    height: number,
  ) => Figure
  exportViewport: Record<string, unknown>
  exportVisibility: (boolean | string)[]
  exportRange: string
  preset: string
  widthMm: number
  heightMm: number
  dpi: number
  fontPt: number
  fontFamily: string
  lineWidth: number
  transparent: boolean
  pointOpacity: number
  includeTitle: boolean
  exportTitle: string
  exportX: string
  exportY: string
  position: string
}

export async function renderPlotImageExport(params: PlotImageExportParams) {
  const {
    format,
    signal,
    plotly,
    requestSource,
    orderedFigure,
    exportViewport,
    exportVisibility,
    exportRange,
    preset,
    widthMm,
    heightMm,
    dpi,
    fontPt,
    fontFamily,
    lineWidth,
    transparent,
    pointOpacity,
    includeTitle,
    exportTitle,
    exportX,
    exportY,
    position,
  } = params

  const temporary = document.createElement('div')
  temporary.style.cssText = 'position:absolute;left:-100000px;top:0'
  document.body.appendChild(temporary)
  try {
    if (
      ![widthMm, heightMm, dpi, fontPt, pointOpacity, lineWidth].every(Number.isFinite) ||
      lineWidth < 0.2 ||
      lineWidth > 5 ||
      pointOpacity < 0.1 ||
      pointOpacity > 1 ||
      widthMm < 20 ||
      widthMm > 600 ||
      heightMm < 20 ||
      heightMm > 600 ||
      dpi < 72 ||
      dpi > 2400 ||
      fontPt < 4.5 ||
      fontPt > 24
    )
      throw new Error('请检查成图尺寸、字号和 DPI。')
    const width = (widthMm * 96) / 25.4
    const height = (heightMm * 96) / 25.4
    if (format === 'png' && width * height * (dpi / 96) ** 2 > 60_000_000)
      throw new Error('成图像素过多，请减小尺寸或 DPI。')
    const currentView = exportRange === 'current'
    const copy = orderedFigure(
      currentView ? exportViewport : {},
      !currentView,
      currentView,
      exportVisibility,
      width,
      height,
    )
    const identity = figureIdentity(copy)
    for (const trace of copy.data as Record<string, unknown>[])
      if (trace.type === 'scattergl') trace.type = 'scatter'
    const font = {
      family: preset.startsWith('cell-') ? 'Arial' : fontFamily,
      size: (fontPt * 96) / 72,
      color: '#111111',
    }
    const background = transparent && format !== 'pdf' ? 'rgba(0,0,0,0)' : 'white'
    copy.layout = {
      ...copy.layout,
      width,
      height,
      autosize: false,
      paper_bgcolor: background,
      plot_bgcolor: background,
      font,
      margin: { l: 55, r: position === 'right' ? 35 : 25, t: 32, b: 48 },
      legend: { ...(copy.layout.legend as object), font },
      title: {
        text:
          typeof copy.layout.title === 'string'
            ? copy.layout.title
            : (copy.layout.title as { text?: string })?.text,
        font,
      },
    }
    const yAxes = Object.keys(copy.layout).filter((key) => /^yaxis\d*$/.test(key))
    for (const [name, value] of Object.entries(copy.layout))
      if (/^[xy]axis\d*$/.test(name) && value && typeof value === 'object') {
        const axis = value as Record<string, unknown>
        axis.tickfont = font
        const original =
          typeof axis.title === 'string' ? axis.title : (axis.title as { text?: string })?.text
        const overrideTitle = name.startsWith('x')
          ? exportX
          : yAxes.length <= 1 || name === 'yaxis'
            ? exportY
            : ''
        axis.title = {
          ...(typeof axis.title === 'object' ? (axis.title as object) : {}),
          text: overrideTitle || String(original ?? ''),
          font,
        }
        Object.assign(axis, {
          showgrid: false,
          zeroline: false,
          showline: true,
          linecolor: '#111111',
          linewidth: (lineWidth * 96) / 72,
          ticks: 'outside',
          tickwidth: (lineWidth * 96) / 72,
        })
        axis.automargin = true
      }
    const titleText = (copy.layout.title as { text?: string })?.text
    copy.layout.title = {
      ...(copy.layout.title as object),
      text: includeTitle ? exportTitle || String(titleText ?? '') : '',
    }
    applyLegend(copy, position)
    const scene = copy.layout.scene as Record<string, unknown> | undefined
    if (scene)
      for (const name of ['xaxis', 'yaxis', 'zaxis']) {
        const axis = (scene[name] ??= {}) as Record<string, unknown>
        axis.tickfont = font
        axis.title = { ...(axis.title as object), font }
      }
    for (const name of Object.keys(copy.layout))
      if (/^coloraxis\d*$/.test(name)) {
        const axis = copy.layout[name] as Record<string, unknown>
        axis.showscale = position !== 'hidden'
        axis.colorbar = {
          ...(axis.colorbar as object),
          tickfont: font,
          title: { ...((axis.colorbar as { title?: object })?.title ?? {}), font },
        }
      }
    for (const trace of copy.data as Record<string, unknown>[]) {
      const bar = trace.colorbar as Record<string, unknown> | undefined
      if (bar)
        trace.colorbar = {
          ...bar,
          tickfont: font,
          title: {
            ...(bar.title as object),
            text: (bar.title as { text?: string })?.text ?? '',
            font,
          },
        }
    }
    for (const annotation of (copy.layout.annotations ?? []) as Record<string, unknown>[]) {
      const existingFont = (annotation.font ?? {}) as Record<string, unknown>
      annotation.font = {
        ...existingFont,
        family: font.family,
        size: font.size,
        color: typeof existingFont.color === 'string' ? existingFont.color : font.color,
      }
    }
    for (const trace of copy.data as Record<string, unknown>[]) {
      const marker = trace.marker as Record<string, unknown> | undefined
      if (marker?.colorbar) {
        const bar = marker.colorbar as Record<string, unknown>
        marker.colorbar = { ...bar, tickfont: font, title: { ...(bar.title as object), font } }
      }
    }
    signal.throwIfAborted()
    await plotly.newPlot(temporary, copy.data as never, copy.layout as never, {
      staticPlot: true,
      displayModeBar: false,
    })
    signal.throwIfAborted()
    const url = await plotly.toImage(temporary, {
      format: format === 'png' ? 'png' : 'svg',
      width,
      height,
      scale: format === 'png' ? dpi / 96 : 1,
    })
    const rendered = await (await fetch(url)).blob()
    const blob =
      format === 'pdf'
        ? await exportFigureRequest(
            'pdf',
            {
              svg: await rendered.text(),
              width_mm: widthMm,
              height_mm: heightMm,
              identity,
              font_family: preset.startsWith('cell-') ? 'Arial' : null,
            },
            requestSource,
            signal,
          )
        : format === 'png'
          ? await pngWithDpi(rendered, dpi)
          : rendered
    const verify = () => exportFigureRequest('check', { metadata: identity }, requestSource, signal)
    if (format !== 'pdf') await verify()
    if (preset.startsWith('cell-') && blob.size > 20 * 1024 * 1024)
      throw new Error('Cell 单图文件应不超过 20 MB，请调整尺寸或分辨率。')
    return { file: blob, preview: format === 'pdf' ? rendered : blob, verify }
  } finally {
    plotly.purge(temporary)
    temporary.remove()
  }
}
