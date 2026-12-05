<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import DevicePanel from './components/DevicePanel.vue'
import ElectrodeLayoutView from './components/ElectrodeLayoutView.vue'
import ImpedanceView from './components/ImpedanceView.vue'
import RecordToolbar from './components/RecordToolbar.vue'
import TriggerPanel from './components/TriggerPanel.vue'
import WaveformCanvas from './components/WaveformCanvas.vue'
import { useI18n } from './i18n'
import { useSessionStore } from './stores/session'

const store = useSessionStore()
const { L, isEn } = useI18n()

const isMobile = ref(typeof window !== 'undefined' ? window.innerWidth <= 900 : false)
const sideTab = ref<'device' | 'trigger'>('device')
const mainTab = ref<'device' | 'wave' | 'layout' | 'impedance'>(
  isMobile.value ? 'device' : 'wave',
)

function updateViewport(): void {
  const mobile = window.innerWidth <= 900
  const changed = mobile !== isMobile.value
  isMobile.value = mobile
  if (changed && !mobile && mainTab.value === 'device') {
    mainTab.value = 'wave'
  }
}

const stateText = computed(() => {
  switch (store.status.state) {
    case 'SIGNAL':
      return L('采集中', 'Acquiring')
    case 'IMPEDANCE':
      return L('阻抗检测中', 'Impedance')
    case 'IDLE':
      return L('已连接 (空闲)', 'Connected (Idle)')
    default:
      return L('未连接', 'Disconnected')
  }
})

const stateClass = computed(() => {
  switch (store.status.state) {
    case 'SIGNAL':
      return 'pill-signal'
    case 'IMPEDANCE':
      return 'pill-imp'
    case 'IDLE':
      return 'pill-idle'
    default:
      return 'pill-off'
  }
})

onMounted(() => {
  window.addEventListener('resize', updateViewport)
  store.init()
})

onUnmounted(() => {
  window.removeEventListener('resize', updateViewport)
})

watch(
  () => store.status.state,
  (next) => {
    if (next === 'SIGNAL') {
      mainTab.value = 'wave'
    } else if (next === 'IMPEDANCE') {
      mainTab.value = 'impedance'
    }
  },
)
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">
        <span class="brand-title">eConEXG</span>
        <span class="brand-sub">Web Console</span>
        <span class="state-pill" :class="stateClass">{{ stateText }}</span>
      </div>

      <div class="metrics">
        <span v-if="store.isConnected" class="metric mono metric-dev">
          {{ store.status.name }} · {{ store.status.channels.length }}ch ·
          {{ store.status.fs }}Hz
          <template v-if="store.isSignal && store.status.actual_fs > 0">
            ({{ L('实测', 'Act') }} {{ store.status.actual_fs }}Hz)
          </template>
        </span>
        <span v-if="store.status.battery !== null" class="metric mono">
          {{ L('电量', 'Bat') }} {{ store.status.battery }}%
        </span>
        <span v-if="store.isSignal" class="metric mono metric-drop">
          {{ L('丢包', 'Drop') }} {{ store.status.packet_drop }}
        </span>
        <span class="metric mono" :class="store.wsConnected ? 'ws-ok' : 'ws-err'">
          WS {{ store.wsConnected ? L('已连接', 'OK') : L('断开', 'Off') }}
        </span>
        <span
          v-if="store.health?.lan_urls?.length"
          class="metric mono lan-tip"
          :title="store.health.lan_urls.join(', ')"
        >
          LAN: {{ store.health.lan_urls[0] }}
        </span>
        <button
          class="btn btn-sm"
          :title="L('切换中英文界面', 'Switch Chinese / English')"
          @click="store.toggleLocale()"
        >
          {{ isEn ? '中文' : 'EN' }}
        </button>
        <button
          class="btn btn-sm"
          :title="L('切换白天/夜间主题', 'Toggle Light / Dark Theme')"
          @click="store.toggleTheme()"
        >
          <span class="btn-label-full">{{ store.theme === 'dark' ? L('☀ 白天模式', '☀ Light') : L('☾ 夜间模式', '☾ Dark') }}</span>
          <span class="btn-label-short">{{ store.theme === 'dark' ? '☀' : '☾' }}</span>
        </button>
        <button
          class="btn btn-danger btn-sm"
          :disabled="store.serverExited"
          @click="store.shutdownServer()"
        >
          {{ store.serverExited ? L('服务已停止', 'Stopped') : L('退出软件', 'Quit') }}
        </button>
      </div>
    </header>

    <div v-if="store.serverExited" class="shutdown-banner">
      {{
        L(
          '后端服务已安全停止并释放设备连接，您现在可以关闭此浏览器标签页。',
          'Backend server has safely stopped and released hardware devices. You may close this browser tab.',
        )
      }}
    </div>

    <div class="workspace">
      <aside class="sidebar">
        <div class="tab-switch">
          <button
            class="tab-btn"
            :class="{ active: sideTab === 'device' }"
            @click="sideTab = 'device'"
          >
            {{ L('采集设备', 'Device') }}
          </button>
          <button
            class="tab-btn"
            :class="{ active: sideTab === 'trigger' }"
            @click="sideTab = 'trigger'"
          >
            {{ L('Trigger / 光刺激', 'Trigger / Stim') }}
          </button>
        </div>

        <div class="sidebar-body">
          <DevicePanel v-show="sideTab === 'device'" @navigate="(tab) => (mainTab = tab)" />
          <TriggerPanel v-show="sideTab === 'trigger'" />
        </div>

        <div class="log-box">
          <div class="field-label" style="margin-bottom: 6px">{{ L('运行日志', 'Activity Log') }}</div>
          <div class="log-list">
            <div
              v-for="entry in store.logs"
              :key="entry.id"
              class="log-item"
              :class="entry.level"
            >
              <span class="mono log-time">[{{ entry.time }}]</span>
              <span>{{ entry.text }}</span>
            </div>
            <div v-if="store.logs.length === 0" class="log-empty">{{ L('暂无日志', 'No logs yet') }}</div>
          </div>
        </div>
      </aside>

      <main class="main-area">
        <div class="main-tabs">
          <button
            v-if="isMobile"
            class="main-tab"
            :class="{ active: mainTab === 'device' }"
            @click="mainTab = 'device'"
          >
            {{ L('设备控制', 'Device') }}
          </button>
          <button
            class="main-tab"
            :class="{ active: mainTab === 'wave' }"
            @click="mainTab = 'wave'"
          >
            {{ isMobile ? L('实时波形', 'Wave') : L('实时波形监视器', 'Waveform Monitor') }}
          </button>
          <button
            class="main-tab"
            :class="{ active: mainTab === 'layout' }"
            @click="mainTab = 'layout'"
          >
            {{ isMobile ? L('电极布置', 'Montage') : L('电极布置', 'Electrode Layout') }}
            ({{ store.isConnected ? `${store.status.channels.length}/${store.status.max_channels}` : L('方案库', 'Presets') }})
          </button>
          <button
            class="main-tab"
            :class="{ active: mainTab === 'impedance' }"
            @click="mainTab = 'impedance'"
          >
            {{ isMobile ? L('阻抗检测', 'Impedance') : L('电极阻抗检测', 'Impedance Check') }}
          </button>
        </div>

        <div class="main-content">
          <div v-if="isMobile && mainTab === 'device'" class="mobile-control-pane">
            <div class="tab-switch">
              <button
                class="tab-btn"
                :class="{ active: sideTab === 'device' }"
                @click="sideTab = 'device'"
              >
                {{ L('采集设备', 'Device') }}
              </button>
              <button
                class="tab-btn"
                :class="{ active: sideTab === 'trigger' }"
                @click="sideTab = 'trigger'"
              >
                {{ L('Trigger / 光刺激', 'Trigger / Stim') }}
              </button>
            </div>
            <div class="mobile-panel-body">
              <DevicePanel v-show="sideTab === 'device'" @navigate="(tab) => (mainTab = tab)" />
              <TriggerPanel v-show="sideTab === 'trigger'" />
            </div>
            <div class="mobile-log-box">
              <div class="field-label" style="margin-bottom: 6px">{{ L('运行日志', 'Activity Log') }}</div>
              <div class="log-list">
                <div
                  v-for="entry in store.logs"
                  :key="entry.id"
                  class="log-item"
                  :class="entry.level"
                >
                  <span class="mono log-time">[{{ entry.time }}]</span>
                  <span>{{ entry.text }}</span>
                </div>
                <div v-if="store.logs.length === 0" class="log-empty">{{ L('暂无日志', 'No logs yet') }}</div>
              </div>
            </div>
          </div>

          <WaveformCanvas v-show="mainTab === 'wave'" />
          <ElectrodeLayoutView v-show="mainTab === 'layout'" />
          <ImpedanceView v-show="mainTab === 'impedance'" />
        </div>

        <RecordToolbar v-if="store.isConnected" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  padding-top: env(safe-area-inset-top, 0px);
  padding-right: env(safe-area-inset-right, 0px);
  padding-bottom: env(safe-area-inset-bottom, 0px);
  padding-left: env(safe-area-inset-left, 0px);
}

.topbar {
  min-height: 48px;
  padding: 6px 14px;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  flex-shrink: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.brand-title {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--accent);
}

.brand-sub {
  font-size: 12px;
  color: var(--text-secondary);
}

.state-pill {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}
.pill-off {
  background: var(--pill-off-bg);
  color: var(--text-secondary);
}
.pill-idle {
  background: var(--pill-idle-bg);
  color: var(--info-text);
}
.pill-signal {
  background: var(--pill-signal-bg);
  color: var(--ok-text);
}
.pill-imp {
  background: var(--pill-imp-bg);
  color: var(--warn-text);
}

.metrics {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.metric {
  font-size: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.ws-ok {
  color: var(--ok-text);
}
.ws-err {
  color: var(--err-text);
}

.btn-label-short {
  display: none;
}

.shutdown-banner {
  padding: 8px 14px;
  background: var(--notice-err-bg);
  border-bottom: 1px solid rgba(239, 68, 68, 0.4);
  color: var(--notice-err-text);
  text-align: center;
  font-weight: 500;
}

.workspace {
  flex: 1;
  min-height: 0;
  display: flex;
}

.sidebar {
  width: 310px;
  flex-shrink: 0;
  background: var(--bg-panel);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.tab-switch {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-bottom: 1px solid var(--border);
}

.tab-btn {
  padding: 9px 8px;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--text-secondary);
  cursor: pointer;
  font-weight: 500;
}

.tab-btn.active {
  color: var(--accent);
  border-bottom-color: var(--accent);
  background: rgba(56, 189, 248, 0.06);
}

.sidebar-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
}

.log-box {
  height: 155px;
  flex-shrink: 0;
  border-top: 1px solid var(--border);
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  background: var(--bg-input);
}

.log-list {
  flex: 1;
  overflow-y: auto;
  font-size: 11px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.log-item {
  color: var(--text-secondary);
  word-break: break-word;
}
.log-item.warn {
  color: var(--warn-text);
}
.log-item.error {
  color: var(--err-text);
}

.log-time {
  color: var(--text-muted);
  margin-right: 5px;
}

.log-empty {
  color: var(--text-muted);
}

.main-area {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.main-tabs {
  display: flex;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
  padding: 0 12px;
  gap: 16px;
  overflow-x: auto;
  scrollbar-width: none;
  flex-shrink: 0;
}

.main-tabs::-webkit-scrollbar {
  display: none;
}

.main-tab {
  padding: 9px 4px;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--text-secondary);
  cursor: pointer;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
}

.main-tab.active {
  color: var(--text-primary);
  border-bottom-color: var(--accent);
}

.main-content {
  flex: 1;
  min-height: 0;
  position: relative;
}

.mobile-control-pane {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  background: var(--bg-root);
}

.mobile-panel-body {
  padding: 12px;
  background: var(--bg-panel);
}

.mobile-log-box {
  margin: 10px 12px 14px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-panel);
  min-height: 130px;
  max-height: 220px;
  display: flex;
  flex-direction: column;
}

@media (max-width: 900px) {
  .sidebar {
    display: none;
  }

  .topbar {
    padding: 6px 10px;
    gap: 6px;
  }

  .brand-sub,
  .lan-tip,
  .metric-drop {
    display: none;
  }

  .metrics {
    gap: 6px;
  }

  .metric-dev {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .btn-label-full {
    display: none;
  }

  .btn-label-short {
    display: inline;
  }

  .main-tabs {
    padding: 0 8px;
    gap: 12px;
  }

  .main-tab {
    padding: 10px 4px;
    font-size: 13px;
  }
}

@media (max-width: 520px) {
  .metric-dev {
    display: none;
  }
}
</style>
