import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { L, getLocale, setGlobalLocale, type Locale } from '../i18n'
import {
  api,
  StreamClient,
  type BinaryWaveFrame,
  type ChannelFilterRule,
  type ChannelSlot,
  type DeepPartial,
  type DeviceCatalog,
  type FilterConfig,
  type FilterMode,
  type HealthInfo,
  type ImpedanceChannelStatus,
  type ImpedanceTelemetry,
  type LastUsedLayout,
  type MontagePreset,
  type ScanItem,
  type SessionStatus,
  type TriggerStatus,
  type UserSettings,
} from '../api/client'

const DEFAULT_FILTER: FilterConfig = {
  detrend: true,
  notch_hz: 50,
  mode: 'bandpass',
  low_hz: 1,
  high_hz: 46,
  order: 4,
  highpass_hz: 1,
  lowpass_hz: 46,
  channel_overrides: {},
}

const DEFAULT_UI_SETTINGS: UserSettings = {
  theme: 'dark',
  locale: 'zh',
  waveform: {
    window_sec: 5,
    scale_uv: 100,
    page_size: 16,
    sweep_mode: 'sweep',
    line_width: 'normal',
    filter: { ...DEFAULT_FILTER, channel_overrides: {} },
  },
  device: {
    device_key: 'mock',
    subtype: 'Mock-16',
    fs: 500,
    manual_target: '',
  },
  montage: {
    system: '10-10',
    show_guides: true,
    show_lobes: false,
    offline_max_channels: 8,
  },
  impedance: {
    view_mode: 'scalp',
  },
  trigger: {
    kind: 'wired',
    port: '',
  },
}

function normalizeFilterConfig(raw: Record<string, any> | undefined): FilterConfig {
  if (!raw || typeof raw !== 'object') {
    return { ...DEFAULT_FILTER, channel_overrides: {} }
  }
  const low =
    raw.low_hz !== undefined
      ? raw.low_hz
      : raw.highpass_hz !== undefined
        ? raw.highpass_hz
        : DEFAULT_FILTER.low_hz
  const high =
    raw.high_hz !== undefined
      ? raw.high_hz
      : raw.lowpass_hz !== undefined
        ? raw.lowpass_hz
        : DEFAULT_FILTER.high_hz
  const mode: FilterMode =
    raw.mode === 'off' || raw.mode === 'bandpass' || raw.mode === 'bandstop'
      ? raw.mode
      : low !== null || high !== null
        ? 'bandpass'
        : 'off'
  const rawOverrides =
    raw.channel_overrides && typeof raw.channel_overrides === 'object'
      ? (raw.channel_overrides as Record<string, ChannelFilterRule>)
      : {}
  return {
    detrend: raw.detrend !== undefined ? Boolean(raw.detrend) : DEFAULT_FILTER.detrend,
    notch_hz: raw.notch_hz !== undefined ? raw.notch_hz : DEFAULT_FILTER.notch_hz,
    mode,
    low_hz: low,
    high_hz: high,
    order: typeof raw.order === 'number' ? raw.order : 4,
    highpass_hz: mode === 'bandpass' ? low : null,
    lowpass_hz: mode === 'bandpass' ? high : null,
    channel_overrides: { ...rawOverrides },
  }
}

function deepMergeObjects<T extends Record<string, any>>(base: T, patch: Record<string, any>): T {
  const out: Record<string, any> = { ...base }
  for (const key of Object.keys(patch)) {
    const val = patch[key]
    if (key === 'channel_overrides' && val !== undefined && val !== null) {
      out[key] = { ...val }
    } else if (
      val !== undefined &&
      val !== null &&
      typeof val === 'object' &&
      !Array.isArray(val) &&
      typeof out[key] === 'object' &&
      out[key] !== null &&
      !Array.isArray(out[key])
    ) {
      out[key] = deepMergeObjects(out[key], val)
    } else if (val !== undefined) {
      out[key] = val
    }
  }
  return out as T
}

function loadCachedSettings(): UserSettings {
  try {
    const raw = localStorage.getItem('econexg-settings')
    if (raw) {
      const parsed = JSON.parse(raw) as Record<string, unknown>
      if (parsed && typeof parsed === 'object') {
        const merged = deepMergeObjects(DEFAULT_UI_SETTINGS, parsed)
        merged.waveform.filter = normalizeFilterConfig(
          (parsed.waveform as Record<string, any> | undefined)?.filter,
        )
        return merged
      }
    }
  } catch {
    // ignore malformed storage
  }
  const legacyTheme = localStorage.getItem('econexg-theme')
  const savedLocale = localStorage.getItem('econexg-locale')
  return {
    ...DEFAULT_UI_SETTINGS,
    theme: legacyTheme === 'light' ? 'light' : 'dark',
    locale: savedLocale === 'en' ? 'en' : 'zh',
  }
}

export interface LogEntry {
  id: number
  time: string
  level: 'info' | 'warn' | 'error'
  text: string
}

type WaveListener = (frame: BinaryWaveFrame) => void
type TriggerListener = (code: number, sampleOffset: number, timestampMs: number) => void

export const useSessionStore = defineStore('session', () => {
  const health = ref<HealthInfo | null>(null)
  const catalog = ref<DeviceCatalog>({ host_os: '', host_arch: '', devices: [] })
  const status = ref<SessionStatus>({
    state: 'DISCONNECTED',
    device_key: null,
    subtype: null,
    target: null,
    name: null,
    fs: 0,
    display_fs: 0,
    actual_fs: 0,
    max_channels: 0,
    channels: [],
    channel_layout: [],
    default_channel_layout: [],
    active_preset_id: null,
    capabilities: null,
    filter: { ...DEFAULT_FILTER, channel_overrides: {} },
    bdf: { active: false, path: null, elapsed_sec: 0 },
    lsl_active: false,
    battery: null,
    packet_drop: 0,
    last_error: null,
    extra: {},
    recordings_dir: '',
  })

  const triggerStatus = ref<TriggerStatus>({ connected: false, kind: null, port: null })
  const triggerPorts = ref<ScanItem[]>([])
  const scanResults = ref<ScanItem[]>([])
  const impedanceValues = ref<(number | null)[]>([])

  function createEmptyImpedance(): ImpedanceTelemetry {
    return {
      values: [],
      prevValues: [],
      statuses: [],
      hasFrame: false,
      isFresh: false,
      pollSeq: 0,
      frameSeq: 0,
      pollIntervalMs: 500,
      expectedRefreshMs: 2000,
      staleThresholdMs: 6000,
      startedMs: null,
      lastFrameMs: null,
      lastMessageMs: null,
      stoppedAtMs: null,
      detectedCount: 0,
      openCount: 0,
      pendingCount: 0,
      totalCount: 0,
    }
  }

  const impedance = ref<ImpedanceTelemetry>(createEmptyImpedance())

  function resetImpedance(starting = false): void {
    impedanceValues.value = []
    const base = createEmptyImpedance()
    if (starting) {
      base.startedMs = Date.now()
      base.totalCount = status.value.channels.length
      base.pendingCount = status.value.channels.length
    }
    impedance.value = base
  }

  function applyImpedanceMessage(msg: Record<string, unknown>): void {
    const rawValues = Array.isArray(msg.values) ? (msg.values as (number | null)[]) : []
    const rawStatuses: ImpedanceChannelStatus[] = Array.isArray(msg.statuses)
      ? (msg.statuses as ImpedanceChannelStatus[])
      : rawValues.map((v) => (v !== null && Number.isFinite(v) ? 'ok' : 'open'))
    const now = Date.now()
    const prev = impedance.value
    const hasFrame = msg.has_frame !== undefined ? Boolean(msg.has_frame) : rawValues.length > 0
    const frameSeq =
      typeof msg.frame_seq === 'number'
        ? msg.frame_seq
        : hasFrame
          ? prev.frameSeq + 1
          : prev.frameSeq
    const pollSeq =
      typeof msg.poll_seq === 'number' ? msg.poll_seq : prev.pollSeq + 1
    const isFresh =
      msg.is_fresh !== undefined
        ? Boolean(msg.is_fresh)
        : hasFrame && frameSeq > prev.frameSeq
    const staleMs =
      typeof msg.stale_ms === 'number' && Number.isFinite(msg.stale_ms)
        ? Math.max(0, msg.stale_ms)
        : 0
    const expectedRefreshMs =
      typeof msg.expected_refresh_ms === 'number' && msg.expected_refresh_ms > 0
        ? msg.expected_refresh_ms
        : prev.expectedRefreshMs
    const staleThresholdMs =
      typeof msg.stale_threshold_ms === 'number' && msg.stale_threshold_ms > 0
        ? msg.stale_threshold_ms
        : Math.max(6000, expectedRefreshMs * 3)
    const pollIntervalMs =
      typeof msg.poll_interval_ms === 'number' && msg.poll_interval_ms > 0
        ? msg.poll_interval_ms
        : prev.pollIntervalMs

    const isNewHardwareFrame = hasFrame && (isFresh || frameSeq > prev.frameSeq)
    const nextPrevValues = isNewHardwareFrame
      ? prev.hasFrame
        ? [...prev.values]
        : []
      : prev.prevValues

    const nextLastFrameMs = hasFrame
      ? isNewHardwareFrame || prev.lastFrameMs === null
        ? now - staleMs
        : prev.lastFrameMs
      : null

    const nextStartedMs = hasFrame
      ? prev.startedMs ?? nextLastFrameMs
      : prev.startedMs ?? now - staleMs

    const detectedCount =
      typeof msg.detected_count === 'number'
        ? msg.detected_count
        : rawStatuses.filter((s) => s === 'ok').length
    const openCount =
      typeof msg.open_count === 'number'
        ? msg.open_count
        : rawStatuses.filter((s) => s === 'open').length
    const pendingCount =
      typeof msg.pending_count === 'number'
        ? msg.pending_count
        : rawStatuses.filter((s) => s === 'pending').length
    const totalCount =
      typeof msg.total_count === 'number' ? msg.total_count : rawValues.length

    const msgActive =
      msg.active !== undefined ? Boolean(msg.active) : status.value.state === 'IMPEDANCE'

    impedanceValues.value = rawValues
    impedance.value = {
      values: rawValues,
      prevValues: nextPrevValues,
      statuses: rawStatuses,
      hasFrame,
      isFresh: isNewHardwareFrame,
      pollSeq,
      frameSeq,
      pollIntervalMs,
      expectedRefreshMs,
      staleThresholdMs,
      startedMs: nextStartedMs,
      lastFrameMs: nextLastFrameMs,
      lastMessageMs: now,
      stoppedAtMs: msgActive ? null : prev.stoppedAtMs ?? (hasFrame ? nextLastFrameMs ?? now : null),
      detectedCount,
      openCount,
      pendingCount,
      totalCount,
    }
  }
  const montages = ref<MontagePreset[]>([])
  const lastUsedMontages = ref<Record<string, string>>({})
  const lastUsedLayouts = ref<Record<string, LastUsedLayout>>({})
  const montagesDir = ref('')
  const wsConnected = ref(false)
  const busy = ref(false)
  const scanning = ref(false)
  const serverExited = ref(false)
  const logs = ref<LogEntry[]>([])

  const settings = ref<UserSettings>(loadCachedSettings())
  const settingsLoaded = ref(false)
  const theme = computed(() => settings.value.theme)
  const locale = computed<Locale>(() => (settings.value.locale === 'en' ? 'en' : 'zh'))
  document.documentElement.dataset.theme = settings.value.theme
  setGlobalLocale(locale.value)

  let pendingSettingsPatch: DeepPartial<UserSettings> | null = null
  let flushTimer: number | null = null

  function mirrorSettingsToStorage(next: UserSettings): void {
    try {
      localStorage.setItem('econexg-settings', JSON.stringify(next))
      localStorage.setItem('econexg-theme', next.theme)
      if (next.locale === 'en' || next.locale === 'zh') {
        localStorage.setItem('econexg-locale', next.locale)
      }
    } catch {
      // ignore storage quota errors
    }
  }

  function patchSettings(patch: DeepPartial<UserSettings>): void {
    const merged = deepMergeObjects(settings.value, patch as Record<string, any>)
    settings.value = merged
    document.documentElement.dataset.theme = merged.theme
    if (merged.locale === 'en' || merged.locale === 'zh') {
      setGlobalLocale(merged.locale)
    }
    mirrorSettingsToStorage(merged)

    pendingSettingsPatch = pendingSettingsPatch
      ? deepMergeObjects(pendingSettingsPatch as Record<string, any>, patch as Record<string, any>)
      : (patch as DeepPartial<UserSettings>)

    if (flushTimer !== null) {
      window.clearTimeout(flushTimer)
    }
    flushTimer = window.setTimeout(async () => {
      const toSend = pendingSettingsPatch
      pendingSettingsPatch = null
      flushTimer = null
      if (!toSend) return
      try {
        await api.updateSettings(toSend)
      } catch {
        // Ignore transient offline save errors; localStorage retains copy
      }
    }, 250)
  }

  function setTheme(mode: 'dark' | 'light'): void {
    patchSettings({ theme: mode })
  }

  function toggleTheme(): void {
    setTheme(theme.value === 'dark' ? 'light' : 'dark')
  }

  function setLocale(next: Locale): void {
    setGlobalLocale(next)
    patchSettings({ locale: next })
  }

  function toggleLocale(): void {
    setLocale(getLocale() === 'en' ? 'zh' : 'en')
  }

  let nextLogId = 1
  const waveListeners = new Set<WaveListener>()
  const triggerListeners = new Set<TriggerListener>()
  let streamClient: StreamClient | null = null

  function addLog(text: string, level: 'info' | 'warn' | 'error' = 'info'): void {
    const now = new Date()
    const time = now.toTimeString().slice(0, 8)
    logs.value.unshift({ id: nextLogId++, time, level, text })
    if (logs.value.length > 40) {
      logs.value.length = 40
    }
  }

  function onWave(fn: WaveListener): () => void {
    waveListeners.add(fn)
    return () => waveListeners.delete(fn)
  }

  function onTrigger(fn: TriggerListener): () => void {
    triggerListeners.add(fn)
    return () => triggerListeners.delete(fn)
  }

  const isConnected = computed(() => status.value.state !== 'DISCONNECTED')
  const isSignal = computed(() => status.value.state === 'SIGNAL')
  const isImpedance = computed(() => status.value.state === 'IMPEDANCE')

  async function refreshMontages(): Promise<void> {
    try {
      const res = await api.listMontages()
      montages.value = res.presets
      lastUsedMontages.value = res.last_used
      lastUsedLayouts.value = res.last_layouts ?? {}
      montagesDir.value = res.montages_dir
    } catch (err) {
      addLog(
        L(
          `加载电极方案列表失败: ${(err as Error).message}`,
          `Failed to load montage presets: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function saveMontagePreset(payload: {
    id?: string | null
    name: string
    description: string
    max_channels: number
    montage_system: '10-20' | '10-10' | '10-5'
    channels: ChannelSlot[]
  }): Promise<MontagePreset> {
    const res = await api.saveMontage(payload)
    await refreshMontages()
    addLog(L(`已保存电极方案「${res.preset.name}」`, `Saved montage preset "${res.preset.name}"`))
    return res.preset
  }

  async function deleteMontagePreset(presetId: string): Promise<void> {
    await api.deleteMontage(presetId)
    await refreshMontages()
    addLog(L('已删除电极方案', 'Deleted montage preset'))
  }

  async function applyChannelLayout(
    channels: ChannelSlot[],
    presetId?: string | null,
  ): Promise<void> {
    busy.value = true
    try {
      status.value = await api.applyChannels(channels, presetId)
      resetImpedance(false)
      await refreshMontages()
      addLog(
        L(
          `已应用电极布置 (${status.value.channels.length} 个启用通道)`,
          `Applied electrode layout (${status.value.channels.length} enabled ch)`,
        ),
      )
    } catch (err) {
      addLog(
        L(
          `应用电极布置失败: ${(err as Error).message}`,
          `Failed to apply electrode layout: ${(err as Error).message}`,
        ),
        'error',
      )
      throw err
    } finally {
      busy.value = false
    }
  }

  async function init(): Promise<void> {
    try {
      const [h, cat, st, trg, mnt, cfg] = await Promise.all([
        api.health(),
        api.catalog(),
        api.status(),
        api.triggerStatus(),
        api.listMontages(),
        api.getSettings(),
      ])
      health.value = h
      catalog.value = cat
      status.value = st
      triggerStatus.value = trg
      montages.value = mnt.presets
      lastUsedMontages.value = mnt.last_used
      lastUsedLayouts.value = mnt.last_layouts ?? {}
      montagesDir.value = mnt.montages_dir
      settings.value = deepMergeObjects(DEFAULT_UI_SETTINGS, cfg.settings)
      document.documentElement.dataset.theme = settings.value.theme
      setGlobalLocale(settings.value.locale === 'en' ? 'en' : 'zh')
      mirrorSettingsToStorage(settings.value)
      settingsLoaded.value = true
    } catch (err) {
      addLog(
        L(
          `初始化连接后端失败: ${(err as Error).message}`,
          `Failed to initialize backend connection: ${(err as Error).message}`,
        ),
        'error',
      )
      settingsLoaded.value = true
    }

    if (!streamClient) {
      streamClient = new StreamClient({
        onWave: (frame) => {
          for (const listener of waveListeners) {
            listener(frame)
          }
        },
        onJson: (msg) => {
          const type = msg.type
          if (type === 'status' && msg.status) {
            const prevState = status.value.state
            const nextStatus = msg.status as SessionStatus
            status.value = nextStatus
            if (nextStatus.state === 'DISCONNECTED') {
              resetImpedance(false)
            } else if (prevState === 'IMPEDANCE' && nextStatus.state !== 'IMPEDANCE') {
              if (impedance.value.hasFrame && impedance.value.stoppedAtMs === null) {
                impedance.value = { ...impedance.value, stoppedAtMs: Date.now() }
              }
            } else if (nextStatus.state === 'IMPEDANCE') {
              if (impedance.value.stoppedAtMs !== null) {
                impedance.value = { ...impedance.value, stoppedAtMs: null }
              }
            }
          } else if (type === 'impedance' && Array.isArray(msg.values)) {
            applyImpedanceMessage(msg)
          } else if (type === 'trigger') {
            const code = Number(msg.code ?? 0)
            const offset = Number(msg.sample_offset ?? 0)
            const ts = Number(msg.timestamp_ms ?? Date.now())
            for (const listener of triggerListeners) {
              listener(code, offset, ts)
            }
          } else if (type === 'error' && msg.message) {
            addLog(String(msg.message), 'error')
          }
        },
        onStateChange: (connected) => {
          wsConnected.value = connected
        },
      })
      streamClient.connect()
    }
  }

  async function scanDevices(deviceKey: string, subtype?: string): Promise<void> {
    scanning.value = true
    try {
      const res = await api.scan(deviceKey, subtype)
      scanResults.value = res.devices
      addLog(
        L(
          `扫描完成：发现 ${res.devices.length} 个设备`,
          `Scan complete: found ${res.devices.length} device(s)`,
        ),
        res.devices.length ? 'info' : 'warn',
      )
    } catch (err) {
      addLog(
        L(`扫描失败: ${(err as Error).message}`, `Scan failed: ${(err as Error).message}`),
        'error',
      )
      scanResults.value = []
    } finally {
      scanning.value = false
    }
  }

  async function connectDevice(
    deviceKey: string,
    target: string | null,
    fs: number,
    subtype?: string,
  ): Promise<void> {
    busy.value = true
    try {
      status.value = await api.connect(deviceKey, target, fs, subtype)
      resetImpedance(false)
      const restored = Boolean(status.value.extra?.restored_layout)
      const restoredName = String(status.value.extra?.restored_layout_name ?? '')
      if (restored) {
        addLog(
          L(
            `已连接 ${status.value.name ?? deviceKey} (${status.value.fs} Hz)，已自动恢复上次电极布置「${restoredName || '上次布置'}」(${status.value.channels.length} ch)`,
            `Connected ${status.value.name ?? deviceKey} (${status.value.fs} Hz); restored last layout "${restoredName || 'Previous Layout'}" (${status.value.channels.length} ch)`,
          ),
        )
      } else {
        addLog(
          L(
            `已连接 ${status.value.name ?? deviceKey} (${status.value.fs} Hz, ${status.value.channels.length} ch)`,
            `Connected ${status.value.name ?? deviceKey} (${status.value.fs} Hz, ${status.value.channels.length} ch)`,
          ),
        )
      }
    } catch (err) {
      addLog(
        L(`连接失败: ${(err as Error).message}`, `Connection failed: ${(err as Error).message}`),
        'error',
      )
      throw err
    } finally {
      busy.value = false
    }
  }

  async function disconnectDevice(): Promise<void> {
    busy.value = true
    try {
      status.value = await api.disconnect()
      resetImpedance(false)
      addLog(L('设备已断开', 'Device disconnected'))
    } catch (err) {
      addLog(
        L(`断开失败: ${(err as Error).message}`, `Disconnect failed: ${(err as Error).message}`),
        'error',
      )
    } finally {
      busy.value = false
    }
  }

  async function startAcquisition(): Promise<void> {
    busy.value = true
    try {
      status.value = await api.startAcquisition()
      addLog(L('开始信号采集', 'Signal acquisition started'))
    } catch (err) {
      addLog(
        L(
          `启动采集失败: ${(err as Error).message}`,
          `Failed to start acquisition: ${(err as Error).message}`,
        ),
        'error',
      )
    } finally {
      busy.value = false
    }
  }

  async function stopAcquisition(): Promise<void> {
    busy.value = true
    try {
      status.value = await api.stopAcquisition()
      addLog(L('已停止采集', 'Signal acquisition stopped'))
    } catch (err) {
      addLog(
        L(
          `停止采集失败: ${(err as Error).message}`,
          `Failed to stop acquisition: ${(err as Error).message}`,
        ),
        'error',
      )
    } finally {
      busy.value = false
    }
  }

  async function startImpedance(): Promise<void> {
    busy.value = true
    try {
      resetImpedance(true)
      status.value = await api.startImpedance()
      addLog(L('开始阻抗检测', 'Impedance check started'))
    } catch (err) {
      resetImpedance(false)
      addLog(
        L(
          `启动阻抗检测失败: ${(err as Error).message}`,
          `Failed to start impedance check: ${(err as Error).message}`,
        ),
        'error',
      )
    } finally {
      busy.value = false
    }
  }

  async function stopImpedance(): Promise<void> {
    busy.value = true
    try {
      status.value = await api.stopImpedance()
      if (impedance.value.hasFrame) {
        impedance.value = { ...impedance.value, stoppedAtMs: Date.now() }
      } else {
        resetImpedance(false)
      }
      addLog(L('已停止阻抗检测', 'Impedance check stopped'))
    } catch (err) {
      addLog(
        L(
          `停止阻抗检测失败: ${(err as Error).message}`,
          `Failed to stop impedance check: ${(err as Error).message}`,
        ),
        'error',
      )
    } finally {
      busy.value = false
    }
  }

  async function updateFilter(filter: FilterConfig): Promise<boolean> {
    try {
      status.value = await api.updateFilter(filter)
      const f = status.value.filter
      const modeText =
        f.mode === 'bandpass'
          ? L(
              `带通 ${f.low_hz ?? '-'}–${f.high_hz ?? '-'} Hz`,
              `Bandpass ${f.low_hz ?? '-'}–${f.high_hz ?? '-'} Hz`,
            )
          : f.mode === 'bandstop'
            ? L(
                `带阻 ${f.low_hz ?? '-'}–${f.high_hz ?? '-'} Hz`,
                `Bandstop ${f.low_hz ?? '-'}–${f.high_hz ?? '-'} Hz`,
              )
            : L('直通 Raw', 'Raw Bypass')
      const extras: string[] = []
      if (f.notch_hz) extras.push(L(`${f.notch_hz}Hz陷波`, `${f.notch_hz}Hz Notch`))
      if (f.detrend) extras.push(L('去直流', 'Detrend'))
      const ovCount = Object.keys(f.channel_overrides || {}).length
      if (ovCount > 0) extras.push(L(`${ovCount}通道独立滤波`, `${ovCount} ch custom`))
      addLog(
        L(
          `已应用滤波：${modeText}${extras.length ? ` (${extras.join(' · ')})` : ''}`,
          `Applied filter: ${modeText}${extras.length ? ` (${extras.join(' · ')})` : ''}`,
        ),
      )
      return true
    } catch (err) {
      addLog(
        L(
          `更新滤波器失败: ${(err as Error).message}`,
          `Failed to update filter: ${(err as Error).message}`,
        ),
        'error',
      )
      throw err
    }
  }

  async function startBdf(filename?: string): Promise<void> {
    try {
      status.value = await api.startBdf(filename)
      addLog(
        L(
          `开始录制 BDF: ${status.value.bdf.path ?? ''}`,
          `Started BDF recording: ${status.value.bdf.path ?? ''}`,
        ),
      )
    } catch (err) {
      addLog(
        L(
          `开始录制失败: ${(err as Error).message}`,
          `Failed to start BDF recording: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function stopBdf(): Promise<void> {
    try {
      const prevPath = status.value.bdf.path
      status.value = await api.stopBdf()
      addLog(
        L(
          `已保存 BDF 文件${prevPath ? `: ${prevPath}` : ''}`,
          `Saved BDF file${prevPath ? `: ${prevPath}` : ''}`,
        ),
      )
    } catch (err) {
      addLog(
        L(
          `停止录制失败: ${(err as Error).message}`,
          `Failed to stop BDF recording: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function sendBdfMarker(label: string): Promise<void> {
    try {
      await api.sendBdfMarker(label)
      addLog(L(`已写入打标: ${label}`, `Wrote BDF marker: ${label}`))
    } catch (err) {
      addLog(
        L(`打标失败: ${(err as Error).message}`, `Marker failed: ${(err as Error).message}`),
        'error',
      )
    }
  }

  async function toggleLsl(enabled: boolean): Promise<void> {
    try {
      status.value = await api.setLsl(enabled)
      addLog(
        status.value.lsl_active
          ? L('LSL 推流已开启', 'LSL stream enabled')
          : L('LSL 推流已关闭', 'LSL stream disabled'),
      )
    } catch (err) {
      addLog(
        L(
          `LSL 操作失败: ${(err as Error).message}`,
          `LSL operation failed: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function runExtraAction(action: string): Promise<void> {
    try {
      const res = await api.extraAction(action)
      addLog(res.message ?? L(`执行 ${action} 成功`, `Action ${action} succeeded`))
    } catch (err) {
      addLog(
        L(`操作失败: ${(err as Error).message}`, `Action failed: ${(err as Error).message}`),
        'error',
      )
    }
  }

  async function refreshTriggerPorts(): Promise<void> {
    try {
      const res = await api.triggerPorts()
      triggerPorts.value = res.ports
    } catch (err) {
      addLog(
        L(
          `获取串口失败: ${(err as Error).message}`,
          `Failed to list serial ports: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function connectTrigger(kind: string, port?: string): Promise<void> {
    try {
      triggerStatus.value = await api.triggerConnect(kind, port)
      addLog(
        L(
          `Trigger 已连接 (${triggerStatus.value.kind})`,
          `Trigger connected (${triggerStatus.value.kind})`,
        ),
      )
    } catch (err) {
      addLog(
        L(
          `Trigger 连接失败: ${(err as Error).message}`,
          `Trigger connection failed: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function disconnectTrigger(): Promise<void> {
    try {
      triggerStatus.value = await api.triggerDisconnect()
      addLog(L('Trigger 已断开', 'Trigger disconnected'))
    } catch (err) {
      addLog(
        L(
          `Trigger 断开失败: ${(err as Error).message}`,
          `Trigger disconnect failed: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function sendTriggerMarker(code: number): Promise<void> {
    try {
      await api.triggerMarker(code)
      addLog(L(`发送硬件 Trigger: ${code}`, `Sent hardware trigger: ${code}`))
    } catch (err) {
      addLog(
        L(
          `发送 Trigger 失败: ${(err as Error).message}`,
          `Failed to send trigger: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function setLightStimulator(mode: 'vep' | 'erp', freqs: number[], erpFreq: number): Promise<void> {
    try {
      await api.triggerLight(mode, freqs, erpFreq)
      addLog(
        L(
          `光刺激器已设为 ${mode.toUpperCase()} 模式`,
          `Light stimulator set to ${mode.toUpperCase()} mode`,
        ),
      )
    } catch (err) {
      addLog(
        L(
          `设置光刺激器失败: ${(err as Error).message}`,
          `Failed to configure light stimulator: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  async function shutdownServer(): Promise<void> {
    try {
      await api.shutdown()
      streamClient?.close()
      serverExited.value = true
      addLog(
        L(
          '后端服务已安全关闭，可以关闭浏览器标签页',
          'Backend server shut down safely; you may close this browser tab',
        ),
      )
    } catch (err) {
      addLog(
        L(
          `关闭服务失败: ${(err as Error).message}`,
          `Shutdown failed: ${(err as Error).message}`,
        ),
        'error',
      )
    }
  }

  return {
    health,
    catalog,
    status,
    triggerStatus,
    triggerPorts,
    scanResults,
    impedanceValues,
    impedance,
    montages,
    lastUsedMontages,
    lastUsedLayouts,
    montagesDir,
    wsConnected,
    busy,
    scanning,
    serverExited,
    logs,
    settings,
    settingsLoaded,
    theme,
    locale,
    isConnected,
    isSignal,
    isImpedance,
    setTheme,
    toggleTheme,
    setLocale,
    toggleLocale,
    patchSettings,
    addLog,
    onWave,
    onTrigger,
    init,
    refreshMontages,
    saveMontagePreset,
    deleteMontagePreset,
    applyChannelLayout,
    scanDevices,
    connectDevice,
    disconnectDevice,
    startAcquisition,
    stopAcquisition,
    startImpedance,
    stopImpedance,
    updateFilter,
    startBdf,
    stopBdf,
    sendBdfMarker,
    toggleLsl,
    runExtraAction,
    refreshTriggerPorts,
    connectTrigger,
    disconnectTrigger,
    sendTriggerMarker,
    setLightStimulator,
    shutdownServer,
  }
})
