export function attachPlotPointerPick(
  graph: HTMLElement,
  options: {
    isEnabled: () => boolean
    onPickX: (payload: { points: { x: number }[]; xUnitsPerPixel?: number }) => void
  },
) {
  let press: { x: number; y: number; panel: Element } | undefined
  let panel: Element | undefined
  let handled = false

  function plotAxis(element?: Element) {
    const axisName = /^x(\d*)y/.exec(element?.getAttribute('data-subplot') ?? '')?.[1] ?? ''
    return `xaxis${axisName}`
  }

  function xAt(pointer: MouseEvent, element?: Element) {
    const axis = (
      graph as unknown as {
        _fullLayout?: Record<
          string,
          { _offset: number; _length: number; p2d(pixel: number): number }
        >
      }
    )._fullLayout?.[plotAxis(element)]
    if (!axis) return
    const pixel = pointer.clientX - graph.getBoundingClientRect().left - axis._offset
    if (pixel < 0 || pixel > axis._length) return
    const x = axis.p2d(pixel)
    return Number.isFinite(x) ? { x, xUnitsPerPixel: Math.abs(axis.p2d(pixel + 1) - x) } : undefined
  }

  const down = (event: PointerEvent) => {
    const target = (event.target as Element)?.closest?.('.nsewdrag, .xdrag')
    const subplot = target?.getAttribute('data-subplot')
    const plot = target?.matches('.nsewdrag')
      ? target
      : [...graph.querySelectorAll('.nsewdrag')].find(
          (region) => region.getAttribute('data-subplot') === subplot,
        )
    panel = plot ?? undefined
    press =
      event.button === 0 && plot ? { x: event.clientX, y: event.clientY, panel: plot } : undefined
    handled = false
  }

  const up = (event: PointerEvent) => {
    const start = press
    press = undefined
    if (
      !options.isEnabled() ||
      !start ||
      Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4
    )
      return
    const box = start.panel.getBoundingClientRect()
    if (event.clientY < box.top || event.clientY > box.bottom + 6) return
    const point = xAt(event, start.panel)
    if (!point) return
    requestAnimationFrame(() => {
      if (!handled && options.isEnabled()) {
        options.onPickX({ points: [{ x: point.x }], xUnitsPerPixel: point.xUnitsPerPixel })
      }
    })
  }

  graph.addEventListener('pointerdown', down)
  // Plotly temporarily captures the drag over the document, outside the graph.
  window.addEventListener('pointerup', up, true)

  return {
    plotAxis,
    xAt,
    currentPanel: () => panel,
    markHandled() {
      handled = true
    },
    cleanup() {
      graph.removeEventListener('pointerdown', down)
      window.removeEventListener('pointerup', up, true)
    },
  }
}
