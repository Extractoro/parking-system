// HTTP client of the Web API (contracts/web.openapi.yaml). Every error answer is Problem Details (RFC 9457).
// Types list only the fields the client uses: unknown extra fields of a response are simply ignored.

export const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8080'

interface Problem {
  type?: string
  title?: string
  status?: number
  detail?: string
  errors?: { field: string; message: string }[]
  [extra: string]: unknown
}

export class ApiError extends Error {
  readonly status: number
  readonly problem: Problem
  readonly requestId: string | null
  readonly retryAfter: number | null // seconds, from Retry-After

  constructor(status: number, problem: Problem, requestId: string | null, retryAfter: number | null = null) {
    super(problem.title ?? `HTTP ${status}`)
    this.status = status
    this.problem = problem
    this.requestId = requestId
    this.retryAfter = retryAfter
  }
}

/** One attempt that got no answer in this time is treated as lost (status 0) and may be retried. */
const TIMEOUT_MS = 10000

export interface Level {
  id: string
  name: string
  spots: number
  /** lab 6: spots with an EV charger, in addition to `spots` (absent on a server of version N) */
  ev_spots?: number
  closed: boolean
}

/** lab 6: the type of a booked spot; a server of version N knows only regular spots */
export type SpotType = 'regular' | 'ev'

/** GET /v1/garages with the feature switches of the server (lab 6) */
interface Catalog {
  garages: Garage[]
  /** the flag ev-booking: only then the client offers the choice of the spot type */
  evBooking: boolean
}

export interface Garage {
  id: string
  name: string
  tz: string
  tariff_minor_per_hour: number
  currency: string
  spots: number
  ev_spots?: number
  levels: Level[]
}

export interface HourSlot {
  hour: string
  free: number
  spots: number
  ev_free?: number
  ev_spots?: number
}

interface LevelHours {
  level_id: string
  garage_id: string
  day: string
  tz: string
  spots: number
  closed: boolean
  hours: HourSlot[]
}

export interface Booking {
  id: string
  level_id: string
  garage_id: string
  plate: string
  from_hour: string
  to_hour: string
  hours: number
  price_minor: number
  currency: string
  status: string
  version: number
  created_at: string
  spot_type?: SpotType
}

/** Long operation of lab 4 (open the barrier): GET Location until succeeded or failed. */
export interface Operation {
  id: string
  kind: string
  booking_id: string
  state: 'pending' | 'running' | 'succeeded' | 'failed'
  version: number
  result: { opened_at: string; effect_id: string } | null
  error: string | null
}

/** An answer of the operation routes with the poll hints of the server. */
export interface OperationAnswer {
  operation: Operation
  location: string
  retryAfter: number | null // seconds; absent once the operation is final
}

function retryAfterOf(headers: Headers): number | null {
  const v = Number(headers.get('Retry-After'))
  return Number.isFinite(v) && v > 0 ? v : null
}

interface BookingPage {
  items: Booking[]
  next_cursor: string | null
}

interface BookingCreate {
  level_id: string
  from_hour: string
  hours: number
  plate: string
  spot_type?: SpotType
}

export interface Me {
  id: string
  login: string
  role: 'user' | 'staff'
}

export interface Session {
  access_token: string
  expires_at: string
  user: Me
}

/** One notification of the feed (lab 5): the same shape in GET /v1/me/notifications and in the WebSocket. */
export interface Notice {
  id: string
  position: number
  type: string
  text: string
  created_at: string
}

interface NoticePage {
  items: Notice[]
  next_after: number | null
}

export interface LevelState {
  id: string
  garage_id: string
  name: string
  spots: number
  closed: boolean
}

// The login session (O3.1): the opaque token is kept in memory and in sessionStorage. sessionStorage
// survives a reload of this tab but is not shared with other tabs and is cleared when the tab closes.
// Any script of this origin can read it (XSS), which is why the page has no third-party scripts and
// the token lives only 8 hours on the server. It is NOT a cookie, so the browser never adds it to a
// request on its own: a page of another site cannot send a request as this user (no CSRF).
const SESSION_KEY = 'session'
let session: Session | null = loadSession()
let onUnauthorized: (() => void) | null = null

function loadSession(): Session | null {
  try {
    const s = JSON.parse(sessionStorage.getItem(SESSION_KEY) ?? 'null') as Session | null
    return s && Date.parse(s.expires_at) > Date.now() ? s : null
  } catch {
    return null
  }
}

export function currentSession(): Session | null {
  return session
}

export function setSession(s: Session | null): void {
  session = s
  if (s) sessionStorage.setItem(SESSION_KEY, JSON.stringify(s))
  else sessionStorage.removeItem(SESSION_KEY)
}

/** Called when the server says the session has ended (401 to a request that had a token). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

/** One HTTP request of the client (Web and DPC): a timeout, the JSON body, a failed answer -> ApiError with
 *  the Problem Details, X-Request-ID and Retry-After. `beforeError` sees the status of every answer first. */
export async function sendJson<T>(
  url: string,
  init: RequestInit,
  { token, unavailable, onStatus }: { token: string | null; unavailable: string; onStatus?: (status: number) => void },
): Promise<{ body: T; headers: Headers }> {
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body) headers.set('Content-Type', 'application/json')

  let response: Response
  const timeout = new AbortController()
  const timer = setTimeout(() => timeout.abort(), TIMEOUT_MS)
  try {
    response = await fetch(url, { ...init, headers, signal: timeout.signal })
  } catch {
    // no answer at all: the request may or may not have been done on the server
    throw new ApiError(0, { title: unavailable }, null)
  } finally {
    clearTimeout(timer)
  }

  const text = await response.text()
  let body: unknown = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = null
  }
  onStatus?.(response.status)
  if (!response.ok) {
    const problem: Problem =
      body && typeof body === 'object' ? (body as Problem) : { title: `HTTP ${response.status}`, detail: text.slice(0, 200) }
    throw new ApiError(response.status, problem, response.headers.get('X-Request-ID'), retryAfterOf(response.headers))
  }
  return { body: body as T, headers: response.headers }
}

function request<T>(path: string, init: RequestInit = {}): Promise<{ body: T; headers: Headers }> {
  const sent = session
  return sendJson<T>(API_URL + path, init, {
    token: sent?.access_token ?? null,
    unavailable: 'Server unavailable',
    onStatus: (status) => {
      if (status === 401 && sent && session === sent) {
        // logged out elsewhere or expired: forget the token and go to the login page
        setSession(null)
        onUnauthorized?.()
      }
    },
  })
}

function bookingPath(id: string): string {
  return `/v1/bookings/${encodeURIComponent(id)}`
}

export const api = {
  /** 200 with the token; a wrong login or password -> ApiError 401 invalid-credentials. */
  login: (login: string, password: string) =>
    request<Session>('/v1/auth/login', { method: 'POST', body: JSON.stringify({ login, password }) }).then((r) => r.body),

  /** Deletes the session on the server; the old token gets 401 everywhere after it. Safe to repeat. */
  logout: () => request<null>('/v1/auth/logout', { method: 'POST' }).then(() => undefined),


  garages: () => request<{ items: Garage[] }>('/v1/garages').then((r) => r.body.items),
  catalog: (): Promise<Catalog> =>
    request<{ items: Garage[]; features?: { ev_booking?: boolean } }>('/v1/garages').then((r) => ({
      garages: r.body.items,
      evBooking: r.body.features?.ev_booking === true,
    })),

  levelHours: (levelId: string, day: string) =>
    request<LevelHours>(`/v1/levels/${encodeURIComponent(levelId)}/hours?day=${encodeURIComponent(day)}`).then((r) => r.body),

  /** Staff function of the card: only the role staff, others get 403 from the server. */
  closeLevel: (levelId: string) =>
    request<LevelState>(`/v1/levels/${encodeURIComponent(levelId)}/close`, { method: 'POST' }).then((r) => r.body),
  openLevel: (levelId: string) =>
    request<LevelState>(`/v1/levels/${encodeURIComponent(levelId)}/open`, { method: 'POST' }).then((r) => r.body),

  /** One booking of the current user; someone else's booking is 404, exactly like a missing one. */
  booking: (id: string) => request<Booking>(bookingPath(id)).then((r) => r.body),

  /** One attempt. The caller makes the key once per user action and sends it with every retry. */
  createBooking: (data: BookingCreate, idempotencyKey: string) =>
    request<Booking>('/v1/bookings', {
      method: 'POST',
      body: JSON.stringify(data),
      headers: { 'Idempotency-Key': idempotencyKey },
    }).then((r) => ({ booking: r.body, replayed: r.headers.get('Idempotent-Replayed') === 'true' })),

  /** Open the barrier (202): one attempt; the caller keeps ONE key per click for all its retries,
   *  so a retry after a lost answer gets the same operation, not a second opening. */
  openBarrier: (bookingId: string, idempotencyKey: string) =>
    request<Operation>(`${bookingPath(bookingId)}/entries`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
    }).then(
      (r): OperationAnswer => ({
        operation: r.body,
        location: r.headers.get('Location') ?? `/v1/operations/${r.body.id}`,
        retryAfter: retryAfterOf(r.headers),
      }),
    ),

  /** The state of an operation by its Location; only the owner sees it (404 otherwise). */
  operation: (location: string) =>
    request<Operation>(location).then(
      (r): OperationAnswer => ({ operation: r.body, location, retryAfter: retryAfterOf(r.headers) }),
    ),

  /** Plate change with the version the user saw: another version -> 412. */
  updatePlate: (id: string, plate: string, version: number) =>
    request<Booking>(bookingPath(id), {
      method: 'PATCH',
      body: JSON.stringify({ plate }),
      headers: { 'If-Match': `"${version}"` },
    }).then((r) => r.body),

  /** Safe to repeat: a cancelled booking answers 200 again and frees nothing twice. */
  cancelBooking: (id: string) => request<Booking>(`${bookingPath(id)}/cancel`, { method: 'POST' }).then((r) => r.body),

  /** Lab 5: a one-time ticket (30 s) for the WebSocket of the gateways; needs the login. */
  wsTicket: () =>
    request<{ ticket: string; expires_in: number }>('/v1/ws-tickets', { method: 'POST' }).then((r) => r.body.ticket),

  /** The largest position of the own feed (0 if none); everything up to it is committed. */
  notificationsHead: () => request<{ position: number }>('/v1/me/notifications/head').then((r) => r.body.position),

  /** Own notifications with position > after, ascending. */
  notificationsAfter: (after: number, limit = 50) =>
    request<NoticePage>(`/v1/me/notifications?after=${after}&limit=${limit}`).then((r) => r.body),

  /** Reads EVERY page of the list by next_cursor (O1.5 + O1.7). */
  async allBookings(limit = 5): Promise<{ items: Booking[]; pages: number }> {
    const items: Booking[] = []
    let cursor: string | null = null
    let pages = 0
    do {
      const query: string = `?limit=${limit}` + (cursor ? `&cursor=${encodeURIComponent(cursor)}` : '')
      const { body } = await request<BookingPage>('/v1/bookings' + query)
      items.push(...body.items)
      cursor = body.next_cursor
      pages += 1
    } while (cursor)
    return { items, pages }
  },
}
