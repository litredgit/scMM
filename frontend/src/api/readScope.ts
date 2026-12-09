import { watch, onActivated, onDeactivated, onUnmounted } from 'vue'

/** Revision is insufficient for reads whose local input can change or return to an earlier value. */
export function useReadScope(identity: () => unknown, resume?: () => void) {
  let generation = 0
  let controller: AbortController | undefined
  let active = true
  let resumeNeeded = false
  const key = () => JSON.stringify(identity())
  const invalidate = () => {
    generation++
    controller?.abort()
    controller = undefined
  }
  watch(key, invalidate, { flush: 'sync' })
  onActivated(() => {
    active = true
    if (resumeNeeded) {
      resumeNeeded = false
      resume?.()
    }
  })
  const stop = () => {
    active = false
    resumeNeeded = true
    invalidate()
  }
  onDeactivated(stop)
  onUnmounted(stop)
  function begin() {
    const token = ++generation
    const source = key()
    return () => active && token === generation && source === key()
  }
  function beginRequest() {
    invalidate()
    const accept = begin()
    controller = new AbortController()
    return { accept, signal: controller.signal }
  }
  return { begin, beginRequest, invalidate, isActive: () => active }
}
