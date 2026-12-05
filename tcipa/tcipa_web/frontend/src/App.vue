<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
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
import { useI18n } from './i18n'
import { useRouter, type RouteName } from './router'

const { isZh, isEn, L, toggleLocale } = useI18n()
const { routeName, isMonitorRoute, push: pushRoute, replace: replaceRoute } = useRouter()

const SESSION_STORAGE_KEY = 'tcipa-active-session-id'
const showGuideModal = ref(false)
const previewConfig = ref<SessionConfig | null>(null)
const restoringSession = ref(false)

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
let setupSyncTimer: number | null = null

const CONFIG_SYNC_KEY = 'tcipa-config-sync'

function readStoredSessionId(): string | null {
  try {
    return window.sessionStorage.getItem(SESSION_STORAGE_KEY)
  } catch {
    return null
  }
}

function saveStoredSessionId(sid: string | null): void {
  try {
    if (sid) {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, sid)
    } else {
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY)
    }
  } catch {
    // ignore storage errors
  }
}

async function refreshBackendConfig(): Promise<void> {
  if (isMonitorRoute.value || routeName.value !== 'start') return
  try {
    const [c, t] = await Promise.all([api.getConfig(), api.triggerStatus()])
    config.value = c.config
    triggerStatus.value = t
  } catch {
    // ignore background sync error
  }
}

function onWindowFocusOrVisible(): void {
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
  void refreshBackendConfig()
}

function onStorageSync(evt: StorageEvent): void {
  if (evt.key === CONFIG_SYNC_KEY) {
    void refreshBackendConfig()
  }
}

function closeGuideModal(): void {
  showGuideModal.value = false
  previewConfig.value = null
}

function openGuidePreview(liveCfg?: SessionConfig): void {
  previewConfig.value = liveCfg ? (JSON.parse(JSON.stringify(liveCfg)) as SessionConfig) : null
  showGuideModal.value = true
}

function onGlobalKeyDown(evt: KeyboardEvent): void {
  if (evt.key === 'Escape' && showGuideModal.value && routeName.value === 'start') {
    evt.preventDefault()
    closeGuideModal()
  }
}

async function loadInitialMetaAndConfig(): Promise<void> {
  try {
    const [m, c, t] = await Promise.all([api.meta(), api.getConfig(), api.triggerStatus()])
    meta.value = m
    config.value = c.config
    triggerStatus.value = t
  } catch {
    // ignore initial load error
  }
}

async function tryRestoreSessionForRoute(targetRoute: RouteName): Promise<void> {
  if (targetRoute === 'monitor' || targetRoute === 'start') return
  const savedSid = activeSessionId.value ?? readStoredSessionId()
  if (!savedSid) {
    if (targetRoute === 'testing' || targetRoute === 'summary') {
      replaceRoute('/start')
    }
    return
  }

  restoringSession.value = true
  try {
    const detail = await api.getSession(savedSid)
    config.value = detail.config
    triggerStatus.value = detail.trigger
    activeSessionId.value = detail.session_id

    if (detail.state === 'active' && detail.page) {
      activePage.value = detail.page
      remainingSeconds.value = detail.remaining_seconds
      summary.value = null
      if (targetRoute !== 'testing') {
        replaceRoute('/testing')
      }
      return
    }
    if (detail.state === 'instructions') {
      activePage.value = null
      summary.value = null
      if (targetRoute !== 'guard') {
        replaceRoute('/guard')
      }
      return
    }
    if ((detail.state === 'completed' || detail.state === 'aborted') && detail.summary) {
      activePage.value = null
      summary.value = detail.summary
      if (targetRoute !== 'summary') {
        replaceRoute('/summary')
      }
      return
    }
    saveStoredSessionId(null)
    activeSessionId.value = null
    if (targetRoute !== 'guard') {
      replaceRoute('/start')
    }
  } catch {
    saveStoredSessionId(null)
    activeSessionId.value = null
    activePage.value = null
    summary.value = null
    if (targetRoute === 'testing' || targetRoute === 'summary') {
      replaceRoute('/start')
    }
  } finally {
    restoringSession.value = false
  }
}

watch(routeName, (next, prev) => {
  if (next !== 'start') {
    closeGuideModal()
  }
  // Protect active timed experiment from accidental browser back navigation
  if (prev === 'testing' && next !== 'testing' && activePage.value && activeSessionId.value && !summary.value) {
    replaceRoute('/testing')
    return
  }
  if (next === 'start') {
    if (!meta.value) {
      void loadInitialMetaAndConfig()
    } else {
      void refreshBackendConfig()
    }
    return
  }
  if (next === 'testing' && (!activePage.value || !activeSessionId.value)) {
    void tryRestoreSessionForRoute('testing')
    return
  }
  if (next === 'summary' && !summary.value) {
    void tryRestoreSessionForRoute('summary')
    return
  }
  if (next === 'guard' && !activeSessionId.value && readStoredSessionId()) {
    void tryRestoreSessionForRoute('guard')
  }
})

onMounted(async () => {
  window.addEventListener('keydown', onGlobalKeyDown)
  window.addEventListener('focus', onWindowFocusOrVisible)
  document.addEventListener('visibilitychange', onWindowFocusOrVisible)
  window.addEventListener('storage', onStorageSync)
  setupSyncTimer = window.setInterval(() => {
    if (routeName.value === 'start' && document.visibilityState !== 'hidden') {
      void refreshBackendConfig()
    }
  }, 5000)

  if (isMonitorRoute.value) return
  const needsRestore =
    routeName.value === 'guard' || routeName.value === 'testing' || routeName.value === 'summary'
  if (needsRestore && readStoredSessionId()) {
    restoringSession.value = true
  }
  await loadInitialMetaAndConfig()
  if (needsRestore) {
    await tryRestoreSessionForRoute(routeName.value)
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onGlobalKeyDown)
  window.removeEventListener('focus', onWindowFocusOrVisible)
  document.removeEventListener('visibilitychange', onWindowFocusOrVisible)
  window.removeEventListener('storage', onStorageSync)
  if (setupSyncTimer !== null) {
    window.clearInterval(setupSyncTimer)
    setupSyncTimer = null
  }
})

function handleStarted(payload: { sessionId: string; config: SessionConfig }): void {
  activeSessionId.value = payload.sessionId
  saveStoredSessionId(payload.sessionId)
  config.value = payload.config
  activePage.value = null
  summary.value = null
  closeGuideModal()
  pushRoute('/guard')
}

async function handleBegin(): Promise<void> {
  if (!activeSessionId.value) {
    replaceRoute('/start')
    return
  }
  busy.value = true
  try {
    const res = await api.beginSession(activeSessionId.value)
    activeSessionId.value = res.session_id
    saveStoredSessionId(res.session_id)
    config.value = res.config
    activePage.value = res.page
    remainingSeconds.value = res.remaining_seconds
    summary.value = null
    pushRoute('/testing')
  } finally {
    busy.value = false
  }
}

async function handleAbortFromInstructions(): Promise<void> {
  if (!activeSessionId.value) {
    pushRoute('/start')
    return
  }
  busy.value = true
  try {
    await api.abortSession(activeSessionId.value)
    await api.removeMonitorSession(activeSessionId.value).catch(() => {})
    activeSessionId.value = null
    saveStoredSessionId(null)
    activePage.value = null
    summary.value = null
    replaceRoute('/start')
  } finally {
    busy.value = false
  }
}

function handleFinished(s: SummaryPayload): void {
  summary.value = s
  activePage.value = null
  triggerStatus.value = s.trigger
  replaceRoute('/summary')
}

function handleSummaryDone(): void {
  activeSessionId.value = null
  saveStoredSessionId(null)
  activePage.value = null
  summary.value = null
  pushRoute('/start')
  void refreshBackendConfig()
}

function openMonitorWindow(tab: 'monitor' | 'settings' = 'monitor'): void {
  const url = tab === 'settings' ? '/monitor/settings' : '/monitor'
  const features = window.innerWidth > 900 ? 'width=1180,height=720' : undefined
  const win = window.open(url, 'tcipa-monitor', features)
  if (win) {
    win.focus()
  } else {
    pushRoute(url)
  }
}
</script>

<template>
  <div class="app-root">
    <header v-if="routeName !== 'testing'" class="app-bar">
      <div class="brand">
        <span class="title">TCIPA Web</span>
        <span class="sub">
          {{ L('认知持续注意力实验平台', 'Cognitive Sustained Attention Platform') }}
        </span>
      </div>
      <div class="nav-right">
        <button
          v-if="!isMonitorRoute && routeName === 'start'"
          class="btn btn-sm"
          type="button"
          @click="openGuidePreview()"
        >
          {{ L('1:1 仿真试做', '1:1 Practice') }}
        </button>
        <button
          v-if="!isMonitorRoute"
          class="btn btn-sm"
          type="button"
          @click="openMonitorWindow('monitor')"
        >
          <span class="nav-btn-full">{{ L('主试后台 (/monitor)', 'Admin Console (/monitor)') }}</span>
          <span class="nav-btn-short">{{ L('后台', 'Admin') }}</span>
        </button>
        <a
          v-else
          href="/start"
          class="btn btn-sm nav-link-btn"
          @click.prevent="pushRoute('/start')"
        >
          <span class="nav-btn-full">{{ L('被试入口 (/start)', 'Participant View (/start)') }}</span>
          <span class="nav-btn-short">{{ L('被试端', 'Test') }}</span>
        </a>
        <button
          class="lang-toggle"
          type="button"
          :aria-label="L('切换为英文界面', 'Switch language to Chinese')"
          :title="L('切换语言 (中 / EN)', 'Switch Language (中 / EN)')"
          @click="toggleLocale"
        >
          <span class="lang-opt" :class="{ active: isZh }">中</span>
          <span class="lang-sep">/</span>
          <span class="lang-opt" :class="{ active: isEn }">EN</span>
        </button>
      </div>
    </header>

    <main class="app-body">
      <div v-if="restoringSession" class="restore-box">
        {{ L('正在恢复实验会话…', 'Restoring session...') }}
      </div>
      <MonitorView v-else-if="isMonitorRoute" />
      <SetupView
        v-else-if="routeName === 'start'"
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
        v-else-if="routeName === 'guard'"
        :config="config"
        :busy="busy"
        :has-session="Boolean(activeSessionId)"
        @begin="handleBegin"
        @abort="handleAbortFromInstructions"
      />
      <ExperimentView
        v-else-if="routeName === 'testing' && activePage && activeSessionId"
        :session-id="activeSessionId"
        :config="config"
        :initial-page="activePage"
        :initial-remaining-seconds="remainingSeconds"
        @finished="handleFinished"
      />
      <MonitorView
        v-else-if="routeName === 'summary' && summary"
        :summary="summary"
        @done="handleSummaryDone"
      />
    </main>

    <div
      v-if="showGuideModal && routeName === 'start' && !isMonitorRoute"
      class="guide-modal-backdrop"
      @click.self="closeGuideModal"
    >
      <div
        class="guide-modal card"
        role="dialog"
        aria-modal="true"
        :aria-label="L('TCIPA 1:1 仿真试做', 'TCIPA 1:1 Interactive Practice')"
      >
        <div class="guide-modal-head">
          <h2>{{ L('TCIPA 1:1 仿真试做', 'TCIPA 1:1 Interactive Practice') }}</h2>
          <button class="btn btn-sm" type="button" @click="closeGuideModal">
            {{ L('关闭 (Esc)', 'Close (Esc)') }}
          </button>
        </div>
        <div class="guide-modal-body">
          <RuleGuidePanel
            :config="previewConfig ?? config"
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
  height: 100dvh;
  display: flex;
  flex-direction: column;
}

.app-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: max(10px, env(safe-area-inset-top)) max(20px, env(safe-area-inset-right)) 10px
    max(20px, env(safe-area-inset-left));
  background: #ffffff;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

.brand {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.brand .title {
  font-size: 16px;
  font-weight: 800;
  color: #0f172a;
  white-space: nowrap;
}

.brand .sub {
  font-size: 12px;
  color: var(--text-sub);
}

.app-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding-bottom: env(safe-area-inset-bottom);
}

.restore-box {
  padding: 40px 20px;
  text-align: center;
  color: var(--text-sub);
  font-size: 14px;
}

.nav-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.nav-btn-short {
  display: none;
}

.nav-link-btn {
  text-decoration: none;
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
  max-height: 90dvh;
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

@media (max-width: 640px) {
  .app-bar {
    padding: max(8px, env(safe-area-inset-top)) max(12px, env(safe-area-inset-right)) 8px
      max(12px, env(safe-area-inset-left));
  }

  .nav-right {
    gap: 6px;
  }

  .nav-btn-full {
    display: none;
  }

  .nav-btn-short {
    display: inline;
  }

  .guide-modal-backdrop {
    padding: 8px;
  }

  .guide-modal {
    max-height: 94dvh;
    padding: 12px 14px;
  }

  .guide-modal-head {
    padding-bottom: 10px;
    margin-bottom: 10px;
  }

  .guide-modal-head h2 {
    font-size: 16px;
  }
}

@media (max-width: 560px) {
  .brand .sub {
    display: none;
  }
}
</style>
