import { ref } from 'vue'
import { useWorkspace } from '../../../stores/workspace'
import { useAuth } from '../../../stores/auth'
import { useViewState } from '../../../api/viewState'
import { useRawParameters } from './useRawParameters'
import { useRawSpectra } from './useRawSpectra'
import { useCellPreview, type CellPreviewValue } from './useCellPreview'

/** Assemble owners; keep the existing raw draft keys and refs for maintenance/save restoration. */
export function useRawWorkbench() {
  const store = useWorkspace(),
    auth = useAuth(),
    sample = ref('')
  const form = useRawParameters(sample)
  const spectra = useRawSpectra({
    sample,
    parameters: () => form.parameters.value,
    assignParameters: form.assignParams,
  })
  const comparisons = ref<Pick<CellPreviewValue, 'metrics' | 'parameters' | 'cell_count'>[]>([])
  const preview = useCellPreview({
    sample,
    parameters: form.valueParams,
    invalidate() {
      const { cells: _cells, ...otherPlots } = spectra.plots.value
      spectra.plots.value = otherPlots
    },
    collected(value) {
      comparisons.value = [
        { metrics: value.metrics, parameters: value.parameters, cell_count: value.cell_count },
        ...comparisons.value,
      ].slice(0, 3)
      spectra.plots.value = { ...spectra.plots.value, cells: value }
      spectra.kind.value = 'cells'
    },
  })
  form.connect({
    reset() {
      spectra.reset()
      preview.reset()
      comparisons.value = []
    },
    edited: preview.edited,
    assigned(value) {
      spectra.refs.value = String(value.reference_mz || value.ref_mz || '')
    },
  })
  const {
    opened,
    summary,
    kind,
    ms,
    scan,
    rtMin,
    rtMax,
    mzMin,
    mzMax,
    refs,
    ppm,
    fast,
    normalize,
    bins,
  } = spectra
  const { jobNote, cellCount } = preview
  const {
    parameters,
    effectiveParameters,
    applicationScope,
    strategy,
    mergePpm,
    autoRanges,
    preset,
  } = form
  const { reset: _reset, eicMethod, ...spectraState } = spectra
  useViewState('raw', {
    sample,
    opened,
    summary,
    parameters,
    kind,
    ms,
    scan,
    rtMin,
    rtMax,
    mzMin,
    mzMax,
    refs,
    ppm,
    fast,
    normalize,
    bins,
    eicMethod,
    jobNote,
    cellCount,
    effectiveParameters,
    applicationScope,
    strategy,
    mergePpm,
    autoRanges,
    preset,
  })
  const { connect: _connect, assignParams: _assign, valueParams: _values, ...formState } = form
  return {
    store,
    auth,
    sample,
    ...formState,
    ...spectraState,
    eicMethod,
    comparisons,
    job: preview.job,
    jobNote,
    cellCount,
    startPreview: preview.startPreview,
    edited: form.edited,
  }
}
