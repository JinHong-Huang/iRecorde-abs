<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import type {
  BinaryWaveFrame,
  ChannelFilterRule,
  FilterConfig,
  FilterMode,
  WaveformLineWidth,
  WaveformSweepMode,
} from '../api/client'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()
const { L } = useI18n()

const canvasRef = ref<HTMLCanvasElement | null>(null)
const containerRef = ref<HTMLDivElement | null>(null)

const windowSec = ref(store.settings.waveform.window_sec)
const scaleUv = ref<number>(store.settings.waveform.scale_uv) // 0 means auto-scale per channel
const pageSize = ref(store.settings.waveform.page_size)
const sweepMode = ref<WaveformSweepMode>(store.settings.waveform.sweep_mode ?? 'sweep')
const lineWidthPref = ref<WaveformLineWidth>(store.settings.waveform.line_width ?? 'normal')
const pageIndex = ref(0)
const paused = ref(false)
const renderFps = ref(0)
const showChannelPicker = ref(false)
const showFilterPanel = ref(false)
const showMobileTools = ref(false)
const showMobileFilter = ref(false)
const selectedFilterHwIndex = ref<number | null>(null)
const filterError = ref<string | null>(null)
const filterApplying = ref(false)
const filterJustApplied = ref(false)
const presetChoice = ref('')
const hiddenIndices = ref<number[]>([])
let appliedBadgeTimer: number | null = null

interface FilterPreset {
  id: string
  labelZh: string
  labelEn: string
  mode: FilterMode
  low_hz: number | null
  high_hz: number | null
}

const FILTER_PRESETS: FilterPreset[] = [
  { id: 'eeg_wide', labelZh: '1–46 Hz 宽带 (只显示)', labelEn: '1–46 Hz Wideband (Pass)', mode: 'bandpass', low_hz: 1, high_hz: 46 },
  { id: 'delta', labelZh: '0.5–4 Hz Delta (只显示)', labelEn: '0.5–4 Hz Delta (Pass)', mode: 'bandpass', low_hz: 0.5, high_hz: 4 },
  { id: 'theta', labelZh: '4–8 Hz Theta (只显示)', labelEn: '4–8 Hz Theta (Pass)', mode: 'bandpass', low_hz: 4, high_hz: 8 },
  { id: 'alpha', labelZh: '8–13 Hz Alpha (只显示)', labelEn: '8–13 Hz Alpha (Pass)', mode: 'bandpass', low_hz: 8, high_hz: 13 },
  { id: 'beta', labelZh: '13–30 Hz Beta (只显示)', labelEn: '13–30 Hz Beta (Pass)', mode: 'bandpass', low_hz: 13, high_hz: 30 },
  { id: 'gamma', labelZh: '30–46 Hz Gamma (只显示)', labelEn: '30–46 Hz Gamma (Pass)', mode: 'bandpass', low_hz: 30, high_hz: 46 },
  { id: 'stop_1_46', labelZh: '1–46 Hz (过滤掉)', labelEn: '1–46 Hz (Bandstop)', mode: 'bandstop', low_hz: 1, high_hz: 46 },
  { id: 'stop_50', labelZh: '48–52 Hz 工频带 (过滤掉)', labelEn: '48–52 Hz Line Band (Stop)', mode: 'bandstop', low_hz: 48, high_hz: 52 },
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

// Display preferences synced from settings without touching in-progress filter edits
watch(
  () => ({
    window_sec: store.settings.waveform.window_sec,
    scale_uv: store.settings.waveform.scale_uv,
    page_size: store.settings.waveform.page_size,
    sweep_mode: store.settings.waveform.sweep_mode,
    line_width: store.settings.waveform.line_width,
  }),
  (wf) => {
    windowSec.value = wf.window_sec
    scaleUv.value = wf.scale_uv
    pageSize.value = wf.page_size
    sweepMode.value = wf.sweep_mode === 'scroll' ? 'scroll' : 'sweep'
    lineWidthPref.value =
      wf.line_width === 'thin' || wf.line_width === 'thick' ? wf.line_width : 'normal'
  },
  { immediate: true },
)

const appliedFilter = computed<FilterConfig>(() => store.status.filter)

function syncFilterFormFrom(src: FilterConfig): void {
  filterForm.detrend = Boolean(src.detrend)
  filterForm.notch_hz = src.notch_hz ?? null
  filterForm.mode = src.mode ?? 'bandpass'
  filterForm.low_hz = src.low_hz ?? src.highpass_hz ?? null
  filterForm.high_hz = src.high_hz ?? src.lowpass_hz ?? null
  filterForm.order = src.order ?? 4
  filterForm.channel_overrides = cloneOverrides(src.channel_overrides)
}

function filterSignature(f: FilterConfig): string {
  const ovs = f.channel_overrides || {}
  const normOvs = Object.keys(ovs)
    .sort()
    .map((k) => {
      const r = ovs[k]
      return [
        k,
        r.mode,
        r.low_hz ?? null,
        r.high_hz ?? null,
        Boolean(r.detrend),
        r.notch_hz ?? null,
        r.order ?? 4,
      ]
    })
  return JSON.stringify([
    f.mode ?? 'bandpass',
    f.low_hz ?? f.highpass_hz ?? null,
    f.high_hz ?? f.lowpass_hz ?? null,
    Boolean(f.detrend),
    f.notch_hz ?? null,
    f.order ?? 4,
    normOvs,
  ])
}

watch(
  () => filterSignature(store.status.filter),
  () => {
    syncFilterFormFrom(store.status.filter)
  },
  { immediate: true },
)

function sameNullableNum(a: number | string | null | undefined, b: number | string | null | undefined): boolean {
  const na = normalizeNullableFreq(a ?? null)
  const nb = normalizeNullableFreq(b ?? null)
  if (na === null && nb === null) return true
  if (na === null || nb === null) return false
  return Math.abs(na - nb) < 1e-6
}

function rulesEqual(
  a: {
    mode: FilterMode
    low_hz: number | null
    high_hz: number | null
    detrend: boolean
    notch_hz: number | null
  },
  b: {
    mode: FilterMode
    low_hz: number | null
    high_hz: number | null
    detrend: boolean
    notch_hz: number | null
  },
): boolean {
  if (a.mode !== b.mode) return false
  if (Boolean(a.detrend) !== Boolean(b.detrend)) return false
  if (!sameNullableNum(a.notch_hz, b.notch_hz)) return false
  if (a.mode === 'off') return true
  return sameNullableNum(a.low_hz, b.low_hz) && sameNullableNum(a.high_hz, b.high_hz)
}

const isGlobalFilterDirty = computed(() => {
  const cur = appliedFilter.value
  return !rulesEqual(
    {
      mode: filterForm.mode,
      low_hz: normalizeNullableFreq(filterForm.low_hz),
      high_hz: normalizeNullableFreq(filterForm.high_hz),
      detrend: filterForm.detrend,
      notch_hz: filterForm.notch_hz,
    },
    {
      mode: cur.mode ?? 'bandpass',
      low_hz: cur.low_hz ?? cur.highpass_hz ?? null,
      high_hz: cur.high_hz ?? cur.lowpass_hz ?? null,
      detrend: Boolean(cur.detrend),
      notch_hz: cur.notch_hz ?? null,
    },
  )
})

function isChannelOverrideDirty(hwIndex: number): boolean {
  const key = String(hwIndex)
  const draft = filterForm.channel_overrides[key]
  const applied = (appliedFilter.value.channel_overrides || {})[key]
  if (!draft && !applied) return false
  if (!draft || !applied) return true
  return !rulesEqual(
    {
      mode: draft.mode,
      low_hz: normalizeNullableFreq(draft.low_hz),
      high_hz: normalizeNullableFreq(draft.high_hz),
      detrend: Boolean(draft.detrend),
      notch_hz: draft.notch_hz ?? null,
    },
    {
      mode: applied.mode,
      low_hz: applied.low_hz ?? null,
      high_hz: applied.high_hz ?? null,
      detrend: Boolean(applied.detrend),
      notch_hz: applied.notch_hz ?? null,
    },
  )
}

const dirtyOverrideCount = computed(() => {
  const keys = new Set([
    ...Object.keys(filterForm.channel_overrides || {}),
    ...Object.keys(appliedFilter.value.channel_overrides || {}),
  ])
  let n = 0
  for (const k of keys) {
    if (isChannelOverrideDirty(Number(k))) n++
  }
  return n
})

const hasAnyFilterDirty = computed(() => isGlobalFilterDirty.value || dirtyOverrideCount.value > 0)

const appliedGlobalSummary = computed(() => {
  const f = appliedFilter.value
  const parts: string[] = []
  if (f.mode === 'bandpass') {
    parts.push(
      L(
        `带通 ${formatHz(f.low_hz ?? f.highpass_hz ?? null)}–${formatHz(f.high_hz ?? f.lowpass_hz ?? null)} Hz`,
        `BP ${formatHz(f.low_hz ?? f.highpass_hz ?? null)}–${formatHz(f.high_hz ?? f.lowpass_hz ?? null)} Hz`,
      ),
    )
  } else if (f.mode === 'bandstop') {
    parts.push(
      L(
        `带阻 ${formatHz(f.low_hz)}–${formatHz(f.high_hz)} Hz`,
        `BS ${formatHz(f.low_hz)}–${formatHz(f.high_hz)} Hz`,
      ),
    )
  } else {
    parts.push(L('原始 Raw', 'Raw'))
  }
  if (f.notch_hz) parts.push(L(`${formatHz(f.notch_hz)}Hz陷波`, `${formatHz(f.notch_hz)}Hz Notch`))
  if (f.detrend) parts.push(L('去直流', 'Detrend'))
  return parts.join(' · ')
})

const overrideCount = computed(() => Object.keys(appliedFilter.value.channel_overrides || {}).length)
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
      sweep_mode: sweepMode.value,
      line_width: lineWidthPref.value,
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

const channelStreamSignature = computed(() =>
  enabledSlots.value.map((s) => `${s.hw_index}:${s.label}`).join('\u0000'),
)

watch(channelStreamSignature, () => {
  hiddenIndices.value = []
})

function showAllChannels(): void {
  hiddenIndices.value = []
}

function hideAllChannels(): void {
  hiddenIndices.value = enabledSlots.value.map((_, idx) => idx)
}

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
let autoScaleRanges = new Float32Array(0)
let autoScaleScratch = new Float32Array(512)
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
  autoScaleRanges = new Float32Array(chCount)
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
  () => `${store.status.channels.length}:${store.status.display_fs || store.status.fs || 500}`,
  () => {
    const chCount = store.status.channels.length
    if (chCount > 0) {
      initBuffers(chCount, store.status.display_fs || store.status.fs || 500)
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

const LEFT_PAD = 132
const RIGHT_PAD = 14
const TOP_PAD = 14
const BOTTOM_PAD = 24

function formatHz(val: number | null): string {
  if (val === null || !Number.isFinite(val)) return '-'
  return Number.isInteger(val) ? String(val) : val.toFixed(1)
}

function formatRuleBadge(hwIndex: number): { text: string; isOverride: boolean } {
  // Always reflect the actual backend-applied filter, never unapplied draft edits
  const applied = appliedFilter.value
  const ov = (applied.channel_overrides || {})[String(hwIndex)]
  const rule = ov ?? applied
  const isOverride = Boolean(ov)

  if (rule.mode === 'bandpass') {
    const l: number | null = ov ? ov.low_hz : (applied.low_hz ?? applied.highpass_hz ?? null)
    const h: number | null = ov ? ov.high_hz : (applied.high_hz ?? applied.lowpass_hz ?? null)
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
let lastBackingW = 0
let lastBackingH = 0
let lastBackingDpr = 1

function snapHalf(v: number, dpr: number): number {
  return (Math.round(v * dpr) + 0.5) / dpr
}

function snapInt(v: number, dpr: number): number {
  return Math.round(v * dpr) / dpr
}

function syncCanvasBackingStore(): { width: number; height: number; dpr: number } | null {
  const canvas = canvasRef.value
  const container = containerRef.value
  if (!canvas || !container) return null
  const rect = container.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return null
  const dpr = Math.max(1, window.devicePixelRatio || 1)
  const physW = Math.max(1, Math.round(rect.width * dpr))
  const physH = Math.max(1, Math.round(rect.height * dpr))
  if (physW !== lastBackingW || physH !== lastBackingH || dpr !== lastBackingDpr) {
    canvas.width = physW
    canvas.height = physH
    canvas.style.width = `${physW / dpr}px`
    canvas.style.height = `${physH / dpr}px`
    lastBackingW = physW
    lastBackingH = physH
    lastBackingDpr = dpr
  }
  return { width: physW / dpr, height: physH / dpr, dpr }
}

function computeSmoothedAutoRange(chIdx: number, buf: Float32Array, validSamples: number): number {
  const n = Math.min(validSamples, ringLen)
  if (n < 2) return 100
  const stride = Math.max(1, Math.floor(n / 512))
  let count = 0
  let maxAbs = 0
  const startIdx = totalWritten >= ringLen ? writePtr : 0
  for (let i = 0; i < n && count < 512; i += stride) {
    const a = Math.abs(buf[(startIdx + i) % ringLen])
    if (Number.isFinite(a)) {
      autoScaleScratch[count++] = a
      if (a > maxAbs) maxAbs = a
    }
  }
  if (count === 0) return 100
  const view = autoScaleScratch.subarray(0, count)
  view.sort()
  const p98 = view[Math.min(count - 1, Math.floor(count * 0.98))]
  const robust = Math.max(10, Math.min(maxAbs * 1.15, Math.max(p98 * 1.35, 10)))
  const prev = autoScaleRanges[chIdx]
  if (!prev || !Number.isFinite(prev) || prev <= 0) {
    autoScaleRanges[chIdx] = robust
    return robust
  }
  const alpha = robust > prev ? 0.25 : 0.05
  const next = prev + (robust - prev) * alpha
  autoScaleRanges[chIdx] = next
  return next
}

function resolveTraceStrokeWidth(dpr: number, samplesPerPhysPx: number): number {
  const base =
    lineWidthPref.value === 'thin'
      ? 0.85
      : lineWidthPref.value === 'thick'
        ? 1.65
        : 1.15
  const densityScale =
    samplesPerPhysPx > 4 ? 0.78 : samplesPerPhysPx > 2 ? 0.88 : 1.0
  return Math.max(1 / dpr, base * densityScale)
}

function clampLaneY(y: number, laneTop: number, laneBottom: number, laneH: number): number {
  return Math.max(laneTop - laneH, Math.min(laneBottom + laneH, y))
}

function traceDirectRingRange(
  ctx: CanvasRenderingContext2D,
  buf: Float32Array,
  bufStart: number,
  sampleCount: number,
  xStartIdx: number,
  leftPad: number,
  plotW: number,
  centerY: number,
  yScale: number,
  laneTop: number,
  laneBottom: number,
  laneH: number,
): void {
  if (sampleCount < 2) return
  const denom = Math.max(1, ringLen - 1)
  ctx.beginPath()
  for (let i = 0; i < sampleCount; i++) {
    const val = buf[(bufStart + i) % ringLen]
    const x = leftPad + ((xStartIdx + i) / denom) * plotW
    const y = clampLaneY(centerY - val * yScale, laneTop, laneBottom, laneH)
    if (i === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  }
  ctx.stroke()
}

function traceSweepRange(
  ctx: CanvasRenderingContext2D,
  buf: Float32Array,
  idxStart: number,
  idxEnd: number,
  leftPad: number,
  plotW: number,
  physPlotW: number,
  dpr: number,
  centerY: number,
  yScale: number,
  laneTop: number,
  laneBottom: number,
  laneH: number,
): void {
  const segLen = idxEnd - idxStart
  if (segLen < 2) return
  if (ringLen <= physPlotW * 1.5) {
    traceDirectRingRange(
      ctx,
      buf,
      idxStart,
      segLen,
      idxStart,
      leftPad,
      plotW,
      centerY,
      yScale,
      laneTop,
      laneBottom,
      laneH,
    )
    return
  }

  const samplesPerPhysPx = ringLen / physPlotW
  const pxStart = Math.max(0, Math.floor((idxStart / ringLen) * physPlotW))
  const pxEnd = Math.min(physPlotW, Math.ceil((idxEnd / ringLen) * physPlotW))
  if (pxEnd <= pxStart) return

  const minDelta = 0.25 / dpr
  ctx.beginPath()
  let started = false

  for (let px = pxStart; px < pxEnd; px++) {
    const s0 = Math.max(idxStart, Math.floor(px * samplesPerPhysPx))
    const s1 = Math.min(idxEnd, Math.max(s0 + 1, Math.floor((px + 1) * samplesPerPhysPx)))
    if (s1 <= s0) continue

    const firstV = buf[s0]
    const lastV = buf[s1 - 1]
    let minV = firstV
    let maxV = firstV
    let minIdx = s0
    let maxIdx = s0
    for (let s = s0 + 1; s < s1; s++) {
      const v = buf[s]
      if (v < minV) {
        minV = v
        minIdx = s
      }
      if (v > maxV) {
        maxV = v
        maxIdx = s
      }
    }

    const x = leftPad + (px + 0.5) / dpr
    const yFirst = clampLaneY(centerY - firstV * yScale, laneTop, laneBottom, laneH)
    const yLast = clampLaneY(centerY - lastV * yScale, laneTop, laneBottom, laneH)
    const yMin = clampLaneY(centerY - maxV * yScale, laneTop, laneBottom, laneH)
    const yMax = clampLaneY(centerY - minV * yScale, laneTop, laneBottom, laneH)

    if (!started) {
      ctx.moveTo(x, yFirst)
      started = true
    } else {
      ctx.lineTo(x, yFirst)
    }
    if (minIdx <= maxIdx) {
      if (Math.abs(yMax - yFirst) > minDelta) ctx.lineTo(x, yMax)
      if (Math.abs(yMin - yMax) > minDelta) ctx.lineTo(x, yMin)
      if (Math.abs(yLast - yMin) > minDelta) ctx.lineTo(x, yLast)
    } else {
      if (Math.abs(yMin - yFirst) > minDelta) ctx.lineTo(x, yMin)
      if (Math.abs(yMax - yMin) > minDelta) ctx.lineTo(x, yMax)
      if (Math.abs(yLast - yMax) > minDelta) ctx.lineTo(x, yLast)
    }
  }
  if (started) ctx.stroke()
}

function traceScrollWaveform(
  ctx: CanvasRenderingContext2D,
  buf: Float32Array,
  validSamples: number,
  leftPad: number,
  plotW: number,
  physPlotW: number,
  dpr: number,
  centerY: number,
  yScale: number,
  laneTop: number,
  laneBottom: number,
  laneH: number,
): void {
  const oldestPtr = writePtr
  const startRel = Math.max(0, ringLen - validSamples)
  const count = ringLen - startRel
  if (count < 2) return

  if (ringLen <= physPlotW * 1.5) {
    traceDirectRingRange(
      ctx,
      buf,
      (oldestPtr + startRel) % ringLen,
      count,
      startRel,
      leftPad,
      plotW,
      centerY,
      yScale,
      laneTop,
      laneBottom,
      laneH,
    )
    return
  }

  // Global-sample-aligned buckets prevent min/max vertical shimmer while scrolling
  const step = Math.max(2, Math.round(ringLen / physPlotW))
  const windowStartAbs = totalWritten - ringLen
  const firstValidAbs = totalWritten - validSamples
  const alignedStartAbs = Math.floor(firstValidAbs / step) * step
  const minDelta = 0.25 / dpr

  ctx.beginPath()
  let started = false
  for (let bAbs = alignedStartAbs; bAbs < totalWritten; bAbs += step) {
    const sAbs0 = Math.max(firstValidAbs, bAbs)
    const sAbs1 = Math.min(totalWritten, bAbs + step)
    if (sAbs1 <= sAbs0) continue

    const rel0 = sAbs0 - windowStartAbs
    const rel1 = sAbs1 - windowStartAbs
    const firstV = buf[(oldestPtr + rel0) % ringLen]
    const lastV = buf[(oldestPtr + rel1 - 1) % ringLen]
    let minV = firstV
    let maxV = firstV
    let minIdx = rel0
    let maxIdx = rel0
    for (let r = rel0 + 1; r < rel1; r++) {
      const v = buf[(oldestPtr + r) % ringLen]
      if (v < minV) {
        minV = v
        minIdx = r
      }
      if (v > maxV) {
        maxV = v
        maxIdx = r
      }
    }

    const midRel = (rel0 + rel1 - 1) * 0.5
    const x = leftPad + (midRel / Math.max(1, ringLen - 1)) * plotW
    const yFirst = clampLaneY(centerY - firstV * yScale, laneTop, laneBottom, laneH)
    const yLast = clampLaneY(centerY - lastV * yScale, laneTop, laneBottom, laneH)
    const yMin = clampLaneY(centerY - maxV * yScale, laneTop, laneBottom, laneH)
    const yMax = clampLaneY(centerY - minV * yScale, laneTop, laneBottom, laneH)

    if (!started) {
      ctx.moveTo(x, yFirst)
      started = true
    } else {
      ctx.lineTo(x, yFirst)
    }
    if (minIdx <= maxIdx) {
      if (Math.abs(yMax - yFirst) > minDelta) ctx.lineTo(x, yMax)
      if (Math.abs(yMin - yMax) > minDelta) ctx.lineTo(x, yMin)
      if (Math.abs(yLast - yMin) > minDelta) ctx.lineTo(x, yLast)
    } else {
      if (Math.abs(yMin - yFirst) > minDelta) ctx.lineTo(x, yMin)
      if (Math.abs(yMax - yMin) > minDelta) ctx.lineTo(x, yMax)
      if (Math.abs(yLast - yMax) > minDelta) ctx.lineTo(x, yLast)
    }
  }
  if (started) ctx.stroke()
}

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
  const metrics = syncCanvasBackingStore()
  if (!metrics) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const { width, height, dpr } = metrics
  const hairline = 1 / dpr

  ctx.save()
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

  const isLight = store.theme === 'light'
  const palette = isLight ? LIGHT_PALETTE : DARK_PALETTE
  const isSweep = sweepMode.value === 'sweep'

  // Background
  ctx.fillStyle = isLight ? '#ffffff' : '#060a12'
  ctx.fillRect(0, 0, width, height)

  const isCompactCanvas = width < 520
  const leftPad = isCompactCanvas ? 74 : LEFT_PAD
  const rightPad = isCompactCanvas ? 8 : RIGHT_PAD
  const topPad = TOP_PAD
  const bottomPad = BOTTOM_PAD
  const plotW = Math.max(10, width - leftPad - rightPad)
  const plotH = Math.max(10, height - topPad - bottomPad)
  const physPlotW = Math.max(2, Math.round(plotW * dpr))

  const channels = visibleChannels.value
  const startCh = visibleStart.value
  const endCh = visibleEnd.value
  const count = Math.max(1, endCh - startCh)
  const laneH = plotH / count

  // Subtle alternating lane shading for multi-channel readability
  if (channels.length > 0 && ringBuffers.length > 0) {
    ctx.fillStyle = isLight ? 'rgba(148, 163, 184, 0.055)' : 'rgba(148, 163, 184, 0.032)'
    for (let idx = 1; idx < count; idx += 2) {
      const y0 = snapInt(topPad + idx * laneH, dpr)
      const y1 = snapInt(topPad + (idx + 1) * laneH, dpr)
      ctx.fillRect(leftPad, y0, plotW, Math.max(1, y1 - y0))
    }
  }

  // Crisp 1-physical-px vertical time grid lines
  ctx.strokeStyle = isLight ? 'rgba(148, 163, 184, 0.32)' : 'rgba(148, 163, 184, 0.12)'
  ctx.lineWidth = hairline
  ctx.fillStyle = isLight ? '#475569' : '#64748b'
  ctx.font = '11px ui-monospace, SFMono-Regular, monospace'
  ctx.textBaseline = 'top'
  ctx.textAlign = 'left'

  const secStep = windowSec.value >= 10 ? 2 : 1
  for (let s = 0; s <= windowSec.value; s += secStep) {
    const rawX = leftPad + (s / windowSec.value) * plotW
    const x = snapHalf(rawX, dpr)
    ctx.beginPath()
    ctx.moveTo(x, topPad)
    ctx.lineTo(x, topPad + plotH)
    ctx.stroke()
    const timeLabel = isSweep ? `${s}s` : `-${windowSec.value - s}s`
    const tx = s === windowSec.value ? snapInt(rawX - 24, dpr) : snapInt(rawX + 3, dpr)
    ctx.fillText(timeLabel, tx, snapInt(topPad + plotH + 5, dpr))
  }

  if (channels.length === 0 || ringBuffers.length === 0) {
    ctx.fillStyle = isLight ? '#475569' : '#64748b'
    ctx.font = `${isCompactCanvas ? 12 : 14}px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(
      store.isConnected
        ? store.status.channels.length === 0
          ? L('请先在「电极布置」中启用至少 1 个通道', 'Enable at least 1 channel in Electrode Layout')
          : L('已连接，点击「开始信号采集」查看实时波形', 'Connected — click "Start Acquisition" to view live EEG')
        : L('请先选择设备并连接（可用 Mock 体验）', 'Connect a device first (or use Mock Simulator)'),
      snapInt(leftPad + plotW / 2, dpr),
      snapInt(topPad + plotH / 2, dpr),
    )
    ctx.strokeStyle = isLight ? '#cbd5e1' : '#1e293b'
    ctx.lineWidth = hairline
    ctx.strokeRect(snapHalf(leftPad, dpr), snapHalf(topPad, dpr), plotW, plotH)
    ctx.restore()
    return
  }

  const validSamples = Math.min(totalWritten, ringLen)
  const gapSamples = Math.max(2, Math.round(ringLen * 0.025))
  const samplesPerPhysPx = ringLen / physPlotW
  const traceWidth = resolveTraceStrokeWidth(dpr, samplesPerPhysPx)

  // Clip full plot area for grid baselines & triggers
  ctx.save()
  ctx.beginPath()
  ctx.rect(leftPad, topPad, plotW, plotH)
  ctx.clip()

  // Trigger vertical markers
  if (triggerEvents.length > 0 && validSamples > 0) {
    ctx.strokeStyle = isLight ? 'rgba(225, 29, 72, 0.85)' : 'rgba(244, 63, 94, 0.8)'
    ctx.fillStyle = isLight ? '#e11d48' : '#fb7185'
    ctx.lineWidth = hairline
    ctx.font = '10px ui-monospace, SFMono-Regular, monospace'
    ctx.textAlign = 'left'
    ctx.textBaseline = 'top'

    for (const ev of triggerEvents) {
      let x = -1
      if (isSweep) {
        const age = totalWritten - ev.sampleIndex
        if (age < 0 || age >= ringLen - gapSamples) continue
        const pos = ((ev.sampleIndex % ringLen) + ringLen) % ringLen
        x = leftPad + (pos / Math.max(1, ringLen - 1)) * plotW
      } else {
        const windowStartSample = totalWritten - ringLen
        const rel = (ev.sampleIndex - windowStartSample) / ringLen
        if (rel < 0 || rel > 1) continue
        x = leftPad + rel * plotW
      }
      const sx = snapHalf(x, dpr)
      ctx.beginPath()
      ctx.moveTo(sx, topPad)
      ctx.lineTo(sx, topPad + plotH)
      ctx.stroke()
      ctx.fillText(`T${ev.code}`, snapInt(x + 3, dpr), snapInt(topPad + 2, dpr))
    }
  }

  // Track effective half-range per visible lane for label readout
  const laneRanges: number[] = new Array(count).fill(scaleUv.value > 0 ? scaleUv.value : 100)

  // Draw waveforms per visible channel
  for (let idx = 0; idx < count; idx++) {
    const chItem = channels[startCh + idx]
    if (!chItem) continue
    const chIdx = chItem.streamIdx
    const buf = ringBuffers[chIdx]
    if (!buf) continue

    const laneTop = topPad + idx * laneH
    const laneBottom = topPad + (idx + 1) * laneH
    const centerY = laneTop + laneH * 0.5
    const baselineY = snapHalf(centerY, dpr)

    // Crisp 1-physical-px lane baseline
    ctx.strokeStyle = isLight ? 'rgba(203, 213, 225, 0.85)' : 'rgba(51, 65, 85, 0.45)'
    ctx.lineWidth = hairline
    ctx.beginPath()
    ctx.moveTo(leftPad, baselineY)
    ctx.lineTo(leftPad + plotW, baselineY)
    ctx.stroke()

    if (validSamples < 2) continue

    const halfRange =
      scaleUv.value > 0
        ? scaleUv.value
        : computeSmoothedAutoRange(chIdx, buf, validSamples)
    laneRanges[idx] = halfRange

    const yScale = (laneH * 0.44) / halfRange

    // Per-lane clip avoids flat clipping bars on lane edges while preventing cross-lane bleed
    ctx.save()
    ctx.beginPath()
    ctx.rect(leftPad, snapInt(laneTop, dpr), plotW, Math.max(1, snapInt(laneBottom, dpr) - snapInt(laneTop, dpr)))
    ctx.clip()

    ctx.strokeStyle = palette[chItem.hwIndex % palette.length]
    ctx.lineWidth = traceWidth
    ctx.lineJoin = 'round'
    ctx.lineCap = 'round'

    if (isSweep) {
      if (totalWritten < ringLen) {
        traceSweepRange(
          ctx,
          buf,
          0,
          writePtr,
          leftPad,
          plotW,
          physPlotW,
          dpr,
          centerY,
          yScale,
          laneTop,
          laneBottom,
          laneH,
        )
      } else {
        const rightStart = writePtr + gapSamples
        if (rightStart < ringLen) {
          // Left (newest) segment: [0, writePtr)
          traceSweepRange(
            ctx,
            buf,
            0,
            writePtr,
            leftPad,
            plotW,
            physPlotW,
            dpr,
            centerY,
            yScale,
            laneTop,
            laneBottom,
            laneH,
          )
          // Right (older stationary) segment: [rightStart, ringLen)
          traceSweepRange(
            ctx,
            buf,
            rightStart,
            ringLen,
            leftPad,
            plotW,
            physPlotW,
            dpr,
            centerY,
            yScale,
            laneTop,
            laneBottom,
            laneH,
          )
        } else {
          // Wipe gap wrapped around right edge -> single contiguous segment
          const wrappedStart = rightStart - ringLen
          traceSweepRange(
            ctx,
            buf,
            wrappedStart,
            writePtr,
            leftPad,
            plotW,
            physPlotW,
            dpr,
            centerY,
            yScale,
            laneTop,
            laneBottom,
            laneH,
          )
        }
      }
    } else {
      traceScrollWaveform(
        ctx,
        buf,
        validSamples,
        leftPad,
        plotW,
        physPlotW,
        dpr,
        centerY,
        yScale,
        laneTop,
        laneBottom,
        laneH,
      )
    }

    ctx.restore()
  }

  // Sweep cursor bar showing live write head cleanly
  if (isSweep && validSamples > 0) {
    const cursorPos = writePtr === 0 && totalWritten > 0 ? ringLen - 1 : writePtr
    const cursorX = leftPad + (cursorPos / Math.max(1, ringLen - 1)) * plotW
    const snappedCursorX = snapHalf(cursorX, dpr)
    ctx.strokeStyle = isLight ? 'rgba(2, 132, 199, 0.72)' : 'rgba(56, 189, 248, 0.78)'
    ctx.lineWidth = Math.max(hairline, 1.25)
    ctx.beginPath()
    ctx.moveTo(snappedCursorX, topPad)
    ctx.lineTo(snappedCursorX, topPad + plotH)
    ctx.stroke()

    // Small top pointer triangle on cursor
    ctx.fillStyle = isLight ? '#0284c7' : '#38bdf8'
    ctx.beginPath()
    ctx.moveTo(cursorX - 4, topPad)
    ctx.lineTo(cursorX + 4, topPad)
    ctx.lineTo(cursorX, topPad + 6)
    ctx.closePath()
    ctx.fill()
  }

  ctx.restore() // remove plot clip

  // Channel labels, filter tags & effective auto-scale on left gutter (pixel-snapped)
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'right'
  const showAutoScaleTag = scaleUv.value <= 0 && validSamples >= 2
  for (let idx = 0; idx < count; idx++) {
    const chItem = channels[startCh + idx]
    if (!chItem) continue
    const centerY = topPad + (idx + 0.5) * laneH
    const badge = formatRuleBadge(chItem.hwIndex)
    const compactLane = laneH < 28 || isCompactCanvas
    const labelX = snapInt(leftPad - 6, dpr)

    ctx.font = `600 ${isCompactCanvas ? 10 : 11}px ui-monospace, SFMono-Regular, monospace`
    ctx.fillStyle = palette[chItem.hwIndex % palette.length]
    ctx.fillText(
      isCompactCanvas ? `${chItem.hwIndex} ${chItem.label}` : `#${chItem.hwIndex} ${chItem.label}`,
      labelX,
      snapInt(compactLane ? centerY : centerY - 7, dpr),
    )

    if (!compactLane) {
      ctx.font = '10px ui-monospace, SFMono-Regular, monospace'
      ctx.fillStyle = badge.isOverride
        ? isLight
          ? '#d97706'
          : '#fbbf24'
        : '#64748b'
      const scaleSuffix = showAutoScaleTag ? ` · ±${Math.round(laneRanges[idx])}µV` : ''
      const subText = `${badge.isOverride ? '• ' : ''}${badge.text}${scaleSuffix}`
      ctx.fillText(subText, labelX, snapInt(centerY + 7, dpr))
    }
  }

  // Crisp 1-physical-px border around plot
  ctx.strokeStyle = isLight ? '#cbd5e1' : '#1e293b'
  ctx.lineWidth = hairline
  ctx.strokeRect(
    snapHalf(leftPad, dpr),
    snapHalf(topPad, dpr),
    Math.round(plotW * dpr) / dpr,
    Math.round(plotH * dpr) / dpr,
  )

  // Compact top-right scale & mode badge inside plot corner
  const scaleTag =
    scaleUv.value > 0 ? `±${scaleUv.value} µV` : L('自动量程', 'Auto')
  const metaText = `${isSweep ? L('扫描', 'Sweep') : L('滚动', 'Scroll')} · ${windowSec.value}s · ${scaleTag} · ${ringFs}Hz`
  ctx.font = '10px ui-monospace, SFMono-Regular, monospace'
  const textW = ctx.measureText(metaText).width
  const pillW = Math.ceil(textW + 14)
  const pillH = 18
  const pillX = snapInt(leftPad + plotW - pillW - 6, dpr)
  const pillY = snapInt(topPad + 5, dpr)
  ctx.fillStyle = isLight ? 'rgba(248, 250, 252, 0.88)' : 'rgba(15, 23, 42, 0.82)'
  ctx.fillRect(pillX, pillY, pillW, pillH)
  ctx.strokeStyle = isLight ? 'rgba(203, 213, 225, 0.9)' : 'rgba(51, 65, 85, 0.85)'
  ctx.lineWidth = hairline
  ctx.strokeRect(snapHalf(pillX, dpr), snapHalf(pillY, dpr), pillW, pillH)
  ctx.fillStyle = isLight ? '#475569' : '#94a3b8'
  ctx.textAlign = 'right'
  ctx.textBaseline = 'middle'
  ctx.fillText(metaText, snapInt(pillX + pillW - 7, dpr), snapInt(pillY + pillH / 2, dpr))

  ctx.restore()
}

function handleCanvasClick(evt: MouseEvent): void {
  const canvas = canvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  const x = evt.clientX - rect.left
  const y = evt.clientY - rect.top
  const activeLeftPad = rect.width < 520 ? 74 : LEFT_PAD
  if (x > activeLeftPad) return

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
  syncCanvasBackingStore()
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
      return L(`${label}：带阻模式必须同时填写下限和上限频率`, `${label}: Bandstop requires both low and high Hz`)
    }
    if (rule.low_hz < 0.05 || rule.high_hz <= rule.low_hz) {
      return L(`${label}：频率范围须满足 0.05 <= 下限 < 上限`, `${label}: Require 0.05 <= low < high`)
    }
  } else if (rule.mode === 'bandpass') {
    if (rule.low_hz !== null && rule.low_hz < 0.05) {
      return L(`${label}：下限频率须 >= 0.05 Hz`, `${label}: Low cutoff must be >= 0.05 Hz`)
    }
    if (rule.high_hz !== null && rule.high_hz < 0.5) {
      return L(`${label}：上限频率须 >= 0.5 Hz`, `${label}: High cutoff must be >= 0.5 Hz`)
    }
    if (rule.low_hz !== null && rule.high_hz !== null && rule.low_hz >= rule.high_hz) {
      return L(`${label}：下限频率必须小于上限频率`, `${label}: Low cutoff must be less than high cutoff`)
    }
  }
  if (rule.mode !== 'off' && nyq !== null) {
    if ((rule.low_hz !== null && rule.low_hz >= nyq) || (rule.high_hz !== null && rule.high_hz >= nyq)) {
      return L(
        `${label}：频率须小于奈奎斯特安全上限 (${nyq.toFixed(1)} Hz)`,
        `${label}: Cutoff must be below Nyquist limit (${nyq.toFixed(1)} Hz)`,
      )
    }
  }
  return null
}

function flashAppliedBadge(): void {
  filterJustApplied.value = true
  if (appliedBadgeTimer !== null) window.clearTimeout(appliedBadgeTimer)
  appliedBadgeTimer = window.setTimeout(() => {
    filterJustApplied.value = false
    appliedBadgeTimer = null
  }, 2200)
}

function revertFilterDraft(): void {
  filterError.value = null
  syncFilterFormFrom(appliedFilter.value)
}

async function applyFilter(): Promise<boolean> {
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
  const err = validateRule(globalRule, L('全局滤波', 'Global Filter'))
  if (err) {
    filterError.value = err
    return false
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
    const ovErr = validateRule(ov, L(`通道 #${Number(k)}`, `Channel #${Number(k)}`))
    if (ovErr) {
      filterError.value = ovErr
      return false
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
  filterApplying.value = true
  try {
    await store.updateFilter(payload)
    store.patchSettings({ waveform: { filter: payload } })
    autoScaleRanges.fill(0)
    flashAppliedBadge()
    return true
  } catch (exc) {
    filterError.value = (exc as Error).message
    return false
  } finally {
    filterApplying.value = false
  }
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
  const f = appliedFilter.value
  if (f.mode === 'bandpass') {
    return L(
      `只显示 ${formatHz(f.low_hz ?? f.highpass_hz ?? null)}–${formatHz(f.high_hz ?? f.lowpass_hz ?? null)} Hz`,
      `Pass ${formatHz(f.low_hz ?? f.highpass_hz ?? null)}–${formatHz(f.high_hz ?? f.lowpass_hz ?? null)} Hz`,
    )
  }
  if (f.mode === 'bandstop') {
    return L(
      `过滤 ${formatHz(f.low_hz)}–${formatHz(f.high_hz)} Hz`,
      `Stop ${formatHz(f.low_hz)}–${formatHz(f.high_hz)} Hz`,
    )
  }
  return L('关闭（原始）', 'Off (Raw)')
}

onUnmounted(() => {
  if (appliedBadgeTimer !== null) window.clearTimeout(appliedBadgeTimer)
})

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
      <!-- Compact Mobile Quick Bar (visible <= 768px) -->
      <div class="mobile-quick-bar">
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

        <select
          v-model.number="scaleUv"
          class="select select-compact"
          @change="saveWaveformPrefs"
        >
          <option :value="50">±50µV</option>
          <option :value="100">±100µV</option>
          <option :value="200">±200µV</option>
          <option :value="500">±500µV</option>
          <option :value="1000">±1000µV</option>
          <option :value="0">{{ L('自动', 'Auto') }}</option>
        </select>

        <button class="btn btn-sm" :class="{ 'btn-primary': paused }" @click="paused = !paused">
          {{ paused ? L('继续', 'Run') : L('暂停', 'Hold') }}
        </button>

        <button
          class="btn btn-sm"
          :class="{ 'btn-primary': showMobileFilter || hasAnyFilterDirty }"
          @click="showMobileFilter = !showMobileFilter"
        >
          {{ L('滤波', 'Filter') }}{{ hasAnyFilterDirty ? ' •' : '' }}
        </button>

        <button
          class="btn btn-sm"
          :class="{ 'btn-primary': showMobileTools }"
          @click="showMobileTools = !showMobileTools"
        >
          {{ L('更多', 'More') }}
        </button>
      </div>

      <!-- Row 1: Display & Scope Controls -->
      <div class="toolbar-row display-row" :class="{ 'mobile-open': showMobileTools }">
        <div class="tool-group">
          <span class="tool-label">{{ L('时窗', 'Window') }}</span>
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

          <span class="tool-label">{{ L('幅值', 'Scale') }}</span>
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
            <option :value="0">{{ L('自动缩放', 'Auto') }}</option>
          </select>

          <span class="tool-label">{{ L('每页通道', 'Per Page') }}</span>
          <select
            v-model.number="pageSize"
            class="select select-compact"
            @change="saveWaveformPrefs"
          >
            <option :value="8">8</option>
            <option :value="16">16</option>
            <option :value="32">32</option>
          </select>

          <span class="tool-label">{{ L('刷新', 'Mode') }}</span>
          <select
            v-model="sweepMode"
            class="select select-compact"
            :title="L('扫描模式波形静止无拖影；滚动模式连续左移', 'Sweep keeps traces stationary; Scroll slides continuously')"
            @change="saveWaveformPrefs"
          >
            <option value="sweep">{{ L('扫描 (清晰)', 'Sweep (Sharp)') }}</option>
            <option value="scroll">{{ L('滚动', 'Scroll') }}</option>
          </select>

          <span class="tool-label">{{ L('线宽', 'Stroke') }}</span>
          <select
            v-model="lineWidthPref"
            class="select select-compact"
            :title="L('波形线条粗细', 'Waveform trace thickness')"
            @change="saveWaveformPrefs"
          >
            <option value="thin">{{ L('细', 'Thin') }}</option>
            <option value="normal">{{ L('标准', 'Normal') }}</option>
            <option value="thick">{{ L('粗', 'Thick') }}</option>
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
          <button class="btn btn-sm" :class="{ 'btn-primary': paused }" @click="paused = !paused">
            {{ paused ? L('继续刷新', 'Resume') : L('暂停冻结', 'Freeze') }}
          </button>

          <button
            v-if="enabledSlots.length > 0"
            class="btn btn-sm"
            :class="{ 'btn-primary': showChannelPicker }"
            @click="showChannelPicker = !showChannelPicker"
          >
            {{ L('显示通道', 'Channels') }} ({{ visibleChannels.length }}/{{ enabledSlots.length }})
          </button>

          <span class="fps-badge mono">{{ renderFps }} FPS</span>
        </div>
      </div>

      <!-- Row 2: Dedicated Real-time Filter Bar -->
      <div class="toolbar-row filter-row" :class="{ dirty: hasAnyFilterDirty, 'mobile-open': showMobileFilter }">
        <div class="tool-group">
          <span class="filter-bar-title">{{ L('实时滤波', 'Live Filter') }}</span>

          <select
            v-model="filterForm.mode"
            class="select select-compact"
            :title="L('全局频段滤波模式（切换后立即生效）', 'Global filter mode (applies immediately)')"
            @change="handleModeChange"
          >
            <option value="bandpass">{{ L('只显示范围 (带通)', 'Bandpass (Keep)') }}</option>
            <option value="bandstop">{{ L('过滤该范围 (带阻)', 'Bandstop (Remove)') }}</option>
            <option value="off">{{ L('频段滤波: 关', 'Filter: Off') }}</option>
          </select>

          <div
            class="freq-range"
            :class="{
              disabled: filterForm.mode === 'off',
              dirty: isGlobalFilterDirty && filterForm.mode !== 'off',
            }"
          >
            <input
              v-model.number="filterForm.low_hz"
              type="number"
              step="0.5"
              min="0.05"
              class="input freq-input mono"
              :placeholder="L('下限', 'Low')"
              :disabled="filterForm.mode === 'off'"
              :title="L('频率下限 (Hz)，修改后按 Enter 或点击右侧「应用」生效', 'Low cutoff (Hz); press Enter or click Apply')"
              @input="filterError = null"
              @keyup.enter="applyFilter"
            />
            <span class="freq-sep">–</span>
            <input
              v-model.number="filterForm.high_hz"
              type="number"
              step="0.5"
              min="0.5"
              class="input freq-input mono"
              :placeholder="L('上限', 'High')"
              :disabled="filterForm.mode === 'off'"
              :title="L('频率上限 (Hz)，修改后按 Enter 或点击右侧「应用」生效', 'High cutoff (Hz); press Enter or click Apply')"
              @input="filterError = null"
              @keyup.enter="applyFilter"
            />
            <span class="freq-unit">Hz</span>
          </div>

          <template v-if="hasAnyFilterDirty">
            <button
              class="btn btn-primary btn-sm apply-filter-btn"
              :disabled="filterApplying"
              :title="L('应用当前修改的滤波范围（快捷键 Enter）', 'Apply filter changes (Enter)')"
              @click="applyFilter"
            >
              {{ filterApplying ? L('应用中…', 'Applying…') : L('应用滤波 (Enter)', 'Apply (Enter)') }}
            </button>
            <button
              class="btn btn-sm"
              :disabled="filterApplying"
              :title="L('放弃未应用的修改，还原为当前生效参数', 'Discard edits and restore active filter')"
              @click="revertFilterDraft"
            >
              {{ L('撤销', 'Revert') }}
            </button>
          </template>
          <span
            v-else
            class="filter-applied-pill"
            :class="{ flash: filterJustApplied }"
            :title="
              L(
                `当前后端正在生效：${appliedGlobalSummary}（预设/模式/去直流/陷波自动即时生效；频率范围修改后点击应用或按 Enter 生效）`,
                `Active in backend: ${appliedGlobalSummary} (presets/mode/detrend/notch apply instantly; click Apply or press Enter after editing Hz)`,
              )
            "
          >
            ✓ {{ filterJustApplied ? L('已应用生效', 'Applied') : L('已生效', 'Active') }}
          </span>

          <select
            v-model="presetChoice"
            class="select select-compact"
            :title="L('选择常用脑电频段预设（选择后自动立即应用）', 'Quick EEG band preset (applies immediately)')"
            @change="handlePresetSelect"
          >
            <option value="">{{ L('快捷预设…', 'Presets…') }}</option>
            <option
              v-for="p in FILTER_PRESETS"
              :key="p.id"
              :value="p.id"
            >
              {{ L(p.labelZh, p.labelEn) }}
            </option>
          </select>

          <label class="chk" :title="L('实时去除慢漂移/直流偏置（勾选即生效）', 'Remove DC offset / slow drift (applies immediately)')">
            <input v-model="filterForm.detrend" type="checkbox" @change="applyFilter" />
            {{ L('去直流', 'Detrend') }}
          </label>

          <select
            v-model="filterForm.notch_hz"
            class="select select-compact"
            :title="L('工频陷波（选择即生效）', 'Powerline notch filter (applies immediately)')"
            @change="applyFilter"
          >
            <option :value="null">{{ L('陷波: 关', 'Notch: Off') }}</option>
            <option :value="50">{{ L('陷波: 50Hz', 'Notch: 50Hz') }}</option>
            <option :value="60">{{ L('陷波: 60Hz', 'Notch: 60Hz') }}</option>
          </select>

          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': showFilterPanel || overrideCount > 0 }"
            :title="L('为各个通道设置独立滤波范围', 'Configure per-channel filter rules')"
            @click="showFilterPanel = !showFilterPanel"
          >
            {{ L('通道滤波', 'Per-Ch') }}{{ overrideCount > 0 ? ` (${overrideCount})` : '' }}
          </button>
        </div>

        <span
          class="filter-live-summary mono"
          :title="
            L(
              `当前实际生效的全局滤波：${appliedGlobalSummary}；仅影响实时预览，BDF 始终录制原始数据`,
              `Active global filter: ${appliedGlobalSummary}; preview only — BDF always records raw data`,
            )
          "
        >
          <template v-if="hasAnyFilterDirty">
            {{ L('待应用 · 当前生效:', 'Pending · Active:') }} {{ appliedGlobalSummary }}
          </template>
          <template v-else>
            {{ L('当前:', 'Active:') }} {{ appliedGlobalSummary }} · {{ L('BDF存原始', 'BDF Raw') }}
          </template>
        </span>
      </div>
    </div>

    <div v-if="filterError" class="filter-error-bar">
      {{ filterError }}
    </div>

    <div v-if="showFilterPanel" class="channel-filter-panel">
      <div class="panel-header">
        <div class="panel-title-wrap">
          <span class="panel-title">{{ L('每通道独立滤波', 'Per-Channel Filter') }}</span>
          <span class="panel-hint">
            {{
              L(
                '提示：仅影响实时波形浏览（点击波形左侧通道标签也可快速定位），BDF 录制始终保存原始数据。',
                'Preview only (tap channel labels on the left to jump here). BDF recording always saves raw signals.',
              )
            }}
          </span>
        </div>
        <div class="panel-actions">
          <button
            v-if="dirtyOverrideCount > 0"
            class="btn btn-primary btn-sm"
            :disabled="filterApplying"
            @click="applyFilter"
          >
            {{ L(`应用通道改动 (${dirtyOverrideCount})`, `Apply (${dirtyOverrideCount})`) }}
          </button>
          <button
            v-if="dirtyOverrideCount > 0"
            class="btn btn-sm"
            :disabled="filterApplying"
            @click="revertFilterDraft"
          >
            {{ L('撤销', 'Revert') }}
          </button>
          <button
            class="btn btn-sm"
            :disabled="overrideCount === 0 && Object.keys(filterForm.channel_overrides).length === 0"
            @click="clearAllOverrides"
          >
            {{ L('全部重置为全局', 'Reset All') }}
          </button>
          <button class="btn btn-sm" @click="showFilterPanel = false">{{ L('关闭', 'Close') }}</button>
        </div>
      </div>

      <div v-if="enabledSlots.length === 0" class="panel-empty">
        {{ L('连接设备并启用通道后，即可针对每个通道独立设置滤波频率范围。', 'Connect a device and enable channels to configure per-channel filters.') }}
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
          <span class="ch-badge mono">#{{ slot.hw_index }} {{ slot.label }}</span>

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
            <option value="inherit">{{ L('跟随全局', 'Inherit Global') }}</option>
            <option value="bandpass">{{ L('只显示范围 (带通)', 'Bandpass') }}</option>
            <option value="bandstop">{{ L('过滤该范围 (带阻)', 'Bandstop') }}</option>
            <option value="off">{{ L('关闭 (直通 Raw)', 'Off (Raw)') }}</option>
          </select>

          <template v-if="filterForm.channel_overrides[String(slot.hw_index)]">
            <div
              v-if="filterForm.channel_overrides[String(slot.hw_index)].mode !== 'off'"
              class="freq-range"
              :class="{ dirty: isChannelOverrideDirty(slot.hw_index) }"
            >
              <input
                v-model.number="filterForm.channel_overrides[String(slot.hw_index)].low_hz"
                type="number"
                step="0.5"
                min="0.05"
                class="input freq-input mono"
                @input="filterError = null"
                @keyup.enter="applyFilter"
              />
              <span class="freq-sep">–</span>
              <input
                v-model.number="filterForm.channel_overrides[String(slot.hw_index)].high_hz"
                type="number"
                step="0.5"
                min="0.5"
                class="input freq-input mono"
                @input="filterError = null"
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
              {{ L('去直流', 'Detrend') }}
            </label>

            <select
              v-model="filterForm.channel_overrides[String(slot.hw_index)].notch_hz"
              class="select select-compact"
              @change="applyFilter"
            >
              <option :value="null">{{ L('陷波: 关', 'Notch: Off') }}</option>
              <option :value="50">{{ L('50Hz 陷波', '50Hz Notch') }}</option>
              <option :value="60">{{ L('60Hz 陷波', '60Hz Notch') }}</option>
            </select>

            <button
              v-if="isChannelOverrideDirty(slot.hw_index)"
              class="btn btn-primary btn-sm"
              :disabled="filterApplying"
              @click.stop="applyFilter"
            >
              {{ L('应用', 'Apply') }}
            </button>
            <span v-else class="ch-applied-tag">✓ {{ L('已生效', 'Active') }}</span>

            <button
              class="btn btn-sm"
              @click.stop="resetChannelOverride(slot.hw_index)"
            >
              {{ L('重置', 'Reset') }}
            </button>
          </template>

          <span v-else class="inherit-summary mono">
            {{ describeGlobalRule() }}
            <template v-if="appliedFilter.notch_hz"> · {{ L(`${appliedFilter.notch_hz}Hz陷波`, `${appliedFilter.notch_hz}Hz Notch`) }}</template>
            <template v-if="appliedFilter.detrend"> · {{ L('去直流', 'Detrend') }}</template>
          </span>
        </div>
      </div>
    </div>

    <div v-if="showChannelPicker && enabledSlots.length > 0" class="picker-bar">
      <button class="btn btn-sm" @click="showAllChannels">{{ L('全部显示', 'Show All') }}</button>
      <button class="btn btn-sm" @click="hideAllChannels">{{ L('全部隐藏', 'Hide All') }}</button>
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
        #{{ slot.hw_index }} {{ slot.label }}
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
  flex-direction: column;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
}

.mobile-quick-bar {
  display: none;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  overflow-x: auto;
  scrollbar-width: none;
}

.mobile-quick-bar::-webkit-scrollbar {
  display: none;
}

.toolbar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 12px;
}

.filter-row {
  background: var(--bg-elevated);
  border-top: 1px solid var(--border);
  transition: background-color 0.2s ease, border-color 0.2s ease;
}

.filter-row.dirty {
  background: var(--notice-warn-bg);
}

.filter-bar-title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--text-secondary);
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--bg-input);
  border: 1px solid var(--border);
}

.tool-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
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
  padding: 1px 4px;
  border-radius: 6px;
  border: 1px solid transparent;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.freq-range.dirty {
  border-color: var(--warning);
  background: rgba(245, 158, 11, 0.12);
}

.freq-range.disabled {
  opacity: 0.5;
}

.freq-input {
  width: 60px;
  padding: 3px 6px;
  font-size: 12px;
}

.apply-filter-btn {
  font-weight: 600;
  box-shadow: 0 0 0 1px rgba(14, 165, 233, 0.35);
}

.filter-applied-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--pill-signal-bg);
  color: var(--ok-text);
  white-space: nowrap;
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}

.filter-applied-pill.flash {
  box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.28);
}

.filter-live-summary {
  font-size: 11px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.filter-row.dirty .filter-live-summary {
  color: var(--warn-text);
  font-weight: 600;
}

.ch-applied-tag {
  font-size: 11px;
  font-weight: 600;
  color: var(--ok-text);
  white-space: nowrap;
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
  overflow: hidden;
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
  position: absolute;
  top: 0;
  left: 0;
  display: block;
}

@media (max-width: 768px) {
  .mobile-quick-bar {
    display: flex;
  }

  .display-row,
  .filter-row {
    display: none;
    padding: 8px;
    border-top: 1px solid var(--border);
  }

  .display-row.mobile-open,
  .filter-row.mobile-open {
    display: flex;
  }

  .filter-live-summary {
    white-space: normal;
    width: 100%;
  }

  .channel-filter-list {
    max-height: 180px;
  }
}
</style>
