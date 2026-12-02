<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { findElectrodeCoord } from '../data/montage1020'
import { useSessionStore } from '../stores/session'
import ScalpMontage from './ScalpMontage.vue'

const store = useSessionStore()
const viewMode = ref<'scalp' | 'grid'>(store.settings.impedance.view_mode)

watch(
  () => store.settings.impedance,
  (imp) => {
    viewMode.value = imp.view_mode
  },
  { immediate: true, deep: true },
)

function setViewMode(mode: 'scalp' | 'grid'): void {
  viewMode.value = mode
  store.patchSettings({ impedance: { view_mode: mode } })
}

const enabledSlots = computed(() => {
  if (store.status.channel_layout.length > 0) {
    return store.status.channel_layout.filter((s) => s.enabled)
  }
  return store.status.channels.map((name, idx) => ({
    hw_index: idx,
    label: name,
    enabled: true,
  }))
})

const items = computed(() => {
  const vals = store.impedanceValues
  return enabledSlots.value.map((slot, idx) => {
    const ohm = idx < vals.length ? vals[idx] : null
    let level: 'good' | 'warn' | 'bad' | 'unknown' = 'unknown'
    let label = '未测量 / 断开'
    if (ohm !== null && Number.isFinite(ohm)) {
      const kOhm = ohm / 1000
      label = `${kOhm.toFixed(1)} kΩ`
      if (kOhm < 10) level = 'good'
      else if (kOhm < 50) level = 'warn'
      else level = 'bad'
    }
    return {
      index: idx,
      hwIndex: slot.hw_index,
      name: slot.label,
      level,
      label,
      isScalp: findElectrodeCoord(slot.label) !== null,
    }
  })
})

const auxItems = computed(() => items.value.filter((item) => !item.isScalp))

const summary = computed(() => {
  let good = 0
  let warn = 0
  let bad = 0
  let unknown = 0
  for (const item of items.value) {
    if (item.level === 'good') good++
    else if (item.level === 'warn') warn++
    else if (item.level === 'bad') bad++
    else unknown++
  }
  return { good, warn, bad, unknown }
})
</script>

<template>
  <div class="impedance-view">
    <div class="imp-header">
      <div class="legend">
        <span class="dot good" /> 良好 (&lt;10 kΩ): {{ summary.good }}
        <span class="dot warn" /> 一般 (10–50 kΩ): {{ summary.warn }}
        <span class="dot bad" /> 偏高 (&gt;50 kΩ): {{ summary.bad }}
        <span class="dot unknown" /> 断开/等待: {{ summary.unknown }}
      </div>
      <div class="imp-actions">
        <div class="seg-group">
          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': viewMode === 'scalp' }"
            @click="setViewMode('scalp')"
          >
            标准头皮分布图
          </button>
          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': viewMode === 'grid' }"
            @click="setViewMode('grid')"
          >
            卡片列表
          </button>
        </div>

        <button
          v-if="!store.isImpedance"
          class="btn btn-primary btn-sm"
          :disabled="!store.isConnected || !store.status.capabilities?.supports_impedance || store.busy"
          @click="store.startImpedance()"
        >
          开始阻抗检测
        </button>
        <button
          v-else
          class="btn btn-danger btn-sm"
          :disabled="store.busy"
          @click="store.stopImpedance()"
        >
          停止阻抗检测
        </button>
      </div>
    </div>

    <div v-if="!store.isConnected" class="empty-tip">
      请先连接支持阻抗检测的设备（如 iRecorder、iSensysS、iSensysC 或 Mock）。
    </div>
    <div v-else-if="!store.status.capabilities?.supports_impedance" class="empty-tip">
      当前设备 ({{ store.status.device_key }}) 不支持硬件阻抗检测。
    </div>
    <template v-else>
      <div v-if="viewMode === 'scalp'" class="scalp-stage">
        <div class="scalp-card card">
          <ScalpMontage
            mode="impedance"
            :slots="enabledSlots"
            :impedance-values="store.impedanceValues"
            :show-guides="true"
            :show-lobes="false"
          />
        </div>
        <div v-if="auxItems.length > 0" class="aux-card card">
          <div class="field-label" style="margin-bottom: 8px">非头皮 / 辅助通道</div>
          <div class="aux-list">
            <div
              v-for="item in auxItems"
              :key="item.index"
              class="imp-card"
              :class="item.level"
            >
              <div class="imp-name mono">#{{ item.hwIndex + 1 }} {{ item.name }}</div>
              <div class="imp-val mono">{{ item.label }}</div>
            </div>
          </div>
        </div>
      </div>

      <div v-else class="imp-grid">
        <div
          v-for="item in items"
          :key="item.index"
          class="imp-card"
          :class="item.level"
        >
          <div class="imp-name mono">#{{ item.hwIndex + 1 }} {{ item.name }}</div>
          <div class="imp-val mono">{{ item.label }}</div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.impedance-view {
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 14px;
  overflow: auto;
  gap: 12px;
}

.imp-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  background: var(--bg-panel);
  border: 1px solid var(--border);
  border-radius: 8px;
}

.imp-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.seg-group {
  display: inline-flex;
  gap: 4px;
}

.legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: var(--text-secondary);
}

.dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-right: 2px;
}
.dot.good { background: var(--success); }
.dot.warn { background: var(--warning); }
.dot.bad { background: var(--danger); }
.dot.unknown { background: var(--text-muted); }

.scalp-stage {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 12px;
}

.scalp-card {
  flex: 1;
  min-height: 0;
  display: flex;
}

.aux-card {
  width: 240px;
  flex-shrink: 0;
  overflow-y: auto;
}

.aux-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.imp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
  gap: 10px;
}

.imp-card {
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-panel);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.imp-card.good {
  border-color: rgba(34, 197, 94, 0.45);
  background: rgba(34, 197, 94, 0.08);
}

.imp-card.warn {
  border-color: rgba(245, 158, 11, 0.45);
  background: rgba(245, 158, 11, 0.08);
}

.imp-card.bad {
  border-color: rgba(239, 68, 68, 0.55);
  background: rgba(239, 68, 68, 0.1);
}

.imp-name {
  font-weight: 600;
  font-size: 13px;
}

.imp-val {
  font-size: 12px;
  color: var(--text-secondary);
}

.empty-tip {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
  font-size: 14px;
}
</style>
