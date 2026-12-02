<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import type { BinaryWaveFrame } from '../api/client'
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
const hiddenIndices = ref<number[]>([])

const filterForm = reactive({
  detrend: store.settings.waveform.filter.detrend,
  notch_hz: store.settings.waveform.filter.notch_hz as number | null,
  highpass_hz: store.settings.waveform.filter.highpass_hz as number | null,
  lowpass_hz: store.settings.waveform.filter.lowpass_hz as number | null,
})

watch(
  () => store.settings.waveform,
  (wf) => {
    windowSec.value = wf.window_sec
    scaleUv.value = wf.scale_uv
    pageSize.value = wf.page_size
    filterForm.detrend = wf.filter.detrend
    filterForm.notch_hz = wf.filter.notch_hz
    filterForm.highpass_hz = wf.filter.highpass_hz
    filterForm.lowpass_hz = wf.filter.lowpass_hz
  },
  { immediate: true, deep: true },
)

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

  const leftPad = 94
  const rightPad = 14
  const topPad = 12
  const bottomPad = 24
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

  // Channel labels on left gutter
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'right'
  ctx.font = '11px ui-monospace, SFMono-Regular, monospace'
  for (let idx = 0; idx < count; idx++) {
    const chItem = channels[startCh + idx]
    if (!chItem) continue
    const centerY = topPad + (idx + 0.5) * laneH
    ctx.fillStyle = palette[chItem.hwIndex % palette.length]
    ctx.fillText(`#${chItem.hwIndex + 1} ${chItem.label}`, leftPad - 8, centerY)
  }

  // Border around plot
  ctx.strokeStyle = isLight ? '#cbd5e1' : '#1e293b'
  ctx.lineWidth = 1
  ctx.strokeRect(leftPad, topPad, plotW, plotH)

  ctx.restore()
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

async function applyFilter(): Promise<void> {
  const payload = {
    detrend: filterForm.detrend,
    notch_hz: filterForm.notch_hz,
    highpass_hz: filterForm.highpass_hz,
    lowpass_hz: filterForm.lowpass_hz,
  }
  store.patchSettings({ waveform: { filter: payload } })
  await store.updateFilter(payload)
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

        <select
          v-model="filterForm.highpass_hz"
          class="select select-compact"
          @change="applyFilter"
        >
          <option :value="null">高通: 关</option>
          <option :value="0.5">高通: 0.5Hz</option>
          <option :value="1">高通: 1Hz</option>
          <option :value="2">高通: 2Hz</option>
        </select>

        <select
          v-model="filterForm.lowpass_hz"
          class="select select-compact"
          @change="applyFilter"
        >
          <option :value="null">低通: 关</option>
          <option :value="30">低通: 30Hz</option>
          <option :value="45">低通: 45Hz</option>
          <option :value="70">低通: 70Hz</option>
          <option :value="100">低通: 100Hz</option>
        </select>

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
      <canvas ref="canvasRef" class="scope-canvas" />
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
