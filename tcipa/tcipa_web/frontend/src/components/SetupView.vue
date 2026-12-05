<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  api,
  type MetaOptions,
  type ParticipantForm,
  type SessionConfig,
  type TriggerEvent,
  type TriggerStatus,
} from '../api/client'
import { useI18n } from '../i18n'

const { locale, L } = useI18n()

const props = defineProps<{
  meta: MetaOptions | null
  initialConfig: SessionConfig
  triggerStatus: TriggerStatus
}>()

const emit = defineEmits<{
  (e: 'started', payload: { sessionId: string; participant: ParticipantForm; config: SessionConfig }): void
  (e: 'configSaved', cfg: SessionConfig): void
  (e: 'triggerUpdated', st: TriggerStatus): void
  (e: 'openMonitor', tab?: 'monitor' | 'settings'): void
  (e: 'openGuide', cfg: SessionConfig): void
}>()

const DEFAULT_VISION_ZH = '正常或矫正正常'
const DEFAULT_VISION_EN = 'Normal or corrected-to-normal'
const DEMO_NAME_ZH = '测试被试'
const DEMO_NAME_EN = 'Test Subject'

const participant = ref<ParticipantForm>({
  identity_type: '学生证',
  participant_id: '',
  name: '',
  age: 20,
  gender: '男',
  infection_history: '否',
  vision: L(DEFAULT_VISION_ZH, DEFAULT_VISION_EN),
})

watch(locale, (next) => {
  if (participant.value.vision === DEFAULT_VISION_ZH && next === 'en') {
    participant.value.vision = DEFAULT_VISION_EN
  } else if (participant.value.vision === DEFAULT_VISION_EN && next === 'zh') {
    participant.value.vision = DEFAULT_VISION_ZH
  }
  if (participant.value.name === DEMO_NAME_ZH && next === 'en') {
    participant.value.name = DEMO_NAME_EN
  } else if (participant.value.name === DEMO_NAME_EN && next === 'zh') {
    participant.value.name = DEMO_NAME_ZH
  }
})

const errorMsg = ref<string | null>(null)
const triggerBusy = ref(false)
const testCode = ref(1)
const lastTestEvent = ref<TriggerEvent | null>(null)
const busy = ref(false)
const isFullscreen = ref(false)

const canFullscreen = computed(() => {
  if (typeof document === 'undefined') return false
  const el = document.documentElement as HTMLElement & {
    webkitRequestFullscreen?: () => Promise<void> | void
  }
  return Boolean(el?.requestFullscreen || el?.webkitRequestFullscreen)
})

function syncFullscreenState(): void {
  if (typeof document === 'undefined') return
  const doc = document as Document & { webkitFullscreenElement?: Element | null }
  isFullscreen.value = Boolean(doc.fullscreenElement || doc.webkitFullscreenElement)
}

async function toggleFullscreen(): Promise<void> {
  if (typeof document === 'undefined') return
  const doc = document as Document & {
    webkitFullscreenElement?: Element | null
    webkitExitFullscreen?: () => Promise<void> | void
  }
  const el = document.documentElement as HTMLElement & {
    webkitRequestFullscreen?: () => Promise<void> | void
  }
  try {
    if (!doc.fullscreenElement && !doc.webkitFullscreenElement) {
      if (el.requestFullscreen) {
        await el.requestFullscreen()
      } else if (el.webkitRequestFullscreen) {
        await el.webkitRequestFullscreen()
      }
    } else if (doc.exitFullscreen) {
      await doc.exitFullscreen()
    } else if (doc.webkitExitFullscreen) {
      await doc.webkitExitFullscreen()
    }
  } catch {
    // ignore fullscreen permission errors
  } finally {
    syncFullscreenState()
  }
}

onMounted(() => {
  syncFullscreenState()
  document.addEventListener('fullscreenchange', syncFullscreenState)
  document.addEventListener('webkitfullscreenchange', syncFullscreenState)
})

onUnmounted(() => {
  document.removeEventListener('fullscreenchange', syncFullscreenState)
  document.removeEventListener('webkitfullscreenchange', syncFullscreenState)
})

const config = computed(() => props.initialConfig)
const triggerEnabled = computed(() => config.value.trigger.mode !== 'off')
const isIdCard = computed(() => participant.value.identity_type === '身份证')

const formattedDuration = computed(() => {
  const sec = config.value.duration_seconds
  if (sec % 60 === 0 && sec >= 60) {
    const mins = sec / 60
    return L(`${mins} 分钟`, `${mins} min`)
  }
  return L(`${sec} 秒`, `${sec}s`)
})

const triggerModeLabel = computed(() => {
  switch (config.value.trigger.mode) {
    case 'wireless':
      return L('无线打标盒 (FTDI)', 'Wireless TriggerBox')
    case 'wired':
      return L('有线打标盒 (STM32)', 'Wired TriggerBox')
    case 'http_relay':
      return L('HTTP 转发 (eConEXG)', 'HTTP Relay (eConEXG)')
    default:
      return L('已关闭', 'Off')
  }
})

const triggerStrategyLabel = computed(() => {
  switch (config.value.trigger.strategy) {
    case 'stimulus':
      return L('仅刺激呈现', 'Stimulus Onset')
    case 'response':
      return L('仅作答结果', 'Response Only')
    case 'both':
      return L('呈现 + 作答', 'Onset + Response')
    default:
      return config.value.trigger.strategy
  }
})

const testResult = computed<string | null>(() => {
  const ev = lastTestEvent.value
  if (!ev) return null
  if (ev.status === 'sent') {
    return L(
      `发送成功: 码=${ev.code} (${ev.latency_ms} ms)`,
      `Sent OK: Code=${ev.code} (${ev.latency_ms} ms)`,
    )
  }
  return L(
    `状态: ${ev.status} ${ev.error ?? ''}`.trim(),
    `Status: ${ev.status} ${ev.error ?? ''}`.trim(),
  )
})

function identityTypeLabel(value: string): string {
  switch (value) {
    case '学生证':
      return L('学生证', 'Student ID')
    case '身份证':
      return L('身份证', 'National ID')
    case '驾驶证':
      return L('驾驶证', "Driver's License")
    case '士兵证':
      return L('士兵证', 'Military ID')
    case '护照':
      return L('护照', 'Passport')
    default:
      return value
  }
}

function genderLabel(value: string): string {
  switch (value) {
    case '男':
      return L('男', 'Male')
    case '女':
      return L('女', 'Female')
    case '其他':
      return L('其他', 'Other')
    default:
      return value
  }
}

function infectionLabel(value: string): string {
  switch (value) {
    case '否':
      return L('否', 'No')
    case '是':
      return L('是', 'Yes')
    case '不详':
      return L('不详', 'Unknown')
    case '无':
      return L('无', 'None')
    default:
      return value
  }
}

function fillDemoParticipant(): void {
  participant.value = {
    identity_type: '学生证',
    participant_id: 'TEST001',
    name: L(DEMO_NAME_ZH, DEMO_NAME_EN),
    age: 22,
    gender: '男',
    infection_history: '否',
    vision: L(DEFAULT_VISION_ZH, DEFAULT_VISION_EN),
  }
}

async function handleConnectTrigger(): Promise<void> {
  triggerBusy.value = true
  errorMsg.value = null
  lastTestEvent.value = null
  try {
    const st = await api.triggerConnect(config.value.trigger)
    emit('triggerUpdated', st)
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    triggerBusy.value = false
  }
}

async function handleDisconnectTrigger(): Promise<void> {
  triggerBusy.value = true
  try {
    const st = await api.triggerDisconnect()
    emit('triggerUpdated', st)
  } finally {
    triggerBusy.value = false
  }
}

async function handleTestTrigger(): Promise<void> {
  lastTestEvent.value = null
  errorMsg.value = null
  try {
    const res = await api.triggerTest(testCode.value, 'setup_test')
    emit('triggerUpdated', res.status)
    lastTestEvent.value = res.event
  } catch (err) {
    errorMsg.value = (err as Error).message
  }
}

async function handleStart(): Promise<void> {
  errorMsg.value = null
  busy.value = true
  try {
    // Always sync latest backend config set by experimenter in /monitor
    const cfgRes = await api.getConfig()
    const liveCfg = cfgRes.config
    emit('configSaved', liveCfg)

    if (liveCfg.trigger.mode !== 'off') {
      const liveTrig = await api.triggerStatus()
      emit('triggerUpdated', liveTrig)
      if (!liveTrig.connected) {
        const st = await api.triggerConnect(liveCfg.trigger)
        emit('triggerUpdated', st)
      }
    }

    const startedSnap = await api.startSession(participant.value)
    emit('started', {
      sessionId: startedSnap.session_id,
      participant: participant.value,
      config: startedSnap.config,
    })
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="setup-shell" :class="{ 'single-col-shell': !triggerEnabled }">
    <div class="flow-banner card">
      <div class="flow-steps">
        <span class="flow-title">{{ L('实验流程', 'Session Flow') }}</span>
        <span class="flow-step"><strong>①</strong> {{ L('填写被试信息', 'Enter participant info') }}</span>
        <template v-if="triggerEnabled">
          <span class="flow-arrow">→</span>
          <span class="flow-step"><strong>②</strong> {{ L('确认硬件打标连接', 'Verify TriggerBox') }}</span>
          <span class="flow-arrow">→</span>
          <span class="flow-step"><strong>③</strong> {{ L('1:1 仿真试做并开始', '1:1 practice & begin') }}</span>
        </template>
        <template v-else>
          <span class="flow-arrow">→</span>
          <span class="flow-step"><strong>②</strong> {{ L('1:1 仿真试做', '1:1 practice') }}</span>
          <span class="flow-arrow">→</span>
          <span class="flow-step"><strong>③</strong> {{ L('开始正式实验', 'Start formal test') }}</span>
        </template>
      </div>
      <button
        class="btn btn-sm flow-btn"
        type="button"
        @click="emit('openGuide', config)"
      >
        {{ L('预览 1:1 仿真试做', 'Preview 1:1 Practice') }}
      </button>
    </div>

    <div v-if="errorMsg" class="alert-err">{{ errorMsg }}</div>

    <div class="setup-grid" :class="{ 'is-single': !triggerEnabled }">
      <div class="left-col">
        <section class="card">
          <div class="card-head">
            <h2>{{ L('被试信息登记', 'Participant Info') }}</h2>
            <div class="card-head-actions">
              <button
                v-if="canFullscreen"
                class="btn btn-sm"
                :class="{ 'btn-fs-active': isFullscreen }"
                type="button"
                @click="toggleFullscreen"
              >
                {{ isFullscreen ? L('退出全屏', 'Exit Fullscreen') : L('进入全屏', 'Enter Fullscreen') }}
              </button>
              <button class="btn btn-sm" type="button" @click="fillDemoParticipant">
                {{ L('快速填入测试信息', 'Fill Demo Data') }}
              </button>
            </div>
          </div>
          <div class="form-grid">
            <div>
              <label class="field-label">{{ L('证件类型', 'ID Type') }}</label>
              <select v-model="participant.identity_type" class="select">
                <option
                  v-for="item in meta?.options.identity_types ?? ['学生证', '身份证', '驾驶证', '士兵证', '护照']"
                  :key="item"
                  :value="item"
                >
                  {{ identityTypeLabel(item) }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">{{ L('证件号 / 学号 *', 'ID / Student No. *') }}</label>
              <input
                v-model="participant.participant_id"
                class="input"
                :placeholder="L('如 P001 或 18位身份证', 'e.g. P001 or 18-digit ID')"
              />
            </div>
            <div>
              <label class="field-label">{{ L('姓名 *', 'Name *') }}</label>
              <input
                v-model="participant.name"
                class="input"
                :placeholder="L('请输入姓名', 'Enter full name')"
              />
            </div>
            <div>
              <label class="field-label">
                {{ L('年龄 (6–100)', 'Age (6–100)') }}{{ isIdCard ? L(' [身份证自动识别]', ' [Auto from ID]') : '' }}
              </label>
              <input
                v-model.number="participant.age"
                type="number"
                class="input"
                min="6"
                max="100"
                :disabled="isIdCard"
              />
            </div>
            <div>
              <label class="field-label">
                {{ L('性别', 'Gender') }}{{ isIdCard ? L(' [自动识别]', ' [Auto]') : '' }}
              </label>
              <select v-model="participant.gender" class="select" :disabled="isIdCard">
                <option
                  v-for="g in meta?.options.genders ?? ['男', '女', '其他']"
                  :key="g"
                  :value="g"
                >
                  {{ genderLabel(g) }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">{{ L('曾感染新冠', 'COVID-19 History') }}</label>
              <select v-model="participant.infection_history" class="select">
                <option
                  v-for="opt in meta?.options.infection_options ?? ['否', '是', '不详']"
                  :key="opt"
                  :value="opt"
                >
                  {{ infectionLabel(opt) }}
                </option>
              </select>
            </div>
            <div class="span-2">
              <label class="field-label">{{ L('视力情况 *', 'Vision *') }}</label>
              <input
                v-model="participant.vision"
                class="input"
                :placeholder="L('如 正常或矫正正常', 'e.g. Normal or corrected-to-normal')"
              />
            </div>
          </div>

          <div class="active-cfg-bar">
            <div class="cfg-chips">
              <span class="cfg-label">{{ L('当前实验配置：', 'Active Setup:') }}</span>
              <span class="cfg-chip mono">{{ config.rows }}×{{ config.columns }}</span>
              <span class="cfg-chip mono">{{ config.symbol_type }}</span>
              <span class="cfg-chip mono">{{ config.difficulty }}</span>
              <span class="cfg-chip">{{ formattedDuration }}</span>
              <span class="cfg-chip">
                {{ config.input_mode === 'KEYBOARD' ? L('键盘作答', 'Keyboard') : L('按钮作答', 'Buttons') }}
              </span>
            </div>
            <button
              class="btn-link"
              type="button"
              @click="emit('openMonitor', 'settings')"
            >
              {{ L('后台修改参数 →', 'Admin Settings →') }}
            </button>
          </div>
        </section>

        <section v-if="!triggerEnabled" class="card launch-card">
          <div class="launch-actions">
            <button
              class="btn btn-primary start-btn"
              type="button"
              :disabled="busy"
              @click="handleStart"
            >
              {{ busy ? L('正在初始化实验…', 'Initializing session...') : L('进入 1:1 仿真试做 →', 'Proceed to 1:1 Practice →') }}
            </button>
          </div>
        </section>
      </div>

      <div v-if="triggerEnabled" class="right-col">
        <section class="card">
          <div class="card-head">
            <h2>{{ L('硬件打标（TriggerBox）', 'Hardware Trigger (TriggerBox)') }}</h2>
            <span
              class="pill"
              :class="triggerStatus.connected ? 'pill-ok' : 'pill-off'"
            >
              {{
                triggerStatus.connected
                  ? L(`已连接 (${triggerStatus.mode})`, `Connected (${triggerStatus.mode})`)
                  : L('未连接', 'Disconnected')
              }}
            </span>
          </div>

          <div class="trigger-summary">
            <div class="ts-row">
              <span class="ts-k">{{ L('打标通道', 'Channel') }}</span>
              <strong class="ts-v">{{ triggerModeLabel }}</strong>
            </div>
            <div v-if="config.trigger.mode === 'http_relay'" class="ts-row">
              <span class="ts-k">{{ L('转发地址', 'Relay URL') }}</span>
              <span class="ts-v mono">{{ config.trigger.relay_url }}</span>
            </div>
            <div v-else-if="triggerStatus.port || config.trigger.port" class="ts-row">
              <span class="ts-k">{{ L('串口', 'Port') }}</span>
              <span class="ts-v mono">{{ triggerStatus.port || config.trigger.port }}</span>
            </div>
            <div class="ts-row">
              <span class="ts-k">{{ L('打标策略', 'Strategy') }}</span>
              <span class="ts-v">{{ triggerStrategyLabel }}</span>
            </div>
          </div>

          <div class="trigger-controls">
            <div class="btn-row">
              <button
                v-if="!triggerStatus.connected"
                class="btn btn-primary"
                type="button"
                :disabled="triggerBusy"
                @click="handleConnectTrigger"
              >
                {{ triggerBusy ? L('连接中...', 'Connecting...') : L('连接打标设备', 'Connect Trigger') }}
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

            <div class="trigger-foot">
              <button
                class="btn-link"
                type="button"
                @click="emit('openMonitor', 'settings')"
              >
                {{ L('在后台修改打标通道或关闭打标 →', 'Configure or disable trigger in Admin →') }}
              </button>
            </div>
          </div>
        </section>

        <section class="card launch-card">
          <div class="launch-actions">
            <button
              class="btn btn-primary start-btn"
              type="button"
              :disabled="busy"
              @click="handleStart"
            >
              {{ busy ? L('正在初始化实验…', 'Initializing session...') : L('进入 1:1 仿真试做 →', 'Proceed to 1:1 Practice →') }}
            </button>
            <button class="btn" type="button" @click="emit('openMonitor', 'monitor')">
              {{ L('打开主试后台 (/monitor)', 'Open Admin Console (/monitor)') }}
            </button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.setup-shell {
  max-width: 1140px;
  margin: 0 auto;
  padding: 20px;
}

.setup-shell.single-col-shell {
  max-width: 820px;
}

.flow-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 11px 16px;
  margin-bottom: 16px;
  background: #f8fafc;
}

.flow-steps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
  color: var(--text-sub);
}

.flow-title {
  padding: 2px 8px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #334155;
  font-size: 12px;
  font-weight: 700;
}

.flow-step {
  color: #1e293b;
}

.flow-step strong {
  color: var(--primary);
}

.flow-arrow {
  color: #94a3b8;
  font-weight: 700;
}

.flow-btn {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.flow-btn:hover {
  background: #dbeafe;
}

.alert-err {
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
  font-size: 13px;
}

.setup-grid {
  display: grid;
  grid-template-columns: 1.2fr 0.85fr;
  gap: 16px;
  align-items: start;
}

.setup-grid.is-single {
  grid-template-columns: 1fr;
}

.left-col,
.right-col {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}

.card-head h2 {
  margin: 0;
  font-size: 16px;
  color: #0f172a;
}

.card-head-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.btn-fs-active {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 14px;
}

.span-2 {
  grid-column: span 2;
}

.active-cfg-bar {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.cfg-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.cfg-label {
  font-size: 12px;
  color: var(--text-muted);
}

.cfg-chip {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  font-size: 11.5px;
  color: var(--text-sub);
}

.btn-link {
  padding: 2px 4px;
  border: none;
  background: transparent;
  color: var(--primary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  touch-action: manipulation;
}

.btn-link:hover {
  text-decoration: underline;
}

.trigger-summary {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  margin-bottom: 12px;
}

.ts-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
}

.ts-k {
  color: var(--text-sub);
}

.ts-v {
  color: #0f172a;
  word-break: break-all;
  text-align: right;
}

.trigger-controls {
  display: flex;
  flex-direction: column;
  gap: 10px;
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

.trigger-foot {
  padding-top: 4px;
  border-top: 1px dashed var(--border);
}

.launch-card {
  background: #f8fafc;
}

.launch-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.start-btn {
  width: 100%;
  padding: 12px 18px;
  font-size: 15px;
  font-weight: 700;
}

@media (max-width: 960px) {
  .setup-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 768px) {
  .setup-shell {
    padding: 12px;
  }

  .flow-banner {
    padding: 10px 12px;
  }

  .flow-btn {
    width: 100%;
  }

  .form-grid {
    grid-template-columns: 1fr;
  }

  .span-2 {
    grid-column: span 1;
  }

  .test-fire {
    margin-left: 0;
    width: 100%;
  }

  .start-btn {
    min-height: 46px;
  }
}
</style>
