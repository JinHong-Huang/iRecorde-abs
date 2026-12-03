<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import DevicePanel from './components/DevicePanel.vue'
import ElectrodeLayoutView from './components/ElectrodeLayoutView.vue'
import ImpedanceView from './components/ImpedanceView.vue'
import RecordToolbar from './components/RecordToolbar.vue'
import TriggerPanel from './components/TriggerPanel.vue'
import WaveformCanvas from './components/WaveformCanvas.vue'
import { useSessionStore } from './stores/session'

const store = useSessionStore()

const sideTab = ref<'device' | 'trigger'>('device')
const mainTab = ref<'wave' | 'layout' | 'impedance'>('wave')

const stateText = computed(() => {
  switch (store.status.state) {
    case 'SIGNAL':
      return '采集中'
    case 'IMPEDANCE':
      return '阻抗检测中'
    case 'IDLE':
      return '已连接 (空闲)'
    default:
      return '未连接'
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
  store.init()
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
        <span v-if="store.isConnected" class="metric mono">
          {{ store.status.name }} · {{ store.status.channels.length }}ch ·
          {{ store.status.fs }}Hz
          <template v-if="store.isSignal && store.status.actual_fs > 0">
            (实测 {{ store.status.actual_fs }}Hz)
          </template>
        </span>
        <span v-if="store.status.battery !== null" class="metric mono">
          电量 {{ store.status.battery }}%
        </span>
        <span v-if="store.isSignal" class="metric mono">
          丢包 {{ store.status.packet_drop }}
        </span>
        <span class="metric mono" :class="store.wsConnected ? 'ws-ok' : 'ws-err'">
          WS {{ store.wsConnected ? '已连接' : '断开' }}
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
          title="切换白天/夜间主题"
          @click="store.toggleTheme()"
        >
          {{ store.theme === 'dark' ? '☀ 白天模式' : '☾ 夜间模式' }}
        </button>
        <button
          class="btn btn-danger btn-sm"
          :disabled="store.serverExited"
          @click="store.shutdownServer()"
        >
          {{ store.serverExited ? '服务已停止' : '退出软件' }}
        </button>
      </div>
    </header>

    <div v-if="store.serverExited" class="shutdown-banner">
      后端服务已安全停止并释放设备连接，您现在可以关闭此浏览器标签页。
    </div>

    <div class="workspace">
      <aside class="sidebar">
        <div class="tab-switch">
          <button
            class="tab-btn"
            :class="{ active: sideTab === 'device' }"
            @click="sideTab = 'device'"
          >
            采集设备
          </button>
          <button
            class="tab-btn"
            :class="{ active: sideTab === 'trigger' }"
            @click="sideTab = 'trigger'"
          >
            Trigger / 光刺激
          </button>
        </div>

        <div class="sidebar-body">
          <DevicePanel v-show="sideTab === 'device'" @navigate="(tab) => (mainTab = tab)" />
          <TriggerPanel v-show="sideTab === 'trigger'" />
        </div>

        <div class="log-box">
          <div class="field-label" style="margin-bottom: 6px">运行日志</div>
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
            <div v-if="store.logs.length === 0" class="log-empty">暂无日志</div>
          </div>
        </div>
      </aside>

      <main class="main-area">
        <div class="main-tabs">
          <button
            class="main-tab"
            :class="{ active: mainTab === 'wave' }"
            @click="mainTab = 'wave'"
          >
            实时波形监视器
          </button>
          <button
            class="main-tab"
            :class="{ active: mainTab === 'layout' }"
            @click="mainTab = 'layout'"
          >
            电极布置 ({{ store.isConnected ? `${store.status.channels.length}/${store.status.max_channels}` : '方案库' }})
          </button>
          <button
            class="main-tab"
            :class="{ active: mainTab === 'impedance' }"
            @click="mainTab = 'impedance'"
          >
            电极阻抗检测
          </button>
        </div>

        <div class="main-content">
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
}

.topbar {
  height: 48px;
  padding: 0 14px;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-shrink: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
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
  align-items: center;
  gap: 10px;
  overflow: hidden;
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
}

.main-tab {
  padding: 9px 4px;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--text-secondary);
  cursor: pointer;
  font-weight: 500;
}

.main-tab.active {
  color: var(--text-primary);
  border-bottom-color: var(--accent);
}

.main-content {
  flex: 1;
  min-height: 0;
}
</style>
