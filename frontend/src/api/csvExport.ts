import { shallowRef } from 'vue'
import { sessionVersion } from './client'
import { workspaceBlob } from './workspaceDownload'

export type CellSelection = 'random' | 'strongest' | 'first'
export type CsvExportRequest = {
  filename: string
  isCurrent?: () => boolean
  load: (labels: Record<string, string>, signal: AbortSignal) => Promise<Blob>
  verify?: () => Promise<unknown>
  archive?: boolean
  matrix?: boolean
  quick?: (
    labels: Record<string, string>,
    signal: AbortSignal,
    cells: CellSelection,
  ) => Promise<Blob>
  samples?: { id: string; name: string; label: string }[]
  labels?: Record<string, string>
  onLabels?: (labels: Record<string, string>) => void
}

export const csvExport = shallowRef<CsvExportRequest>()

export function openCsvExport(request: CsvExportRequest) {
  const session = sessionVersion()
  csvExport.value = {
    ...request,
    isCurrent: () => sessionVersion() === session && (request.isCurrent?.() ?? true),
  }
}

export function openWorkspaceCsv(
  filename: string,
  path: string,
  options: Parameters<typeof workspaceBlob>[1],
  archive = false,
) {
  openCsvExport({
    filename,
    archive,
    isCurrent: options.isCurrent,
    load: (_, signal) => workspaceBlob(path, { ...options, signal }),
  })
}

export function openMatrixCsv(
  filename: string,
  options: Parameters<typeof workspaceBlob>[1],
  path: (preview?: CellSelection) => string,
) {
  const load = (_: Record<string, string>, signal: AbortSignal, preview?: CellSelection) =>
    workspaceBlob(path(preview), {
      ...options,
      ...(options.body ? { body: { ...options.body, preview } } : {}),
      signal,
    })
  openCsvExport({ filename, isCurrent: options.isCurrent, matrix: true, load, quick: load })
}

export function openCsvText(
  filename: string,
  text: string,
  isCurrent?: () => boolean,
  verify?: CsvExportRequest['verify'],
) {
  openCsvExport({
    filename,
    isCurrent,
    verify,
    load: async () => new Blob([text], { type: 'text/csv;charset=utf-8' }),
  })
}
