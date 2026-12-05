<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()
const { L } = useI18n()

const emit = defineEmits<{
  (e: 'navigate', tab: 'wave' | 'layout' | 'impedance'): void
}>()

const selectedKey = ref(store.settings.device.device_key)
const selectedSubtype = ref(store.settings.device.subtype)
const selectedFs = ref(store.settings.device.fs)
const manualTarget = ref(store.settings.device.manual_target)
const selectedScanId = ref('')
let hydrating = false

function saveDevicePrefs(): void {
  if (hydrating) return
  nextTick(() => {
    store.patchSettings({
      device: {
        device_key: selectedKey.value,
        subtype: selectedSubtype.value,
        fs: selectedFs.value,
        manual_target: manualTarget.value,
      },
    })
  })
}

watch(
  () => store.settings.device,
  (dev) => {
    hydrating = true
    selectedKey.value = dev.device_key
    selectedSubtype.value = dev.subtype
    selectedFs.value = dev.fs
    manualTarget.value = dev.manual_target
    nextTick(() => {
      hydrating = false
    })
  },
  { immediate: true, deep: true },
)

const selectedCap = computed(() => {
  return (
    store.catalog.devices.find((d) => d.device_key === selectedKey.value) ??
    store.catalog.devices[0] ??
    null
  )
})

const subtypeOptions = computed(() => selectedCap.value?.subtypes ?? [])

const freqOptions = computed(() => {
  if (!selectedCap.value) return [500]
  const map = selectedCap.value.available_frequencies
  return map[selectedSubtype.value] ?? Object.values(map)[0] ?? [500]
})

const isWindowsOnlyBlocked = computed(() => {
  if (!selectedCap.value) return false
  return (
    store.catalog.host_os !== 'Windows' &&
    selectedCap.value.windows_only_subtypes.includes(selectedSubtype.value)
  )
})

watch(
  () => store.catalog.devices,
  (devices) => {
    if (devices.length && !devices.some((d) => d.device_key === selectedKey.value)) {
      selectedKey.value = devices[0].device_key
    }
  },
  { immediate: true },
)

watch(selectedCap, (cap) => {
  if (!cap) return
  if (!cap.subtypes.includes(selectedSubtype.value)) {
    selectedSubtype.value = cap.subtypes[0] ?? ''
  }
  if (!hydrating) {
    store.scanResults = []
    selectedScanId.value = ''
    manualTarget.value = ''
  }
})

watch(freqOptions, (freqs) => {
  if (freqs.length && !freqs.includes(selectedFs.value)) {
    selectedFs.value = freqs.includes(500) ? 500 : freqs[0]
  }
})

async function handleScan() {
  await store.scanDevices(selectedKey.value, selectedSubtype.value)
  if (store.scanResults.length > 0) {
    selectedScanId.value = store.scanResults[0].id
  }
}

async function handleConnect() {
  const target = manualTarget.value.trim() || selectedScanId.value || null
  try {
    await store.connectDevice(
      selectedKey.value,
      target,
      selectedFs.value,
      selectedSubtype.value,
    )
  } catch {
    // Error logged in store
  }
}

async function handleStartAcquisition() {
  emit('navigate', 'wave')
  await store.startAcquisition()
}

async function handleStartImpedance() {
  emit('navigate', 'impedance')
  await store.startImpedance()
}
</script>

<template>
  <div class="device-panel">
    <div class="section">
      <label class="field-label">{{ L('设备类型', 'Device Type') }}</label>
      <select
        v-model="selectedKey"
        class="select"
        :disabled="store.isConnected || store.busy"
        @change="saveDevicePrefs"
      >
        <option
          v-for="dev in store.catalog.devices"
          :key="dev.device_key"
          :value="dev.device_key"
        >
          {{ dev.display_name }}
        </option>
      </select>
    </div>

    <div v-if="subtypeOptions.length > 1" class="section">
      <label class="field-label">{{ L('型号 / 通道规格', 'Model / Channels') }}</label>
      <select
        v-model="selectedSubtype"
        class="select"
        :disabled="store.isConnected || store.busy"
        @change="saveDevicePrefs"
      >
        <option v-for="sub in subtypeOptions" :key="sub" :value="sub">
          {{ sub }}
          <template v-if="selectedCap?.windows_only_subtypes.includes(sub)">
            {{ L('(仅 Windows)', '(Windows Only)') }}
          </template>
        </option>
      </select>
    </div>

    <div class="section">
      <label class="field-label">{{ L('采样率 (Hz)', 'Sample Rate (Hz)') }}</label>
      <select
        v-model.number="selectedFs"
        class="select"
        :disabled="store.isConnected || store.busy"
        @change="saveDevicePrefs"
      >
        <option v-for="fs in freqOptions" :key="fs" :value="fs">
          {{ fs }} Hz
        </option>
      </select>
    </div>

    <div v-if="selectedCap?.supports_scan" class="section">
      <div class="row-between">
        <label class="field-label">{{ L('扫描目标设备', 'Target Device') }}</label>
        <button
          class="btn btn-sm"
          :disabled="store.isConnected || store.scanning || store.busy || isWindowsOnlyBlocked"
          @click="handleScan"
        >
          {{ store.scanning ? L('扫描中...', 'Scanning...') : L('扫描设备', 'Scan') }}
        </button>
      </div>
      <select
        v-model="selectedScanId"
        class="select"
        :disabled="store.isConnected || store.busy"
      >
        <option value="">{{ L('自动选择首个可用设备', 'Auto-select first available device') }}</option>
        <option v-for="item in store.scanResults" :key="item.id" :value="item.id">
          {{ item.label }}
        </option>
      </select>
    </div>

    <div class="section">
      <label class="field-label">{{ L('手动指定地址 / 串口 (可选)', 'Manual Address / Port (Optional)') }}</label>
      <input
        v-model="manualTarget"
        type="text"
        class="input"
        :placeholder="L('如 /dev/ttyUSB0, COM3, iRe-E4A793', 'e.g. /dev/ttyUSB0, COM3, iRe-E4A793')"
        :disabled="store.isConnected || store.busy"
        @change="saveDevicePrefs"
      />
    </div>

    <div v-if="isWindowsOnlyBlocked" class="warn-box">
      {{
        L(
          `当前系统为 ${store.catalog.host_os}，${selectedSubtype} 仅支持 Windows 蓝牙协议。`,
          `Current OS is ${store.catalog.host_os}; ${selectedSubtype} only supports Windows Bluetooth protocol.`,
        )
      }}
    </div>

    <div v-else-if="selectedCap?.notes" class="hint-box">
      {{ selectedCap.notes }}
    </div>

    <div class="actions-grid">
      <button
        v-if="!store.isConnected"
        class="btn btn-primary"
        :disabled="store.busy || isWindowsOnlyBlocked"
        @click="handleConnect"
      >
        {{ store.busy ? L('连接中...', 'Connecting...') : L('连接设备', 'Connect Device') }}
      </button>
      <button
        v-else
        class="btn btn-danger"
        :disabled="store.busy"
        @click="store.disconnectDevice()"
      >
        {{ L('断开连接', 'Disconnect') }}
      </button>
    </div>

    <div v-if="store.isConnected" class="card control-card">
      <div class="field-label" style="margin-bottom: 8px">{{ L('采集模式控制', 'Acquisition Mode') }}</div>
      <div class="actions-grid">
        <button
          v-if="!store.isSignal"
          class="btn btn-success"
          :disabled="store.busy"
          @click="handleStartAcquisition"
        >
          {{ L('开始信号采集', 'Start Acquisition') }}
        </button>
        <button
          v-else
          class="btn btn-danger"
          :disabled="store.busy"
          @click="store.stopAcquisition()"
        >
          {{ L('停止采集', 'Stop Acquisition') }}
        </button>

        <template v-if="store.status.capabilities?.supports_impedance">
          <button
            v-if="!store.isImpedance"
            class="btn"
            :disabled="store.busy"
            @click="handleStartImpedance"
          >
            {{ L('开始阻抗检测', 'Start Impedance') }}
          </button>
          <button
            v-else
            class="btn btn-danger"
            :disabled="store.busy"
            @click="store.stopImpedance()"
          >
            {{ L('停止阻抗检测', 'Stop Impedance') }}
          </button>
        </template>

        <button
          v-if="store.status.capabilities?.supports_shock"
          class="btn"
          :disabled="store.busy"
          @click="store.runExtraAction('shock_band')"
        >
          {{ L('触发臂环震动', 'Vibrate Armband') }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.device-panel {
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

.actions-grid {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.control-card {
  background: var(--bg-input);
}

.hint-box {
  padding: 8px 10px;
  border-radius: 6px;
  background: rgba(56, 189, 248, 0.08);
  border: 1px solid rgba(56, 189, 248, 0.25);
  color: var(--text-secondary);
  font-size: 12px;
}

.warn-box {
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--notice-warn-bg);
  border: 1px solid rgba(245, 158, 11, 0.35);
  color: var(--warn-text);
  font-size: 12px;
}
</style>
