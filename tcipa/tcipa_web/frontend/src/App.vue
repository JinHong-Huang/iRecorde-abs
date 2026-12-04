<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  api,
  type MetaOptions,
  type PagePayload,
  type SessionConfig,
  type SummaryPayload,
  type TriggerStatus,
} from './api/client'
import ExperimentView from './components/ExperimentView.vue'
import InstructionView from './components/InstructionView.vue'
import MonitorView from './components/MonitorView.vue'
import RuleGuidePanel from './components/RuleGuidePanel.vue'
import SetupView from './components/SetupView.vue'

const isMonitorRoute = computed(() => window.location.pathname.startsWith('/monitor'))
const view = ref<'setup' | 'instructions' | 'experiment' | 'summary'>('setup')
const showGuideModal = ref(false)
const previewConfig = ref<SessionConfig | null>(null)

const meta = ref<MetaOptions | null>(null)
const config = ref<SessionConfig>({
  rows: 6,
  columns: 20,
  symbol_type: 'cauc',
  figure_count: 8,
  difficulty: 'EASY',
  sequence_source: 'SIMULATOR',
  duration_seconds: 900,
  seed: null,
  input_mode: 'KEYBOARD',
  hurst_fit_method: 'L2',
  monitor_enabled: true,
  button_layout: 'ROW',
  trigger: {
    mode: 'off',
    port: '',
    relay_url: 'http://127.0.0.1:18080',
    strategy: 'stimulus',
    min_interval_ms: 55,
    codes: {},
  },
})

const triggerStatus = ref<TriggerStatus>({
  connected: false,
  mode: 'off',
  port: '',
  relay_url: 'http://127.0.0.1:18080',
  strategy: 'stimulus',
  min_interval_ms: 55,
  last_error: null,
  stats: { sent: 0, throttled: 0, error: 0, skipped_off: 0 },
  recent_events: [],
})

const activeSessionId = ref<string | null>(null)
const activePage = ref<PagePayload | null>(null)
const remainingSeconds = ref(900)
const summary = ref<SummaryPayload | null>(null)
const busy = ref(false)

function closeGuideModal(): void {
  showGuideModal.value = false
  previewConfig.value = null
}

function openGuidePreview(liveCfg?: SessionConfig): void {
  previewConfig.value = liveCfg ? (JSON.parse(JSON.stringify(liveCfg)) as SessionConfig) : null
  showGuideModal.value = true
}

function onGlobalKeyDown(evt: KeyboardEvent): void {
  if (evt.key === 'Escape' && showGuideModal.value && view.value === 'setup') {
    evt.preventDefault()
    closeGuideModal()
  }
}

onMounted(async () => {
  window.addEventListener('keydown', onGlobalKeyDown)
  if (isMonitorRoute.value) return
  try {
    const [m, c, t] = await Promise.all([api.meta(), api.getConfig(), api.triggerStatus()])
    meta.value = m
    config.value = c.config
    triggerStatus.value = t
  } catch {
    // ignore initial load error
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onGlobalKeyDown)
})

function handleStarted(payload: { sessionId: string; config: SessionConfig }): void {
  activeSessionId.value = payload.sessionId
  config.value = payload.config
  closeGuideModal()
  view.value = 'instructions'
}

async function handleBegin(): Promise<void> {
  busy.value = true
  try {
    const res = await api.beginSession(activeSessionId.value)
    activeSessionId.value = res.session_id
    config.value = res.config
    activePage.value = res.page
    remainingSeconds.value = res.remaining_seconds
    view.value = 'experiment'
  } finally {
    busy.value = false
  }
}

async function handleAbortFromInstructions(): Promise<void> {
  busy.value = true
  try {
    if (activeSessionId.value) {
      await api.abortSession(activeSessionId.value)
      await api.removeMonitorSession(activeSessionId.value).catch(() => {})
    }
    activeSessionId.value = null
    view.value = 'setup'
  } finally {
    busy.value = false
  }
}

function handleFinished(s: SummaryPayload): void {
  summary.value = s
  triggerStatus.value = s.trigger
  view.value = 'summary'
}

function handleSummaryDone(): void {
  activeSessionId.value = null
  summary.value = null
  view.value = 'setup'
}

function openMonitorWindow(): void {
  window.open('/monitor', 'tcipa-monitor', 'width=1160,height=640')
}
</script>

<template>
  <div class="app-root">
    <header v-if="view !== 'experiment'" class="app-bar">
      <div class="brand">
        <span class="title">TCIPA Web</span>
        <span class="sub">认知持续注意力实验 &amp; TriggerBox 联动平台</span>
      </div>
      <div class="nav-right">
        <button
          v-if="!isMonitorRoute && view === 'setup'"
          class="btn btn-sm"
          type="button"
          @click="openGuidePreview()"
        >
          答题规则与示例
        </button>
        <button
          v-if="!isMonitorRoute"
          class="btn btn-sm"
          type="button"
          @click="openMonitorWindow"
        >
          打开副屏监控 (/monitor)
        </button>
      </div>
    </header>

    <main class="app-body">
      <MonitorView v-if="isMonitorRoute" />
      <SetupView
        v-else-if="view === 'setup'"
        :meta="meta"
        :initial-config="config"
        :trigger-status="triggerStatus"
        @started="handleStarted"
        @config-saved="(c) => (config = c)"
        @trigger-updated="(st) => (triggerStatus = st)"
        @open-monitor="openMonitorWindow"
        @open-guide="openGuidePreview"
      />
      <InstructionView
        v-else-if="view === 'instructions'"
        :config="config"
        :rule-image-url="meta?.rule_image_url ?? '/assets/figures/rule.png'"
        :busy="busy"
        @begin="handleBegin"
        @abort="handleAbortFromInstructions"
      />
      <ExperimentView
        v-else-if="view === 'experiment' && activePage && activeSessionId"
        :session-id="activeSessionId"
        :config="config"
        :initial-page="activePage"
        :initial-remaining-seconds="remainingSeconds"
        @finished="handleFinished"
      />
      <MonitorView
        v-else-if="view === 'summary' && summary"
        :summary="summary"
        @done="handleSummaryDone"
      />
    </main>

    <div
      v-if="showGuideModal && view === 'setup' && !isMonitorRoute"
      class="guide-modal-backdrop"
      @click.self="closeGuideModal"
    >
      <div class="guide-modal card" role="dialog" aria-modal="true" aria-label="TCIPA 答题规则与示例">
        <div class="guide-modal-head">
          <h2>TCIPA 答题指引与仿真试做</h2>
          <button class="btn btn-sm" type="button" @click="closeGuideModal">
            关闭 (Esc)
          </button>
        </div>
        <div class="guide-modal-body">
          <RuleGuidePanel
            :config="previewConfig ?? config"
            :rule-image-url="meta?.rule_image_url ?? '/assets/figures/rule.png'"
            :enable-keyboard-practice="true"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.app-root {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.app-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 20px;
  background: #ffffff;
  border-bottom: 1px solid var(--border);
}

.brand {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.brand .title {
  font-size: 16px;
  font-weight: 800;
  color: #0f172a;
}

.brand .sub {
  font-size: 12px;
  color: var(--text-sub);
}

.app-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.nav-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.guide-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  background: rgba(15, 23, 42, 0.52);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.guide-modal {
  width: min(1040px, 100%);
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  padding: 18px 22px;
}

.guide-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--border);
}

.guide-modal-head h2 {
  margin: 0;
  font-size: 18px;
  color: #0f172a;
}

.guide-modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
}
</style>
