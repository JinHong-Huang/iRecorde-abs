<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { findElectrodeCoord } from '../data/montage1020'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'
import ScalpMontage from './ScalpMontage.vue'

const store = useSessionStore()
const { L } = useI18n()
const viewMode = ref<'scalp' | 'grid'>(store.settings.impedance.view_mode)

watch(
  () => store.settings.impedance,
  (imp) => {
    viewMode.value = imp.view_mode
  },
  { immediate: true, deep: true },
)

function setViewMode(mode: 'scalp' | 'grid'): void {
  viewMode.value = mode
  store.patchSettings({ impedance: { view_mode: mode } })
}

// 200ms local ticker to keep relative refresh age and progress bar smooth
const nowMs = ref<number>(Date.now())
let tickTimer: number | null = null
let flashTimer: number | null = null
const isFlashing = ref(false)

onMounted(() => {
  tickTimer = window.setInterval(() => {
    nowMs.value = Date.now()
  }, 200)
})

onUnmounted(() => {
  if (tickTimer !== null) window.clearInterval(tickTimer)
  if (flashTimer !== null) window.clearTimeout(flashTimer)
})

watch(
  () => store.impedance.frameSeq,
  (seq, prevSeq) => {
    if (seq > 0 && seq !== prevSeq && store.isImpedance) {
      nowMs.value = Date.now()
      isFlashing.value = true
      if (flashTimer !== null) window.clearTimeout(flashTimer)
      flashTimer = window.setTimeout(() => {
        isFlashing.value = false
        flashTimer = null
      }, 450)
    }
  },
)

function formatClock(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return '--'
  const d = new Date(ms)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

function formatAgeSec(ms: number): string {
  const sec = Math.max(0, ms) / 1000
  if (sec < 60) return L(`${sec.toFixed(1)} 秒`, `${sec.toFixed(1)}s`)
  const min = Math.floor(sec / 60)
  const rem = Math.floor(sec % 60)
  return L(`${min} 分 ${rem} 秒`, `${min}m ${rem}s`)
}

function formatKOhm(ohm: number): string {
  const k = ohm / 1000
  if (k >= 1000) return `${(k / 1000).toFixed(2)} MΩ`
  return `${k.toFixed(1)} kΩ`
}

const enabledSlots = computed(() => {
  if (store.status.channel_layout.length > 0) {
    return store.status.channel_layout.filter((s) => s.enabled)
  }
  return store.status.channels.map((name, idx) => ({
    hw_index: idx,
    label: name,
    enabled: true,
  }))
})

const imp = computed(() => store.impedance)

const elapsedSinceLastFrameMs = computed(() => {
  if (imp.value.hasFrame && imp.value.lastFrameMs !== null) {
    const refTime = store.isImpedance ? nowMs.value : imp.value.stoppedAtMs ?? nowMs.value
    return Math.max(0, refTime - imp.value.lastFrameMs)
  }
  return null
})

const waitingElapsedMs = computed(() => {
  if (!store.isImpedance || imp.value.hasFrame) return 0
  const start = imp.value.startedMs ?? nowMs.value
  return Math.max(0, nowMs.value - start)
})

const isStale = computed(() => {
  if (!store.isImpedance) return false
  if (!store.wsConnected) return true
  const threshold = imp.value.staleThresholdMs
  if (imp.value.hasFrame && elapsedSinceLastFrameMs.value !== null) {
    return elapsedSinceLastFrameMs.value >= threshold
  }
  return waitingElapsedMs.value >= threshold
})

const isWaitingFirstFrame = computed(() => store.isImpedance && !imp.value.hasFrame)

type ChannelCardLevel = 'good' | 'ok' | 'warn' | 'bad' | 'open' | 'pending' | 'idle'

const items = computed(() => {
  const vals = imp.value.values
  const prevVals = imp.value.prevValues
  const stats = imp.value.statuses
  const waiting = isWaitingFirstFrame.value
  return enabledSlots.value.map((slot, idx) => {
    const ohm = idx < vals.length ? vals[idx] : null
    const prevOhm = idx < prevVals.length ? prevVals[idx] : null
    const rawStatus = idx < stats.length ? stats[idx] : undefined

    let level: ChannelCardLevel = 'idle'
    let badge = L('未开始', 'Idle')
    let label = L('未开始检测', 'Not started')
    let deltaText = ''
    let deltaDir: 'down' | 'up' | 'flat' | '' = ''
    let changed = false

    if (ohm !== null && Number.isFinite(ohm)) {
      const kOhm = ohm / 1000
      label = formatKOhm(ohm)
      if (kOhm < 10) {
        level = 'good'
        badge = L('良好', 'Good')
      } else if (kOhm < 30) {
        level = 'ok'
        badge = L('达标', 'Pass')
      } else if (kOhm < 50) {
        level = 'warn'
        badge = L('一般', 'Fair')
      } else {
        level = 'bad'
        badge = L('偏高', 'High')
      }
      if (prevOhm !== null && Number.isFinite(prevOhm)) {
        const diffK = (ohm - prevOhm) / 1000
        if (Math.abs(diffK) >= 0.1) {
          changed = true
          deltaDir = diffK < 0 ? 'down' : 'up'
          deltaText = `${diffK < 0 ? '↓' : '↑'} ${Math.abs(diffK).toFixed(1)}`
        } else {
          deltaDir = 'flat'
          deltaText = '—'
        }
      }
    } else if (rawStatus === 'pending' || waiting) {
      level = 'pending'
      badge = L('等待中', 'Waiting')
      label = L('等待首帧…', 'Waiting…')
    } else if (rawStatus === 'open') {
      level = 'open'
      badge = L('未接触', 'Open')
      label = L('未检测到 (开路)', 'Not detected (Open)')
      if (prevOhm !== null && Number.isFinite(prevOhm)) {
        changed = true
      }
    }

    return {
      index: idx,
      hwIndex: slot.hw_index,
      name: slot.label,
      level,
      badge,
      label,
      deltaText,
      deltaDir,
      changed,
      isScalp: findElectrodeCoord(slot.label) !== null,
    }
  })
})

const auxItems = computed(() => items.value.filter((item) => !item.isScalp))

const summary = computed(() => {
  let good = 0
  let ok = 0
  let warn = 0
  let bad = 0
  let open = 0
  let pending = 0
  let idle = 0
  for (const item of items.value) {
    if (item.level === 'good') good++
    else if (item.level === 'ok') ok++
    else if (item.level === 'warn') warn++
    else if (item.level === 'bad') bad++
    else if (item.level === 'open') open++
    else if (item.level === 'pending') pending++
    else idle++
  }
  const qualified = good + ok
  const detected = qualified + warn + bad
  const total = items.value.length
  return { good, ok, warn, bad, open, pending, idle, qualified, detected, total }
})

type BannerTone = 'live' | 'waiting' | 'warn' | 'error' | 'idle'

const banner = computed<{
  tone: BannerTone
  pill: string
  headline: string
  subline: string
  scalpBadge: string
}>(() => {
  const { detected, open, total } = summary.value
  const expectedSec = (imp.value.expectedRefreshMs / 1000).toFixed(1)

  if (store.isImpedance) {
    if (!store.wsConnected) {
      return {
        tone: 'error',
        pill: L('连接断开', 'Disconnected'),
        headline: L('实时通道已断开，阻抗数据暂停刷新', 'WebSocket disconnected; impedance updates paused'),
        subline: L('正在等待 WebSocket 自动重连…', 'Waiting for WebSocket auto-reconnect…'),
        scalpBadge: L('连接断开 · 暂停刷新', 'Disconnected · Paused'),
      }
    }
    if (isStale.value) {
      const waitMs = imp.value.hasFrame
        ? (elapsedSinceLastFrameMs.value ?? 0)
        : waitingElapsedMs.value
      if (!imp.value.hasFrame) {
        return {
          tone: 'error',
          pill: L('首帧超时', 'First Frame Timeout'),
          headline: L(
            `已等待 ${formatAgeSec(waitMs)} 仍未收到设备阻抗数据`,
            `No impedance data received after ${formatAgeSec(waitMs)}`,
          ),
          subline: L(
            `后台已轮询 ${imp.value.pollSeq} 次，请检查设备供电、通信链路或重启阻抗检测`,
            `Polled ${imp.value.pollSeq} times; check power, link, or restart impedance check`,
          ),
          scalpBadge: L(`首帧超时（${formatAgeSec(waitMs)}）`, `Timeout (${formatAgeSec(waitMs)})`),
        }
      }
      return {
        tone: 'error',
        pill: L('刷新超时', 'Refresh Stale'),
        headline: L(
          `已 ${formatAgeSec(waitMs)} 未收到设备新数据，当前显示为旧值`,
          `No fresh update for ${formatAgeSec(waitMs)}; showing previous values`,
        ),
        subline: L(
          `正常刷新约 ${expectedSec} 秒/次；请检查设备连接状态或电池电量`,
          `Expected refresh ~${expectedSec}s/frame; check device link or battery`,
        ),
        scalpBadge: L(`刷新超时（${formatAgeSec(waitMs)}未更新）`, `Stale (${formatAgeSec(waitMs)})`),
      }
    }
    if (!imp.value.hasFrame) {
      return {
        tone: 'waiting',
        pill: L('等待首帧', 'Waiting'),
        headline: L(
          `正在检测 · 等待设备返回首帧阻抗数据（已等待 ${formatAgeSec(waitingElapsedMs.value)}）`,
          `Measuring · Waiting for first impedance frame (${formatAgeSec(waitingElapsedMs.value)})`,
        ),
        subline: L(
          `硬件计算窗口约需 ${expectedSec} 秒，后台已轮询 ${imp.value.pollSeq} 次`,
          `Hardware window ~${expectedSec}s · Polled ${imp.value.pollSeq} time(s)`,
        ),
        scalpBadge: L(`等待首帧 · ${formatAgeSec(waitingElapsedMs.value)}`, `Waiting · ${formatAgeSec(waitingElapsedMs.value)}`),
      }
    }
    if (detected === 0 && total > 0) {
      return {
        tone: 'warn',
        pill: L('未检测到接触', 'No Contact'),
        headline: L(
          `设备已正常刷新，但未检测到有效电极接触（0 / ${total} 通道有效）`,
          `Device refreshing, but 0 / ${total} channels have valid contact`,
        ),
        subline: L(
          '全部通道均处于开路状态，请检查电极帽佩戴、导电膏以及参考/接地电极连接',
          'All channels open-circuit; check cap fit, gel, and Ref/GND electrodes',
        ),
        scalpBadge: L(`已刷新 · 0/${total} 有效接触`, `Live · 0/${total} contact`),
      }
    }
    return {
      tone: 'live',
      pill: L('实时刷新中', 'Live'),
      headline:
        open > 0
          ? L(
              `已检测到 ${detected} / ${total} 通道接触（${open} 通道未接触/开路）`,
              `Detected ${detected} / ${total} channels (${open} open / lead-off)`,
            )
          : L(
              `全部 ${detected} / ${total} 通道均已检测到有效接触`,
              `All ${detected} / ${total} channels detected`,
            ),
      subline:
        summary.value.good === total && total > 0
          ? L('所有通道阻抗均为良好 (<10 kΩ)，可以直接开始信号采集', 'All channels Good (<10 kΩ) — ready to acquire')
          : summary.value.qualified === total && total > 0
            ? L(
                `所有通道阻抗均已达标 (<30 kΩ：良好 ${summary.value.good} · 达标 ${summary.value.ok})，可以开始信号采集`,
                `All channels passed (<30 kΩ: Good ${summary.value.good} · Pass ${summary.value.ok}) — ready to acquire`,
              )
            : L(
                `达标 (<30 kΩ) ${summary.value.qualified}/${total} · 良好 ${summary.value.good} · 微绿 ${summary.value.ok} · 一般 ${summary.value.warn} · 偏高 ${summary.value.bad}${open > 0 ? ` · 开路 ${open}` : ''}`,
                `Pass (<30 kΩ) ${summary.value.qualified}/${total} · Good ${summary.value.good} · Pass ${summary.value.ok} · Fair ${summary.value.warn} · High ${summary.value.bad}${open > 0 ? ` · Open ${open}` : ''}`,
              ),
      scalpBadge: L(
        `实时 · 已测 ${detected}/${total} · 第 ${imp.value.frameSeq} 次`,
        `Live · ${detected}/${total} · #${imp.value.frameSeq}`,
      ),
    }
  }

  if (imp.value.hasFrame) {
    const snapTime = formatClock(imp.value.lastFrameMs)
    return {
      tone: 'idle',
      pill: L('已停止（快照）', 'Stopped (Snapshot)'),
      headline: L(
        `阻抗检测已停止 · 当前保留 ${snapTime} 的最后一次结果`,
        `Impedance stopped · Showing snapshot from ${snapTime}`,
      ),
      subline: L(
        `该快照中已检测到 ${detected} / ${total} 通道${open > 0 ? `，${open} 通道开路` : ''}（共刷新 ${imp.value.frameSeq} 次）`,
        `Snapshot: ${detected} / ${total} detected${open > 0 ? `, ${open} open` : ''} (${imp.value.frameSeq} refreshes)`,
      ),
      scalpBadge: L(`已停止 · ${snapTime} 快照`, `Stopped · ${snapTime}`),
    }
  }

  return {
    tone: 'idle',
    pill: L('未开始', 'Idle'),
    headline: L('尚未启动阻抗检测', 'Impedance check not started'),
    subline: L(
      '点击右上角「开始阻抗检测」后，系统将持续监测电极接触状态并实时显示刷新进度',
      'Click "Start Impedance" to monitor electrode contact and live refresh status',
    ),
    scalpBadge: '',
  }
})

const refreshAgeLabel = computed(() => {
  if (store.isImpedance) {
    if (!imp.value.hasFrame) {
      return L(
        `尚未收到首帧（等待 ${formatAgeSec(waitingElapsedMs.value)}）`,
        `Waiting first frame (${formatAgeSec(waitingElapsedMs.value)})`,
      )
    }
    const age = elapsedSinceLastFrameMs.value ?? 0
    return L(
      `${formatAgeSec(age)}前 (${formatClock(imp.value.lastFrameMs)})`,
      `${formatAgeSec(age)} ago (${formatClock(imp.value.lastFrameMs)})`,
    )
  }
  if (imp.value.hasFrame && imp.value.lastFrameMs !== null) {
    return L(`${formatClock(imp.value.lastFrameMs)}（已停止）`, `${formatClock(imp.value.lastFrameMs)} (Stopped)`)
  }
  return '--'
})

const refreshProgressPct = computed(() => {
  if (!store.isImpedance) return 0
  const elapsed = imp.value.hasFrame
    ? (elapsedSinceLastFrameMs.value ?? 0)
    : waitingElapsedMs.value
  const expected = Math.max(250, imp.value.expectedRefreshMs)
  return Math.min(100, Math.round((elapsed / expected) * 100))
})

const progressTone = computed<'normal' | 'delay' | 'stale'>(() => {
  if (isStale.value) return 'stale'
  const elapsed = imp.value.hasFrame
    ? (elapsedSinceLastFrameMs.value ?? 0)
    : waitingElapsedMs.value
  if (elapsed > imp.value.expectedRefreshMs * 1.35) return 'delay'
  return 'normal'
})
</script>

<template>
  <div class="impedance-view">
    <div class="imp-header">
      <div class="legend">
        <span class="legend-item"><span class="dot good" /> {{ L('良好 (<10 kΩ)', 'Good (<10 kΩ)') }}: <strong>{{ summary.good }}</strong></span>
        <span class="legend-item"><span class="dot ok" /> {{ L('达标 (10–30 kΩ)', 'Pass (10–30 kΩ)') }}: <strong>{{ summary.ok }}</strong></span>
        <span class="legend-item"><span class="dot warn" /> {{ L('一般 (30–50 kΩ)', 'Fair (30–50 kΩ)') }}: <strong>{{ summary.warn }}</strong></span>
        <span class="legend-item"><span class="dot bad" /> {{ L('偏高 (≥50 kΩ)', 'High (≥50 kΩ)') }}: <strong>{{ summary.bad }}</strong></span>
        <span class="legend-item"><span class="dot open" /> {{ L('未接触/开路', 'Open') }}: <strong>{{ summary.open }}</strong></span>
        <span v-if="summary.pending > 0" class="legend-item">
          <span class="dot pending" /> {{ L('等待首帧', 'Waiting') }}: <strong>{{ summary.pending }}</strong>
        </span>
        <span v-if="summary.idle > 0 && !store.isImpedance && !imp.hasFrame" class="legend-item">
          <span class="dot idle" /> {{ L('未开始', 'Idle') }}: <strong>{{ summary.idle }}</strong>
        </span>
      </div>
      <div class="imp-actions">
        <div class="seg-group">
          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': viewMode === 'scalp' }"
            @click="setViewMode('scalp')"
          >
            {{ L('标准头皮分布图', 'Scalp Map') }}
          </button>
          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': viewMode === 'grid' }"
            @click="setViewMode('grid')"
          >
            {{ L('卡片列表', 'Card Grid') }}
          </button>
        </div>

        <button
          v-if="!store.isImpedance"
          class="btn btn-primary btn-sm"
          :disabled="!store.isConnected || !store.status.capabilities?.supports_impedance || store.busy"
          @click="store.startImpedance()"
        >
          {{ L('开始阻抗检测', 'Start Impedance') }}
        </button>
        <button
          v-else
          class="btn btn-danger btn-sm"
          :disabled="store.busy"
          @click="store.stopImpedance()"
        >
          {{ L('停止阻抗检测', 'Stop Impedance') }}
        </button>
      </div>
    </div>

    <div v-if="!store.isConnected" class="empty-tip">
      {{ L('请先连接支持阻抗检测的设备（如 iRecorder、iSensysS、iSensysC 或 Mock）。', 'Please connect a device that supports impedance check (e.g. iRecorder, iSensysS, iSensysC, or Mock).') }}
    </div>
    <div v-else-if="!store.status.capabilities?.supports_impedance" class="empty-tip">
      {{ L(`当前设备 (${store.status.device_key}) 不支持硬件阻抗检测。`, `Current device (${store.status.device_key}) does not support hardware impedance check.`) }}
    </div>
    <template v-else>
      <!-- Live Detection & Refresh Telemetry Banner -->
      <div class="imp-status-banner" :class="[`tone-${banner.tone}`, { flashing: isFlashing }]">
        <div class="banner-main">
          <div class="banner-left">
            <span class="status-pill" :class="`tone-${banner.tone}`">
              <span
                class="pulse-dot"
                :class="{
                  spinning: banner.tone === 'waiting',
                  breathe: banner.tone === 'live' || banner.tone === 'warn',
                  ripple: isFlashing,
                }"
              />
              {{ banner.pill }}
            </span>
            <div class="banner-copy">
              <div class="banner-headline">{{ banner.headline }}</div>
              <div class="banner-subline">{{ banner.subline }}</div>
            </div>
          </div>

          <div class="telemetry-strip mono">
            <div class="tel-cell">
              <span class="tel-label">{{ L('上次刷新', 'Last Refresh') }}</span>
              <span class="tel-value" :class="{ stale: isStale }">{{ refreshAgeLabel }}</span>
            </div>
            <div class="tel-cell">
              <span class="tel-label">{{ L('真实刷新次数', 'Refreshes') }}</span>
              <span class="tel-value" :class="{ 'flash-pop': isFlashing }">
                {{ imp.frameSeq > 0 ? L(`第 ${imp.frameSeq} 次`, `#${imp.frameSeq}`) : L('0 次', '0') }}
              </span>
            </div>
            <div class="tel-cell">
              <span class="tel-label">{{ L('刷新周期', 'Interval') }}</span>
              <span class="tel-value">{{ L(`约 ${(imp.expectedRefreshMs / 1000).toFixed(1)} 秒/次`, `~${(imp.expectedRefreshMs / 1000).toFixed(1)}s/frame`) }}</span>
            </div>
          </div>
        </div>

        <div v-if="store.isImpedance" class="refresh-bar-track" :title="L('距离下一次硬件阻抗刷新的预期进度', 'Expected progress to next hardware impedance refresh')">
          <div
            class="refresh-bar-fill"
            :class="progressTone"
            :style="{ width: `${refreshProgressPct}%` }"
          />
        </div>
      </div>

      <div v-if="viewMode === 'scalp'" class="scalp-stage">
        <div class="scalp-card card">
          <ScalpMontage
            mode="impedance"
            :slots="enabledSlots"
            :impedance-values="imp.values"
            :impedance-statuses="imp.statuses"
            :impedance-active="store.isImpedance"
            :impedance-stale="isStale"
            :impedance-waiting="isWaitingFirstFrame"
            :impedance-flashing="isFlashing"
            :impedance-badge-text="banner.scalpBadge"
            :impedance-badge-tone="banner.tone"
            :show-guides="true"
            :show-lobes="false"
          />
        </div>
        <div v-if="auxItems.length > 0" class="aux-card card">
          <div class="field-label" style="margin-bottom: 8px">{{ L('非头皮 / 辅助通道', 'Non-Scalp / Aux Channels') }}</div>
          <div class="aux-list">
            <div
              v-for="item in auxItems"
              :key="item.index"
              class="imp-card"
              :class="[item.level, { 'just-updated': isFlashing && item.changed, dimmed: isStale || (!store.isImpedance && imp.hasFrame) }]"
            >
              <div class="imp-card-top">
                <span class="imp-name mono">#{{ item.hwIndex }} {{ item.name }}</span>
                <span class="imp-tag" :class="item.level">{{ item.badge }}</span>
              </div>
              <div class="imp-card-bottom mono">
                <span class="imp-val">{{ item.label }}</span>
                <span v-if="item.deltaText" class="imp-delta" :class="item.deltaDir">
                  {{ item.deltaText }}
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div v-else class="imp-grid">
        <div
          v-for="item in items"
          :key="item.index"
          class="imp-card"
          :class="[item.level, { 'just-updated': isFlashing && item.changed, dimmed: isStale || (!store.isImpedance && imp.hasFrame) }]"
        >
          <div class="imp-card-top">
            <span class="imp-name mono">#{{ item.hwIndex }} {{ item.name }}</span>
            <span class="imp-tag" :class="item.level">{{ item.badge }}</span>
          </div>
          <div class="imp-card-bottom mono">
            <span class="imp-val">{{ item.label }}</span>
            <span v-if="item.deltaText" class="imp-delta" :class="item.deltaDir">
              {{ item.deltaText }}
            </span>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.impedance-view {
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 14px;
  overflow: auto;
  gap: 10px;
}

.imp-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  background: var(--bg-panel);
  border: 1px solid var(--border);
  border-radius: 8px;
}

.imp-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.seg-group {
  display: inline-flex;
  gap: 4px;
}

.legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: var(--text-secondary);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
}
.dot.good { background: var(--success); }
.dot.ok { background: #84cc16; }
.dot.warn { background: var(--warning); }
.dot.bad { background: var(--danger); }
.dot.open {
  background: transparent;
  border: 1.5px dashed var(--danger);
}
.dot.pending {
  background: transparent;
  border: 1.5px dashed var(--accent);
}
.dot.idle { background: var(--text-muted); }

/* Status Banner */
.imp-status-banner {
  position: relative;
  overflow: hidden;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-panel);
  transition: border-color 0.25s ease, box-shadow 0.25s ease;
}

.imp-status-banner.tone-live {
  border-color: rgba(34, 197, 94, 0.42);
  background: linear-gradient(90deg, rgba(34, 197, 94, 0.08), var(--bg-panel) 55%);
}

.imp-status-banner.tone-live.flashing {
  border-color: rgba(34, 197, 94, 0.85);
  box-shadow: 0 0 0 1px rgba(34, 197, 94, 0.28);
}

.imp-status-banner.tone-waiting {
  border-color: rgba(56, 189, 248, 0.45);
  background: linear-gradient(90deg, var(--notice-info-bg), var(--bg-panel) 55%);
}

.imp-status-banner.tone-warn {
  border-color: rgba(245, 158, 11, 0.5);
  background: linear-gradient(90deg, var(--notice-warn-bg), var(--bg-panel) 55%);
}

.imp-status-banner.tone-warn.flashing {
  border-color: rgba(245, 158, 11, 0.9);
  box-shadow: 0 0 0 1px rgba(245, 158, 11, 0.3);
}

.imp-status-banner.tone-error {
  border-color: rgba(239, 68, 68, 0.6);
  background: linear-gradient(90deg, var(--notice-err-bg), var(--bg-panel) 55%);
}

.banner-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
}

.banner-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 240px;
  flex: 1;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
  background: var(--pill-off-bg);
  color: var(--text-secondary);
}

.status-pill.tone-live {
  background: var(--pill-signal-bg);
  color: var(--ok-text);
}

.status-pill.tone-waiting {
  background: var(--pill-idle-bg);
  color: var(--info-text);
}

.status-pill.tone-warn {
  background: var(--pill-imp-bg);
  color: var(--warn-text);
}

.status-pill.tone-error {
  background: var(--notice-err-bg);
  color: var(--err-text);
}

.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
  flex-shrink: 0;
}

.pulse-dot.breathe {
  animation: dot-breathe 1.8s ease-in-out infinite;
}

.pulse-dot.ripple {
  box-shadow: 0 0 0 5px rgba(34, 197, 94, 0.35);
  transition: box-shadow 0.3s ease;
}

.pulse-dot.spinning {
  background: transparent;
  border: 2px solid currentColor;
  border-top-color: transparent;
  animation: dot-spin 0.9s linear infinite;
}

@keyframes dot-breathe {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.45; transform: scale(0.82); }
}

@keyframes dot-spin {
  to { transform: rotate(360deg); }
}

.banner-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.banner-headline {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.banner-subline {
  font-size: 11.5px;
  color: var(--text-secondary);
}

.telemetry-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  padding-left: 12px;
  border-left: 1px solid var(--border);
}

.tel-cell {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.tel-label {
  font-size: 10.5px;
  color: var(--text-muted);
}

.tel-value {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
  transition: color 0.2s ease;
}

.tel-value.stale {
  color: var(--err-text);
}

.tel-value.flash-pop {
  color: var(--ok-text);
}

.refresh-bar-track {
  width: 100%;
  height: 3px;
  background: var(--bg-elevated);
}

.refresh-bar-fill {
  height: 100%;
  transition: width 0.2s linear, background-color 0.2s ease;
}

.refresh-bar-fill.normal {
  background: var(--success);
}

.refresh-bar-fill.delay {
  background: var(--warning);
}

.refresh-bar-fill.stale {
  background: var(--danger);
}

.scalp-stage {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 12px;
}

.scalp-card {
  flex: 1;
  min-height: 0;
  display: flex;
}

.aux-card {
  width: 260px;
  flex-shrink: 0;
  overflow-y: auto;
}

.aux-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.imp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 10px;
}

.imp-card {
  padding: 10px 11px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-panel);
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color 0.25s ease, box-shadow 0.25s ease, opacity 0.2s ease;
}

.imp-card.dimmed {
  opacity: 0.72;
}

.imp-card.good {
  border-color: rgba(34, 197, 94, 0.48);
  background: rgba(34, 197, 94, 0.09);
}

.imp-card.ok {
  border-color: rgba(132, 204, 22, 0.5);
  background: rgba(132, 204, 22, 0.1);
}

.imp-card.warn {
  border-color: rgba(245, 158, 11, 0.45);
  background: rgba(245, 158, 11, 0.08);
}

.imp-card.bad {
  border-color: rgba(239, 68, 68, 0.55);
  background: rgba(239, 68, 68, 0.1);
}

.imp-card.open {
  border: 1px dashed rgba(239, 68, 68, 0.65);
  background: rgba(239, 68, 68, 0.05);
}

.imp-card.pending {
  border: 1px dashed rgba(56, 189, 248, 0.55);
  background: var(--notice-info-bg);
  animation: card-wait-pulse 1.4s ease-in-out infinite;
}

.imp-card.idle {
  border-color: var(--border);
  background: var(--bg-panel);
}

.imp-card.just-updated {
  box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.35);
}

@keyframes card-wait-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.6; }
}

.imp-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.imp-name {
  font-weight: 600;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.imp-tag {
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  white-space: nowrap;
  flex-shrink: 0;
  background: var(--pill-off-bg);
  color: var(--text-muted);
}

.imp-tag.good {
  background: var(--pill-signal-bg);
  color: var(--ok-text);
}

.imp-tag.ok {
  background: rgba(132, 204, 22, 0.18);
  color: #a3e635;
}

:global(:root[data-theme='light']) .imp-tag.ok {
  background: rgba(132, 204, 22, 0.18);
  color: #4d7c0f;
}

.imp-tag.warn {
  background: var(--pill-imp-bg);
  color: var(--warn-text);
}

.imp-tag.bad {
  background: var(--notice-err-bg);
  color: var(--err-text);
}

.imp-tag.open {
  background: var(--notice-err-bg);
  color: var(--err-text);
}

.imp-tag.pending {
  background: var(--pill-idle-bg);
  color: var(--info-text);
}

.imp-card-bottom {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
}

.imp-val {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.imp-card.open .imp-val {
  color: var(--err-text);
  font-size: 11.5px;
}

.imp-card.pending .imp-val {
  color: var(--info-text);
  font-size: 11.5px;
}

.imp-card.idle .imp-val {
  color: var(--text-muted);
  font-weight: 500;
  font-size: 11.5px;
}

.imp-delta {
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.imp-delta.down {
  color: var(--ok-text);
}

.imp-delta.up {
  color: var(--err-text);
}

.imp-delta.flat {
  color: var(--text-muted);
}

.empty-tip {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
  font-size: 14px;
  text-align: center;
  padding: 16px;
}

@media (max-width: 860px) {
  .impedance-view {
    padding: 10px;
  }

  .telemetry-strip {
    width: 100%;
    padding-left: 0;
    padding-top: 8px;
    border-left: none;
    border-top: 1px solid var(--border);
    justify-content: space-between;
  }

  .scalp-stage {
    flex-direction: column;
  }

  .aux-card {
    width: 100%;
    max-height: 240px;
  }

  .imp-grid {
    grid-template-columns: repeat(auto-fill, minmax(145px, 1fr));
  }
}
</style>
