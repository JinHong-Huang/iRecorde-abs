<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  api,
  MonitorClient,
  type Decision,
  type DecisionBreakdown,
  type HurstSnapshot,
  type MonitorSnapshot,
  type ParticipantForm,
  type SessionMonitorItem,
  type SummaryPayload,
  type TriggerStatus,
} from '../api/client'

const props = defineProps<{
  summary?: SummaryPayload | null
}>()

const emit = defineEmits<{
  (e: 'done'): void
}>()

const canvasRef = ref<HTMLCanvasElement | null>(null)
const snap = ref<MonitorSnapshot | null>(null)
const snapReceivedAt = ref<number>(Date.now())
const nowMs = ref<number>(Date.now())
const wsOk = ref(false)

const selectedSessionId = ref<string | null>(null)
const filterTab = ref<'all' | 'active' | 'instructions' | 'finished'>('all')
const searchText = ref('')
const actionBusy = ref(false)
const actionError = ref<string | null>(null)

let client: MonitorClient | null = null
let resizeObserver: ResizeObserver | null = null
let tickTimer: number | null = null

const isSummaryMode = computed(() => Boolean(props.summary))

const sessions = computed<SessionMonitorItem[]>(() => snap.value?.sessions ?? [])

const selectedSession = computed<SessionMonitorItem | null>(() => {
  if (!selectedSessionId.value) return null
  return sessions.value.find((s) => s.session_id === selectedSessionId.value) ?? null
})

const showDetailView = computed(() => isSummaryMode.value || selectedSession.value !== null)

const filteredSessions = computed<SessionMonitorItem[]>(() => {
  const q = searchText.value.trim().toLowerCase()
  return sessions.value.filter((s) => {
    if (filterTab.value === 'active' && s.state !== 'active') return false
    if (filterTab.value === 'instructions' && s.state !== 'instructions') return false
    if (
      filterTab.value === 'finished' &&
      s.state !== 'completed' &&
      s.state !== 'aborted'
    ) {
      return false
    }
    if (!q) return true
    const name = (s.participant?.name ?? '').toLowerCase()
    const pid = (s.participant?.participant_id ?? '').toLowerCase()
    const ip = (s.client_ip ?? '').toLowerCase()
    return name.includes(q) || pid.includes(q) || ip.includes(q)
  })
})

function stateBadgeFor(state: string): { text: string; cls: string } {
  switch (state) {
    case 'active':
      return { text: '实验进行中', cls: 'st-active' }
    case 'instructions':
      return { text: '阅读指引中', cls: 'st-info' }
    case 'completed':
      return { text: '实验已完成', cls: 'st-ok' }
    case 'aborted':
      return { text: '实验已中止', cls: 'st-warn' }
    default:
      return { text: '待机中', cls: 'st-idle' }
  }
}

function formatClock(secRaw: number | null | undefined): string {
  if (secRaw === null || secRaw === undefined || Number.isNaN(secRaw)) return '--:--'
  const sec = Math.max(0, Math.round(secRaw))
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function shortStartTime(iso: string | undefined): string {
  if (!iso) return ''
  const match = iso.match(/T(\d{2}:\d{2})/)
  return match ? match[1] : ''
}

function liveRemainingFor(item: SessionMonitorItem): number {
  if (item.state !== 'active') return item.remaining_seconds
  const delta = Math.max(0, (nowMs.value - snapReceivedAt.value) / 1000)
  return Math.max(0, item.remaining_seconds - delta)
}

function cardAccuracyClass(item: SessionMonitorItem): string {
  if (item.stats.total_trials < 5) return ''
  if (item.stats.accuracy_pct < 65) return 'acc-low'
  if (item.stats.accuracy_pct < 80) return 'acc-mid'
  return 'acc-good'
}

function selectSession(sessionId: string): void {
  actionError.value = null
  selectedSessionId.value = sessionId
}

function backToOverview(): void {
  actionError.value = null
  selectedSessionId.value = null
}

async function handleRemoveSession(sessionId: string): Promise<void> {
  if (actionBusy.value) return
  actionBusy.value = true
  actionError.value = null
  try {
    const updated = await api.removeMonitorSession(sessionId)
    snap.value = updated
    snapReceivedAt.value = Date.now()
    if (selectedSessionId.value === sessionId) {
      selectedSessionId.value = null
    }
  } catch (err) {
    actionError.value = (err as Error).message
  } finally {
    actionBusy.value = false
  }
}

async function handleClearFinished(): Promise<void> {
  if (actionBusy.value) return
  actionBusy.value = true
  actionError.value = null
  try {
    const updated = await api.clearFinishedMonitorSessions()
    snap.value = updated
    snapReceivedAt.value = Date.now()
    if (
      selectedSessionId.value &&
      !updated.sessions.some((s) => s.session_id === selectedSessionId.value)
    ) {
      selectedSessionId.value = null
    }
  } catch (err) {
    actionError.value = (err as Error).message
  } finally {
    actionBusy.value = false
  }
}

// --- Detail View Computed Bindings (shared by Summary Mode & Selected Participant Live Mode) ---

const activeSummary = computed<SummaryPayload | null>(() => {
  if (props.summary) return props.summary
  return selectedSession.value?.summary ?? null
})

const currentState = computed<string>(() => {
  if (props.summary) return props.summary.status
  return selectedSession.value?.state ?? 'idle'
})

const stateBadge = computed(() => {
  const base = stateBadgeFor(currentState.value)
  if (currentState.value === 'aborted') {
    return { text: '实验已中止（已完成试次已保存）', cls: base.cls }
  }
  return base
})

const participant = computed<ParticipantForm | null>(() => {
  if (props.summary) return props.summary.participant
  return selectedSession.value?.participant ?? null
})

const detailClientIp = computed<string>(() => {
  if (props.summary) return ''
  return selectedSession.value?.client_ip ?? ''
})

const pageCount = computed<number>(() => {
  if (props.summary) return props.summary.page_count
  const sess = selectedSession.value
  if (!sess) return 0
  if (sess.state === 'completed' || sess.state === 'aborted') {
    return sess.summary?.page_count ?? sess.page_number ?? 0
  }
  return sess.page_number ?? 0
})

const totalTrials = computed<number>(() => {
  if (props.summary) return props.summary.total_trials
  return selectedSession.value?.stats.total_trials ?? 0
})

const correctCount = computed<number>(() => {
  if (props.summary) return props.summary.correct_count
  return selectedSession.value?.stats.correct_count ?? 0
})

const accuracyPct = computed<number>(() => {
  if (props.summary) return props.summary.accuracy_pct
  return selectedSession.value?.stats.accuracy_pct ?? 0
})

const meanRtSeconds = computed<number>(() => {
  if (props.summary) return props.summary.mean_rt_seconds
  return selectedSession.value?.stats.mean_rt_seconds ?? 0
})

const EMPTY_BREAKDOWN: Record<Decision, DecisionBreakdown> = {
  I: { total: 0, correct: 0, accuracy_pct: 0 },
  Y: { total: 0, correct: 0, accuracy_pct: 0 },
  N: { total: 0, correct: 0, accuracy_pct: 0 },
}

const perDecision = computed<Record<Decision, DecisionBreakdown>>(() => {
  if (props.summary) return props.summary.per_decision
  return selectedSession.value?.stats.per_decision ?? EMPTY_BREAKDOWN
})

const EMPTY_HURST: HurstSnapshot = {
  fit_method: 'L2',
  count: 0,
  points: 0,
  mean: 0,
  std: 0,
  range: 0,
  rs: null,
  fit: null,
  mse: null,
  mae: null,
  log_scales: [],
  log_statistics: [],
}

const hurst = computed<HurstSnapshot>(() => {
  if (props.summary) return props.summary.hurst
  return selectedSession.value?.hurst ?? EMPTY_HURST
})

const EMPTY_TRIGGER: TriggerStatus = {
  connected: false,
  mode: 'off',
  port: '',
  relay_url: '',
  strategy: 'stimulus',
  min_interval_ms: 55,
  last_error: null,
  stats: { sent: 0, throttled: 0, error: 0, skipped_off: 0 },
  recent_events: [],
}

const trigger = computed<TriggerStatus>(() => {
  if (props.summary) return props.summary.trigger
  return selectedSession.value?.trigger ?? EMPTY_TRIGGER
})

const reversedEvents = computed(() => (trigger.value.recent_events ?? []).slice().reverse())

const downloadableFiles = computed<
  Array<{ key: string; label: string; relPath: string; basename: string; folder: string; url: string }>
>(() => {
  const files = activeSummary.value?.files
  if (!files) return []
  const labelMap: Record<string, string> = {
    trials: '试次明细 CSV',
    compatibility_csv: '兼容分析 CSV',
    metadata: '会话元数据 JSON',
  }
  return Object.entries(files).map(([key, relPath]) => {
    const parts = relPath.split('/').filter(Boolean)
    const basename = parts[parts.length - 1] ?? relPath
    const folder = parts.length > 1 ? parts.slice(0, -1).join('/') : ''
    const encodedPath = parts.map((seg) => encodeURIComponent(seg)).join('/')
    return {
      key,
      label: labelMap[key] ?? key,
      relPath,
      basename,
      folder,
      url: `/api/files/${encodedPath}`,
    }
  })
})

const downloadFolder = computed(() => downloadableFiles.value[0]?.folder ?? '')

const timeLabel = computed<string>(() => {
  if (props.summary || currentState.value === 'completed' || currentState.value === 'aborted') {
    return '实验用时'
  }
  return '剩余时间'
})

const formattedDetailTime = computed<string>(() => {
  if (props.summary) return formatClock(props.summary.elapsed_seconds)
  const sess = selectedSession.value
  if (!sess) return '--:--'
  if (sess.state === 'completed' || sess.state === 'aborted') {
    return formatClock(sess.summary?.elapsed_seconds ?? sess.elapsed_seconds)
  }
  return formatClock(liveRemainingFor(sess))
})

const canRemoveSelected = computed(() => {
  const sess = selectedSession.value
  return Boolean(sess && sess.state !== 'active')
})

const DECISION_META: Array<{ key: Decision; name: string; desc: string; cls: string }> = [
  { key: 'I', name: 'Ignore (I)', desc: '非目标跳过', cls: 'dec-i' },
  { key: 'Y', name: 'Yes (Y)', desc: '目标 + 前特殊', cls: 'dec-y' },
  { key: 'N', name: 'No (N)', desc: '目标 + 前非特殊', cls: 'dec-n' },
]

function drawHurstPlot(): void {
  const canvas = canvasRef.value
  const current = hurst.value
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const dpr = window.devicePixelRatio || 1
  const rect = canvas.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  canvas.width = Math.floor(rect.width * dpr)
  canvas.height = Math.floor(rect.height * dpr)

  ctx.save()
  ctx.scale(dpr, dpr)

  const w = rect.width
  const h = rect.height
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, w, h)

  const padL = 56
  const padR = 20
  const padT = 22
  const padB = 38
  const pw = Math.max(20, w - padL - padR)
  const ph = Math.max(20, h - padT - padB)

  const xs = current.log_scales ?? []
  const ys = current.log_statistics ?? []
  const fit = current.fit

  if (!xs.length) {
    ctx.strokeStyle = '#cbd5e1'
    ctx.strokeRect(padL, padT, pw, ph)
    ctx.fillStyle = '#94a3b8'
    ctx.font = '13px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText('暂无足够有效点，完成更多试次后自动绘制双对数拟合曲线', padL + pw / 2, padT + ph / 2)
    ctx.restore()
    return
  }

  let xmin = Math.min(...xs)
  let xmax = Math.max(...xs)
  const fittedVals = fit ? [fit.slope * xmin + fit.intercept, fit.slope * xmax + fit.intercept] : []
  const allY = [...ys, ...fittedVals]
  let ymin = allY.length ? Math.min(...allY) : 0
  let ymax = allY.length ? Math.max(...allY) : 1

  const xPad = Math.max((xmax - xmin) * 0.08, 0.06)
  const yPad = Math.max((ymax - ymin) * 0.1, 0.06)
  xmin -= xPad
  xmax += xPad
  ymin -= yPad
  ymax += yPad

  const toX = (v: number) => padL + ((v - xmin) / (xmax - xmin)) * pw
  const toY = (v: number) => padT + ph - ((v - ymin) / (ymax - ymin)) * ph

  // Grid & ticks
  ctx.strokeStyle = '#e2e8f0'
  ctx.lineWidth = 1
  ctx.fillStyle = '#64748b'
  ctx.font = '11px ui-monospace, monospace'
  for (let i = 0; i <= 4; i++) {
    const gx = padL + (i / 4) * pw
    ctx.beginPath()
    ctx.moveTo(gx, padT)
    ctx.lineTo(gx, padT + ph)
    ctx.stroke()
    ctx.textAlign = 'center'
    ctx.textBaseline = 'top'
    ctx.fillText((xmin + (i / 4) * (xmax - xmin)).toFixed(2), gx, padT + ph + 6)

    const gy = padT + ph - (i / 4) * ph
    ctx.beginPath()
    ctx.moveTo(padL, gy)
    ctx.lineTo(padL + pw, gy)
    ctx.stroke()
    ctx.textAlign = 'right'
    ctx.textBaseline = 'middle'
    ctx.fillText((ymin + (i / 4) * (ymax - ymin)).toFixed(2), padL - 6, gy)
  }

  ctx.strokeStyle = '#94a3b8'
  ctx.strokeRect(padL, padT, pw, ph)

  // Scatter points
  ctx.fillStyle = '#2458a6'
  for (let i = 0; i < xs.length; i++) {
    ctx.beginPath()
    ctx.arc(toX(xs[i]), toY(ys[i]), 3, 0, Math.PI * 2)
    ctx.fill()
  }

  // Fit line
  if (fit && xs.length >= 2) {
    const x0 = xs[0]
    const x1 = xs[xs.length - 1]
    ctx.strokeStyle = '#dc2626'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(toX(x0), toY(fit.slope * x0 + fit.intercept))
    ctx.lineTo(toX(x1), toY(fit.slope * x1 + fit.intercept))
    ctx.stroke()
  }

  ctx.restore()
}

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  if (isSummaryMode.value) {
    if (evt.key === ' ' || evt.key === 'Enter' || evt.key === 'Escape') {
      evt.preventDefault()
      emit('done')
    }
    return
  }
  if (selectedSessionId.value && evt.key === 'Escape') {
    evt.preventDefault()
    backToOverview()
  }
}

watch(
  canvasRef,
  (el) => {
    resizeObserver?.disconnect()
    resizeObserver = null
    if (el) {
      if (typeof ResizeObserver !== 'undefined') {
        resizeObserver = new ResizeObserver(() => drawHurstPlot())
        resizeObserver.observe(el)
      }
      void nextTick(() => drawHurstPlot())
    }
  },
  { flush: 'post' },
)

watch(
  [hurst, selectedSessionId],
  () => {
    if (showDetailView.value) {
      void nextTick(() => drawHurstPlot())
    }
  },
  { deep: true },
)

watch(sessions, (list) => {
  if (
    selectedSessionId.value &&
    !list.some((s) => s.session_id === selectedSessionId.value)
  ) {
    selectedSessionId.value = null
  }
})

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  if (!isSummaryMode.value) {
    tickTimer = window.setInterval(() => {
      nowMs.value = Date.now()
    }, 1000)
    client = new MonitorClient(
      (s) => {
        snap.value = s
        snapReceivedAt.value = Date.now()
      },
      (ok) => {
        wsOk.value = ok
      },
    )
    client.connect()
  }
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  client?.close()
  if (tickTimer !== null) {
    window.clearInterval(tickTimer)
  }
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="mon-shell">
    <div v-if="actionError" class="alert-err">{{ actionError }}</div>

    <!-- ==================== 视图 A：多人实时总览看板 (/monitor) ==================== -->
    <template v-if="!showDetailView">
      <div class="board-header card">
        <div class="board-head-top">
          <div>
            <div class="title-row">
              <h2>TCIPA 多人实时监控看板</h2>
              <span class="ws-chip mono" :class="wsOk ? 'ws-ok' : 'ws-err'">
                WS {{ wsOk ? '已连接' : '重连中' }}
              </span>
            </div>
            <div class="sub">
              支持多终端 / 多窗口并发测试；点击任意被试卡片查看实时 Hurst 拟合曲线、分类表现、打标日志与文件下载
            </div>
          </div>

          <div class="summary-pills mono">
            <div class="sum-pill pill-active">
              <span>正在测试</span>
              <strong>{{ snap?.active_count ?? 0 }}</strong>
            </div>
            <div class="sum-pill pill-inst">
              <span>阅读指引</span>
              <strong>{{ snap?.instructions_count ?? 0 }}</strong>
            </div>
            <div class="sum-pill pill-done">
              <span>已结束</span>
              <strong>{{ snap?.finished_count ?? 0 }}</strong>
            </div>
            <div class="sum-pill pill-trig">
              <span>全局打标 ({{ snap?.trigger.mode ?? 'off' }})</span>
              <strong>{{ snap?.trigger.stats.sent ?? 0 }} 次</strong>
            </div>
          </div>
        </div>

        <div class="board-toolbar">
          <div class="filter-tabs">
            <button
              type="button"
              class="ftab"
              :class="{ active: filterTab === 'all' }"
              @click="filterTab = 'all'"
            >
              全部 ({{ snap?.total_sessions ?? 0 }})
            </button>
            <button
              type="button"
              class="ftab"
              :class="{ active: filterTab === 'active' }"
              @click="filterTab = 'active'"
            >
              进行中 ({{ snap?.active_count ?? 0 }})
            </button>
            <button
              type="button"
              class="ftab"
              :class="{ active: filterTab === 'instructions' }"
              @click="filterTab = 'instructions'"
            >
              指引中 ({{ snap?.instructions_count ?? 0 }})
            </button>
            <button
              type="button"
              class="ftab"
              :class="{ active: filterTab === 'finished' }"
              @click="filterTab = 'finished'"
            >
              已结束 ({{ snap?.finished_count ?? 0 }})
            </button>
          </div>

          <div class="toolbar-right">
            <input
              v-model="searchText"
              class="input search-input"
              placeholder="搜索姓名 / 编号 / IP…"
            />
            <button
              class="btn btn-sm"
              type="button"
              :disabled="actionBusy || (snap?.finished_count ?? 0) === 0"
              @click="handleClearFinished"
            >
              清理已结束记录
            </button>
          </div>
        </div>
      </div>

      <div v-if="filteredSessions.length" class="participant-grid">
        <article
          v-for="item in filteredSessions"
          :key="item.session_id"
          class="p-card card"
          :class="`p-state-${item.state}`"
          role="button"
          tabindex="0"
          @click="selectSession(item.session_id)"
          @keydown.enter.prevent="selectSession(item.session_id)"
          @keydown.space.prevent="selectSession(item.session_id)"
        >
          <div class="p-card-head">
            <div class="p-identity">
              <strong class="p-title">{{ item.participant?.name || '未命名被试' }}</strong>
              <span class="p-pid mono">{{ item.participant?.participant_id || item.session_id }}</span>
            </div>
            <span class="status-tag" :class="stateBadgeFor(item.state).cls">
              {{ stateBadgeFor(item.state).text }}
            </span>
          </div>

          <div class="p-meta mono">
            <span>{{ item.config.symbol_type }} · {{ item.config.difficulty }}</span>
            <span v-if="shortStartTime(item.created_at)">· {{ shortStartTime(item.created_at) }}</span>
            <span v-if="item.client_ip">· {{ item.client_ip }}</span>
          </div>

          <div class="p-metrics">
            <div class="pm">
              <span>进度</span>
              <strong class="mono">{{ item.stats.total_trials }} 题 / {{ item.page_number }} 页</strong>
            </div>
            <div class="pm">
              <span>正确率</span>
              <strong class="mono" :class="cardAccuracyClass(item)">
                {{ item.stats.accuracy_pct.toFixed(1) }}%
              </strong>
            </div>
            <div class="pm">
              <span>平均 RT</span>
              <strong class="mono">{{ (item.stats.mean_rt_seconds * 1000).toFixed(0) }} ms</strong>
            </div>
            <div class="pm">
              <span>Hurst H</span>
              <strong class="mono">{{ item.hurst.fit ? item.hurst.fit.slope.toFixed(3) : '--' }}</strong>
            </div>
          </div>

          <div class="p-acc-bar">
            <div
              class="p-acc-fill"
              :class="cardAccuracyClass(item)"
              :style="{ width: `${Math.min(100, Math.max(0, item.stats.accuracy_pct))}%` }"
            />
          </div>

          <div class="p-card-foot">
            <span class="p-time mono">
              <template v-if="item.state === 'active'">
                剩余 {{ formatClock(liveRemainingFor(item)) }}
              </template>
              <template v-else-if="item.state === 'instructions'">
                等待开始
              </template>
              <template v-else>
                用时 {{ formatClock(item.summary?.elapsed_seconds ?? item.elapsed_seconds) }}
                <span v-if="item.summary && Object.keys(item.summary.files || {}).length" class="file-dot">· 已存档</span>
              </template>
            </span>

            <div class="p-foot-actions">
              <button
                v-if="item.state !== 'active'"
                type="button"
                class="remove-mini"
                title="移除此记录"
                @click.stop="handleRemoveSession(item.session_id)"
              >
                移除
              </button>
              <span class="detail-link">查看详情 →</span>
            </div>
          </div>
        </article>
      </div>

      <div v-else class="card empty-board">
        <template v-if="!sessions.length">
          <h3>当前暂无被试正在测试</h3>
          <p>
            请在主窗口或同一局域网下的多台设备打开本平台并开始实验；所有被试的实时状态会自动汇总在此看板中。
          </p>
        </template>
        <template v-else>
          <h3>没有符合当前筛选条件的被试记录</h3>
          <p>请切换上方状态标签或清空搜索关键词。</p>
        </template>
      </div>
    </template>

    <!-- ==================== 视图 B：单人实时详情 / 实验结果摘要 ==================== -->
    <template v-else>
      <!-- 多人模式下顶部返回总览 + 快速切换条 -->
      <div v-if="!isSummaryMode" class="detail-nav card">
        <button class="btn btn-sm" type="button" @click="backToOverview">
          ← 返回多人总览 (Esc)
        </button>

        <div class="quick-switcher">
          <span class="qs-label">切换被试：</span>
          <button
            v-for="item in sessions"
            :key="item.session_id"
            type="button"
            class="qs-chip"
            :class="{ active: item.session_id === selectedSessionId }"
            @click="selectSession(item.session_id)"
          >
            <span class="qs-dot" :class="`dot-${item.state}`" />
            <span>{{ item.participant?.name || item.session_id }}</span>
            <span v-if="shortStartTime(item.created_at)" class="mono qs-trials">
              {{ shortStartTime(item.created_at) }}
            </span>
            <span class="mono qs-trials">{{ item.stats.total_trials }}题</span>
          </button>
        </div>

        <button
          v-if="canRemoveSelected && selectedSessionId"
          class="btn btn-sm"
          type="button"
          :disabled="actionBusy"
          @click="handleRemoveSession(selectedSessionId)"
        >
          移除此记录
        </button>
      </div>

      <!-- 顶部状态与核心 KPI -->
      <div class="mon-header card">
        <div class="head-top">
          <div class="head-left">
            <div class="title-row">
              <span class="status-tag" :class="stateBadge.cls">{{ stateBadge.text }}</span>
              <h2>
                {{ isSummaryMode ? '实验结果摘要与分析' : '被试实时详情与结果摘要' }}
                <span v-if="participant?.name" class="p-name">· {{ participant.name }}</span>
              </h2>
            </div>
            <div class="sub mono">
              <span v-if="participant?.participant_id">编号: {{ participant.participant_id }} · </span>
              <span v-if="detailClientIp">终端: {{ detailClientIp }} · </span>
              <span>第 {{ pageCount }} 页</span>
              <template v-if="!isSummaryMode">
                · WS: <span :class="wsOk ? 'ok' : 'err'">{{ wsOk ? '已连接' : '重连中' }}</span>
              </template>
            </div>
          </div>

          <div v-if="isSummaryMode" class="head-actions">
            <button class="btn btn-primary" type="button" @click="emit('done')">
              返回开始界面 (Space / Enter)
            </button>
          </div>
        </div>

        <div class="kpi-grid">
          <div class="m-kpi">
            <span class="kpi-label">完成试次 / 页数</span>
            <strong class="mono">{{ totalTrials }} 题 / {{ pageCount }} 页</strong>
          </div>
          <div class="m-kpi">
            <span class="kpi-label">总正确率</span>
            <strong class="mono">
              {{ accuracyPct.toFixed(1) }}%
              <small class="kpi-sub">({{ correctCount }}/{{ totalTrials }})</small>
            </strong>
          </div>
          <div class="m-kpi">
            <span class="kpi-label">平均反应时 (RT)</span>
            <strong class="mono">{{ (meanRtSeconds * 1000).toFixed(1) }} ms</strong>
          </div>
          <div class="m-kpi">
            <span class="kpi-label">在线 Hurst H ({{ hurst.fit_method }})</span>
            <strong class="mono">{{ hurst.fit ? hurst.fit.slope.toFixed(4) : '--' }}</strong>
          </div>
          <div class="m-kpi">
            <span class="kpi-label">拟合 R² / MSE</span>
            <strong class="mono">
              {{ hurst.fit?.r2 !== null && hurst.fit?.r2 !== undefined ? hurst.fit.r2.toFixed(3) : '--' }}
              /
              {{ hurst.mse !== null && hurst.mse !== undefined ? hurst.mse.toFixed(5) : '--' }}
            </strong>
          </div>
          <div class="m-kpi">
            <span class="kpi-label">{{ timeLabel }}</span>
            <strong class="mono">{{ formattedDetailTime }}</strong>
          </div>
        </div>
      </div>

      <!-- 中段：Hurst 拟合图 + 决策分类表现 & 数据文件下载 -->
      <div class="mon-grid">
        <section class="card plot-card">
          <div class="sec-head">
            <h3>在线修正 R/S 双对数拟合 (log10(m) vs log10(R/S))</h3>
            <span class="mono sec-sub">
              m={{ hurst.count }} · 有效点={{ hurst.points }} · MAE={{ hurst.mae?.toFixed(5) ?? '--' }}
            </span>
          </div>
          <canvas ref="canvasRef" class="hurst-canvas" />
        </section>

        <div class="right-stack">
          <section class="card">
            <div class="sec-head">
              <h3>各决策分类表现</h3>
              <span class="sec-sub">按理想判决分类统计</span>
            </div>
            <table class="tbl">
              <thead>
                <tr>
                  <th>决策类型</th>
                  <th>题数</th>
                  <th>正确</th>
                  <th>正确率</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in DECISION_META" :key="item.key">
                  <td>
                    <span class="dec-pill" :class="item.cls">{{ item.name }}</span>
                    <span class="dec-desc">{{ item.desc }}</span>
                  </td>
                  <td class="mono">{{ perDecision[item.key].total }}</td>
                  <td class="mono">{{ perDecision[item.key].correct }}</td>
                  <td>
                    <div class="acc-cell">
                      <span class="mono acc-num">{{ perDecision[item.key].accuracy_pct.toFixed(1) }}%</span>
                      <div class="acc-bar">
                        <div
                          class="acc-fill"
                          :class="item.cls"
                          :style="{ width: `${Math.min(100, Math.max(0, perDecision[item.key].accuracy_pct))}%` }"
                        />
                      </div>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </section>

          <section class="card">
            <div class="sec-head">
              <h3>数据文件下载</h3>
              <span class="sec-sub mono">
                {{ downloadFolder ? `data/${downloadFolder}/` : 'CSV / 元数据 JSON' }}
              </span>
            </div>
            <div v-if="downloadableFiles.length" class="dl-links">
              <a
                v-for="file in downloadableFiles"
                :key="file.relPath"
                class="btn btn-sm dl-btn"
                :href="file.url"
                :download="file.basename"
              >
                <span>下载 {{ file.label }}</span>
                <span class="mono dl-name">{{ file.basename }}</span>
              </a>
            </div>
            <div v-else class="dl-empty">
              实验完成或安全中止后，将自动在此生成可下载的 CSV 与 JSON 结果文件。
            </div>
          </section>
        </div>
      </div>

      <!-- 底段：硬件打标统计 + 实时事件流 -->
      <section class="card trig-card">
        <div class="sec-head trig-head">
          <div class="trig-title">
            <h3>硬件打标统计与事件流</h3>
            <span class="mode-chip mono">{{ trigger.mode }} · {{ trigger.strategy }}</span>
          </div>
          <div class="trig-summary mono">
            <span>已发送: <strong>{{ trigger.stats.sent }}</strong></span>
            <span>间隔保护跳过: <strong>{{ trigger.stats.throttled }}</strong></span>
            <span>发送异常: <strong>{{ trigger.stats.error }}</strong></span>
            <span>未开启/离线: <strong>{{ trigger.stats.skipped_off }}</strong></span>
          </div>
        </div>

        <div class="event-list mono">
          <div
            v-for="(ev, idx) in reversedEvents"
            :key="idx"
            class="ev-row"
          >
            <span class="ev-time">{{ ev.time }}</span>
            <span class="ev-code">T{{ ev.code }}</span>
            <span class="ev-label">{{ ev.label }}</span>
            <span class="ev-lat">{{ ev.latency_ms.toFixed(2) }} ms</span>
            <span class="ev-st" :class="ev.status">{{ ev.status }}</span>
          </div>
          <div v-if="!reversedEvents.length" class="empty">暂无打标事件记录</div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.mon-shell {
  max-width: 1280px;
  margin: 0 auto;
  padding: 18px 20px 26px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.alert-err {
  padding: 10px 14px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
  font-size: 13px;
}

/* ==================== 多人总览样式 ==================== */
.board-header {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.board-head-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
}

.ws-chip {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.ws-chip.ws-ok {
  background: #dcfce7;
  color: #166534;
}

.ws-chip.ws-err {
  background: #fee2e2;
  color: #991b1b;
}

.summary-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.sum-pill {
  padding: 7px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 84px;
  font-size: 11px;
  color: var(--text-sub);
}

.sum-pill strong {
  font-size: 15px;
  color: var(--text-main);
}

.sum-pill.pill-active {
  background: #eff6ff;
  border-color: #93c5fd;
}

.sum-pill.pill-active strong {
  color: #1d4ed8;
}

.sum-pill.pill-inst {
  background: #eef2ff;
  border-color: #c7d2fe;
}

.sum-pill.pill-done {
  background: #f0fdf4;
  border-color: #bbf7d0;
}

.board-toolbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.filter-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ftab {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: #ffffff;
  color: var(--text-sub);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.ftab:hover {
  background: #f1f5f9;
}

.ftab.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.search-input {
  width: 210px;
  padding: 6px 10px;
  font-size: 12px;
}

.participant-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

@media (max-width: 1024px) {
  .participant-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .participant-grid {
    grid-template-columns: 1fr;
  }
}

.p-card {
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 10px;
  border-left: 4px solid #cbd5e1;
  transition: transform 0.12s, box-shadow 0.12s, border-color 0.12s;
}

.p-card:hover,
.p-card:focus-visible {
  transform: translateY(-2px);
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.08);
  outline: none;
}

.p-card.p-state-active {
  border-left-color: #2563eb;
}

.p-card.p-state-instructions {
  border-left-color: #6366f1;
}

.p-card.p-state-completed {
  border-left-color: #16a34a;
}

.p-card.p-state-aborted {
  border-left-color: #d97706;
}

.p-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}

.p-identity {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.p-title {
  font-size: 16px;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.p-pid {
  font-size: 11px;
  color: var(--text-muted);
}

.p-meta {
  font-size: 11px;
  color: var(--text-sub);
}

.p-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.pm {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 9px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11px;
  color: var(--text-sub);
}

.pm strong {
  font-size: 13.5px;
  color: #0f172a;
}

.pm strong.acc-low {
  color: #dc2626;
}

.pm strong.acc-mid {
  color: #d97706;
}

.pm strong.acc-good {
  color: #15803d;
}

.p-acc-bar {
  height: 5px;
  border-radius: 999px;
  background: #e2e8f0;
  overflow: hidden;
}

.p-acc-fill {
  height: 100%;
  border-radius: 999px;
  background: #2563eb;
  transition: width 0.2s;
}

.p-acc-fill.acc-low {
  background: #dc2626;
}

.p-acc-fill.acc-mid {
  background: #d97706;
}

.p-acc-fill.acc-good {
  background: #16a34a;
}

.p-card-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 12px;
}

.p-time {
  color: var(--text-sub);
}

.file-dot {
  color: #15803d;
  font-weight: 600;
}

.p-foot-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.remove-mini {
  border: 1px solid var(--border-strong);
  background: #ffffff;
  color: var(--text-muted);
  border-radius: 5px;
  padding: 2px 7px;
  font-size: 11px;
  cursor: pointer;
}

.remove-mini:hover {
  color: #dc2626;
  border-color: #fca5a5;
  background: #fef2f2;
}

.detail-link {
  color: var(--primary);
  font-weight: 600;
}

.empty-board {
  text-align: center;
  padding: 40px 24px;
}

.empty-board h3 {
  margin: 0 0 8px;
  font-size: 16px;
  color: #334155;
}

.empty-board p {
  margin: 0;
  font-size: 13px;
  color: var(--text-muted);
}

/* ==================== 详情导航条 ==================== */
.detail-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 12px 16px;
}

.quick-switcher {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  flex: 1;
}

.qs-label {
  font-size: 12px;
  color: var(--text-sub);
  font-weight: 600;
}

.qs-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: #ffffff;
  color: var(--text-main);
  font-size: 12px;
  cursor: pointer;
}

.qs-chip:hover {
  background: #f1f5f9;
}

.qs-chip.active {
  background: #eff6ff;
  border-color: #2563eb;
  color: #1d4ed8;
  font-weight: 700;
}

.qs-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: #94a3b8;
}

.qs-dot.dot-active {
  background: #2563eb;
}

.qs-dot.dot-instructions {
  background: #6366f1;
}

.qs-dot.dot-completed {
  background: #16a34a;
}

.qs-dot.dot-aborted {
  background: #d97706;
}

.qs-trials {
  font-size: 11px;
  color: var(--text-muted);
}

/* ==================== 单人详情 / 结果摘要样式 ==================== */
.mon-header {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.head-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.mon-header h2,
.board-header h2 {
  margin: 0;
  font-size: 19px;
  color: #0f172a;
}

.p-name {
  font-weight: 600;
  color: #334155;
}

.status-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.status-tag.st-active {
  background: #dbeafe;
  color: #1d4ed8;
}

.status-tag.st-info {
  background: #e0e7ff;
  color: #3730a3;
}

.status-tag.st-ok {
  background: #dcfce7;
  color: #166534;
}

.status-tag.st-warn {
  background: #fef3c7;
  color: #92400e;
}

.status-tag.st-idle {
  background: #e2e8f0;
  color: #475569;
}

.sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-sub);
}

.sub .ok {
  color: var(--success);
  font-weight: 700;
}

.sub .err {
  color: var(--danger);
  font-weight: 700;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 1024px) {
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 600px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.m-kpi {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 9px 12px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.kpi-label {
  font-size: 11px;
  color: var(--text-sub);
}

.m-kpi strong {
  font-size: 15px;
  color: var(--text-main);
}

.kpi-sub {
  font-size: 11px;
  font-weight: 500;
  color: var(--text-muted);
}

.mon-grid {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 16px;
  align-items: start;
}

@media (max-width: 960px) {
  .mon-grid {
    grid-template-columns: 1fr;
  }
}

.right-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.sec-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}

.sec-head h3 {
  margin: 0;
  font-size: 14px;
  color: #0f172a;
}

.sec-sub {
  font-size: 11px;
  color: var(--text-sub);
}

.hurst-canvas {
  width: 100%;
  height: 360px;
  display: block;
  border: 1px solid var(--border);
  border-radius: 6px;
}

.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.tbl th,
.tbl td {
  text-align: left;
  padding: 8px 6px;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}

.tbl th {
  font-size: 12px;
  color: var(--text-sub);
}

.dec-pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  margin-right: 6px;
}

.dec-pill.dec-i {
  background: #f2c94c;
  color: #111827;
}

.dec-pill.dec-y {
  background: #d9363e;
  color: #ffffff;
}

.dec-pill.dec-n {
  background: #2468c9;
  color: #ffffff;
}

.dec-desc {
  font-size: 11px;
  color: var(--text-muted);
}

.acc-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 84px;
}

.acc-num {
  font-size: 12px;
  font-weight: 600;
}

.acc-bar {
  height: 5px;
  border-radius: 999px;
  background: #e2e8f0;
  overflow: hidden;
}

.acc-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.2s;
}

.acc-fill.dec-i {
  background: #eab308;
}

.acc-fill.dec-y {
  background: #d9363e;
}

.acc-fill.dec-n {
  background: #2468c9;
}

.dl-links {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dl-btn {
  justify-content: space-between;
  text-decoration: none;
  padding: 8px 12px;
}

.dl-name {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 220px;
  white-space: nowrap;
}

.dl-empty {
  padding: 14px 12px;
  border-radius: 6px;
  background: var(--bg-subtle);
  border: 1px dashed var(--border-strong);
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
}

.trig-head {
  align-items: center;
}

.trig-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mode-chip {
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 11px;
  font-weight: 600;
}

.trig-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--text-sub);
}

.trig-summary strong {
  color: var(--text-main);
}

.event-list {
  max-height: 240px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
}

.ev-row {
  display: grid;
  grid-template-columns: 92px 48px 1fr 72px 84px;
  gap: 8px;
  align-items: center;
  padding: 5px 10px;
  border-radius: 5px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
}

@media (max-width: 680px) {
  .ev-row {
    grid-template-columns: 82px 42px 1fr 74px;
  }

  .ev-lat {
    display: none;
  }
}

.ev-code {
  font-weight: 700;
  color: var(--primary);
}

.ev-lat {
  text-align: right;
  color: var(--text-muted);
}

.ev-st {
  text-align: center;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 11px;
}

.ev-st.sent {
  background: #dcfce7;
  color: #166534;
}

.ev-st.throttled {
  background: #fef3c7;
  color: #92400e;
}

.ev-st.error {
  background: #fee2e2;
  color: #991b1b;
}

.ev-st.off,
.ev-st.disconnected {
  background: #e2e8f0;
  color: #475569;
}

.empty {
  color: var(--text-muted);
  padding: 18px;
  text-align: center;
}
</style>
