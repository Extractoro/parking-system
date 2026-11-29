// DPC lab 4: the batch report of Spark. "Refresh report" starts the job (POST /v1/reports/main/refresh), the page
// polls GET /v1/reports/main while the job runs and shows the published rows next to the independent reference
// (GET /v1/reports/main/reference), compared by garage_id: counts and sums exactly, the average within 1e-9.

import { useCallback, useRef, useState } from 'react'
import { dpc, type Report, type ReportReference, type ReportRow } from './dpc'
import { money } from './format'
import { CheckCircle, Spinner } from './icons'
import { DpcProblemAlert } from './components'
import { usePolling } from './usePolling'

const POLL_RUNNING_MS = 1000
const POLL_IDLE_MS = 5000
const TOLERANCE = 1e-9
const INT_FIELDS = ['sessions', 'total_minutes', 'revenue_minor'] as const

/** null = the row matches the reference row of the same garage; otherwise what differs. */
function rowDiff(row: ReportRow, ref: ReportRow | undefined): string | null {
  if (!ref) return 'missing in the reference'
  for (const f of INT_FIELDS) if (row[f] !== ref[f]) return `${f}: ${row[f]} ≠ ${ref[f]}`
  if (row.name !== ref.name) return 'name differs'
  const d = Math.abs(row.avg_minutes - ref.avg_minutes)
  if (d > TOLERANCE * Math.max(1, Math.abs(ref.avg_minutes))) return `avg_minutes differs by ${d.toExponential(1)}`
  return null
}

function compareAll(rows: ReportRow[], ref: ReportReference | null) {
  if (!ref) return null
  const byKey = new Map(ref.rows.map((r) => [r.garage_id, r]))
  const diffs = new Map(rows.map((r) => [r.garage_id, rowDiff(r, byKey.get(r.garage_id))]))
  const extra = ref.rows.filter((r) => !rows.some((x) => x.garage_id === r.garage_id)).length
  const ok = rows.length > 0 && extra === 0 && [...diffs.values()].every((d) => d === null)
  return { diffs, ok, extra }
}

/** Problem Details of the DPC api in plain words: the slugs of this page. */
const REPORT_PROBLEMS: Record<string, [string, string]> = {
  'report-running': ['A report is already running', 'Wait for it to finish: the page shows its state.'],
  'runner-unavailable': ['Spark is not running', 'Start it with docker compose up -d spark-master spark-worker-1 spark-worker-2 spark-runner.'],
  'no-data': ['No data set', 'Generate it with docker compose run --rm datasets.'],
}

function Problem({ error }: { error: unknown }) {
  return <DpcProblemAlert error={error} texts={REPORT_PROBLEMS} start="docker compose up -d api spark-runner" />
}

const setName = (facts?: string | null) => (facts ? facts.split('/').slice(-2, -1)[0] : '–')

/** Faster while a report job runs. */
const nextPollMs = (r: { job: { state: string } } | null) => (r?.job.state === 'running' ? POLL_RUNNING_MS : POLL_IDLE_MS)

export default function ReportPage() {
  const [report, setReport] = useState<Report | null>(null)
  const [reference, setReference] = useState<ReportReference | null>(null)
  const [refLoading, setRefLoading] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [starting, setStarting] = useState(false)
  const [dataset, setDataset] = useState<'small' | 'big'>('small')
  const refRun = useRef<string | null>(null)
  const alive = useRef(true)

  const loadReference = useCallback(async (run: string) => {
    refRun.current = run
    setRefLoading(true)
    try {
      const ref = await dpc.reportReference()
      if (alive.current && refRun.current === run) setReference(ref)
    } catch (err) {
      if (alive.current) setError(err)
    } finally {
      if (alive.current) setRefLoading(false)
    }
  }, [])

  const poll = useCallback(async () => {
    try {
      const r = await dpc.report()
      if (!alive.current) return null
      setReport(r)
      // the reference is computed once per published run (the same set as that run)
      if (r.published && refRun.current !== r.published.run) void loadReference(r.published.run)
      return r
    } catch (err) {
      if (alive.current) setError(err)
      return null
    }
  }, [loadReference])

  usePolling(alive, poll, nextPollMs)

  async function refresh() {
    setStarting(true)
    setError(null)
    try {
      const job = await dpc.refreshReport(dataset)
      setReport((r) => (r ? { ...r, job } : { job, published: null, rows: [] }))
    } catch (err) {
      setError(err)
    } finally {
      setStarting(false)
      void poll()
    }
  }

  const job = report?.job
  const running = job?.state === 'running'
  const rows = report?.rows ?? []
  const sameRun = reference && report?.published && reference.published?.run === report.published.run
  const cmp = sameRun ? compareAll(rows, reference) : null
  const totalSessions = rows.reduce((s, r) => s + r.sessions, 0)

  return (
    <main id="content" className="page">
      <div className="page-head">
        <div>
          <h1>Report</h1>
          <p>
            Sessions, average parking time and revenue per garage: a Spark job joins the parking history with the garages
            and groups by garage; an independent reference without Spark checks the published result.
          </p>
        </div>
      </div>

      <div className="columns">
        <div className="col-main">
          <section className="card section" aria-labelledby="report-run-title">
            <h2 id="report-run-title" className="eyebrow">
              Spark job
            </h2>
            <div className="row-actions">
              <button
                type="button"
                className="btn btn-primary"
                disabled={starting || running}
                aria-busy={starting || running || undefined}
                onClick={() => void refresh()}
              >
                {(starting || running) && <Spinner size={16} color="#fff" />}
                Refresh report
              </button>
              <label className="field inline">
                <span>Data set</span>
                <select className="input" value={dataset} disabled={running} onChange={(e) => setDataset(e.target.value as 'small' | 'big')}>
                  <option value="small">small (10⁵ rows)</option>
                  <option value="big">big (10⁷ rows)</option>
                </select>
              </label>
              {job && (
                <span className={`badge state ${job.state === 'running' ? 'processing' : job.state}`} data-testid="job-state">
                  {job.state === 'none' ? 'no runs yet' : job.state}
                  {job.seconds != null ? ` · ${job.seconds} s` : ''}
                </span>
              )}
            </div>
            {job?.run && (
              <p className="small muted mono">
                run {job.run} · set {setName(job.facts)} · join {job.join}
              </p>
            )}
            {job?.state === 'failed' && report?.published && (
              <p className="small">The last run failed; the previously published report {report.published.run} is shown.</p>
            )}
            {error != null && <Problem error={error} />}
          </section>

          <section className="card section" aria-labelledby="report-rows-title">
            <div className="row-between">
              <h2 id="report-rows-title" className="eyebrow">
                Published report
              </h2>
              {cmp ? (
                <span className={`badge ${cmp.ok ? 'confirmed' : 'danger'}`} data-testid="reference-match">
                  {cmp.ok ? 'Matches the reference' : 'Differs from the reference'}
                </span>
              ) : (
                rows.length > 0 && (
                  <span className="badge" data-testid="reference-match">
                    {refLoading ? 'Computing the reference…' : 'Reference not loaded'}
                  </span>
                )
              )}
            </div>
            {rows.length === 0 ? (
              <p className="muted">No published report yet. Press “Refresh report”.</p>
            ) : (
              <table className="compute-table report-table">
                <caption>
                  {report?.published && (
                    <>
                      Run {report.published.run}, set {setName(report.published.facts)}, {totalSessions.toLocaleString('en-US')}{' '}
                      sessions
                    </>
                  )}
                </caption>
                <thead>
                  <tr>
                    <th>Garage</th>
                    <th className="num">Sessions</th>
                    <th className="num">Avg time, min</th>
                    <th className="num">Revenue</th>
                    <th>Reference</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const d = cmp?.diffs.get(r.garage_id)
                    return (
                      <tr key={r.garage_id} className={d ? 'bad' : ''}>
                        <td>
                          {r.name} <span className="muted small mono">{r.garage_id}</span>
                        </td>
                        <td className="mono num">{r.sessions.toLocaleString('en-US')}</td>
                        <td className="mono num">{r.avg_minutes.toFixed(2)}</td>
                        <td className="mono num">{money(r.revenue_minor, 'UAH')}</td>
                        <td>
                          {cmp ? (
                            d === null ? (
                              <span className="ok-mark">
                                <CheckCircle color="var(--success)" size={14} /> equal
                              </span>
                            ) : (
                              <span className="small">{d}</span>
                            )
                          ) : (
                            '–'
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </section>
        </div>

        <aside className="col-side">
          <section className="card section" aria-labelledby="report-meta-title">
            <h2 id="report-meta-title" className="eyebrow">
              How it is checked
            </h2>
            <dl className="kv">
              <div>
                <dt>Published</dt>
                <dd className="mono">{report?.published ? new Date(report.published.written_at).toISOString().slice(0, 19).replace('T', ' ') + ' UTC' : '–'}</dd>
              </div>
              <div>
                <dt>Reference set</dt>
                <dd className="mono">{reference ? setName(reference.facts) : '–'}</dd>
              </div>
              <div>
                <dt>Reference time</dt>
                <dd className="mono">{reference ? `${reference.seconds} s` : '–'}</dd>
              </div>
              <div>
                <dt>Rule</dt>
                <dd>counts and sums equal, average within {TOLERANCE.toExponential(0)}</dd>
              </div>
            </dl>
            {cmp && cmp.extra > 0 && <p className="small">{cmp.extra} garages of the reference are missing in the report.</p>}
          </section>
        </aside>
      </div>
    </main>
  )
}
