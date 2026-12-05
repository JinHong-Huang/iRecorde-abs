<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()
const { L } = useI18n()

const kind = ref<'wired' | 'wireless' | 'light_stimulator'>(store.settings.trigger.kind)
const selectedPort = ref(store.settings.trigger.port)
const customMarker = ref(1)
const erpFreq = ref(10)
const vepFreqs = ref<number[]>([10, 12, 15, 0, 0, 0])

watch(
  () => store.settings.trigger,
  (trg) => {
    kind.value = trg.kind
    selectedPort.value = trg.port
  },
  { immediate: true, deep: true },
)

function saveTriggerPrefs(): void {
  store.patchSettings({
    trigger: {
      kind: kind.value,
      port: selectedPort.value,
    },
  })
}

onMounted(() => {
  store.refreshTriggerPorts()
})

async function handleConnect() {
  saveTriggerPrefs()
  await store.connectTrigger(kind.value, selectedPort.value || undefined)
}
</script>

<template>
  <div class="trigger-panel">
    <div class="section">
      <label class="field-label">{{ L('Trigger / 刺激器类型', 'Trigger / Stimulator Type') }}</label>
      <select
        v-model="kind"
        class="select"
        :disabled="store.triggerStatus.connected"
        @change="saveTriggerPrefs"
      >
        <option value="wired">{{ L('TriggerBox Wired (有线)', 'TriggerBox Wired') }}</option>
        <option value="wireless">{{ L('TriggerBox Wireless (无线)', 'TriggerBox Wireless') }}</option>
        <option value="light_stimulator">{{ L('LightStimulator (光刺激器)', 'LightStimulator') }}</option>
      </select>
    </div>

    <div class="section">
      <div class="row-between">
        <label class="field-label">{{ L('串口', 'Serial Port') }}</label>
        <button class="btn btn-sm" @click="store.refreshTriggerPorts()">{{ L('刷新串口', 'Refresh') }}</button>
      </div>
      <select
        v-model="selectedPort"
        class="select"
        :disabled="store.triggerStatus.connected"
        @change="saveTriggerPrefs"
      >
        <option value="">{{ L('自动识别设备串口', 'Auto-detect serial port') }}</option>
        <option v-for="p in store.triggerPorts" :key="p.id" :value="p.id">
          {{ p.label }}
        </option>
      </select>
    </div>

    <div>
      <button
        v-if="!store.triggerStatus.connected"
        class="btn btn-primary"
        style="width: 100%"
        @click="handleConnect"
      >
        {{ L('连接 Trigger 设备', 'Connect Trigger') }}
      </button>
      <button
        v-else
        class="btn btn-danger"
        style="width: 100%"
        @click="store.disconnectTrigger()"
      >
        {{ L('断开', 'Disconnect') }} ({{ store.triggerStatus.port }})
      </button>
    </div>

    <div
      v-if="store.triggerStatus.connected && store.triggerStatus.kind !== 'light_stimulator'"
      class="card"
    >
      <div class="field-label" style="margin-bottom: 8px">{{ L('发送事件标记 (Marker)', 'Send Event Marker') }}</div>
      <div class="quick-grid">
        <button
          v-for="code in [1, 2, 3, 4, 5, 6, 7, 8]"
          :key="code"
          class="btn btn-sm"
          @click="store.sendTriggerMarker(code)"
        >
          M{{ code }}
        </button>
      </div>
      <div class="custom-row">
        <input
          v-model.number="customMarker"
          type="number"
          min="1"
          max="255"
          class="input"
        />
        <button class="btn btn-primary btn-sm" @click="store.sendTriggerMarker(customMarker)">
          {{ L('发送', 'Send') }}
        </button>
      </div>
    </div>

    <div
      v-if="store.triggerStatus.connected && store.triggerStatus.kind === 'light_stimulator'"
      class="card"
    >
      <div class="field-label" style="margin-bottom: 8px">{{ L('光刺激器控制', 'Light Stimulator Control') }}</div>
      <div class="custom-row" style="margin-bottom: 10px">
        <input v-model.number="erpFreq" type="number" step="0.1" min="0" max="100" class="input" />
        <button class="btn btn-sm" @click="store.setLightStimulator('erp', vepFreqs, erpFreq)">
          {{ L('ERP 模式', 'ERP Mode') }}
        </button>
      </div>
      <div class="vep-grid">
        <input
          v-for="(_, idx) in vepFreqs"
          :key="idx"
          v-model.number="vepFreqs[idx]"
          type="number"
          step="0.1"
          min="0"
          max="100"
          class="input"
          :placeholder="`CH${idx + 1}`"
        />
      </div>
      <button
        class="btn btn-primary btn-sm"
        style="width: 100%; margin-top: 8px"
        @click="store.setLightStimulator('vep', vepFreqs, erpFreq)"
      >
        {{ L('应用 VEP 频率', 'Apply VEP Frequencies') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.trigger-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.section {
  display: flex;
  flex-direction: column;
}

.row-between {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 4px;
}

.quick-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  margin-bottom: 10px;
}

.custom-row {
  display: flex;
  gap: 6px;
}

.vep-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
}
</style>
