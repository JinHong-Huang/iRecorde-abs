export type TriggerMode = 'off' | 'wireless' | 'wired' | 'http_relay'
export type TriggerStrategy = 'stimulus' | 'response' | 'both'
export type Decision = 'I' | 'Y' | 'N'

export interface TriggerConfig {
  mode: TriggerMode
  port: string
  relay_url: string
  strategy: TriggerStrategy
  min_interval_ms: number
  codes: Record<string, number>
}

export interface SessionConfig {
  rows: number
  columns: number
  symbol_type: string
  figure_count: number
  difficulty: 'EASY' | 'HARD'
  sequence_source: 'SIMULATOR' | 'EXAMINE'
  duration_seconds: number
  seed: number | null
  input_mode: 'KEYBOARD' | 'BUTTON'
  hurst_fit_method: 'L1' | 'L2'
  monitor_enabled: boolean
  button_layout: 'ROW' | 'TRIANGLE'
  trigger: TriggerConfig
}

export interface ParticipantForm {
  identity_type: string
  participant_id: string
  name: string
  age: number | null
  gender: string
  infection_history: string
  vision: string
}

export interface PortItem {
  id: string
  label: string
  hint: 'wireless' | 'wired' | 'amplifier' | 'other'
  serial: string
  vid: string | null
  pid: string | null
}

export interface TriggerEvent {
  time: string
  code: number
  label: string
  status: 'sent' | 'throttled' | 'error' | 'off' | 'disconnected'
  mode: string
  latency_ms: number
  error?: string
}

export interface TriggerStatus {
  connected: boolean
  mode: TriggerMode
  port: string
  relay_url: string
  strategy: TriggerStrategy
  min_interval_ms: number
  last_error: string | null
  stats: {
    sent: number
    throttled: number
    error: number
    skipped_off: number
  }
  recent_events: TriggerEvent[]
}

export interface PageRule {
  targets: [number, number]
  special: number
}

export interface PagePayload {
  number: number
  rows: number
  columns: number
  symbols: number[]
  symbol_urls: Record<string, string>
  rules: PageRule[]
  active_index: number
  active_row: number
  active_column: number
}

export interface HurstSnapshot {
  fit_method: 'L1' | 'L2'
  count: number
  points: number
  mean: number
  std: number
  range: number
  rs: number | null
  fit: {
    slope: number
    intercept: number
    r2: number | null
    rmse: number
  } | null
  mse: number | null
  mae: number | null
  log_scales: number[]
  log_statistics: number[]
}

export interface DecisionBreakdown {
  total: number
  correct: number
  accuracy_pct: number
}

export interface SummaryPayload {
  session_id?: string
  status: string
  participant: ParticipantForm | null
  total_trials: number
  page_count: number
  correct_count: number
  accuracy_pct: number
  mean_rt_seconds: number
  elapsed_seconds: number
  per_decision: Record<Decision, DecisionBreakdown>
  hurst: HurstSnapshot
  trigger: TriggerStatus
  files: Record<string, string>
}

export interface SessionMonitorItem {
  session_id: string
  state: 'idle' | 'instructions' | 'active' | 'completed' | 'aborted'
  created_at: string
  updated_at: string
  client_ip: string
  participant: ParticipantForm | null
  config: SessionConfig
  default_config?: SessionConfig
  page_number: number
  active_index: number
  remaining_seconds: number
  elapsed_seconds: number
  stats: {
    total_trials: number
    correct_count: number
    accuracy_pct: number
    mean_rt_seconds: number
    per_decision: Record<Decision, DecisionBreakdown>
  }
  hurst: HurstSnapshot
  trigger: TriggerStatus
  summary: SummaryPayload | null
}

export interface SessionDetailPayload extends SessionMonitorItem {
  page: PagePayload | null
}

export interface MonitorSnapshot {
  type: 'monitor'
  state: 'idle' | 'instructions' | 'active' | 'completed' | 'aborted'
  session_id: string | null
  active_session_id: string | null
  active_count: number
  instructions_count: number
  finished_count: number
  total_sessions: number
  sessions: SessionMonitorItem[]
  participant: ParticipantForm | null
  config: SessionConfig
  default_config?: SessionConfig
  page_number: number
  active_index: number
  remaining_seconds: number
  elapsed_seconds: number
  stats: {
    total_trials: number
    correct_count: number
    accuracy_pct: number
    mean_rt_seconds: number
    per_decision: Record<Decision, DecisionBreakdown>
  }
  hurst: HurstSnapshot
  trigger: TriggerStatus
  summary: SummaryPayload | null
}

export interface SessionDetailPayload extends SessionMonitorItem {
  page: PagePayload | null
}

export interface MetaOptions {
  options: {
    rows: number[]
    columns: number[]
    symbol_types: string[]
    figure_counts: number[]
    difficulties: ('EASY' | 'HARD')[]
    sequence_sources: ('SIMULATOR' | 'EXAMINE')[]
    durations: number[]
    input_modes: ('KEYBOARD' | 'BUTTON')[]
    button_layouts: ('ROW' | 'TRIANGLE')[]
    hurst_fit_methods: ('L1' | 'L2')[]
    trigger_modes: TriggerMode[]
    trigger_strategies: TriggerStrategy[]
    identity_types: string[]
    genders: string[]
    infection_options: string[]
  }
  default_trigger_codes: Record<string, number>
  rule_image_url: string
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  const text = await resp.text()
  let data: unknown = {}
  try {
    data = text ? JSON.parse(text) : {}
  } catch {
    data = { detail: text }
  }
  if (!resp.ok) {
    const detail =
      typeof data === 'object' && data !== null && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `HTTP ${resp.status}`
    throw new Error(detail)
  }
  return data as T
}

export const api = {
  meta: () => req<MetaOptions>('/api/meta'),
  getConfig: () => req<{ config: SessionConfig }>('/api/config'),
  saveConfig: (config: SessionConfig) =>
    req<{ config: SessionConfig }>('/api/config', {
      method: 'PUT',
      body: JSON.stringify(config),
    }),
  resetConfig: () => req<{ config: SessionConfig }>('/api/config/reset', { method: 'POST' }),
  triggerPorts: () => req<{ ports: PortItem[] }>('/api/trigger/ports'),
  triggerStatus: () => req<TriggerStatus>('/api/trigger/status'),
  triggerConnect: (cfg: TriggerConfig) =>
    req<TriggerStatus>('/api/trigger/connect', {
      method: 'POST',
      body: JSON.stringify(cfg),
    }),
  triggerDisconnect: () =>
    req<TriggerStatus>('/api/trigger/disconnect', { method: 'POST' }),
  triggerTest: (code: number, label = 'manual_test') =>
    req<{ event: TriggerEvent; status: TriggerStatus }>('/api/trigger/test', {
      method: 'POST',
      body: JSON.stringify({ code, label }),
    }),
  sessionState: () => req<MonitorSnapshot>('/api/session/state'),
  getSession: (sessionId: string) =>
    req<SessionDetailPayload>(`/api/session/${encodeURIComponent(sessionId)}`),
  startSession: (participant: ParticipantForm, config?: SessionConfig) =>
    req<SessionMonitorItem>('/api/session/start', {
      method: 'POST',
      body: JSON.stringify(config !== undefined ? { participant, config } : { participant }),
    }),
  beginSession: (session_id?: string | null) =>
    req<{
      session_id: string
      state: string
      config: SessionConfig
      participant: ParticipantForm | null
      page: PagePayload
      remaining_seconds: number
      trigger_event: TriggerEvent | null
    }>('/api/session/begin', {
      method: 'POST',
      body: JSON.stringify({ session_id: session_id ?? null }),
    }),
  markPresented: (page_number: number, index: number, session_id?: string | null) =>
    req<{ session_id?: string; trigger_event: TriggerEvent | null; state: string }>(
      '/api/session/presented',
      {
        method: 'POST',
        body: JSON.stringify({ page_number, index, session_id: session_id ?? null }),
      },
    ),
  respond: (decision: Decision, rt_seconds: number, wall_time?: string, session_id?: string | null) =>
    req<{
      session_id?: string
      finished: boolean
      state: string
      page_changed?: boolean
      page?: PagePayload | null
      active_index?: number
      active_row?: number
      active_column?: number
      page_number?: number
      remaining_seconds: number
      order?: number
      summary?: SummaryPayload
      trigger_event?: TriggerEvent | null
    }>('/api/session/respond', {
      method: 'POST',
      body: JSON.stringify({ decision, rt_seconds, wall_time, session_id: session_id ?? null }),
    }),
  abortSession: (session_id?: string | null) =>
    req<SummaryPayload>('/api/session/abort', {
      method: 'POST',
      body: JSON.stringify({ session_id: session_id ?? null }),
    }),
  completeSession: (session_id?: string | null) =>
    req<SummaryPayload>('/api/session/complete', {
      method: 'POST',
      body: JSON.stringify({ session_id: session_id ?? null }),
    }),
  resetSession: (session_id?: string | null) =>
    req<MonitorSnapshot>('/api/session/reset', {
      method: 'POST',
      body: JSON.stringify({ session_id: session_id ?? null }),
    }),
  removeMonitorSession: (session_id: string) =>
    req<MonitorSnapshot>(`/api/monitor/sessions/${encodeURIComponent(session_id)}`, {
      method: 'DELETE',
    }),
  clearFinishedMonitorSessions: () =>
    req<MonitorSnapshot>('/api/monitor/sessions/clear', {
      method: 'POST',
    }),
  listFiles: () => req<{ files: { name: string; size: number; mtime: string }[] }>('/api/files'),
}

export class MonitorClient {
  private ws: WebSocket | null = null
  private closedManually = false
  private timer: number | null = null
  private onSnap: (snap: MonitorSnapshot) => void
  private onConn: (ok: boolean) => void

  constructor(onSnap: (snap: MonitorSnapshot) => void, onConn: (ok: boolean) => void) {
    this.onSnap = onSnap
    this.onConn = onConn
  }

  connect(): void {
    this.closedManually = false
    this.open()
  }

  private open(): void {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/monitor`)
    this.ws = ws
    ws.onopen = () => this.onConn(true)
    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(String(evt.data)) as MonitorSnapshot
        if (msg.type === 'monitor') {
          this.onSnap(msg)
        }
      } catch {
        // ignore malformed json
      }
    }
    ws.onclose = () => {
      this.onConn(false)
      this.ws = null
      if (!this.closedManually) {
        this.timer = window.setTimeout(() => this.open(), 1500)
      }
    }
    ws.onerror = () => ws.close()
  }

  close(): void {
    this.closedManually = true
    if (this.timer !== null) {
      window.clearTimeout(this.timer)
      this.timer = null
    }
    this.ws?.close()
    this.ws = null
  }
}
