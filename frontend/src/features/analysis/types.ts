import type { Component, InjectionKey } from 'vue'
import type { WorkspaceView } from '../../api/types'
import type contract from './results.contract.json'
import type { useAnalysis } from './composables/useAnalysis'
export type AnalysisOperation = keyof typeof contract.operations
export type ResultName = keyof typeof contract.resultPlots
export type { PlotKind } from './results.generated'
export interface AnalysisTransport {
  isCurrent?(): boolean
  read<T>(path: string, body?: Record<string, unknown>): Promise<T | undefined>
  mutate(
    path: string,
    body: Record<string, unknown>,
    method?: string,
  ): Promise<WorkspaceView | undefined>
  command<T>(path: string, body: Record<string, unknown>): Promise<T | undefined>
}
export interface AnalysisModule {
  id: string
  name: string
  group: string
  component: Component
  requires: readonly string[]
  plugin?: string
}
export const analysisKey: InjectionKey<ReturnType<typeof useAnalysis>> = Symbol('analysis')
