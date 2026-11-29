// DPC lab 5: the panel of the streaming job. The page lists the runs of stream.py (GET /v1/panel/runs), shows the
// finalized windows of the chosen run (GET /v1/panel) next to the same windows counted without Spark from the
// file the run was fed from (GET /v1/panel/batch), and marks whether they match window by window.
import { useCallback, useEffect, useRef, useState } from 'react'
import { DpcProblemAlert } from './components'
import { dpc, type PanelRun, type PanelWindow } from './dpc'
import { usePolling } from './usePolling'

const POLL_MS = 5000
const TZ = 'UTC'

const PANEL_PROBLEMS: Record<string, [string, string]> = {
  'no-events-file': ['No event file', 'Generate the sets with docker compose run --rm datasets.'],
}

function Problem({ error }: { error: unknown }) {
  return <DpcProblemAlert error={error} texts={PANEL_PROBLEMS} start="docker compose up -d api stream" />
}

const key = (w: PanelWindow) => `${w.window_start}|${w.garage_id}`
const hhmm = (iso: string) => new Date(iso).toLocaleTimeString('en-GB', { timeZone: TZ, hour: '2-digit', minute: '2-digit' })

/** Every window of the stream against the batch: equal entries and exits. The batch may have windows the stream
 *  has not finalized yet: they are shown as pending, not as a difference. */
function compare(stream: PanelWindow[], batch: PanelWindow[]) {
  const byKey = new Map(batch.map((w) => [key(w), w]))
  const diff = new Set(
    stream
      .filter((w) => {
        const b = byKey.get(key(w))
        return !b || b.entries !== w.entries || b.exits !== w.exits
      })
      .map(key),
  )
  return { byKey, diff, ok: stream.length > 0 && diff.size === 0, pending: Math.max(batch.length - stream.length, 0) }
}

export default function PanelPage() {
  const [runs, setRuns] = useState<PanelRun[]>([])
  const [run, setRun] = useState('')
  const [stream, setStream] = useState<PanelWindow[]>([])
  const [batch, setBatch] = useState<PanelWindow[]>([])
  const [error, setError] = useState<unknown>(null)
  const alive = useRef(true)
  const selected = useRef(run) // the run on screen now: an answer for another run is dropped
  selected.current = run

  const poll = useCallback(async () => {
    try {
      const list = await dpc.panelRuns()
      if (!alive.current) return
      setRuns(list)
      const chosen = run || list[0]?.run_id || ''
      if (!run && chosen) setRun((current) => current || chosen) // the newest run until the user picks one
      if (chosen && (run === '' || selected.current === run)) {
        const [s, b] = await Promise.all([dpc.panel(chosen), dpc.panelBatch(chosen)])
        if (!alive.current || (run !== '' && selected.current !== run)) return
        setStream(s)
        setBatch(b)
      }
      setError(null)
    } catch (err) {
      if (alive.current) setError(err)
    }
  }, [run])

  useEffect(() => {
    // another run: no windows of the old one while the first answer comes
    setStream([])
    setBatch([])
  }, [run])
  usePolling(alive, poll, POLL_MS)

  const current = runs.find((r) => r.run_id === run)
  const cmp = compare(stream, batch)
  return (
    <main id="content" className="page">
      <div className="page-head">
        <div>
          <h1>Panel</h1>
          <p>
            Entries and exits per garage in windows of event time: the Spark stream writes a window once the watermark
            has passed it; the same windows counted without Spark from the same events check the result.
          </p>
        </div>
      </div>

      <section className="card section" aria-labelledby="panel-run-title">
        <h2 id="panel-run-title" className="eyebrow">
          Run of the stream
        </h2>
        <div className="row-actions">
          <label className="field inline">
            <span>Run</span>
            <select className="input" value={run} onChange={(e) => setRun(e.target.value)} data-testid="panel-run">
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.windows} windows)
                </option>
              ))}
            </select>
          </label>
          {stream.length > 0 && (
            <span className={`badge ${cmp.ok ? 'confirmed' : 'danger'}`} data-testid="batch-match">
              {cmp.ok ? 'Matches the batch calculation' : `Differs from the batch in ${cmp.diff.size} windows`}
            </span>
          )}
        </div>
        {current && (
          <p className="small muted mono">
            window {current.window_minutes} min · watermark {current.watermark_minutes} min ·{' '}
            {current.events_file ?? current.topic}
            {cmp.pending > 0 ? ` · ${cmp.pending} windows not finalized yet` : ''}
          </p>
        )}
        {runs.length === 0 && error == null && <p className="muted">No runs yet: the service stream starts the run main.</p>}
        {error != null && <Problem error={error} />}
      </section>

      {stream.length > 0 && (
        <section className="card section" aria-labelledby="panel-windows-title">
          <h2 id="panel-windows-title" className="eyebrow">
            Finalized windows ({TZ})
          </h2>
          <table className="compute-table report-table">
            <thead>
              <tr>
                <th>Window</th>
                <th>Garage</th>
                <th className="num">Entries</th>
                <th className="num">Exits</th>
                <th>Batch</th>
              </tr>
            </thead>
            <tbody>
              {stream.map((w) => {
                const b = cmp.byKey.get(key(w))
                const bad = cmp.diff.has(key(w))
                return (
                  <tr key={key(w)} className={bad ? 'bad' : ''}>
                    <td className="mono">
                      {hhmm(w.window_start)} to {hhmm(w.window_end)}
                    </td>
                    <td>{w.garage_id}</td>
                    <td className="mono num">{w.entries}</td>
                    <td className="mono num">{w.exits}</td>
                    <td className="mono">{bad ? (b ? `${b.entries} / ${b.exits}` : 'missing') : '='}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </section>
      )}
    </main>
  )
}
