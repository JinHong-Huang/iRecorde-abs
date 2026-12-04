<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  api,
  type MetaOptions,
  type ParticipantForm,
  type PortItem,
  type SessionConfig,
  type TriggerStatus,
} from '../api/client'

const props = defineProps<{
  meta: MetaOptions | null
  initialConfig: SessionConfig
  triggerStatus: TriggerStatus
}>()

const emit = defineEmits<{
  (e: 'started', payload: { sessionId: string; participant: ParticipantForm; config: SessionConfig }): void
  (e: 'configSaved', cfg: SessionConfig): void
  (e: 'triggerUpdated', st: TriggerStatus): void
  (e: 'openMonitor'): void
  (e: 'openGuide', cfg: SessionConfig): void
}>()

const participant = ref<ParticipantForm>({
  identity_type: '学生证',
  participant_id: '',
  name: '',
  age: 20,
  gender: '男',
  infection_history: '否',
  vision: '正常或矫正正常',
})

const config = ref<SessionConfig>(JSON.parse(JSON.stringify(props.initialConfig)) as SessionConfig)
const customDuration = ref('')
const durationChoice = ref(900)
const ports = ref<PortItem[]>([])
const errorMsg = ref<string | null>(null)
const triggerBusy = ref(false)
const testCode = ref(1)
const testResult = ref<string | null>(null)
const busy = ref(false)

watch(
  () => props.initialConfig,
  (val) => {
    config.value = JSON.parse(JSON.stringify(val)) as SessionConfig
    const presets = props.meta?.options.durations ?? [300, 600, 900, 1200, 1800]
    if (presets.includes(val.duration_seconds)) {
      durationChoice.value = val.duration_seconds
      customDuration.value = ''
    } else {
      durationChoice.value = -1
      customDuration.value = String(val.duration_seconds)
    }
  },
  { immediate: true },
)

const isIdCard = computed(() => participant.value.identity_type === '身份证')

function resolvedDuration(): number {
  if (durationChoice.value > 0) return durationChoice.value
  const n = Number(customDuration.value.trim())
  return Number.isInteger(n) && n > 0 ? n : config.value.duration_seconds
}

function fillDemoParticipant(): void {
  participant.value = {
    identity_type: '学生证',
    participant_id: 'TEST001',
    name: '测试被试',
    age: 22,
    gender: '男',
    infection_history: '否',
    vision: '正常或矫正正常',
  }
}

async function refreshPorts(): Promise<void> {
  try {
    const res = await api.triggerPorts()
    ports.value = res.ports
    if (config.value.trigger.mode === 'wireless' && !config.value.trigger.port) {
      const preferred = res.ports.find((p) => p.hint === 'wireless')
      if (preferred) config.value.trigger.port = preferred.id
    }
  } catch {
    ports.value = []
  }
}

async function handleSaveConfig(): Promise<void> {
  errorMsg.value = null
  try {
    config.value.duration_seconds = resolvedDuration()
    const res = await api.saveConfig(config.value)
    config.value = res.config
    emit('configSaved', res.config)
  } catch (err) {
    errorMsg.value = (err as Error).message
  }
}

async function handleResetConfig(): Promise<void> {
  errorMsg.value = null
  try {
    const res = await api.resetConfig()
    config.value = res.config
    emit('configSaved', res.config)
  } catch (err) {
    errorMsg.value = (err as Error).message
  }
}

async function handleConnectTrigger(): Promise<void> {
  triggerBusy.value = true
  errorMsg.value = null
  testResult.value = null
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
  testResult.value = null
  errorMsg.value = null
  try {
    const res = await api.triggerTest(testCode.value, 'setup_test')
    emit('triggerUpdated', res.status)
    testResult.value =
      res.event.status === 'sent'
        ? `发送成功: 码=${res.event.code} (${res.event.latency_ms} ms)`
        : `状态: ${res.event.status} ${res.event.error ?? ''}`
  } catch (err) {
    errorMsg.value = (err as Error).message
  }
}

async function handleStart(): Promise<void> {
  errorMsg.value = null
  busy.value = true
  try {
    config.value.duration_seconds = resolvedDuration()
    if (config.value.trigger.mode !== 'off' && !props.triggerStatus.connected) {
      const st = await api.triggerConnect(config.value.trigger)
      emit('triggerUpdated', st)
    }
    const startedSnap = await api.startSession(participant.value, config.value)
    emit('started', {
      sessionId: startedSnap.session_id,
      participant: participant.value,
      config: config.value,
    })
  } catch (err) {
    errorMsg.value = (err as Error).message
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void refreshPorts()
})
</script>

<template>
  <div class="setup-shell">
    <div class="flow-banner card">
      <div class="flow-steps">
        <span class="flow-title">主试流程</span>
        <span class="flow-step"><strong>①</strong> 填写被试与实验参数</span>
        <span class="flow-arrow">→</span>
        <span class="flow-step"><strong>②</strong> 连接硬件打标（可选）</span>
        <span class="flow-arrow">→</span>
        <span class="flow-step"><strong>③</strong> 给被试讲解规则并开始</span>
      </div>
      <button
        class="btn btn-sm flow-btn"
        type="button"
        @click="emit('openGuide', config)"
      >
        预览 3 步答题指引
      </button>
    </div>

    <div v-if="errorMsg" class="alert-err">{{ errorMsg }}</div>

    <div class="setup-grid">
      <div class="left-col">
        <section class="card">
          <div class="card-head">
            <h2>1. 被试信息</h2>
            <button class="btn btn-sm" type="button" @click="fillDemoParticipant">
              快速填入测试信息
            </button>
          </div>
          <div class="form-grid">
            <div>
              <label class="field-label">证件类型</label>
              <select v-model="participant.identity_type" class="select">
                <option
                  v-for="item in meta?.options.identity_types ?? ['学生证', '身份证', '驾驶证', '士兵证', '护照']"
                  :key="item"
                  :value="item"
                >
                  {{ item }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">证件号 / 学号 *</label>
              <input v-model="participant.participant_id" class="input" placeholder="如 P001 或 18位身份证" />
            </div>
            <div>
              <label class="field-label">姓名 *</label>
              <input v-model="participant.name" class="input" placeholder="请输入姓名" />
            </div>
            <div>
              <label class="field-label">年龄 (6–100){{ isIdCard ? ' [身份证自动识别]' : '' }}</label>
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
              <label class="field-label">性别{{ isIdCard ? ' [自动识别]' : '' }}</label>
              <select v-model="participant.gender" class="select" :disabled="isIdCard">
                <option
                  v-for="g in meta?.options.genders ?? ['男', '女', '其他']"
                  :key="g"
                  :value="g"
                >
                  {{ g }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">曾感染新冠</label>
              <select v-model="participant.infection_history" class="select">
                <option
                  v-for="opt in meta?.options.infection_options ?? ['否', '是', '不详']"
                  :key="opt"
                  :value="opt"
                >
                  {{ opt }}
                </option>
              </select>
            </div>
            <div class="span-2">
              <label class="field-label">视力情况 *</label>
              <input v-model="participant.vision" class="input" placeholder="如 正常或矫正正常" />
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>2. 实验参数设置</h2>
            <div class="btn-row">
              <button class="btn btn-sm" type="button" @click="handleSaveConfig">保存默认配置</button>
              <button class="btn btn-sm" type="button" @click="handleResetConfig">恢复默认</button>
            </div>
          </div>
          <div class="form-grid">
            <div>
              <label class="field-label">矩阵行数</label>
              <select v-model.number="config.rows" class="select">
                <option v-for="r in meta?.options.rows ?? [4, 6, 8, 10]" :key="r" :value="r">{{ r }} 行</option>
              </select>
            </div>
            <div>
              <label class="field-label">矩阵列数</label>
              <select v-model.number="config.columns" class="select">
                <option v-for="c in meta?.options.columns ?? [10, 15, 20, 25]" :key="c" :value="c">{{ c }} 列</option>
              </select>
            </div>
            <div>
              <label class="field-label">图元类型</label>
              <select v-model="config.symbol_type" class="select">
                <option v-for="st in meta?.options.symbol_types ?? ['3G-808', 'cauc', 'cvam', 'cistercian']" :key="st" :value="st">
                  {{ st }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">普通图元数量</label>
              <select v-model.number="config.figure_count" class="select">
                <option v-for="fc in meta?.options.figure_counts ?? [3, 4, 5, 6, 7, 8]" :key="fc" :value="fc">
                  {{ fc }} 个
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">难度</label>
              <select v-model="config.difficulty" class="select">
                <option value="EASY">EASY（全局共用规则）</option>
                <option value="HARD">HARD（每行独立规则）</option>
              </select>
            </div>
            <div>
              <label class="field-label">序列来源</label>
              <select v-model="config.sequence_source" class="select">
                <option value="SIMULATOR">SIMULATOR（Kuiper 随机）</option>
                <option value="EXAMINE">EXAMINE（固定考题表）</option>
              </select>
            </div>
            <div>
              <label class="field-label">测试时长</label>
              <select v-model.number="durationChoice" class="select">
                <option v-for="d in meta?.options.durations ?? [300, 600, 900, 1200, 1800]" :key="d" :value="d">
                  {{ d }} 秒（{{ Math.round(d / 60) }} 分钟）
                </option>
                <option :value="-1">自定义时长（秒）</option>
              </select>
            </div>
            <div v-if="durationChoice === -1">
              <label class="field-label">自定义秒数</label>
              <input v-model="customDuration" type="number" min="5" class="input" placeholder="例如 60" />
            </div>
            <div v-else>
              <label class="field-label">随机种子 (可选)</label>
              <input v-model.number="config.seed" type="number" class="input" placeholder="留空每次随机" />
            </div>
            <div>
              <label class="field-label">作答方式</label>
              <select v-model="config.input_mode" class="select">
                <option value="KEYBOARD">键盘（J=Ignore, K=Yes, L=No）</option>
                <option value="BUTTON">屏幕按钮（触屏 / 鼠标）</option>
              </select>
            </div>
            <div>
              <label class="field-label">按钮排列（按钮模式）</label>
              <select
                v-model="config.button_layout"
                class="select"
                :disabled="config.input_mode !== 'BUTTON'"
              >
                <option value="ROW">一行三列</option>
                <option value="TRIANGLE">等边三角形</option>
              </select>
            </div>
            <div>
              <label class="field-label">Hurst 拟合方式</label>
              <select v-model="config.hurst_fit_method" class="select">
                <option value="L2">L2（最小二乘，默认）</option>
                <option value="L1">L1（最小绝对偏差）</option>
              </select>
            </div>
          </div>
        </section>
      </div>

      <div class="right-col">
        <section class="card">
          <div class="card-head">
            <h2>3. 硬件打标（TriggerBox）</h2>
            <span
              class="pill"
              :class="triggerStatus.connected ? 'pill-ok' : 'pill-off'"
            >
              {{ triggerStatus.connected ? `已连接 (${triggerStatus.mode})` : '未连接' }}
            </span>
          </div>

          <div class="trigger-form">
            <div>
              <label class="field-label">打标通道</label>
              <select v-model="config.trigger.mode" class="select">
                <option value="off">关闭（仅纯行为实验 / 记录逻辑码）</option>
                <option value="wireless">无线打标盒直连（FTDI 0403:6001）</option>
                <option value="wired">有线打标盒直连（STM32 0483:5740）</option>
                <option value="http_relay">HTTP 转发至 eConEXG Web（免抢串口）</option>
              </select>
            </div>

            <div v-if="config.trigger.mode === 'wireless' || config.trigger.mode === 'wired'">
              <div class="row-between">
                <label class="field-label">串口选择</label>
                <button class="btn btn-sm" type="button" @click="refreshPorts">刷新串口</button>
              </div>
              <select v-model="config.trigger.port" class="select">
                <option value="">自动识别匹配硬件</option>
                <option v-for="p in ports" :key="p.id" :value="p.id">
                  {{ p.label }}
                </option>
              </select>
            </div>

            <div v-if="config.trigger.mode === 'http_relay'">
              <label class="field-label">eConEXG Web Console 地址</label>
              <input v-model="config.trigger.relay_url" class="input mono" placeholder="http://127.0.0.1:18080" />
            </div>

            <div>
              <label class="field-label">打标时机策略</label>
              <select v-model="config.trigger.strategy" class="select">
                <option value="stimulus">仅刺激呈现打标（I=10, Y=11, N=12 · 推荐 ERP）</option>
                <option value="response">仅作答结果打标（对21-23 / 错31-33）</option>
                <option value="both">双打标（呈现 + 作答；无线间隔 &lt;55ms 自动保护）</option>
              </select>
            </div>

            <div class="row-2">
              <div>
                <label class="field-label">无线最小保护间隔 (ms)</label>
                <input
                  v-model.number="config.trigger.min_interval_ms"
                  type="number"
                  min="0"
                  max="1000"
                  class="input mono"
                />
              </div>
              <div>
                <label class="field-label">事件码映射（避开保留码 13）</label>
                <div class="code-tip mono">
                  开始:1 · 翻页:2 · 结束:250 · 中止:251<br />
                  呈现 I/Y/N: 10/11/12 · 正确:21-23 · 错误:31-33
                </div>
              </div>
            </div>

            <div class="btn-row">
              <button
                v-if="!triggerStatus.connected"
                class="btn btn-primary"
                type="button"
                :disabled="triggerBusy || config.trigger.mode === 'off'"
                @click="handleConnectTrigger"
              >
                {{ triggerBusy ? '连接中...' : '连接打标设备' }}
              </button>
              <button
                v-else
                class="btn btn-danger"
                type="button"
                :disabled="triggerBusy"
                @click="handleDisconnectTrigger"
              >
                断开打标设备
              </button>

              <div class="test-fire">
                <input v-model.number="testCode" type="number" min="1" max="255" class="input mono code-in" />
                <button
                  class="btn btn-sm"
                  type="button"
                  :disabled="!triggerStatus.connected"
                  @click="handleTestTrigger"
                >
                  发送测试码
                </button>
              </div>
            </div>

            <div v-if="testResult" class="hint-ok mono">{{ testResult }}</div>
            <div v-if="triggerStatus.last_error" class="hint-warn">{{ triggerStatus.last_error }}</div>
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
              {{ busy ? '正在初始化实验…' : '进入实验说明页 →' }}
            </button>
            <button class="btn" type="button" @click="emit('openMonitor')">
              打开实时监控窗口 (/monitor)
            </button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.setup-shell {
  max-width: 1260px;
  margin: 0 auto;
  padding: 20px;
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
  border-radius: 6px;
  background: #dbeafe;
  color: #1e40af;
  font-size: 12px;
  font-weight: 700;
}

.flow-step strong {
  color: var(--primary);
}

.flow-arrow {
  color: #94a3b8;
  font-weight: 700;
}

.flow-btn {
  background: #eff6ff;
  border-color: #93c5fd;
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
  grid-template-columns: 1.25fr 1fr;
  gap: 18px;
  align-items: start;
}

@media (max-width: 960px) {
  .setup-grid {
    grid-template-columns: 1fr;
  }
}

.left-col,
.right-col {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.card-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.span-2 {
  grid-column: span 2;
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
  margin-bottom: 4px;
}

.row-2 {
  display: grid;
  grid-template-columns: 150px 1fr;
  gap: 12px;
}

.code-tip {
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-sub);
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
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
  width: 64px;
  padding: 5px 8px;
}

.pill {
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}

.pill-ok {
  background: #dcfce7;
  color: #166534;
}

.pill-off {
  background: #f1f5f9;
  color: #475569;
}

.hint-ok {
  font-size: 12px;
  color: #15803d;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 6px;
  padding: 6px 10px;
}

.hint-warn {
  font-size: 12px;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 6px;
  padding: 6px 10px;
}

.launch-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.start-btn {
  padding: 12px 18px;
  font-size: 15px;
  font-weight: 600;
}
</style>
