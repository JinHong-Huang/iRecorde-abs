<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  api,
  type Decision,
  type PagePayload,
  type SessionConfig,
  type SummaryPayload,
} from '../api/client'
import { useI18n } from '../i18n'

const { L } = useI18n()

const props = defineProps<{
  sessionId: string
  config: SessionConfig
  initialPage: PagePayload
  initialRemainingSeconds: number
}>()

const emit = defineEmits<{
  (e: 'finished', summary: SummaryPayload): void
}>()

const matrixScrollRef = ref<HTMLDivElement | null>(null)
const page = ref<PagePayload>(props.initialPage)
const activeIndex = ref(props.initialPage.active_index)
const remainingSeconds = ref(props.initialRemainingSeconds)
const submitting = ref(false)
const completingState = ref(false)
const showAbortConfirm = ref(false)
const activeButtonFeedback = ref<Decision | null>(null)
const lastTriggerText = ref<string>('')
const isNarrowViewport = ref(false)

let onsetPerfMs = performance.now()
let lastTickPerf = performance.now()
let countdownTimer: number | null = null
let completing = false

function updateViewportMode(): void {
  if (typeof window === 'undefined') return
  isNarrowViewport.value = window.innerWidth <= 900
}

const activeRow = computed(() => Math.floor(activeIndex.value / page.value.columns))
const activeCol = computed(() => activeIndex.value % page.value.columns)
const totalCells = computed(() => page.value.rows * page.value.columns)

const visibleRules = computed(() => {
  if (props.config.difficulty === 'EASY') {
    return page.value.rules.slice(0, 1)
  }
  return page.value.rules
})

const currentActiveRule = computed(() => {
  if (props.config.difficulty === 'EASY') {
    return page.value.rules[0] ?? null
  }
  return page.value.rules[activeRow.value] ?? page.value.rules[0] ?? null
})

const matrixGridColumnsStyle = computed(() =>
  isNarrowViewport.value
    ? `26px repeat(${page.value.columns}, minmax(40px, 1fr))`
    : `28px repeat(${page.value.columns}, minmax(0, 1fr))`,
)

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

function scrollActiveCellIntoView(): void {
  const container = matrixScrollRef.value
  if (!container) return
  if (container.scrollWidth <= container.clientWidth + 2 && container.scrollHeight <= container.clientHeight + 2) {
    return
  }
  const activeEl = container.querySelector('.sym-cell.cell-active') as HTMLElement | null
  if (activeEl && typeof activeEl.scrollIntoView === 'function') {
    activeEl.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' })
  }
}

watch(
  () => props.initialPage,
  (nextPage) => {
    page.value = nextPage
    activeIndex.value = nextPage.active_index
    void scheduleStimulusOnset()
  },
)

watch([activeIndex, () => page.value.number, isNarrowViewport], () => {
  void nextTick(() => {
    scrollActiveCellIntoView()
  })
})

async function scheduleStimulusOnset(): Promise<void> {
  await nextTick()
  scrollActiveCellIntoView()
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
  if (submitting.value || completing || showAbortConfirm.value) return
  submitting.value = true
  const rtSeconds = Math.max(0, (performance.now() - onsetPerfMs) / 1000.0)
  const wallTime = new Date().toISOString()

  activeButtonFeedback.value = decision
  window.setTimeout(() => {
    if (activeButtonFeedback.value === decision) activeButtonFeedback.value = null
  }, 140)

  try {
    const res = await api.respond(decision, rtSeconds, wallTime, props.sessionId)
    remainingSeconds.value = res.remaining_seconds
    if (res.trigger_event) {
      lastTriggerText.value = `T${res.trigger_event.code} (${res.trigger_event.status})`
    }
    if (res.finished && res.summary) {
      completing = true
      completingState.value = true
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

function requestAbort(): void {
  if (completing) return
  showAbortConfirm.value = true
}

function cancelAbort(): void {
  showAbortConfirm.value = false
}

async function confirmAbort(): Promise<void> {
  if (completing) return
  showAbortConfirm.value = false
  completing = true
  completingState.value = true
  try {
    const summary = await api.abortSession(props.sessionId)
    emit('finished', summary)
  } catch {
    completing = false
    completingState.value = false
  }
}

async function handleComplete(): Promise<void> {
  if (completing) return
  showAbortConfirm.value = false
  completing = true
  completingState.value = true
  try {
    const summary = await api.completeSession(props.sessionId)
    emit('finished', summary)
  } catch {
    completing = false
    completingState.value = false
  }
}

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  const key = evt.key.toLowerCase()
  if (showAbortConfirm.value) {
    if (key === 'escape') {
      evt.preventDefault()
      cancelAbort()
    } else if (key === 'enter') {
      evt.preventDefault()
      void confirmAbort()
    }
    return
  }
  if (key === 'escape') {
    evt.preventDefault()
    requestAbort()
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

onMounted(() => {
  updateViewportMode()
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateViewportMode)
  }
  window.addEventListener('keydown', onKeyDown)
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
  window.removeEventListener('resize', updateViewportMode)
  window.removeEventListener('keydown', onKeyDown)
  if (countdownTimer !== null) {
    window.clearInterval(countdownTimer)
  }
})
</script>

<template>
  <div class="exp-stage">
    <div class="exp-top">
      <div class="exp-meta mono">
        <span>{{ L(`第 ${page.number} 页`, `Page ${page.number}`) }} · {{ activeIndex + 1 }}/{{ totalCells }}</span>
        <span v-if="lastTriggerText" class="trig-badge">{{ lastTriggerText }}</span>
      </div>
      <div class="exp-actions">
        <button class="btn btn-danger btn-sm" type="button" @click="requestAbort">
          <span class="hide-xs">{{ L('退出 (Esc)', 'Abort (Esc)') }}</span>
          <span class="show-xs">{{ L('退出', 'Abort') }}</span>
        </button>
      </div>
    </div>

    <!-- Pinned compact active-row rule bar + countdown for mobile/tablet (<= 900px) -->
    <div v-if="currentActiveRule" class="mobile-rule-bar">
      <div class="m-rule-left">
        <span class="m-rule-badge">
          {{
            config.difficulty === 'EASY'
              ? L('全局规则', 'Shared Rule')
              : L(`第 ${activeRow + 1} 行规则`, `Row ${activeRow + 1} Rule`)
          }}
        </span>
        <div class="m-rule-symbols">
          <div class="m-rule-item">
            <span class="m-rule-lbl">{{ L('目标', 'Target') }}</span>
            <div class="m-rule-cell">
              <img :src="symbolSrc(currentActiveRule.targets[0])" :alt="L('目标1', 'Target 1')" />
            </div>
          </div>
          <div class="m-rule-item">
            <span class="m-rule-lbl">{{ L('目标', 'Target') }}</span>
            <div class="m-rule-cell">
              <img :src="symbolSrc(currentActiveRule.targets[1])" :alt="L('目标2', 'Target 2')" />
            </div>
          </div>
          <div class="m-rule-item">
            <span class="m-rule-lbl special-lbl">{{ L('特殊', 'Special') }}</span>
            <div class="m-rule-cell special">
              <img :src="symbolSrc(currentActiveRule.special)" :alt="L('特殊', 'Special')" />
            </div>
          </div>
        </div>
      </div>

      <div class="m-timer-box">
        <span class="m-timer-cap">{{ L('剩余', 'Left') }}</span>
        <span class="m-timer-val mono" :class="{ low: remainingSeconds <= 30 }">
          {{ formattedTime }}
        </span>
      </div>
    </div>

    <div class="exp-main">
      <aside class="rule-pane">
        <div class="section-title">{{ L('对照规则区', 'Reference Rules') }}</div>
        <div class="rule-sub">{{ L('目标=阳性 · 黄底=特殊', 'Target=Positive · Yellow=Special') }}</div>
        <div class="rule-header-row">
          <span></span>
          <span>{{ L('目标', 'Target') }}</span>
          <span>{{ L('目标', 'Target') }}</span>
          <span>{{ L('特殊', 'Special') }}</span>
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
            <span class="row-num mono">{{ config.difficulty === 'EASY' ? L('全部', 'All') : rIdx + 1 }}</span>
            <div class="rule-cell">
              <img :src="symbolSrc(rule.targets[0])" :alt="L('目标1', 'Target 1')" />
            </div>
            <div class="rule-cell">
              <img :src="symbolSrc(rule.targets[1])" :alt="L('目标2', 'Target 2')" />
            </div>
            <div class="rule-cell special">
              <img :src="symbolSrc(rule.special)" :alt="L('特殊', 'Special')" />
            </div>
          </div>
        </div>

        <div class="timer-box">
          <div class="timer-cap">{{ L('剩余时间', 'Time Remaining') }}</div>
          <div class="timer-val mono" :class="{ low: remainingSeconds <= 30 }">
            {{ formattedTime }}
          </div>
        </div>
      </aside>

      <section class="matrix-pane">
        <div class="section-title matrix-title">
          {{ L('逐格判断区（按红框顺序）', 'Stimulus Grid (Follow Red Frame)') }}
        </div>
        <div ref="matrixScrollRef" class="matrix-scroll">
          <div class="matrix-wrap">
            <div
              class="col-headers"
              :style="{ gridTemplateColumns: matrixGridColumnsStyle }"
            >
              <span class="sticky-col-head"></span>
              <span v-for="c in page.columns" :key="c" class="col-num mono">{{ c }}</span>
            </div>

            <div class="matrix-rows">
              <div
                v-for="r in page.rows"
                :key="r"
                class="matrix-row"
                :class="{ 'row-active': r - 1 === activeRow }"
                :style="{ gridTemplateColumns: matrixGridColumnsStyle }"
              >
                <span class="row-num sticky-row-num mono">{{ r }}</span>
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
        </div>
      </section>
    </div>

    <footer class="exp-footer">
      <div
        class="btn-pad"
        :class="
          config.input_mode === 'BUTTON' && config.button_layout === 'TRIANGLE' && !isNarrowViewport
            ? 'pad-triangle'
            : config.input_mode === 'BUTTON' && config.button_layout === 'TRIANGLE'
              ? 'pad-triangle pad-triangle-mobile'
              : 'pad-row'
        "
      >
        <button
          type="button"
          class="resp-btn btn-ignore"
          :class="{ pressed: activeButtonFeedback === 'I' }"
          @click="submitDecision('I')"
        >
          <span class="resp-label">{{ L('忽略 (I)', 'Ignore (I)') }}</span>
          <span class="resp-sub">
            {{ L('非目标', 'Non-target') }}<template v-if="config.input_mode === 'KEYBOARD'"> · J</template>
          </span>
        </button>
        <button
          type="button"
          class="resp-btn btn-yes"
          :class="{ pressed: activeButtonFeedback === 'Y' }"
          @click="submitDecision('Y')"
        >
          <span class="resp-label">{{ L('是 (Y)', 'Yes (Y)') }}</span>
          <span class="resp-sub">
            {{ L('目标+前特殊', 'Target+Special') }}<template v-if="config.input_mode === 'KEYBOARD'"> · K</template>
          </span>
        </button>
        <button
          type="button"
          class="resp-btn btn-no"
          :class="{ pressed: activeButtonFeedback === 'N' }"
          @click="submitDecision('N')"
        >
          <span class="resp-label">{{ L('否 (N)', 'No (N)') }}</span>
          <span class="resp-sub">
            {{ L('目标+前非特殊', 'Target+Other') }}<template v-if="config.input_mode === 'KEYBOARD'"> · L</template>
          </span>
        </button>
      </div>
    </footer>

    <!-- Abort Confirmation Modal -->
    <div v-if="showAbortConfirm" class="exp-overlay" @click.self="cancelAbort">
      <div
        class="confirm-dialog card"
        role="dialog"
        aria-modal="true"
        :aria-label="L('确认提前中止实验', 'Confirm Abort Experiment')"
      >
        <h3>{{ L('确认提前中止实验？', 'Abort Experiment Early?') }}</h3>
        <p>
          {{
            L(
              '已完成的所有试次与计时数据会自动保存，并立即进入实验结果摘要页面。',
              'All completed trials and timing records will be saved automatically before opening the summary view.',
            )
          }}
        </p>
        <div class="confirm-actions">
          <button class="btn" type="button" @click="cancelAbort">
            {{ L('继续实验 (Esc)', 'Resume (Esc)') }}
          </button>
          <button class="btn btn-danger" type="button" @click="confirmAbort">
            {{ L('确认中止 (Enter)', 'Confirm Abort (Enter)') }}
          </button>
        </div>
      </div>
    </div>

    <!-- Completing Overlay -->
    <div v-if="completingState" class="exp-overlay">
      <div class="confirm-dialog card saving-box">
        <h3>{{ L('实验已结束，正在汇总结果…', 'Session complete — saving results...') }}</h3>
        <p>{{ L('请稍候，即将展示行为指标、Hurst 曲线与数据下载。', 'Please wait while metrics, Hurst fit, and exports are prepared.') }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.exp-stage {
  position: relative;
  height: 100%;
  height: 100dvh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  color: #111827;
  padding: max(10px, env(safe-area-inset-top)) max(18px, env(safe-area-inset-right))
    max(12px, env(safe-area-inset-bottom)) max(18px, env(safe-area-inset-left));
  user-select: none;
  overflow: hidden;
}

.exp-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  flex-shrink: 0;
}

.exp-meta {
  font-size: 13px;
  color: #475569;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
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
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.show-xs {
  display: none;
}

/* Mobile compact rule bar (hidden on desktop) */
.mobile-rule-bar {
  display: none;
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
  min-height: 0;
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
  min-width: 0;
}

.matrix-scroll {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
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
  flex-shrink: 0;
}

.btn-pad.pad-row {
  display: flex;
  gap: 20px;
}

.btn-pad.pad-triangle {
  display: grid;
  grid-template-columns: 96px 96px;
  grid-template-rows: 84px 84px;
  gap: 10px 36px;
  justify-items: center;
  align-items: center;
}

.btn-pad.pad-triangle .btn-ignore {
  grid-column: span 2;
  border-radius: 999px;
  width: 88px;
  height: 88px;
  min-width: 0;
  padding: 4px;
}

.btn-pad.pad-triangle .btn-yes,
.btn-pad.pad-triangle .btn-no {
  border-radius: 999px;
  width: 88px;
  height: 88px;
  min-width: 0;
  padding: 4px;
}

.btn-pad.pad-triangle .resp-sub {
  display: none;
}

.resp-btn {
  min-width: 158px;
  min-height: 54px;
  padding: 6px 14px;
  border-radius: 10px;
  border: 2px solid transparent;
  cursor: pointer;
  touch-action: manipulation;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  transition: transform 0.08s;
}

.resp-label {
  font-size: 16px;
  font-weight: 700;
  line-height: 1.15;
}

.resp-sub {
  font-size: 11px;
  opacity: 0.9;
  line-height: 1.15;
}

.resp-btn.pressed {
  transform: scale(0.93);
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

/* Modal & Overlay */
.exp-overlay {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(15, 23, 42, 0.56);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.confirm-dialog {
  width: min(440px, 100%);
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 20px 22px;
}

.confirm-dialog h3 {
  margin: 0;
  font-size: 17px;
  color: #0f172a;
}

.confirm-dialog p {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-sub);
}

.confirm-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 4px;
}

.saving-box {
  text-align: center;
}

/* ==================== Mobile & Tablet Responsive (<= 900px) ==================== */
@media (max-width: 900px) {
  .exp-stage {
    padding: max(8px, env(safe-area-inset-top)) max(10px, env(safe-area-inset-right))
      max(10px, env(safe-area-inset-bottom)) max(10px, env(safe-area-inset-left));
  }

  .exp-top {
    margin-bottom: 6px;
  }

  .exp-meta {
    font-size: 12px;
    gap: 6px;
  }

  .rule-pane {
    display: none;
  }

  .mobile-rule-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 6px 10px;
    margin-bottom: 6px;
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    flex-shrink: 0;
  }

  .m-rule-left {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .m-rule-badge {
    padding: 3px 7px;
    border-radius: 6px;
    background: #dbeafe;
    color: #1e40af;
    font-size: 11px;
    font-weight: 700;
    white-space: nowrap;
  }

  .m-rule-symbols {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .m-rule-item {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
  }

  .m-rule-lbl {
    font-size: 10px;
    font-weight: 600;
    color: #475569;
    line-height: 1;
  }

  .m-rule-lbl.special-lbl {
    color: #a16207;
  }

  .m-rule-cell {
    width: 34px;
    height: 34px;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    background: #ffffff;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 3px;
  }

  .m-rule-cell.special {
    background: #fefce8;
    border-color: #eab308;
  }

  .m-rule-cell img {
    width: 84%;
    height: 84%;
    object-fit: contain;
  }

  .m-timer-box {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    padding: 4px 9px;
    background: #eff4f9;
    border: 1px solid #c5d3e1;
    border-radius: 7px;
    flex-shrink: 0;
  }

  .m-timer-cap {
    font-size: 10px;
    color: #455a70;
    line-height: 1.1;
  }

  .m-timer-val {
    font-size: 18px;
    font-weight: 800;
    color: #142e49;
    line-height: 1.15;
  }

  .m-timer-val.low {
    color: #dc2626;
  }

  .exp-main {
    grid-template-columns: 1fr;
    gap: 0;
  }

  .matrix-title {
    font-size: 12px;
    color: #64748b;
    margin-bottom: 4px;
  }

  .matrix-scroll {
    overflow: auto;
    -webkit-overflow-scrolling: touch;
    scroll-behavior: smooth;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 4px 6px 6px 2px;
    background: #ffffff;
  }

  .matrix-wrap {
    width: max-content;
    min-width: 100%;
    flex: 1;
  }

  .sticky-col-head,
  .sticky-row-num {
    position: sticky;
    left: 0;
    background: #ffffff;
    z-index: 3;
  }

  .matrix-row.row-active .sticky-row-num {
    background: #eff6ff;
    color: #1d4ed8;
    font-weight: 700;
  }

  .sym-cell {
    min-width: 40px;
    min-height: 40px;
    aspect-ratio: 1 / 1;
  }

  .exp-footer {
    padding-top: 8px;
    border-top: 1px solid #e2e8f0;
    margin-top: 6px;
    background: #ffffff;
  }

  .btn-pad.pad-row {
    width: 100%;
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }

  .btn-pad.pad-row .resp-btn {
    min-width: 0;
    min-height: 58px;
    padding: 8px 6px;
  }

  .btn-pad.pad-triangle-mobile {
    grid-template-columns: 80px 80px;
    grid-template-rows: 70px 70px;
    gap: 8px 28px;
  }

  .btn-pad.pad-triangle-mobile .btn-ignore,
  .btn-pad.pad-triangle-mobile .btn-yes,
  .btn-pad.pad-triangle-mobile .btn-no {
    width: 72px;
    height: 72px;
  }

  .resp-label {
    font-size: 15px;
  }

  .resp-sub {
    font-size: 10.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 100%;
  }
}

@media (max-width: 520px) {
  .hide-xs {
    display: none;
  }

  .show-xs {
    display: inline;
  }

  .m-rule-badge {
    font-size: 10px;
    padding: 2px 5px;
  }

  .m-rule-cell {
    width: 30px;
    height: 30px;
  }

  .m-timer-val {
    font-size: 16px;
  }

  .confirm-actions {
    flex-direction: column-reverse;
  }

  .confirm-actions .btn {
    width: 100%;
  }
}
</style>
