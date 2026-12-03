<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import type { BinaryWaveFrame, ChannelFilterRule, FilterConfig, FilterMode } from '../api/client'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()

const canvasRef = ref<HTMLCanvasElement | null>(null)
const containerRef = ref<HTMLDivElement | null>(null)

const windowSec = ref(store.settings.waveform.window_sec)
const scaleUv = ref<number>(store.settings.waveform.scale_uv) // 0 means auto-scale per channel
const pageSize = ref(store.settings.waveform.page_size)
const pageIndex = ref(0)
const paused = ref(false)
const renderFps = ref(0)
const showChannelPicker = ref(false)
const showFilterPanel = ref(false)
const selectedFilterHwIndex = ref<number | null>(null)
const filterError = ref<string | null>(null)
const presetChoice = ref('')
const hiddenIndices = ref<number[]>([])

interface FilterPreset {
  id: string
  label: string
  mode: FilterMode
  low_hz: number | null
  high_hz: number | null
}

const FILTER_PRESETS: FilterPreset[] = [
  { id: 'eeg_wide', label: '1–46 Hz 宽带 (只显示)', mode: 'bandpass', low_hz: 1, high_hz: 46 },
  { id: 'delta', label: '0.5–4 Hz Delta (只显示)', mode: 'bandpass', low_hz: 0.5, high_hz: 4 },
  { id: 'theta', label: '4–8 Hz Theta (只显示)', mode: 'bandpass', low_hz: 4, high_hz: 8 },
  { id: 'alpha', label: '8–13 Hz Alpha (只显示)', mode: 'bandpass', low_hz: 8, high_hz: 13 },
  { id: 'beta', label: '13–30 Hz Beta (只显示)', mode: 'bandpass', low_hz: 13, high_hz: 30 },
  { id: 'gamma', label: '30–46 Hz Gamma (只显示)', mode: 'bandpass', low_hz: 30, high_hz: 46 },
  { id: 'stop_1_46', label: '1–46 Hz (过滤掉)', mode: 'bandstop', low_hz: 1, high_hz: 46 },
  { id: 'stop_50', label: '48–52 Hz 工频带 (过滤掉)', mode: 'bandstop', low_hz: 48, high_hz: 52 },
]

const filterForm = reactive<{
  detrend: boolean
  notch_hz: number | null
  mode: FilterMode
  low_hz: number | null
  high_hz: number | null
  order: number
  channel_overrides: Record<string, ChannelFilterRule>
}>({
  detrend: store.settings.waveform.filter.detrend,
  notch_hz: store.settings.waveform.filter.notch_hz,
  mode: store.settings.waveform.filter.mode,
  low_hz: store.settings.waveform.filter.low_hz,
  high_hz: store.settings.waveform.filter.high_hz,
  order: store.settings.waveform.filter.order ?? 4,
  channel_overrides: { ...(store.settings.waveform.filter.channel_overrides || {}) },
})

function cloneOverrides(
  src: Record<string, ChannelFilterRule> | undefined,
): Record<string, ChannelFilterRule> {
  const out: Record<string, ChannelFilterRule> = {}
  if (!src) return out
  for (const [k, v] of Object.entries(src)) {
    out[k] = {
      mode: v.mode,
      low_hz: v.low_hz,
      high_hz: v.high_hz,
      detrend: v.detrend,
      notch_hz: v.notch_hz,
      order: v.order ?? 4,
    }
  }
  return out
}

watch(
  () => store.settings.waveform,
  (wf) => {
    windowSec.value = wf.window_sec
    scaleUv.value = wf.scale_uv
    pageSize.value = wf.page_size
    filterForm.detrend = wf.filter.detrend
    filterForm.notch_hz = wf.filter.notch_hz
    filterForm.mode = wf.filter.mode ?? 'bandpass'
    filterForm.low_hz = wf.filter.low_hz ?? wf.filter.highpass_hz ?? null
    filterForm.high_hz = wf.filter.high_hz ?? wf.filter.lowpass_hz ?? null
    filterForm.order = wf.filter.order ?? 4
    filterForm.channel_overrides = cloneOverrides(wf.filter.channel_overrides)
  },
  { immediate: true, deep: true },
)

const overrideCount = computed(() => Object.keys(filterForm.channel_overrides).length)
const activeNyquistLimit = computed(() => {
  const fs = store.status.fs
  return fs > 0 ? fs * 0.48 : null
})

function saveWaveformPrefs(): void {
  store.patchSettings({
    waveform: {
      window_sec: windowSec.value,
      scale_uv: scaleUv.value,
      page_size: pageSize.value,
    },
  })
}

const enabledSlots = computed(() => {
  if (store.status.channel_layout.length > 0) {
    return store.status.channel_layout.filter((s) => s.enabled)
  }
  return store.status.channels.map((label, idx) => ({
    hw_index: idx,
    label,
    enabled: true,
  }))
})

const visibleChannels = computed(() => {
  const hiddenSet = new Set(hiddenIndices.value)
  return enabledSlots.value
    .map((slot, streamIdx) => ({
      streamIdx,
      hwIndex: slot.hw_index,
      label: slot.label,
    }))
    .filter((item) => !hiddenSet.has(item.streamIdx))
})

const totalChannels = computed(() => visibleChannels.value.length)
const totalPages = computed(() => Math.max(1, Math.ceil(totalChannels.value / pageSize.value)))

const visibleStart = computed(() => pageIndex.value * pageSize.value)
const visibleEnd = computed(() =>
  Math.min(totalChannels.value, visibleStart.value + pageSize.value),
)

watch(
  () => store.status.channels,
  () => {
    hiddenIndices.value = []
  },
)

function toggleStreamChannel(streamIdx: number): void {
  const idx = hiddenIndices.value.indexOf(streamIdx)
  if (idx === -1) {
    hiddenIndices.value = [...hiddenIndices.value, streamIdx]
  } else {
    hiddenIndices.value = hiddenIndices.value.filter((v) => v !== streamIdx)
  }
}

watch([totalChannels, pageSize], () => {
  if (pageIndex.value >= totalPages.value) {
    pageIndex.value = Math.max(0, totalPages.value - 1)
  }
})

// Ring buffers storing channel-major samples for smooth multi-channel scope
let ringChannels = 0
let ringFs = 500
let ringLen = 2500
let ringBuffers: Float32Array[] = []
let writePtr = 0
let totalWritten = 0

interface TriggerEvent {
  sampleIndex: number
  code: number
}
let triggerEvents: TriggerEvent[] = []

function initBuffers(chCount: number, fs: number): void {
  const safeFs = Math.max(50, Math.round(fs || 500))
  const nextLen = Math.max(250, Math.round(safeFs * windowSec.value))
  if (chCount === ringChannels && safeFs === ringFs && nextLen === ringLen) {
    return
  }
  ringChannels = chCount
  ringFs = safeFs
  ringLen = nextLen
  ringBuffers = Array.from({ length: chCount }, () => new Float32Array(ringLen))
  writePtr = 0
  totalWritten = 0
  triggerEvents = []
}

watch(windowSec, () => {
  if (ringChannels > 0) {
    const ch = ringChannels
    const fs = ringFs
    ringChannels = 0
    initBuffers(ch, fs)
  }
})

watch(
  () => store.status.channels,
  (chs) => {
    if (chs.length > 0) {
      initBuffers(chs.length, store.status.display_fs || store.status.fs || 500)
    } else {
      ringChannels = 0
      ringBuffers = []
      triggerEvents = []
    }
  },
  { immediate: true },
)

function pushWaveFrame(frame: BinaryWaveFrame): void {
  if (paused.value) return
  if (
    frame.chCount !== ringChannels ||
    Math.abs(frame.displayFs - ringFs) > 1
  ) {
    initBuffers(frame.chCount, frame.displayFs)
  }
  const n = frame.sampleCount
  if (n <= 0 || ringLen <= 0) return

  for (let ch = 0; ch < frame.chCount; ch++) {
    const srcOffset = ch * n
    const dst = ringBuffers[ch]
    let ptr = writePtr
    for (let i = 0; i < n; i++) {
      dst[ptr] = frame.data[srcOffset + i]
      ptr++
      if (ptr >= ringLen) ptr = 0
    }
  }
  writePtr = (writePtr + n) % ringLen
  totalWritten += n

  const minSample = totalWritten - ringLen
  if (triggerEvents.length > 0) {
    triggerEvents = triggerEvents.filter((ev) => ev.sampleIndex >= minSample)
  }
}

function pushTrigger(code: number, sampleOffset: number): void {
  if (paused.value || ringLen <= 0) return
  triggerEvents.push({
    sampleIndex: totalWritten + sampleOffset,
    code,
  })
}

const DARK_PALETTE = [
  '#38bdf8',
  '#34d399',
  '#a78bfa',
  '#fbbf24',
  '#f472b6',
  '#60a5fa',
  '#4ade80',
  '#fb923c',
]

const LIGHT_PALETTE = [
  '#0284c7',
  '#059669',
  '#7c3aed',
  '#d97706',
  '#db2777',
  '#2563eb',
  '#16a34a',
  '#ea580c',
]

const LEFT_PAD = 122
const RIGHT_PAD = 14
const TOP_PAD = 12
const BOTTOM_PAD = 24

function formatHz(val: number | null): string {
  if (val === null || !Number.isFinite(val)) return '-'
  return Number.isInteger(val) ? String(val) : val.toFixed(1)
}

function formatRuleBadge(hwIndex: number): { text: string; isOverride: boolean } {
  const ov = filterForm.channel_overrides[String(hwIndex)]
  const rule = ov ?? filterForm
  const isOverride = Boolean(ov)

  if (rule.mode === 'bandpass') {
    const l = rule.low_hz
    const h = rule.high_hz
    if (l !== null && h !== null) {
      return { text: `BP ${formatHz(l)}-${formatHz(h)}Hz`, isOverride }
    }
    if (l !== null) return { text: `HP ${formatHz(l)}Hz`, isOverride }
    if (h !== null) return { text: `LP ${formatHz(h)}Hz`, isOverride }
  } else if (rule.mode === 'bandstop') {
    return {
      text: `BS ${formatHz(rule.low_hz)}-${formatHz(rule.high_hz)}Hz`,
      isOverride,
    }
  }
  return {
    text: rule.notch_hz ? `RAW+${formatHz(rule.notch_hz)}N` : 'RAW',
    isOverride,
  }
}

let rafId = 0
let resizeObserver: ResizeObserver | null = null
let fpsCount = 0
let fpsLast = performance.now()

function drawScope(): void {
  rafId = window.requestAnimationFrame(drawScope)

  fpsCount++
  const now = performance.now()
  if (now - fpsLast >= 1000) {
    renderFps.value = Math.round((fpsCount * 1000) / (now - fpsLast))
    fpsCount = 0
    fpsLast = now
  }

  const canvas = canvasRef.value
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const dpr = window.devicePixelRatio || 1
  const width = canvas.width / dpr
  const height = canvas.height / dpr
  if (width <= 0 || height <= 0) return

  ctx.save()
  ctx.scale(dpr, dpr)

  const isLight = store.theme === 'light'
  const palette = isLight ? LIGHT_PALETTE : DARK_PALETTE

  // Background
  ctx.fillStyle = isLight ? '#ffffff' : '#060a12'
  ctx.fillRect(0, 0, width, height)

  const leftPad = LEFT_PAD
  const rightPad = RIGHT_PAD
  const topPad = TOP_PAD
  const bottomPad = BOTTOM_PAD
  const plotW = Math.max(10, width - leftPad - rightPad)
  const plotH = Math.max(10, height - topPad - bottomPad)

  // Grid lines (vertical seconds)
  ctx.strokeStyle = isLight ? 'rgba(148, 163, 184, 0.28)' : 'rgba(148, 163, 184, 0.11)'
  ctx.lineWidth = 1
  ctx.fillStyle = isLight ? '#475569' : '#64748b'
  ctx.font = '11px ui-monospace, SFMono-Regular, monospace'
  ctx.textBaseline = 'top'

  const secStep = windowSec.value >= 10 ? 2 : 1
  for (let s = 0; s <= windowSec.value; s += secStep) {
    const x = leftPad + (s / windowSec.value) * plotW
    ctx.beginPath()
    ctx.moveTo(x, topPad)
    ctx.lineTo(x, topPad + plotH)
    ctx.stroke()
    ctx.fillText(`-${windowSec.value - s}s`, x + 3, topPad + plotH + 5)
  }

  const channels = visibleChannels.value
  if (channels.length === 0 || ringBuffers.length === 0) {
    ctx.fillStyle = isLight ? '#475569' : '#64748b'
    ctx.font = '14px sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(
      store.isConnected
        ? store.status.channels.length === 0
          ? '请先在「电极布置」中启用至少 1 个通道'
          : '已连接，点击左侧「开始信号采集」以查看实时波形（或检查通道显示筛选）'
        : '请先在左侧选择设备并连接（可直接使用 Mock Simulator 体验）',
      leftPad + plotW / 2,
      topPad + plotH / 2,
    )
    ctx.restore()
    return
  }

  const startCh = visibleStart.value
  const endCh = visibleEnd.value
  const count = Math.max(1, endCh - startCh)
  const laneH = plotH / count
  const validSamples = Math.min(totalWritten, ringLen)

  // Clip plot area
  ctx.save()
  ctx.beginPath()
  ctx.rect(leftPad, topPad, plotW, plotH)
  ctx.clip()

  // Trigger vertical markers
  if (triggerEvents.length > 0 && validSamples > 0) {
    const windowStartSample = totalWritten - ringLen
    ctx.strokeStyle = isLight ? 'rgba(225, 29, 72, 0.8)' : 'rgba(244, 63, 94, 0.75)'
    ctx.fillStyle = isLight ? '#e11d48' : '#fb7185'
    ctx.font = '10px ui-monospace, monospace'
    for (const ev of triggerEvents) {
      const rel = (ev.sampleIndex - windowStartSample) / ringLen
      if (rel < 0 || rel > 1) continue
      const x = leftPad + rel * plotW
      ctx.beginPath()
      ctx.moveTo(x, topPad)
      ctx.lineTo(x, topPad + plotH)
      ctx.stroke()
      ctx.fillText(`T${ev.code}`, x + 3, topPad + 2)
    }
  }

  // Draw waveforms per visible channel
  const pixelBuckets = Math.max(2, Math.floor(plotW))
  for (let idx = 0; idx < count; idx++) {
    const chItem = channels[startCh + idx]
    if (!chItem) continue
    const chIdx = chItem.streamIdx
    const buf = ringBuffers[chIdx]
    if (!buf) continue

    const centerY = topPad + (idx + 0.5) * laneH

    // Lane baseline
    ctx.strokeStyle = isLight ? 'rgba(203, 213, 225, 0.85)' : 'rgba(51, 65, 85, 0.45)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(leftPad, centerY)
    ctx.lineTo(leftPad + plotW, centerY)
    ctx.stroke()

    if (validSamples < 2) continue

    let halfRange = scaleUv.value
    if (halfRange <= 0) {
      let maxAbs = 10
      for (let i = 0; i < ringLen; i++) {
        const a = Math.abs(buf[i])
        if (a > maxAbs) maxAbs = a
      }
      halfRange = maxAbs * 1.15
    }

    const yScale = (laneH * 0.42) / halfRange
    ctx.strokeStyle = palette[chItem.hwIndex % palette.length]
    ctx.lineWidth = 1.25
    ctx.beginPath()

    const oldestPtr = writePtr
    if (ringLen <= pixelBuckets * 2) {
      for (let i = 0; i < ringLen; i++) {
        const val = buf[(oldestPtr + i) % ringLen]
        const x = leftPad + (i / (ringLen - 1)) * plotW
        const y = Math.max(
          topPad + idx * laneH + 2,
          Math.min(topPad + (idx + 1) * laneH - 2, centerY - val * yScale),
        )
        if (i === 0) ctx.moveTo(x, y)
        else ctx.lineTo(x, y)
      }
    } else {
      // Min-max envelope decimation per horizontal pixel for high-fs smoothness
      const samplesPerPx = ringLen / pixelBuckets
      for (let px = 0; px < pixelBuckets; px++) {
        const s0 = Math.floor(px * samplesPerPx)
        const s1 = Math.min(ringLen, Math.floor((px + 1) * samplesPerPx))
        let minV = Infinity
        let maxV = -Infinity
        for (let s = s0; s < s1; s++) {
          const v = buf[(oldestPtr + s) % ringLen]
          if (v < minV) minV = v
          if (v > maxV) maxV = v
        }
        const x = leftPad + px
        const yMin = Math.max(
          topPad + idx * laneH + 2,
          Math.min(topPad + (idx + 1) * laneH - 2, centerY - maxV * yScale),
        )
        const yMax = Math.max(
          topPad + idx * laneH + 2,
          Math.min(topPad + (idx + 1) * laneH - 2, centerY - minV * yScale),
        )
        if (px === 0) {
          ctx.moveTo(x, yMin)
        } else {
          ctx.lineTo(x, yMin)
        }
        if (Math.abs(yMax - yMin) > 0.5) {
          ctx.lineTo(x, yMax)
        }
      }
    }
    ctx.stroke()
  }

  ctx.restore() // remove clip

  // Channel labels & filter tags on left gutter
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'right'
  for (let idx = 0; idx < count; idx++) {
    const chItem = channels[startCh + idx]
    if (!chItem) continue
    const centerY = topPad + (idx + 0.5) * laneH
    const badge = formatRuleBadge(chItem.hwIndex)
    const compactLane = laneH < 28

    ctx.font = '11px ui-monospace, SFMono-Regular, monospace'
    ctx.fillStyle = palette[chItem.hwIndex % palette.length]
    ctx.fillText(
      `#${chItem.hwIndex + 1} ${chItem.label}`,
      leftPad - 8,
      compactLane ? centerY : centerY - 7,
    )

    if (!compactLane) {
      ctx.font = '10px ui-monospace, SFMono-Regular, monospace'
      ctx.fillStyle = badge.isOverride
        ? isLight
          ? '#d97706'
          : '#fbbf24'
        : isLight
          ? '#64748b'
          : '#64748b'
      ctx.fillText(badge.isOverride ? `• ${badge.text}` : badge.text, leftPad - 8, centerY + 7)
    }
  }

  // Border around plot
  ctx.strokeStyle = isLight ? '#cbd5e1' : '#1e293b'
  ctx.lineWidth = 1
  ctx.strokeRect(leftPad, topPad, plotW, plotH)

  ctx.restore()
}

function handleCanvasClick(evt: MouseEvent): void {
  const canvas = canvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  const x = evt.clientX - rect.left
  const y = evt.clientY - rect.top
  if (x > LEFT_PAD) return

  const channels = visibleChannels.value
  const startCh = visibleStart.value
  const endCh = visibleEnd.value
  const count = Math.max(1, endCh - startCh)
  const plotH = Math.max(10, rect.height - TOP_PAD - BOTTOM_PAD)
  if (y < TOP_PAD || y > TOP_PAD + plotH) return

  const laneIdx = Math.floor(((y - TOP_PAD) / plotH) * count)
  const chItem = channels[startCh + laneIdx]
  if (!chItem) return

  selectedFilterHwIndex.value = chItem.hwIndex
  showFilterPanel.value = true
}

function resizeCanvas(): void {
  const canvas = canvasRef.value
  const container = containerRef.value
  if (!canvas || !container) return
  const rect = container.getBoundingClientRect()
  const dpr = window.devicePixelRatio || 1
  canvas.width = Math.max(1, Math.floor(rect.width * dpr))
  canvas.height = Math.max(1, Math.floor(rect.height * dpr))
}

function normalizeNullableFreq(val: number | string | null): number | null {
  if (val === null || val === '' || val === undefined) return null
  const num = Number(val)
  return Number.isFinite(num) ? num : null
}

function validateRule(rule: ChannelFilterRule, label: string): string | null {
  const nyq = activeNyquistLimit.value
  if (rule.mode === 'bandstop') {
    if (rule.low_hz === null || rule.high_hz === null) {
      return `${label}：带阻模式必须同时填写下限和上限频率`
    }
    if (rule.low_hz < 0.05 || rule.high_hz <= rule.low_hz) {
      return `${label}：频率范围须满足 0.05 <= 下限 < 上限`
    }
  } else if (rule.mode === 'bandpass') {
    if (rule.low_hz !== null && rule.low_hz < 0.05) {
      return `${label}：下限频率须 >= 0.05 Hz`
    }
    if (rule.high_hz !== null && rule.high_hz < 0.5) {
      return `${label}：上限频率须 >= 0.5 Hz`
    }
    if (rule.low_hz !== null && rule.high_hz !== null && rule.low_hz >= rule.high_hz) {
      return `${label}：下限频率必须小于上限频率`
    }
  }
  if (rule.mode !== 'off' && nyq !== null) {
    if ((rule.low_hz !== null && rule.low_hz >= nyq) || (rule.high_hz !== null && rule.high_hz >= nyq)) {
      return `${label}：频率须小于奈奎斯特安全上限 (${nyq.toFixed(1)} Hz)`
    }
  }
  return null
}

async function applyFilter(): Promise<void> {
  filterForm.low_hz = normalizeNullableFreq(filterForm.low_hz)
  filterForm.high_hz = normalizeNullableFreq(filterForm.high_hz)

  const globalRule: ChannelFilterRule = {
    mode: filterForm.mode,
    low_hz: filterForm.low_hz,
    high_hz: filterForm.high_hz,
    detrend: filterForm.detrend,
    notch_hz: filterForm.notch_hz,
    order: filterForm.order,
  }
  const err = validateRule(globalRule, '全局滤波')
  if (err) {
    filterError.value = err
    return
  }

  const sanitizedOverrides: Record<string, ChannelFilterRule> = {}
  for (const [k, rawOv] of Object.entries(filterForm.channel_overrides)) {
    const ov: ChannelFilterRule = {
      mode: rawOv.mode,
      low_hz: normalizeNullableFreq(rawOv.low_hz),
      high_hz: normalizeNullableFreq(rawOv.high_hz),
      detrend: Boolean(rawOv.detrend),
      notch_hz: rawOv.notch_hz,
      order: rawOv.order ?? 4,
    }
    const ovErr = validateRule(ov, `通道 #${Number(k) + 1}`)
    if (ovErr) {
      filterError.value = ovErr
      return
    }
    sanitizedOverrides[k] = ov
  }

  filterError.value = null
  const payload: FilterConfig = {
    detrend: filterForm.detrend,
    notch_hz: filterForm.notch_hz,
    mode: filterForm.mode,
    low_hz: filterForm.low_hz,
    high_hz: filterForm.high_hz,
    order: filterForm.order,
    highpass_hz: filterForm.mode === 'bandpass' ? filterForm.low_hz : null,
    lowpass_hz: filterForm.mode === 'bandpass' ? filterForm.high_hz : null,
    channel_overrides: sanitizedOverrides,
  }
  store.patchSettings({ waveform: { filter: payload } })
  await store.updateFilter(payload)
}

function handleModeChange(): void {
  if (filterForm.mode !== 'off') {
    if (filterForm.low_hz === null) filterForm.low_hz = 1
    if (filterForm.high_hz === null) filterForm.high_hz = 46
  }
  void applyFilter()
}

function handlePresetSelect(): void {
  const preset = FILTER_PRESETS.find((p) => p.id === presetChoice.value)
  presetChoice.value = ''
  if (!preset) return
  filterForm.mode = preset.mode
  filterForm.low_hz = preset.low_hz
  filterForm.high_hz = preset.high_hz
  void applyFilter()
}

function getChannelModeValue(hwIndex: number): 'inherit' | FilterMode {
  const ov = filterForm.channel_overrides[String(hwIndex)]
  return ov ? ov.mode : 'inherit'
}

function setChannelMode(hwIndex: number, nextMode: 'inherit' | FilterMode): void {
  const key = String(hwIndex)
  if (nextMode === 'inherit') {
    if (key in filterForm.channel_overrides) {
      const next = cloneOverrides(filterForm.channel_overrides)
      delete next[key]
      filterForm.channel_overrides = next
      void applyFilter()
    }
    return
  }

  const existing = filterForm.channel_overrides[key]
  const low = existing?.low_hz ?? filterForm.low_hz ?? 1
  const high = existing?.high_hz ?? filterForm.high_hz ?? 46
  const next = cloneOverrides(filterForm.channel_overrides)
  next[key] = {
    mode: nextMode,
    low_hz: low,
    high_hz: high,
    detrend: existing?.detrend ?? filterForm.detrend,
    notch_hz: existing !== undefined ? existing.notch_hz : filterForm.notch_hz,
    order: existing?.order ?? filterForm.order,
  }
  filterForm.channel_overrides = next
  void applyFilter()
}

function resetChannelOverride(hwIndex: number): void {
  setChannelMode(hwIndex, 'inherit')
}

function clearAllOverrides(): void {
  if (overrideCount.value === 0) return
  filterForm.channel_overrides = {}
  selectedFilterHwIndex.value = null
  void applyFilter()
}

function describeGlobalRule(): string {
  if (filterForm.mode === 'bandpass') {
    return `只显示 ${formatHz(filterForm.low_hz)}–${formatHz(filterForm.high_hz)} Hz`
  }
  if (filterForm.mode === 'bandstop') {
    return `过滤 ${formatHz(filterForm.low_hz)}–${formatHz(filterForm.high_hz)} Hz`
  }
  return '关闭（原始）'
}

let unsubWave: (() => void) | null = null
let unsubTrigger: (() => void) | null = null

onMounted(() => {
  resizeCanvas()
  if (containerRef.value) {
    resizeObserver = new ResizeObserver(() => resizeCanvas())
    resizeObserver.observe(containerRef.value)
  }
  unsubWave = store.onWave(pushWaveFrame)
  unsubTrigger = store.onTrigger((code, offset) => pushTrigger(code, offset))
  rafId = window.requestAnimationFrame(drawScope)
})

onUnmounted(() => {
  window.cancelAnimationFrame(rafId)
  resizeObserver?.disconnect()
  unsubWave?.()
  unsubTrigger?.()
})
</script>

<template>
  <div class="wave-view">
    <div class="scope-toolbar">
      <div class="tool-group">
        <span class="tool-label">时窗</span>
        <select
          v-model.number="windowSec"
          class="select select-compact"
          @change="saveWaveformPrefs"
        >
          <option :value="2">2s</option>
          <option :value="5">5s</option>
          <option :value="10">10s</option>
          <option :value="20">20s</option>
        </select>

        <span class="tool-label">幅值</span>
        <select
          v-model.number="scaleUv"
          class="select select-compact"
          @change="saveWaveformPrefs"
        >
          <option :value="50">±50 µV</option>
          <option :value="100">±100 µV</option>
          <option :value="200">±200 µV</option>
          <option :value="500">±500 µV</option>
          <option :value="1000">±1000 µV</option>
          <option :value="0">自动缩放</option>
        </select>

        <span class="tool-label">每页通道</span>
        <select
          v-model.number="pageSize"
          class="select select-compact"
          @change="saveWaveformPrefs"
        >
          <option :value="8">8</option>
          <option :value="16">16</option>
          <option :value="32">32</option>
        </select>

        <div v-if="totalPages > 1" class="pager">
          <button
            class="btn btn-sm"
            :disabled="pageIndex <= 0"
            @click="pageIndex--"
          >
            ◀
          </button>
          <span class="mono">{{ pageIndex + 1 }}/{{ totalPages }}</span>
          <button
            class="btn btn-sm"
            :disabled="pageIndex >= totalPages - 1"
            @click="pageIndex++"
          >
            ▶
          </button>
        </div>
      </div>

      <div class="tool-group">
        <select
          v-model="filterForm.mode"
          class="select select-compact"
          title="全局频段滤波模式"
          @change="handleModeChange"
        >
          <option value="bandpass">只显示范围 (带通)</option>
          <option value="bandstop">过滤该范围 (带阻)</option>
          <option value="off">频段滤波: 关</option>
        </select>

        <div class="freq-range" :class="{ disabled: filterForm.mode === 'off' }">
          <input
            v-model.number="filterForm.low_hz"
            type="number"
            step="0.5"
            min="0.05"
            class="input freq-input mono"
            placeholder="下限"
            :disabled="filterForm.mode === 'off'"
            title="频率下限 (Hz)"
            @change="applyFilter"
            @keyup.enter="applyFilter"
          />
          <span class="freq-sep">–</span>
          <input
            v-model.number="filterForm.high_hz"
            type="number"
            step="0.5"
            min="0.5"
            class="input freq-input mono"
            placeholder="上限"
            :disabled="filterForm.mode === 'off'"
            title="频率上限 (Hz)"
            @change="applyFilter"
            @keyup.enter="applyFilter"
          />
          <span class="freq-unit">Hz</span>
        </div>

        <select
          v-model="presetChoice"
          class="select select-compact"
          title="快捷频段预设"
          @change="handlePresetSelect"
        >
          <option value="">快捷预设…</option>
          <option
            v-for="p in FILTER_PRESETS"
            :key="p.id"
            :value="p.id"
          >
            {{ p.label }}
          </option>
        </select>

        <label class="chk">
          <input v-model="filterForm.detrend" type="checkbox" @change="applyFilter" />
          去直流
        </label>

        <select
          v-model="filterForm.notch_hz"
          class="select select-compact"
          @change="applyFilter"
        >
          <option :value="null">陷波: 关</option>
          <option :value="50">陷波: 50Hz</option>
          <option :value="60">陷波: 60Hz</option>
        </select>

        <button
          class="btn btn-sm"
          :class="{ 'btn-primary': showFilterPanel || overrideCount > 0 }"
          title="点击为各个通道设置独立滤波范围"
          @click="showFilterPanel = !showFilterPanel"
        >
          通道滤波{{ overrideCount > 0 ? ` (${overrideCount})` : '' }}
        </button>

        <button class="btn btn-sm" @click="paused = !paused">
          {{ paused ? '继续刷新' : '暂停冻结' }}
        </button>

        <button
          v-if="enabledSlots.length > 0"
          class="btn btn-sm"
          :class="{ 'btn-primary': showChannelPicker }"
          @click="showChannelPicker = !showChannelPicker"
        >
          显示通道 ({{ visibleChannels.length }}/{{ enabledSlots.length }})
        </button>

        <span class="fps-badge mono">{{ renderFps }} FPS</span>
      </div>
    </div>

    <div v-if="filterError" class="filter-error-bar">
      {{ filterError }}
    </div>

    <div v-if="showFilterPanel" class="channel-filter-panel">
      <div class="panel-header">
        <div class="panel-title-wrap">
          <span class="panel-title">每通道独立滤波</span>
          <span class="panel-hint">
            提示：仅影响实时波形浏览（点击波形左侧通道标签也可快速定位），BDF 录制始终保存原始数据。
          </span>
        </div>
        <div class="panel-actions">
          <button
            class="btn btn-sm"
            :disabled="overrideCount === 0"
            @click="clearAllOverrides"
          >
            全部重置为全局
          </button>
          <button class="btn btn-sm" @click="showFilterPanel = false">关闭</button>
        </div>
      </div>

      <div v-if="enabledSlots.length === 0" class="panel-empty">
        连接设备并启用通道后，即可针对每个通道独立设置滤波频率范围。
      </div>

      <div v-else class="channel-filter-list">
        <div
          v-for="slot in enabledSlots"
          :key="slot.hw_index"
          class="ch-filter-row"
          :class="{
            active: selectedFilterHwIndex === slot.hw_index,
            customized: Boolean(filterForm.channel_overrides[String(slot.hw_index)]),
          }"
          @click="selectedFilterHwIndex = slot.hw_index"
        >
          <span class="ch-badge mono">#{{ slot.hw_index + 1 }} {{ slot.label }}</span>

          <select
            :value="getChannelModeValue(slot.hw_index)"
            class="select select-compact"
            @change="
              setChannelMode(
                slot.hw_index,
                ($event.target as HTMLSelectElement).value as 'inherit' | FilterMode,
              )
            "
          >
            <option value="inherit">跟随全局</option>
            <option value="bandpass">只显示范围 (带通)</option>
            <option value="bandstop">过滤该范围 (带阻)</option>
            <option value="off">关闭 (直通 Raw)</option>
          </select>

          <template v-if="filterForm.channel_overrides[String(slot.hw_index)]">
            <div
              v-if="filterForm.channel_overrides[String(slot.hw_index)].mode !== 'off'"
              class="freq-range"
            >
              <input
                v-model.number="filterForm.channel_overrides[String(slot.hw_index)].low_hz"
                type="number"
                step="0.5"
                min="0.05"
                class="input freq-input mono"
                @change="applyFilter"
                @keyup.enter="applyFilter"
              />
              <span class="freq-sep">–</span>
              <input
                v-model.number="filterForm.channel_overrides[String(slot.hw_index)].high_hz"
                type="number"
                step="0.5"
                min="0.5"
                class="input freq-input mono"
                @change="applyFilter"
                @keyup.enter="applyFilter"
              />
              <span class="freq-unit">Hz</span>
            </div>

            <label class="chk">
              <input
                v-model="filterForm.channel_overrides[String(slot.hw_index)].detrend"
                type="checkbox"
                @change="applyFilter"
              />
              去直流
            </label>

            <select
              v-model="filterForm.channel_overrides[String(slot.hw_index)].notch_hz"
              class="select select-compact"
              @change="applyFilter"
            >
              <option :value="null">陷波: 关</option>
              <option :value="50">50Hz 陷波</option>
              <option :value="60">60Hz 陷波</option>
            </select>

            <button
              class="btn btn-sm"
              @click.stop="resetChannelOverride(slot.hw_index)"
            >
              重置
            </button>
          </template>

          <span v-else class="inherit-summary mono">
            {{ describeGlobalRule() }}
            <template v-if="filterForm.notch_hz"> · {{ filterForm.notch_hz }}Hz陷波</template>
            <template v-if="filterForm.detrend"> · 去直流</template>
          </span>
        </div>
      </div>
    </div>

    <div v-if="showChannelPicker && enabledSlots.length > 0" class="picker-bar">
      <button class="btn btn-sm" @click="hiddenIndices = []">全部显示</button>
      <label
        v-for="(slot, idx) in enabledSlots"
        :key="slot.hw_index"
        class="chk picker-chip mono"
      >
        <input
          type="checkbox"
          :checked="!hiddenIndices.includes(idx)"
          @change="toggleStreamChannel(idx)"
        />
        #{{ slot.hw_index + 1 }} {{ slot.label }}
      </label>
    </div>

    <div ref="containerRef" class="canvas-wrap">
      <canvas ref="canvasRef" class="scope-canvas" @click="handleCanvasClick" />
    </div>
  </div>
</template>

<style scoped>
.wave-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.scope-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
}

.tool-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.tool-label {
  font-size: 12px;
  color: var(--text-secondary);
}

.select-compact {
  width: auto;
  padding: 4px 8px;
  font-size: 12px;
}

.freq-range {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.freq-range.disabled {
  opacity: 0.5;
}

.freq-input {
  width: 62px;
  padding: 3px 6px;
  font-size: 12px;
}

.freq-sep,
.freq-unit {
  font-size: 12px;
  color: var(--text-secondary);
}

.pager {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  cursor: pointer;
}

.fps-badge {
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--bg-input);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 11px;
}

.filter-error-bar {
  padding: 6px 12px;
  font-size: 12px;
  background: var(--notice-err-bg);
  color: var(--notice-err-text);
  border-bottom: 1px solid var(--border);
}

.channel-filter-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  background: var(--bg-elevated);
  border-bottom: 1px solid var(--border);
}

.panel-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.panel-title-wrap {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
}

.panel-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.panel-hint {
  font-size: 11px;
  color: var(--text-secondary);
}

.panel-actions {
  display: flex;
  gap: 6px;
}

.panel-empty {
  font-size: 12px;
  color: var(--text-secondary);
  padding: 4px 0;
}

.channel-filter-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 220px;
  overflow-y: auto;
  padding-right: 4px;
}

.ch-filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--bg-panel);
  border: 1px solid var(--border);
}

.ch-filter-row.customized {
  border-color: var(--warning);
}

.ch-filter-row.active {
  box-shadow: 0 0 0 1px var(--accent);
  border-color: var(--accent);
}

.ch-badge {
  min-width: 96px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.inherit-summary {
  font-size: 11px;
  color: var(--text-secondary);
}

.canvas-wrap {
  flex: 1;
  min-height: 0;
  position: relative;
}

.picker-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  background: var(--bg-input);
  border-bottom: 1px solid var(--border);
  max-height: 92px;
  overflow-y: auto;
}

.picker-chip {
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--bg-panel);
  border: 1px solid var(--border);
  font-size: 11px;
}

.scope-canvas {
  display: block;
  width: 100%;
  height: 100%;
}
</style>
