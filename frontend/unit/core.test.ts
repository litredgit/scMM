import { afterEach, describe, expect, it, vi } from 'vitest'
import { csvOffsets, csvRecords } from '../src/api/csvPreview'
import { operationDetails, operationValue } from '../src/api/operation'
import { serialPolling } from '../src/api/polling'
import {
  isChromatogram,
  isMassSpectrum,
  spectrumPresentation,
  spectrumVector,
} from '../src/components/spectrumPresentation'
import { guideForPage } from '../src/features/documentation/documentation'
import { BEFORE_MAINTENANCE } from '../src/api/maintenance'
import { useReadScope } from '../src/api/readScope'
import { mergeRelayout } from '../src/components/plotViewport'
import { normalizeExtractionParams, parseMassList } from '../src/features/raw/extractionParameters'
import type { Figure } from '../src/api/types'

vi.hoisted(() => vi.stubGlobal('window', new EventTarget()))

describe('workbench contracts', () => {
  afterEach(() => vi.useRealTimers())

  it('keeps time-series plots on their own axes and merges complete relayout ranges', () => {
    const trajectory = { data: [], layout: { xaxis: { title: 'Time (s)' } } }
    expect(isChromatogram(trajectory)).toBe(false)
    expect(mergeRelayout({}, { 'xaxis.range[0]': 3, 'xaxis.range[1]': 6 }, {}, true)).toEqual({
      'xaxis.range': [3, 6],
      'xaxis.autorange': false,
    })
    expect(mergeRelayout({}, { 'xaxis.range[1]': 6 }, {}, true)).toEqual({})
    expect(mergeRelayout({}, { 'xaxis.range[1]': 6 }, { 'xaxis.range': [1, 4] }, true)).toEqual({
      'xaxis.range': [1, 6],
      'xaxis.autorange': false,
    })
  })

  it('ignores a late poll after stopping', async () => {
    vi.useFakeTimers()
    let finish!: () => void
    const published: string[] = []
    const action = vi.fn(async (current: () => boolean) => {
      await new Promise<void>((resolve) => {
        finish = resolve
      })
      if (current()) published.push('ready')
    })
    const polling = serialPolling(action, 100, vi.fn())
    polling.start()
    await Promise.resolve()
    polling.stop()
    finish()
    await vi.runAllTimersAsync()
    expect(action).toHaveBeenCalledTimes(1)
    expect(published).toEqual([])
  })

  it('indexes UTF-8 CSV with a quoted line break as a single record', async () => {
    const text = 'id,备注\r\n1,"第一行\n第二行"\r\n'
    const blob = new Blob([text])
    expect(csvRecords(text)).toEqual([
      ['id', '备注'],
      ['1', '第一行\n第二行'],
    ])
    expect(await csvOffsets(blob, 10, new AbortController().signal)).toEqual([
      0,
      new Blob(['id,备注\r\n']).size,
      blob.size,
    ])
  })

  it('distinguishes preview from a committed analysis operation', () => {
    expect(
      operationDetails('/analysis/operation', { operation: 'normalize', preview: true }),
    ).toEqual({
      label: '归一化',
      phase: 'reading',
    })
    expect(operationValue({ status: 'succeeded', value: 0 })).toBe(0)
  })

  it('invalidates a read when a newer read begins for the same input', () => {
    const warnings = vi.spyOn(console, 'warn').mockImplementation(() => {})
    try {
      const scope = useReadScope(() => 'same')
      const first = scope.begin()
      const second = scope.begin()
      expect(first()).toBe(false)
      expect(second()).toBe(true)
      scope.invalidate()
      expect(second()).toBe(false)
    } finally {
      warnings.mockRestore()
    }
  })

  it('opens the step-specific guide and uses the shared maintenance event', () => {
    expect(guideForPage('/raw')).toEqual({ file: 'docs/extraction.md', anchor: '预览与应用参数' })
    expect(guideForPage('/unknown')).toEqual({ file: 'docs/README.md' })
    expect(BEFORE_MAINTENANCE).toBe('scmm-before-maintenance')
  })

  it('recognizes an m/z spectrum and preserves its export table', () => {
    const figure: Figure = {
      layout: {
        xaxis: { title: { text: 'm/z' } },
        meta: { export_tables: { peaks: 'mz,intensity\n1,2' } },
      },
      data: [{ x: [1], y: [2], type: 'scatter' }],
    }
    expect(isMassSpectrum(figure)).toBe(true)
    const shown = spectrumPresentation(
      figure,
      {
        relative: false,
        labels: false,
        decimals: 4,
        threshold: 0,
        interaction: 'zoom',
      },
      900,
    )
    expect(shown.layout.meta).toMatchObject({
      export_tables: { peaks: 'mz,intensity\n1,2' },
      spectrum_style: 'xcalibur_qual_browser',
    })
  })

  it('applies Xcalibur Qual Browser styling with NL, minor ticks and fragment/parent m/z axes', () => {
    const mirror: Figure = {
      layout: {
        xaxis: { title: { text: 'Fragment m/z' } },
        yaxis: { title: { text: 'Relative Abundance (%)' } },
      },
      data: [{ x: [184.0733, 184.0733], y: [0, 100], mode: 'lines', type: 'scatter' }],
    }
    expect(isMassSpectrum(mirror)).toBe(true)
    const styled = spectrumPresentation(
      {
        layout: { xaxis: { title: { text: 'Parent m/z' } } },
        data: [{ x: [760.5851, 761.5884], y: [5.4e5, 2.2e5], mode: 'lines', type: 'scatter' }],
      },
      { relative: true, labels: true, decimals: 4, threshold: 1, interaction: 'zoom' },
      900,
    )
    expect((styled.layout.xaxis as { linecolor?: string }).linecolor).toBe('#000000')
    expect((styled.layout.yaxis as { title?: { text?: string } }).title?.text).toBe(
      'Relative Abundance (%)',
    )
    expect(
      (styled.layout.annotations as { text?: string }[]).some((a) => a.text === 'NL: 5.40E5'),
    ).toBe(true)
  })

  it('keeps the normalization scale and raw NL through spectrum zoom', () => {
    const settings = {
      relative: true,
      labels: false,
      decimals: 4,
      threshold: 1,
      interaction: 'zoom',
    } as const
    const viewport = { 'xaxis.range': [199, 201] }
    const shown = spectrumPresentation(
      {
        layout: { xaxis: { title: 'm/z' } },
        data: [{ x: [100, 200], y: [100000, 50000], mode: 'lines' }],
      },
      settings,
      900,
      460,
      'right',
      viewport,
    )
    expect(shown.data[0]).toMatchObject({ y: [100, 50] })
    expect(shown.layout.annotations).toContainEqual(expect.objectContaining({ text: 'NL: 1.00E5' }))

    const mirror = spectrumPresentation(
      {
        layout: {
          xaxis: { title: 'Fragment m/z' },
          meta: { relative_intensity_allowed: false, nl_value: 100000 },
        },
        data: [
          { x: [100, 100, null, 200, 200, null], y: [0, 100, null, 0, 50, null], mode: 'lines' },
        ],
      },
      { ...settings, labels: true },
      900,
      460,
      'right',
      viewport,
    )
    expect(mirror.data[0]).toMatchObject({ y: [0, 100, null, 0, 50, null] })
    expect(mirror.layout.annotations).toContainEqual(
      expect.objectContaining({ text: 'NL: 1.00E5' }),
    )
    expect(mirror.layout.annotations).toContainEqual(expect.objectContaining({ text: '200.0000' }))
  })

  it('filters chromatogram peak RT labels against the zoomed y-axis range', () => {
    const chrom: Figure = {
      layout: {
        xaxis: { title: { text: 'RT (s)' } },
        yaxis: { title: { text: 'Intensity' } },
      },
      data: [
        {
          x: [0, 30, 60, 90, 120, 150, 180],
          y: [1, 100, 2, 10, 40, 10, 1],
          mode: 'lines',
          type: 'scattergl',
        },
      ],
    }
    const zoomed = spectrumPresentation(
      chrom,
      { relative: true, labels: true, decimals: 4, threshold: 1, interaction: 'zoom' },
      900,
      460,
      'right',
      { 'yaxis.range': [0, 50] },
    )
    const texts = (zoomed.layout.annotations as { text?: string }[]).map((a) => a.text)
    expect(texts).toContain('NL: 1.00E2')
    expect(texts).toContain('2.00')
    expect(texts).not.toContain('0.50')
  })

  it('uses the same raw base peak for NL and relative abundance after downsampling', () => {
    const shown = spectrumPresentation(
      {
        layout: {
          xaxis: { title: 'm/z' },
          meta: { nl_value: 100, annotation_source_identity: 'measured-source' },
        },
        data: [
          { x: [100, 101, 102], y: [0, 10, 0], mode: 'lines' },
          { x: [100, 101, 102], y: [-1, -1, -1], mode: 'lines' },
        ],
      },
      { relative: true, labels: true, decimals: 4, threshold: 1, interaction: 'zoom' },
      900,
    )
    expect(shown.data[0]).toMatchObject({ y: [0, 10, 0] })
    expect(shown.layout.annotations).toContainEqual(expect.objectContaining({ text: 'NL: 1.00E2' }))
    expect(shown.layout.annotations).toContainEqual(expect.objectContaining({ text: '101.0000' }))
  })

  it('labels only visible peaks using each MS1 subplot’s axes', () => {
    const shown = spectrumPresentation(
      {
        layout: {
          xaxis: { title: 'Parent m/z' },
          xaxis2: { title: 'Overlap m/z' },
          yaxis2: { matches: 'y' },
          meta: { relative_intensity_allowed: false },
        },
        data: [
          { x: [100, 101, 102], y: [0, 80, 0], mode: 'lines' },
          {
            x: [105, 106, 107, 108, 109],
            y: [0, 70, 0, 60, 0],
            mode: 'lines',
            xaxis: 'x2',
            yaxis: 'y2',
          },
        ],
      },
      { relative: true, labels: true, decimals: 4, threshold: 1, interaction: 'zoom' },
      900,
      460,
      'right',
      { 'xaxis2.range': [107.5, 108.5] },
    )
    const labels = (
      shown.layout.annotations as { text: string; xref: string; yref: string }[]
    ).filter((label) => !label.text.startsWith('NL:'))
    expect(labels).toMatchObject([
      { text: '101.0000', xref: 'x', yref: 'y' },
      { text: '108.0000', xref: 'x2', yref: 'y2' },
    ])
  })

  it('applies Xcalibur Qual Browser styling to chromatograms with RT (min), NL and peak RT labels', () => {
    const chrom: Figure = {
      layout: {
        xaxis: { title: { text: 'RT (s)' } },
        yaxis: { title: { text: 'Intensity' } },
      },
      data: [
        {
          x: [0, 30, 60, 90, 120],
          y: [10, 50, 2.5e6, 80, 15],
          mode: 'lines',
          type: 'scattergl',
        },
      ],
    }
    expect(isChromatogram(chrom)).toBe(true)
    const styled = spectrumPresentation(
      chrom,
      { relative: true, labels: true, decimals: 4, threshold: 1, interaction: 'zoom' },
      900,
    )
    expect(
      (styled.layout.xaxis as { title?: { text?: string }; linecolor?: string }).title?.text,
    ).toBe('RT (min)')
    expect((styled.layout.xaxis as { linecolor?: string }).linecolor).toBe('#000000')
    expect((styled.layout.yaxis as { title?: { text?: string } }).title?.text).toBe(
      'Relative Abundance (%)',
    )
    const texts = (styled.layout.annotations as { text?: string }[]).map((a) => a.text)
    expect(texts).toContain('NL: 2.50E6')
    expect(texts).toContain('1.00')
  })
})

describe('view draft lifecycle', () => {
  it('keeps evicted values and never replays a pending value over a new edit or scope', async () => {
    const { createRenderer, nextTick, ref, watch } = await import('vue')
    const draft = await import('../src/api/viewState')
    const { captureViews, clearPendingViews, restoreViews, useViewState } = draft
    const restorationFlags: boolean[] = []
    clearPendingViews()
    const renderer = createRenderer({
      createComment: () => ({}),
      createElement: () => ({}),
      createText: () => ({}),
      insert() {},
      nextSibling: () => null,
      parentNode: () => null,
      patchProp() {},
      remove() {},
      setElementText() {},
      setText() {},
    })
    const mount = (initial: string) => {
      const field = ref(initial)
      const app = renderer.createApp({
        setup() {
          const initialize = useViewState('panel', { field })
          watch(
            () => initial,
            () => initialize(() => (field.value = 'initialized')),
            { immediate: true, flush: 'post' },
          )
          watch(
            field,
            () => {
              if (field.value === 'edited') restorationFlags.push(draft.restoringViews)
            },
            { flush: 'post' },
          )
          return () => null
        },
      })
      app.mount({})
      return { field, unmount: () => app.unmount() }
    }
    const first = mount('default')
    await nextTick()
    first.field.value = 'edited'
    await nextTick()
    first.unmount()
    expect(captureViews().panel).toEqual({ field: 'edited' })
    const returned = mount('default')
    await nextTick()
    expect(returned.field.value).toEqual('edited')
    await nextTick()
    expect(restorationFlags).toEqual([false, true])
    clearPendingViews()
    returned.unmount()
    expect(captureViews().panel).toBeUndefined()
    await restoreViews({ panel: { field: 'pending' } })
    const incoming = mount('default')
    incoming.field.value = 'new edit'
    await nextTick()
    expect(incoming.field.value).toEqual('new edit')
    incoming.unmount()
    clearPendingViews()
  })

  it('normalizes reference_mz mass lists and invalidates in-flight serial polls on refresh', async () => {
    expect(parseMassList('150.1234， 200.5\n300')).toEqual([150.1234, 200.5, 300])
    expect(normalizeExtractionParams({ reference_mz: '150, 250', cell_snr: 3 })).toEqual({
      reference_mz: [150, 250],
      cell_snr: 3,
    })
    expect(() => parseMassList('150, bad')).toThrow(/参考离子 m\/z 无效/)

    vi.useFakeTimers()
    let releaseFirst!: () => void
    let calls = 0
    const published: number[] = []
    const polling = serialPolling(
      async (isCurrent) => {
        const idx = ++calls
        if (idx === 1) {
          await new Promise<void>((resolve) => {
            releaseFirst = resolve
          })
        }
        if (isCurrent()) published.push(idx)
      },
      100,
      vi.fn(),
    )
    polling.start(true)
    await Promise.resolve()
    const rerunPromise = polling.refresh()
    releaseFirst()
    await rerunPromise
    await Promise.resolve()
    polling.stop()
    expect(published).toEqual([2])
  })

  it('caches decoded vectors, respects decimals, and adapts zoomed peak labels over visible traces', () => {
    const encoded = {
      dtype: 'f8',
      bdata: btoa(String.fromCharCode(...new Uint8Array(new Float64Array([100, 101]).buffer))),
    }
    expect(spectrumVector(encoded)).toBe(spectrumVector(encoded))

    const styled = spectrumPresentation(
      {
        layout: { xaxis: { title: 'm/z' } },
        data: [
          { x: [100, 101, 102, 200, 201, 202], y: [0, 1e6, 0, 0, 500, 0], mode: 'lines' },
          { x: [100, 101, 102], y: [0, 9e9, 0], mode: 'lines', visible: 'legendonly' },
        ],
      },
      { relative: true, labels: true, decimals: 2, threshold: 1, interaction: 'zoom' },
      900,
      460,
      'right',
      { 'xaxis.range': [199, 203] },
    )
    const texts = (styled.layout.annotations as { text?: string }[]).map((a) => a.text)
    expect(texts).toContain('NL: 1.00E6')
    expect(texts).toContain('201.00')
  })
})
