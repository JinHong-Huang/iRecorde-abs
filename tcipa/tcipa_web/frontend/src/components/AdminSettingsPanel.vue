<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  api,
  type MetaOptions,
  type PortItem,
  type SessionConfig,
  type TriggerEvent,
  type TriggerMode,
  type TriggerStatus,
} from '../api/client'
import { useI18n } from '../i18n'

const { L } = useI18n()

const CONFIG_SYNC_KEY = 'tcipa-config-sync'

const props = defineProps<{
  liveTrigger?: TriggerStatus | null
}>()

const emit = defineEmits<{
  (e: 'configUpdated', cfg: SessionConfig): void
  (e: 'triggerUpdated', st: TriggerStatus): void
}>()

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

const loading = ref(true)
const saving = ref(false)
const triggerBusy = ref(false)
const ports = ref<PortItem[]>([])
const testCode = ref<number>(1)
const lastTestEvent = ref<TriggerEvent | null>(null)
const errorMsg = ref<string | null>(null)
const saveNotice = ref<{ zh: string; en: string } | null>(null)
const lastActiveTriggerMode = ref<Exclude<TriggerMode, 'off'>>('wireless')

const durationChoice = ref<number>(900)
const customDuration = ref<string>('60')

const triggerEnabled = computed(() => config.value.trigger.mode !== 'off')

const testResult = computed(() => {
  const ev = lastTestEvent.value
  if (!ev) return null
  return L(
    `测试码 ${ev.code} -> ${ev.status} (${ev.latency_ms.toFixed(2)} ms)`,
    `Test code ${ev.code} -> ${ev.status} (${ev.latency_ms.toFixed(2)} ms)`,
  )
})

function syncDurationInputs(sec: number): void {
  const presets = meta.value?.options.durations ?? [300, 600, 900, 1200, 1800]
  if (presets.includes(sec)) {
    durationChoice.value = sec
  } else {
    durationChoice.value = -1
    customDuration.value = String(sec)
  }
}

function resolvedDuration(): number {
  if (durationChoice.value === -1) {
    const parsed = parseInt(customDuration.value, 10)
    if (!Number.isFinite(parsed) || parsed < 5) {
      throw new Error(L('自定义测试时长必须为 >= 5 的整数秒', 'Custom duration must be an integer >= 5 seconds'))
    }
    return parsed
  }
  return durationChoice.value
}

function notifyTabsConfigChanged(): void {
  try {
    window.localStorage.setItem(CONFIG_SYNC_KEY, String(Date.now()))
  } catch {
    // ignore storage quota / privacy mode errors
  }
}

function flashSaved(zh: string, en: string): void {
  saveNotice.value = { zh, en }
  window.setTimeout(() => {
    if (saveNotice.value?.zh === zh) saveNotice.value = null
  }, 3200)
}

watch(
  () => props.liveTrigger,
  (next) => {
    if (next) {
      triggerStatus.value = next
    }
  },
)

watch(
  () => config.value.trigger.mode,
  (mode) => {
    if (mode !== 'off') {
      lastActiveTriggerMode.value = mode
    }
  },
)

async function loadAll(): Promise<void> {
  loading.value = true
  errorMsg.value = null
  try {
    const [m, c, st] = await Promise.all([api.meta(), api.getConfig(), api.triggerStatus()])
    meta.value = m
    config.value = JSON.parse(JSON.stringify(c.config)) as SessionConfig
    if (config.value.trigger.mode !== 'off') {
      lastActiveTriggerMode.value = config.value.trigger.mode
    }
    syncDurationInputs(config.value.duration_seconds)
    triggerStatus.value = st
    await refreshPorts()
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    loading.value = false
  }
}

async function refreshPorts(): Promise<void> {
  try {
    const res = await api.triggerPorts()
    ports.value = res.ports
  } catch {
    // ignore port list failure
  }
}

async function persistConfig(zhMsg: string, enMsg: string): Promise<void> {
  errorMsg.value = null
  saving.value = true
  try {
    config.value.duration_seconds = resolvedDuration()
    const res = await api.saveConfig(config.value)
    config.value = JSON.parse(JSON.stringify(res.config)) as SessionConfig
    syncDurationInputs(config.value.duration_seconds)
    const st = await api.triggerStatus()
    triggerStatus.value = st
    emit('configUpdated', res.config)
    emit('triggerUpdated', st)
    notifyTabsConfigChanged()
    flashSaved(zhMsg, enMsg)
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    saving.value = false
  }
}

async function handleSaveConfig(): Promise<void> {
  await persistConfig(
    '实验参数已保存，新开始的被试将自动应用此配置',
    'Settings saved — all new sessions will use this configuration',
  )
}

async function handleResetConfig(): Promise<void> {
  errorMsg.value = null
  saving.value = true
  try {
    const res = await api.resetConfig()
    config.value = JSON.parse(JSON.stringify(res.config)) as SessionConfig
    syncDurationInputs(config.value.duration_seconds)
    const st = await api.triggerStatus()
    triggerStatus.value = st
    lastTestEvent.value = null
    emit('configUpdated', res.config)
    emit('triggerUpdated', st)
    notifyTabsConfigChanged()
    flashSaved('已恢复默认实验参数（默认不打标）', 'Reset to default settings (trigger off)')
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    saving.value = false
  }
}

async function setTriggerEnabled(enabled: boolean): Promise<void> {
  if (enabled === triggerEnabled.value || saving.value || triggerBusy.value) return
  if (enabled) {
    config.value.trigger.mode = lastActiveTriggerMode.value || 'wireless'
    await refreshPorts()
    await persistConfig(
      '已开启硬件打标，可在下方配置通道并连接设备',
      'Hardware trigger enabled — configure and connect below',
    )
  } else {
    config.value.trigger.mode = 'off'
    lastTestEvent.value = null
    await persistConfig(
      '已关闭硬件打标（纯行为模式，前台与监控页将隐藏硬件打标模块）',
      'Hardware trigger disabled (behavioral-only mode; trigger UI hidden)',
    )
  }
}

async function handleConnectTrigger(): Promise<void> {
  errorMsg.value = null
  triggerBusy.value = true
  try {
    config.value.duration_seconds = resolvedDuration()
    await api.saveConfig(config.value)
    const st = await api.triggerConnect(config.value.trigger)
    triggerStatus.value = st
    emit('configUpdated', config.value)
    emit('triggerUpdated', st)
    notifyTabsConfigChanged()
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    triggerBusy.value = false
  }
}

async function handleDisconnectTrigger(): Promise<void> {
  errorMsg.value = null
  triggerBusy.value = true
  try {
    const st = await api.triggerDisconnect()
    triggerStatus.value = st
    emit('triggerUpdated', st)
    notifyTabsConfigChanged()
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    triggerBusy.value = false
  }
}

async function handleTestTrigger(): Promise<void> {
  lastTestEvent.value = null
  errorMsg.value = null
  try {
    const res = await api.triggerTest(testCode.value, 'admin_test')
    triggerStatus.value = res.status
    emit('triggerUpdated', res.status)
    lastTestEvent.value = res.event
  } catch (err) {
    errorMsg.value = (err as Error).message
  }
}

onMounted(() => {
  void loadAll()
})
</script>

<template>
  <div class="admin-settings">
    <div v-if="errorMsg" class="alert-err">{{ errorMsg }}</div>
    <div v-if="saveNotice" class="alert-ok">{{ L(saveNotice.zh, saveNotice.en) }}</div>

    <div v-if="loading" class="card loading-box">
      {{ L('正在加载实验配置…', 'Loading experiment settings...') }}
    </div>

    <div v-else class="settings-grid">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>{{ L('实验参数设置', 'Experiment Settings') }}</h2>
            <p class="card-sub">
              {{
                L(
                  '在此统一配置全局实验参数，保存后被试端无需手动设置，新开始的会话将自动生效。',
                  'Configure global experiment parameters here. Participants will automatically use saved settings.',
                )
              }}
            </p>
          </div>
          <div class="btn-row">
            <button class="btn btn-primary btn-sm" type="button" :disabled="saving" @click="handleSaveConfig">
              {{ saving ? L('保存中…', 'Saving...') : L('保存实验配置', 'Save Settings') }}
            </button>
            <button class="btn btn-sm" type="button" :disabled="saving" @click="handleResetConfig">
              {{ L('恢复默认', 'Reset Defaults') }}
            </button>
          </div>
        </div>

        <div class="form-grid">
          <div>
            <label class="field-label">{{ L('矩阵行数', 'Matrix Rows') }}</label>
            <select v-model.number="config.rows" class="select">
              <option v-for="r in meta?.options.rows ?? [4, 6, 8, 10]" :key="r" :value="r">
                {{ L(`${r} 行`, `${r} rows`) }}
              </option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('矩阵列数', 'Matrix Columns') }}</label>
            <select v-model.number="config.columns" class="select">
              <option v-for="c in meta?.options.columns ?? [10, 15, 20, 25]" :key="c" :value="c">
                {{ L(`${c} 列`, `${c} cols`) }}
              </option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('图元类型', 'Symbol Set') }}</label>
            <select v-model="config.symbol_type" class="select">
              <option
                v-for="st in meta?.options.symbol_types ?? ['3G-808', 'cauc', 'cvam', 'cistercian']"
                :key="st"
                :value="st"
              >
                {{ st }}
              </option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('普通图元数量', 'Regular Symbol Count') }}</label>
            <select v-model.number="config.figure_count" class="select">
              <option v-for="fc in meta?.options.figure_counts ?? [3, 4, 5, 6, 7, 8]" :key="fc" :value="fc">
                {{ L(`${fc} 个`, `${fc} symbols`) }}
              </option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('难度', 'Difficulty') }}</label>
            <select v-model="config.difficulty" class="select">
              <option value="EASY">{{ L('EASY（全局共用规则）', 'EASY (Shared rule across rows)') }}</option>
              <option value="HARD">{{ L('HARD（每行独立规则）', 'HARD (Unique rule per row)') }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('序列来源', 'Sequence Source') }}</label>
            <select v-model="config.sequence_source" class="select">
              <option value="SIMULATOR">{{ L('SIMULATOR（Kuiper 随机）', 'SIMULATOR (Kuiper randomized)') }}</option>
              <option value="EXAMINE">{{ L('EXAMINE（固定考题表）', 'EXAMINE (Fixed exam sheet)') }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('测试时长', 'Test Duration') }}</label>
            <select v-model.number="durationChoice" class="select">
              <option v-for="d in meta?.options.durations ?? [300, 600, 900, 1200, 1800]" :key="d" :value="d">
                {{ L(`${d} 秒（${Math.round(d / 60)} 分钟）`, `${d}s (${Math.round(d / 60)} min)`) }}
              </option>
              <option :value="-1">{{ L('自定义时长（秒）', 'Custom duration (s)') }}</option>
            </select>
          </div>
          <div v-if="durationChoice === -1">
            <label class="field-label">{{ L('自定义秒数', 'Custom Seconds') }}</label>
            <input
              v-model="customDuration"
              type="number"
              min="5"
              class="input"
              :placeholder="L('例如 60', 'e.g. 60')"
            />
          </div>
          <div v-else>
            <label class="field-label">{{ L('随机种子 (可选)', 'Random Seed (Optional)') }}</label>
            <input
              v-model.number="config.seed"
              type="number"
              class="input"
              :placeholder="L('留空每次随机', 'Leave blank for random')"
            />
          </div>
          <div>
            <label class="field-label">{{ L('作答方式', 'Input Mode') }}</label>
            <select v-model="config.input_mode" class="select">
              <option value="KEYBOARD">{{ L('键盘（J=Ignore, K=Yes, L=No）', 'Keyboard (J=Ignore, K=Yes, L=No)') }}</option>
              <option value="BUTTON">{{ L('屏幕按钮（触屏 / 鼠标）', 'On-screen Buttons (Touch / Mouse)') }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('按钮排列（按钮模式）', 'Button Layout (Button Mode)') }}</label>
            <select
              v-model="config.button_layout"
              class="select"
              :disabled="config.input_mode !== 'BUTTON'"
            >
              <option value="ROW">{{ L('一行三列', 'Single Row (3 cols)') }}</option>
              <option value="TRIANGLE">{{ L('等边三角形', 'Triangle Layout') }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">{{ L('Hurst 拟合方式', 'Hurst Fit Method') }}</label>
            <select v-model="config.hurst_fit_method" class="select">
              <option value="L2">{{ L('L2（最小二乘，默认）', 'L2 (Least Squares, default)') }}</option>
              <option value="L1">{{ L('L1（最小绝对偏差）', 'L1 (Least Absolute Deviations)') }}</option>
            </select>
          </div>
        </div>
      </section>

      <section class="card trigger-section">
        <div class="trigger-toggle-head">
          <div>
            <h2>{{ L('是否启用硬件打标', 'Hardware Trigger (Optional)') }}</h2>
            <p class="card-sub">
              {{
                L(
                  '关闭时为纯行为实验模式，被试端与监控页均不显示硬件打标模块。',
                  'When disabled, runs in pure behavioral mode and hides all hardware trigger UI.',
                )
              }}
            </p>
          </div>

          <div class="seg-switch" role="group" :aria-label="L('硬件打标开关', 'Hardware trigger toggle')">
            <button
              type="button"
              class="seg-btn"
              :class="{ active: !triggerEnabled }"
              :disabled="saving || triggerBusy"
              @click="setTriggerEnabled(false)"
            >
              {{ L('不打标', 'Off') }}
            </button>
            <button
              type="button"
              class="seg-btn seg-on"
              :class="{ active: triggerEnabled }"
              :disabled="saving || triggerBusy"
              @click="setTriggerEnabled(true)"
            >
              {{ L('启用打标', 'Enabled') }}
            </button>
          </div>
        </div>

        <div v-if="!triggerEnabled" class="trigger-off-note">
          {{
            L(
              '当前状态：不打标（仅记录行为数据）。如需与脑电设备联动同步打标，请切换为「启用打标」。',
              'Current status: Off (behavioral data only). Switch to "Enabled" to configure TriggerBox synchronization.',
            )
          }}
        </div>

        <div v-else class="trigger-panel">
          <div class="trigger-status-bar">
            <span class="trigger-panel-title">{{ L('硬件打标配置（TriggerBox）', 'Hardware TriggerBox Configuration') }}</span>
            <span class="pill" :class="triggerStatus.connected ? 'pill-ok' : 'pill-off'">
              {{
                triggerStatus.connected
                  ? L(`已连接 (${triggerStatus.mode})`, `Connected (${triggerStatus.mode})`)
                  : L('未连接', 'Disconnected')
              }}
            </span>
          </div>

          <div class="trigger-form">
            <div>
              <label class="field-label">{{ L('打标通道', 'Trigger Channel') }}</label>
              <select v-model="config.trigger.mode" class="select">
                <option value="wireless">{{ L('无线打标盒直连（FTDI 0403:6001）', 'Wireless TriggerBox (FTDI 0403:6001)') }}</option>
                <option value="wired">{{ L('有线打标盒直连（STM32 0483:5740）', 'Wired TriggerBox (STM32 0483:5740)') }}</option>
                <option value="http_relay">{{ L('HTTP 转发至 eConEXG Web（免抢串口）', 'HTTP Relay to eConEXG Web (No COM lock)') }}</option>
              </select>
            </div>

            <div v-if="config.trigger.mode === 'wireless' || config.trigger.mode === 'wired'">
              <div class="row-between">
                <label class="field-label">{{ L('串口选择', 'Serial Port') }}</label>
                <button class="btn btn-sm" type="button" @click="refreshPorts">
                  {{ L('刷新串口', 'Refresh Ports') }}
                </button>
              </div>
              <select v-model="config.trigger.port" class="select">
                <option value="">{{ L('自动识别匹配硬件', 'Auto-detect matching hardware') }}</option>
                <option v-for="p in ports" :key="p.id" :value="p.id">
                  {{ p.label }}
                </option>
              </select>
            </div>

            <div v-if="config.trigger.mode === 'http_relay'">
              <label class="field-label">{{ L('eConEXG Web Console 地址', 'eConEXG Web Console URL') }}</label>
              <input v-model="config.trigger.relay_url" class="input mono" placeholder="http://127.0.0.1:18080" />
            </div>

            <div>
              <label class="field-label">{{ L('打标时机策略', 'Trigger Timing Strategy') }}</label>
              <select v-model="config.trigger.strategy" class="select">
                <option value="stimulus">
                  {{ L('仅刺激呈现打标（I=10, Y=11, N=12 · 推荐 ERP）', 'Stimulus Onset Only (I=10, Y=11, N=12 · ERP Recommended)') }}
                </option>
                <option value="response">
                  {{ L('仅作答结果打标（对21-23 / 错31-33）', 'Response Only (Correct 21-23 / Wrong 31-33)') }}
                </option>
                <option value="both">
                  {{ L('双打标（呈现 + 作答；无线间隔 <55ms 自动保护）', 'Both (Onset + Response; wireless <55ms guard)') }}
                </option>
              </select>
            </div>

            <div class="row-2">
              <div>
                <label class="field-label">{{ L('无线最小保护间隔 (ms)', 'Wireless Min Guard (ms)') }}</label>
                <input
                  v-model.number="config.trigger.min_interval_ms"
                  type="number"
                  min="0"
                  max="1000"
                  class="input mono"
                />
              </div>
              <div>
                <label class="field-label">{{ L('事件码映射（避开保留码 13）', 'Event Code Map (Avoids 13)') }}</label>
                <div class="code-tip mono">
                  {{ L('开始:1 · 翻页:2 · 结束:250 · 中止:251', 'Start:1 · Page:2 · End:250 · Abort:251') }}<br />
                  {{ L('呈现 I/Y/N: 10/11/12 · 正确:21-23 · 错误:31-33', 'Onset I/Y/N: 10/11/12 · OK:21-23 · Err:31-33') }}
                </div>
              </div>
            </div>

            <div class="btn-row">
              <button
                v-if="!triggerStatus.connected"
                class="btn btn-primary"
                type="button"
                :disabled="triggerBusy"
                @click="handleConnectTrigger"
              >
                {{ triggerBusy ? L('连接中...', 'Connecting...') : L('保存并连接打标设备', 'Save & Connect Trigger') }}
              </button>
              <button
                v-else
                class="btn btn-danger"
                type="button"
                :disabled="triggerBusy"
                @click="handleDisconnectTrigger"
              >
                {{ L('断开打标设备', 'Disconnect Trigger') }}
              </button>

              <button
                class="btn btn-sm"
                type="button"
                :disabled="saving"
                @click="handleSaveConfig"
              >
                {{ L('仅保存打标参数', 'Save Trigger Params') }}
              </button>

              <div class="test-fire">
                <input v-model.number="testCode" type="number" min="1" max="255" class="input mono code-in" />
                <button
                  class="btn btn-sm"
                  type="button"
                  :disabled="!triggerStatus.connected"
                  @click="handleTestTrigger"
                >
                  {{ L('发送测试码', 'Send Test') }}
                </button>
              </div>
            </div>

            <div v-if="testResult" class="hint-ok mono">{{ testResult }}</div>
            <div v-if="triggerStatus.last_error" class="hint-warn">{{ triggerStatus.last_error }}</div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.admin-settings {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.alert-err {
  padding: 10px 14px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
  font-size: 13px;
}

.alert-ok {
  padding: 10px 14px;
  border-radius: 8px;
  background: #f0fdf4;
  border: 1px solid #86efac;
  color: #166534;
  font-size: 13px;
  font-weight: 500;
}

.loading-box {
  text-align: center;
  color: var(--text-sub);
  padding: 28px;
}

.settings-grid {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-bottom: 14px;
}

.card-head h2,
.trigger-toggle-head h2 {
  margin: 0;
  font-size: 16px;
  color: #0f172a;
}

.card-sub {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--text-sub);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px 14px;
}

.trigger-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.trigger-toggle-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.seg-switch {
  display: inline-flex;
  padding: 3px;
  border-radius: 8px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-strong);
  gap: 3px;
  flex-shrink: 0;
}

.seg-btn {
  padding: 6px 14px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--text-sub);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  touch-action: manipulation;
  transition: background 0.14s, color 0.14s;
}

.seg-btn.active {
  background: #ffffff;
  color: #0f172a;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.1);
}

.seg-btn.seg-on.active {
  background: var(--primary);
  color: #ffffff;
}

.seg-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.trigger-off-note {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--bg-subtle);
  border: 1px dashed var(--border-strong);
  color: var(--text-sub);
  font-size: 13px;
}

.trigger-panel {
  padding-top: 12px;
  border-top: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.trigger-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.trigger-panel-title {
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}

.trigger-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.row-between {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.row-2 {
  display: grid;
  grid-template-columns: 200px 1fr;
  gap: 12px;
  align-items: start;
}

.btn-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.test-fire {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
}

.code-in {
  width: 72px;
  text-align: center;
}

.code-tip {
  font-size: 11.5px;
  color: var(--text-sub);
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 10px;
  line-height: 1.5;
}

.pill {
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.pill-ok {
  background: #dcfce7;
  color: #166534;
}

.pill-off {
  background: #e2e8f0;
  color: #475569;
}

.hint-ok {
  padding: 7px 10px;
  border-radius: 6px;
  background: #f0fdf4;
  border: 1px solid #86efac;
  color: #166534;
  font-size: 12px;
}

.hint-warn {
  padding: 7px 10px;
  border-radius: 6px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #92400e;
  font-size: 12px;
}

@media (max-width: 900px) {
  .form-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .form-grid,
  .row-2 {
    grid-template-columns: 1fr;
  }

  .test-fire {
    margin-left: 0;
    width: 100%;
  }

  .seg-switch {
    width: 100%;
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
}
</style>
