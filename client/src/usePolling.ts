import { useEffect, type RefObject } from 'react'

/** Calls `poll` now and again `delay` ms after each call has finished, while the page is mounted and `poll` is
 *  the same function (a new `poll`, e.g. another garage, starts a new loop and ends the old one: a call of the
 *  old loop still running when it ends schedules nothing). `alive` is false once the page is gone: the
 *  callbacks of the page check it before setting state. `delay` may depend on the last result. */
export function usePolling<T>(alive: RefObject<boolean>, poll: () => Promise<T>, delay: number | ((last: T) => number)): void {
  useEffect(() => {
    alive.current = true
    let active = true // this loop; alive is shared with the next loop of the same page
    let timer: ReturnType<typeof setTimeout>
    const loop = async () => {
      const last = await poll()
      if (active && alive.current) timer = setTimeout(loop, typeof delay === 'function' ? delay(last) : delay)
    }
    void loop()
    return () => {
      active = false
      alive.current = false
      clearTimeout(timer)
    }
  }, [alive, poll, delay])
}
