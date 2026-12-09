import { ref, watch } from 'vue'
import { request, sessionVersion } from './client'
import { useReadScope } from './readScope'
import { useWorkspace } from '../stores/workspace'

type Read = <T>(path: string, body?: Record<string, unknown>) => Promise<T>

/** Read-only POSTs carry a revision without occupying the workspace's write-operation slot. */
export function useWorkspaceReads(identity: () => unknown, resume?: () => void) {
  const store = useWorkspace()
  const key = () => [store.current?.workspace_id, store.current?.revision, identity()]
  const scope = useReadScope(key, resume)
  const loading = ref(false)
  const error = ref('')
  watch(
    () => JSON.stringify(key()),
    () => {
      error.value = ''
      loading.value = false
    },
    { flush: 'sync' },
  )

  async function run<T>(action: (read: Read) => Promise<T>) {
    const snapshot = store.current
    if (!snapshot) return
    const { accept, signal } = scope.beginRequest()
    if (!accept()) return
    const session = sessionVersion()
    const current = () => accept() && session === sessionVersion()
    error.value = ''
    loading.value = true
    const read: Read = (path, body) =>
      request(`/workspace${path}`, {
        workspace: snapshot.workspace_id,
        method: body === undefined ? 'GET' : 'POST',
        body: body === undefined ? undefined : { ...body, revision: snapshot.revision },
        signal,
      })
    try {
      const value = await action(read)
      if (current()) return value
    } catch (cause) {
      if (current()) error.value = cause instanceof Error ? cause.message : String(cause)
    } finally {
      if (current()) loading.value = false
    }
  }

  return { run, loading, error }
}
