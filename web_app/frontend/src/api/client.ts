export interface DeviceCapability {
  device_key: string
  display_name: string
  category: 'simulator' | 'amplifier'
  subtypes: string[]
  available_frequencies: Record<string, number[]>
  supports_scan: boolean
  supports_impedance: boolean
  supports_battery: boolean
  supports_bdf: boolean
  supports_lsl: boolean
  supports_imu: boolean
  supports_shock: boolean
  windows_only_subtypes: string[]
  notes: string
}

export interface DeviceCatalog {
  host_os: string
  host_arch: string
  devices: DeviceCapability[]
}

export type FilterMode = 'off' | 'bandpass' | 'bandstop'

export interface ChannelFilterRule {
  mode: FilterMode
  low_hz: number | null
  high_hz: number | null
  detrend: boolean
  notch_hz: number | null
  order?: number
}

export interface FilterConfig {
  detrend: boolean
  notch_hz: number | null
  mode: FilterMode
  low_hz: number | null
  high_hz: number | null
  order: number
  highpass_hz?: number | null
  lowpass_hz?: number | null
  channel_overrides: Record<string, ChannelFilterRule>
}

export type WaveformSweepMode = 'sweep' | 'scroll'
export type WaveformLineWidth = 'thin' | 'normal' | 'thick'

export interface UserSettings {
  theme: 'dark' | 'light'
  locale?: 'zh' | 'en'
  waveform: {
    window_sec: number
    scale_uv: number
    page_size: number
    sweep_mode: WaveformSweepMode
    line_width: WaveformLineWidth
    filter: FilterConfig
  }
  device: {
    device_key: string
    subtype: string
    fs: number
    manual_target: string
  }
  montage: {
    system: '10-20' | '10-10' | '10-5'
    show_guides: boolean
    show_lobes: boolean
    offline_max_channels: number
  }
  impedance: {
    view_mode: 'scalp' | 'grid'
  }
  trigger: {
    kind: 'wired' | 'wireless' | 'light_stimulator'
    port: string
  }
}

export type DeepPartial<T> = {
  [K in keyof T]?: T[K] extends Record<string, unknown> ? DeepPartial<T[K]> : T[K]
}

export interface ChannelSlot {
  hw_index: number
  label: string
  enabled: boolean
}

export type ImpedanceChannelStatus = 'ok' | 'open' | 'pending'

export interface ImpedanceTelemetry {
  values: (number | null)[]
  prevValues: (number | null)[]
  statuses: ImpedanceChannelStatus[]
  hasFrame: boolean
  isFresh: boolean
  pollSeq: number
  frameSeq: number
  pollIntervalMs: number
  expectedRefreshMs: number
  staleThresholdMs: number
  startedMs: number | null
  lastFrameMs: number | null
  lastMessageMs: number | null
  stoppedAtMs: number | null
  detectedCount: number
  openCount: number
  pendingCount: number
  totalCount: number
}

export interface MontagePreset {
  id: string
  name: string
  description: string
  max_channels: number
  montage_system: '10-20' | '10-10' | '10-5'
  builtin: boolean
  updated_at: string
  channels: ChannelSlot[]
}

export interface LastUsedLayout {
  preset_id: string | null
  preset_name: string | null
  max_channels: number
  montage_system: '10-20' | '10-10' | '10-5'
  channels: ChannelSlot[]
  updated_at: string
}

export interface MontageListResponse {
  presets: MontagePreset[]
  last_used: Record<string, string>
  last_layouts?: Record<string, LastUsedLayout>
  montages_dir: string
}

export interface SessionStatus {
  state: 'DISCONNECTED' | 'IDLE' | 'SIGNAL' | 'IMPEDANCE'
  device_key: string | null
  subtype: string | null
  target: string | null
  name: string | null
  fs: number
  display_fs: number
  actual_fs: number
  max_channels: number
  channels: string[]
  channel_layout: ChannelSlot[]
  default_channel_layout: ChannelSlot[]
  active_preset_id: string | null
  capabilities: DeviceCapability | null
  filter: FilterConfig
  bdf: {
    active: boolean
    path: string | null
    elapsed_sec: number
  }
  lsl_active: boolean
  battery: number | null
  packet_drop: number
  last_error: string | null
  extra: Record<string, unknown>
  recordings_dir: string
}

export interface ScanItem {
  id: string
  label: string
}

export interface TriggerStatus {
  connected: boolean
  kind: string | null
  port: string | null
}

export interface HealthInfo {
  status: string
  host: string
  port: number | null
  lan_urls: string[]
  static_ready: boolean
  data_dir?: string
}

export interface BinaryWaveFrame {
  chCount: number
  sampleCount: number
  displayFs: number
  timestampMs: number
  data: Float32Array
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  const text = await resp.text()
  let parsed: unknown = null
  try {
    parsed = text ? JSON.parse(text) : {}
  } catch {
    parsed = { detail: text }
  }
  if (!resp.ok) {
    const detail =
      typeof parsed === 'object' && parsed !== null && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `HTTP ${resp.status}`
    throw new Error(detail)
  }
  return parsed as T
}

export const api = {
  health: () => request<HealthInfo>('/api/health'),
  catalog: () => request<DeviceCatalog>('/api/devices/catalog'),
  scan: (device_key: string, subtype?: string) =>
    request<{ devices: ScanItem[] }>('/api/devices/scan', {
      method: 'POST',
      body: JSON.stringify({ device_key, subtype: subtype ?? null }),
    }),
  status: () => request<SessionStatus>('/api/session/status'),
  connect: (device_key: string, target: string | null, fs: number, subtype?: string) =>
    request<SessionStatus>('/api/session/connect', {
      method: 'POST',
      body: JSON.stringify({ device_key, target, fs, subtype: subtype ?? null }),
    }),
  disconnect: () =>
    request<SessionStatus>('/api/session/disconnect', { method: 'POST' }),
  startAcquisition: () =>
    request<SessionStatus>('/api/session/acquisition/start', { method: 'POST' }),
  stopAcquisition: () =>
    request<SessionStatus>('/api/session/acquisition/stop', { method: 'POST' }),
  startImpedance: () =>
    request<SessionStatus>('/api/session/impedance/start', { method: 'POST' }),
  stopImpedance: () =>
    request<SessionStatus>('/api/session/impedance/stop', { method: 'POST' }),
  updateFilter: (filter: FilterConfig) =>
    request<SessionStatus>('/api/session/filter', {
      method: 'POST',
      body: JSON.stringify(filter),
    }),
  getSettings: () =>
    request<{ settings: UserSettings; settings_file: string }>('/api/settings'),
  updateSettings: (patch: DeepPartial<UserSettings>) =>
    request<{ settings: UserSettings }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  resetSettings: () =>
    request<{ settings: UserSettings }>('/api/settings/reset', {
      method: 'POST',
    }),
  listMontages: () => request<MontageListResponse>('/api/montages'),
  saveMontage: (payload: {
    id?: string | null
    name: string
    description: string
    max_channels: number
    montage_system: '10-20' | '10-10' | '10-5'
    channels: ChannelSlot[]
  }) =>
    request<{ preset: MontagePreset }>('/api/montages', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteMontage: (presetId: string) =>
    request<{ ok: boolean }>(`/api/montages/${encodeURIComponent(presetId)}`, {
      method: 'DELETE',
    }),
  applyChannels: (channels: ChannelSlot[], presetId?: string | null) =>
    request<SessionStatus>('/api/session/channels', {
      method: 'POST',
      body: JSON.stringify({ channels, preset_id: presetId ?? null }),
    }),
  startBdf: (filename?: string) =>
    request<SessionStatus>('/api/session/bdf/start', {
      method: 'POST',
      body: JSON.stringify({ filename: filename || null }),
    }),
  stopBdf: () =>
    request<SessionStatus>('/api/session/bdf/stop', { method: 'POST' }),
  sendBdfMarker: (label: string) =>
    request<{ ok: boolean }>('/api/session/bdf/marker', {
      method: 'POST',
      body: JSON.stringify({ label }),
    }),
  setLsl: (enabled: boolean) =>
    request<SessionStatus>('/api/session/lsl', {
      method: 'POST',
      body: JSON.stringify({ enabled }),
    }),
  extraAction: (action: string, params: Record<string, unknown> = {}) =>
    request<{ ok: boolean; message?: string }>('/api/session/action', {
      method: 'POST',
      body: JSON.stringify({ action, params }),
    }),
  triggerPorts: () => request<{ ports: ScanItem[] }>('/api/trigger/ports'),
  triggerStatus: () => request<TriggerStatus>('/api/trigger/status'),
  triggerConnect: (kind: string, port?: string) =>
    request<TriggerStatus>('/api/trigger/connect', {
      method: 'POST',
      body: JSON.stringify({ kind, port: port || null }),
    }),
  triggerDisconnect: () =>
    request<TriggerStatus>('/api/trigger/disconnect', { method: 'POST' }),
  triggerMarker: (code: number) =>
    request<{ ok: boolean; code: number }>('/api/trigger/marker', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  triggerLight: (mode: 'vep' | 'erp', freqs: number[], erp_freq: number) =>
    request<{ ok: boolean }>('/api/trigger/light', {
      method: 'POST',
      body: JSON.stringify({ mode, freqs, erp_freq }),
    }),
  shutdown: () =>
    request<{ ok: boolean; message: string }>('/api/system/shutdown', {
      method: 'POST',
    }),
}

export function decodeBinaryFrame(buf: ArrayBuffer): BinaryWaveFrame | null {
  if (buf.byteLength < 24) return null
  const view = new DataView(buf)
  if (view.getUint8(0) !== 0x45 || view.getUint8(1) !== 0x58) {
    return null
  }
  const chCount = view.getUint32(4, true)
  const sampleCount = view.getUint32(8, true)
  const displayFs = view.getFloat32(12, true)
  const timestampMs = view.getFloat64(16, true)
  const expectedBytes = 24 + chCount * sampleCount * 4
  if (buf.byteLength < expectedBytes) {
    return null
  }
  const data = new Float32Array(buf, 24, chCount * sampleCount)
  return { chCount, sampleCount, displayFs, timestampMs, data }
}

export interface StreamCallbacks {
  onWave: (frame: BinaryWaveFrame) => void
  onJson: (msg: Record<string, unknown>) => void
  onStateChange: (connected: boolean) => void
}

export class StreamClient {
  private ws: WebSocket | null = null
  private closedManually = false
  private reconnectTimer: number | null = null
  private callbacks: StreamCallbacks

  constructor(callbacks: StreamCallbacks) {
    this.callbacks = callbacks
  }

  connect(): void {
    this.closedManually = false
    this.openSocket()
  }

  private openSocket(): void {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${proto}//${window.location.host}/ws/stream`
    const ws = new WebSocket(wsUrl)
    ws.binaryType = 'arraybuffer'
    this.ws = ws

    ws.onopen = () => {
      this.callbacks.onStateChange(true)
    }

    ws.onmessage = (evt) => {
      if (evt.data instanceof ArrayBuffer) {
        const decoded = decodeBinaryFrame(evt.data)
        if (decoded) {
          this.callbacks.onWave(decoded)
        }
      } else if (typeof evt.data === 'string') {
        try {
          const parsed = JSON.parse(evt.data) as Record<string, unknown>
          this.callbacks.onJson(parsed)
        } catch {
          // ignore malformed JSON
        }
      }
    }

    ws.onclose = () => {
      this.callbacks.onStateChange(false)
      this.ws = null
      if (!this.closedManually) {
        this.reconnectTimer = window.setTimeout(() => this.openSocket(), 1500)
      }
    }

    ws.onerror = () => {
      ws.close()
    }
  }

  close(): void {
    this.closedManually = true
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.ws) {
      this.ws.close()
      this.ws = null
    }
  }
}
