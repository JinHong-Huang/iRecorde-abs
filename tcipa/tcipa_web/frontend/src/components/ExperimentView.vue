<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  api,
  type Decision,
  type PagePayload,
  type SessionConfig,
  type SummaryPayload,
} from '../api/client'

const props = defineProps<{
  sessionId: string
  config: SessionConfig
  initialPage: PagePayload
  initialRemainingSeconds: number
}>()

const emit = defineEmits<{
  (e: 'finished', summary: SummaryPayload): void
}>()

const stageRef = ref<HTMLDivElement | null>(null)
const page = ref<PagePayload>(props.initialPage)
const activeIndex = ref(props.initialPage.active_index)
const remainingSeconds = ref(props.initialRemainingSeconds)
const isFullscreen = ref(false)
const submitting = ref(false)
const activeButtonFeedback = ref<Decision | null>(null)
const lastTriggerText = ref<string>('')

let onsetPerfMs = performance.now()
let lastTickPerf = performance.now()
let countdownTimer: number | null = null
let completing = false

watch(
  () => props.initialPage,
  (nextPage) => {
    page.value = nextPage
    activeIndex.value = nextPage.active_index
    void scheduleStimulusOnset()
  },
)

const activeRow = computed(() => Math.floor(activeIndex.value / page.value.columns))
const activeCol = computed(() => activeIndex.value % page.value.columns)
const totalCells = computed(() => page.value.rows * page.value.columns)

const visibleRules = computed(() => {
  if (props.config.difficulty === 'EASY') {
    return page.value.rules.slice(0, 1)
  }
  return page.value.rules
})

const formattedTime = computed(() => {
  const sec = Math.max(0, Math.ceil(remainingSeconds.value))
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
})

function symbolSrc(symbolId: number): string {
  const key = String(symbolId)
  if (page.value.symbol_urls[key]) return page.value.symbol_urls[key]
  if (props.config.symbol_type === 'cistercian') {
    return `/assets/figures/cistercian/cistercian-S${symbolId}.png`
  }
  return `/assets/figures/${props.config.symbol_type}-S${symbolId}.png`
}

async function scheduleStimulusOnset(): Promise<void> {
  await nextTick()
  const pNum = page.value.number
  const idx = activeIndex.value
  window.requestAnimationFrame(() => {
    window.requestAnimationFrame(() => {
      onsetPerfMs = performance.now()
      if (props.config.trigger.strategy === 'stimulus' || props.config.trigger.strategy === 'both') {
        void api
          .markPresented(pNum, idx, props.sessionId)
          .then((res) => {
            if (res.trigger_event) {
              lastTriggerText.value = `T${res.trigger_event.code} (${res.trigger_event.status})`
            }
          })
          .catch(() => {})
      }
    })
  })
}

async function submitDecision(decision: Decision): Promise<void> {
  if (submitting.value || completing) return
  submitting.value = true
  const rtSeconds = Math.max(0, (performance.now() - onsetPerfMs) / 1000.0)
  const wallTime = new Date().toISOString()

  if (props.config.input_mode === 'BUTTON') {
    activeButtonFeedback.value = decision
    window.setTimeout(() => {
      if (activeButtonFeedback.value === decision) activeButtonFeedback.value = null
    }, 140)
  }

  try {
    const res = await api.respond(decision, rtSeconds, wallTime, props.sessionId)
    remainingSeconds.value = res.remaining_seconds
    if (res.trigger_event) {
      lastTriggerText.value = `T${res.trigger_event.code} (${res.trigger_event.status})`
    }
    if (res.finished && res.summary) {
      completing = true
      emit('finished', res.summary)
      return
    }
    if (res.page_changed && res.page) {
      page.value = res.page
      activeIndex.value = res.page.active_index
    } else if (typeof res.active_index === 'number') {
      activeIndex.value = res.active_index
    }
    await scheduleStimulusOnset()
  } finally {
    submitting.value = false
  }
}

async function handleAbort(): Promise<void> {
  if (completing) return
  completing = true
  try {
    const summary = await api.abortSession(props.sessionId)
    emit('finished', summary)
  } catch {
    completing = false
  }
}

async function handleComplete(): Promise<void> {
  if (completing) return
  completing = true
  try {
    const summary = await api.completeSession(props.sessionId)
    emit('finished', summary)
  } catch {
    completing = false
  }
}

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  const key = evt.key.toLowerCase()
  if (key === 'escape') {
    evt.preventDefault()
    void handleAbort()
    return
  }
  if (props.config.input_mode !== 'KEYBOARD') return
  if (key === 'j') {
    evt.preventDefault()
    void submitDecision('I')
  } else if (key === 'k') {
    evt.preventDefault()
    void submitDecision('Y')
  } else if (key === 'l') {
    evt.preventDefault()
    void submitDecision('N')
  }
}

async function toggleFullscreen(): Promise<void> {
  try {
    if (!document.fullscreenElement && stageRef.value) {
      await stageRef.value.requestFullscreen()
    } else if (document.fullscreenElement) {
      await document.exitFullscreen()
    }
  } catch {
    // ignore fullscreen permission errors
  }
}

function onFullscreenChange(): void {
  isFullscreen.value = Boolean(document.fullscreenElement)
}

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  document.addEventListener('fullscreenchange', onFullscreenChange)
  void scheduleStimulusOnset()

  lastTickPerf = performance.now()
  countdownTimer = window.setInterval(() => {
    const now = performance.now()
    const dt = (now - lastTickPerf) / 1000.0
    lastTickPerf = now
    remainingSeconds.value = Math.max(0, remainingSeconds.value - dt)
    if (remainingSeconds.value <= 0 && !completing) {
      void handleComplete()
    }
  }, 200)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  if (countdownTimer !== null) {
    window.clearInterval(countdownTimer)
  }
  if (document.fullscreenElement) {
    void document.exitFullscreen().catch(() => {})
  }
})
</script>

<template>
  <div ref="stageRef" class="exp-stage">
    <div class="exp-top">
      <div class="exp-meta mono">
        第 {{ page.number }} 页 · {{ activeIndex + 1 }}/{{ totalCells }}
        <span v-if="lastTriggerText" class="trig-badge">{{ lastTriggerText }}</span>
      </div>
      <div class="exp-actions">
        <button class="btn btn-sm" type="button" @click="toggleFullscreen">
          {{ isFullscreen ? '退出全屏' : '全屏显示' }}
        </button>
        <button class="btn btn-danger btn-sm" type="button" @click="handleAbort">
          退出 (Esc)
        </button>
      </div>
    </div>

    <div class="exp-main">
      <aside class="rule-pane">
        <div class="section-title">对照规则区</div>
        <div class="rule-sub">目标=阳性 · 黄底=特殊</div>
        <div class="rule-header-row">
          <span></span>
          <span>目标</span>
          <span>目标</span>
          <span>特殊</span>
        </div>
        <div
          class="rule-rows"
          :style="{
            gridTemplateRows:
              config.difficulty === 'EASY'
                ? 'auto'
                : `repeat(${page.rows}, minmax(0, 1fr))`,
          }"
        >
          <div
            v-for="(rule, rIdx) in visibleRules"
            :key="rIdx"
            class="rule-row"
            :class="{ active: config.difficulty === 'HARD' && rIdx === activeRow }"
          >
            <span class="row-num mono">{{ config.difficulty === 'EASY' ? '全部' : rIdx + 1 }}</span>
            <div class="rule-cell">
              <img :src="symbolSrc(rule.targets[0])" alt="target1" />
            </div>
            <div class="rule-cell">
              <img :src="symbolSrc(rule.targets[1])" alt="target2" />
            </div>
            <div class="rule-cell special">
              <img :src="symbolSrc(rule.special)" alt="special" />
            </div>
          </div>
        </div>

        <div class="timer-box">
          <div class="timer-cap">剩余时间</div>
          <div class="timer-val mono" :class="{ low: remainingSeconds <= 30 }">
            {{ formattedTime }}
          </div>
        </div>
      </aside>

      <section class="matrix-pane">
        <div class="section-title">逐格判断区（按红框顺序）</div>
        <div class="matrix-wrap">
          <div
            class="col-headers"
            :style="{ gridTemplateColumns: `28px repeat(${page.columns}, minmax(0, 1fr))` }"
          >
            <span></span>
            <span v-for="c in page.columns" :key="c" class="col-num mono">{{ c }}</span>
          </div>

          <div class="matrix-rows">
            <div
              v-for="r in page.rows"
              :key="r"
              class="matrix-row"
              :class="{ 'row-active': r - 1 === activeRow }"
              :style="{ gridTemplateColumns: `28px repeat(${page.columns}, minmax(0, 1fr))` }"
            >
              <span class="row-num mono">{{ r }}</span>
              <div
                v-for="c in page.columns"
                :key="c"
                class="sym-cell"
                :class="{ 'cell-active': r - 1 === activeRow && c - 1 === activeCol }"
              >
                <img :src="symbolSrc(page.symbols[(r - 1) * page.columns + (c - 1)])" alt="sym" />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <footer class="exp-footer">
      <div v-if="config.input_mode === 'KEYBOARD'" class="key-hint mono">
        J = Ignore（非目标跳过） &nbsp;|&nbsp; K = Yes（目标+前为特殊） &nbsp;|&nbsp; L = No（目标+前非特殊） &nbsp;|&nbsp; Esc = 安全中止
      </div>
      <div
        v-else
        class="btn-pad"
        :class="config.button_layout === 'TRIANGLE' ? 'pad-triangle' : 'pad-row'"
      >
        <button
          type="button"
          class="resp-btn btn-ignore"
          :class="{ pressed: activeButtonFeedback === 'I' }"
          @click="submitDecision('I')"
        >
          Ignore
        </button>
        <button
          type="button"
          class="resp-btn btn-yes"
          :class="{ pressed: activeButtonFeedback === 'Y' }"
          @click="submitDecision('Y')"
        >
          Yes
        </button>
        <button
          type="button"
          class="resp-btn btn-no"
          :class="{ pressed: activeButtonFeedback === 'N' }"
          @click="submitDecision('N')"
        >
          No
        </button>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.exp-stage {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  color: #111827;
  padding: 10px 18px 14px;
  user-select: none;
}

.exp-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.exp-meta {
  font-size: 13px;
  color: #475569;
  display: flex;
  align-items: center;
  gap: 10px;
}

.trig-badge {
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 11px;
}

.exp-actions {
  display: flex;
  gap: 8px;
}

.exp-main {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 230px 1fr;
  gap: 18px;
  align-items: stretch;
}

.rule-pane {
  display: flex;
  flex-direction: column;
  border-right: 2px solid #cbd5e1;
  padding-right: 16px;
}

.section-title {
  text-align: center;
  font-size: 16px;
  font-weight: 600;
  color: #1e293b;
  margin-bottom: 6px;
}

.rule-sub {
  text-align: center;
  font-size: 11px;
  color: #64748b;
  margin-bottom: 8px;
}

.rule-header-row {
  display: grid;
  grid-template-columns: 36px repeat(3, 1fr);
  text-align: center;
  font-size: 12px;
  color: #475569;
  margin-bottom: 6px;
}

.rule-rows {
  display: grid;
  gap: 4px;
  flex: 1;
  min-height: 0;
  align-content: start;
}

.rule-row {
  display: grid;
  grid-template-columns: 36px repeat(3, 1fr);
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 4px;
}

.rule-row.active {
  background: #eff6ff;
  outline: 1.5px solid #4da3ff;
}

.rule-cell {
  aspect-ratio: 1 / 1;
  border: 1px solid #d1d5db;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
  background: #ffffff;
}

.rule-cell.special {
  background: #fefce8;
}

.rule-cell img {
  width: 82%;
  height: 82%;
  object-fit: contain;
}

.timer-box {
  margin-top: auto;
  padding: 10px 12px;
  background: #eff4f9;
  border: 1px solid #c5d3e1;
  border-radius: 8px;
  text-align: center;
}

.timer-cap {
  font-size: 12px;
  color: #455a70;
}

.timer-val {
  font-size: 26px;
  font-weight: 700;
  color: #142e49;
}

.timer-val.low {
  color: #dc2626;
}

.matrix-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.matrix-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.col-headers {
  display: grid;
  text-align: center;
  font-size: 12px;
  color: #64748b;
  margin-bottom: 4px;
}

.col-num,
.row-num {
  font-size: 12px;
  color: #64748b;
  display: flex;
  align-items: center;
  justify-content: center;
}

.matrix-rows {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}

.matrix-row {
  display: grid;
  flex: 1;
  min-height: 0;
  border-radius: 2px;
}

.matrix-row.row-active {
  outline: 2px solid #4da3ff;
  outline-offset: -1px;
  z-index: 1;
}

.sym-cell {
  border: 1px solid #e2e8f0;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 0;
  padding: 2px;
  background: #ffffff;
}

.sym-cell.cell-active {
  outline: 3px solid #ff3b30;
  outline-offset: -2px;
  background: #fff5f5;
  z-index: 2;
}

.sym-cell img {
  max-width: 78%;
  max-height: 78%;
  object-fit: contain;
}

.exp-footer {
  padding-top: 10px;
  display: flex;
  justify-content: center;
}

.key-hint {
  font-size: 15px;
  font-weight: 500;
  color: #1e293b;
  padding: 8px 16px;
}

.btn-pad.pad-row {
  display: flex;
  gap: 24px;
}

.btn-pad.pad-triangle {
  display: grid;
  grid-template-columns: 92px 92px;
  grid-template-rows: 78px 78px;
  gap: 10px 36px;
  justify-items: center;
  align-items: center;
}

.btn-pad.pad-triangle .btn-ignore {
  grid-column: span 2;
  border-radius: 999px;
  width: 82px;
  height: 82px;
  padding: 0;
}

.btn-pad.pad-triangle .btn-yes,
.btn-pad.pad-triangle .btn-no {
  border-radius: 999px;
  width: 82px;
  height: 82px;
  padding: 0;
}

.resp-btn {
  min-width: 148px;
  height: 48px;
  border-radius: 8px;
  border: 2px solid transparent;
  font-size: 17px;
  font-weight: 700;
  cursor: pointer;
  transition: transform 0.08s;
}

.resp-btn.pressed {
  transform: scale(0.92);
  border-color: #111827;
}

.btn-ignore {
  background: #f2c94c;
  color: #111827;
}

.btn-yes {
  background: #d9363e;
  color: #ffffff;
}

.btn-no {
  background: #2468c9;
  color: #ffffff;
}
</style>
