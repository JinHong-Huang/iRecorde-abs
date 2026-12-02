<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ChannelSlot, MontagePreset } from '../api/client'
import { findElectrodeCoord, normalizeElectrodeName, type MontageSystem } from '../data/montage1020'
import { useSessionStore } from '../stores/session'
import ScalpMontage from './ScalpMontage.vue'

const store = useSessionStore()

const system = ref<MontageSystem>(store.settings.montage.system)
const showGuides = ref(store.settings.montage.show_guides)
const showLobes = ref(store.settings.montage.show_lobes)
const offlineMaxChannels = ref(store.settings.montage.offline_max_channels)
const activeHwIndex = ref<number | null>(null)

watch(
  () => store.settings.montage,
  (m) => {
    system.value = m.system
    showGuides.value = m.show_guides
    showLobes.value = m.show_lobes
    offlineMaxChannels.value = m.offline_max_channels
  },
  { immediate: true, deep: true },
)

function saveMontagePrefs(): void {
  store.patchSettings({
    montage: {
      system: system.value,
      show_guides: showGuides.value,
      show_lobes: showLobes.value,
      offline_max_channels: offlineMaxChannels.value,
    },
  })
}

function setSystem(sys: MontageSystem): void {
  system.value = sys
  saveMontagePrefs()
}

const draftSlots = ref<ChannelSlot[]>([])
const selectedPresetId = ref('')
const saveName = ref('')
const saveDesc = ref('')
const noticeMsg = ref<{ type: 'info' | 'warn' | 'err'; text: string } | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

const effectiveMaxChannels = computed(() =>
  store.isConnected && store.status.max_channels > 0
    ? store.status.max_channels
    : offlineMaxChannels.value,
)

const enabledSlots = computed(() => draftSlots.value.filter((s) => s.enabled))
const remainingSlots = computed(() =>
  Math.max(0, effectiveMaxChannels.value - enabledSlots.value.length),
)

const canApplyToDevice = computed(() => {
  return store.isConnected && store.status.state === 'IDLE' && !store.busy
})

const currentDeviceLookupKey = computed(() => {
  if (!store.status.device_key) return ''
  return store.status.subtype
    ? `${store.status.device_key}:${store.status.subtype}`
    : store.status.device_key
})

const lastUsedPresetId = computed(() => {
  const key = currentDeviceLookupKey.value
  if (!key) return null
  return (
    store.lastUsedMontages[key] ??
    store.lastUsedMontages[store.status.device_key ?? ''] ??
    null
  )
})

const selectedPresetObj = computed<MontagePreset | null>(() => {
  return store.montages.find((m) => m.id === selectedPresetId.value) ?? null
})

function buildBlankSlots(count: number): ChannelSlot[] {
  return Array.from({ length: count }, (_, idx) => ({
    hw_index: idx,
    label: `CH${idx + 1}`,
    enabled: false,
  }))
}

function syncFromConnectedDevice(): void {
  if (store.isConnected && store.status.channel_layout.length > 0) {
    draftSlots.value = store.status.channel_layout.map((s) => ({ ...s }))
    if (store.status.max_channels > 32) {
      system.value = '10-5'
    } else if (store.status.max_channels <= 16) {
      system.value = '10-10'
    }
    activeHwIndex.value = null
  }
}

watch(
  () => [store.isConnected, store.status.channel_layout] as const,
  ([connected]) => {
    if (connected) {
      syncFromConnectedDevice()
    } else if (draftSlots.value.length === 0) {
      draftSlots.value = buildBlankSlots(offlineMaxChannels.value)
    }
  },
  { immediate: true, deep: true },
)

watch(offlineMaxChannels, (nextCount) => {
  if (store.isConnected) return
  const next = buildBlankSlots(nextCount)
  for (let i = 0; i < Math.min(nextCount, draftSlots.value.length); i++) {
    next[i] = { ...draftSlots.value[i], hw_index: i }
  }
  draftSlots.value = next
  activeHwIndex.value = null
})

function showNotice(type: 'info' | 'warn' | 'err', text: string): void {
  noticeMsg.value = { type, text }
}

function handleToggleElectrode(name: string): void {
  const norm = normalizeElectrodeName(name)
  const existingIdx = draftSlots.value.findIndex(
    (s) => s.enabled && normalizeElectrodeName(s.label) === norm,
  )

  if (existingIdx !== -1) {
    if (activeHwIndex.value === existingIdx) {
      activeHwIndex.value = null
      return
    }
    draftSlots.value[existingIdx].enabled = false
    showNotice('info', `已取消通道 CH${existingIdx + 1} (${norm})`)
    return
  }

  // If user selected a specific physical slot row, assign/replace that slot directly
  if (activeHwIndex.value !== null && activeHwIndex.value < draftSlots.value.length) {
    const slot = draftSlots.value[activeHwIndex.value]
    slot.label = norm
    slot.enabled = true
    showNotice('info', `已将 CH${slot.hw_index + 1} 设为 ${norm}`)
    const nextDisabled = draftSlots.value.find((s) => !s.enabled)
    activeHwIndex.value = nextDisabled ? nextDisabled.hw_index : null
    return
  }

  // Otherwise auto-assign to first free slot
  const freeSlot = draftSlots.value.find((s) => !s.enabled)
  if (!freeSlot) {
    showNotice(
      'warn',
      `已达到当前设备上限 (${effectiveMaxChannels.value} 通道)。请先取消一个已选电极，或在右侧点击指定通道行进行替换。`,
    )
    return
  }
  freeSlot.label = norm
  freeSlot.enabled = true
  noticeMsg.value = null
}

function handleBoxSelect(names: string[]): void {
  const unassigned = names.filter((name) => {
    const norm = normalizeElectrodeName(name)
    return !draftSlots.value.some(
      (s) => s.enabled && normalizeElectrodeName(s.label) === norm,
    )
  })
  if (unassigned.length === 0) return

  const freeSlots = draftSlots.value.filter((s) => !s.enabled)
  if (unassigned.length > freeSlots.length) {
    showNotice(
      'warn',
      `框选了 ${unassigned.length} 个未分配电极，但当前仅剩 ${freeSlots.length} 个空闲通道槽位，请缩小框选范围。`,
    )
    return
  }

  unassigned.forEach((name, idx) => {
    freeSlots[idx].label = normalizeElectrodeName(name)
    freeSlots[idx].enabled = true
  })
  showNotice('info', `已批量分配 ${unassigned.length} 个电极`)
}

function loadPreset(preset: MontagePreset): void {
  const enabledInPreset = preset.channels.filter((c) => c.enabled)
  if (enabledInPreset.length > effectiveMaxChannels.value) {
    showNotice(
      'err',
      `方案「${preset.name}」需要 ${enabledInPreset.length} 个通道，超过当前设备上限 (${effectiveMaxChannels.value} 通道)，无法加载。`,
    )
    return
  }

  const next = buildBlankSlots(effectiveMaxChannels.value)
  // Prefer preserving preset hw_index if within range, otherwise pack sequentially
  const fitsByIndex = enabledInPreset.every((c) => c.hw_index < effectiveMaxChannels.value)
  if (fitsByIndex) {
    for (const c of preset.channels) {
      if (c.hw_index >= 0 && c.hw_index < effectiveMaxChannels.value) {
        next[c.hw_index] = {
          hw_index: c.hw_index,
          label: c.label,
          enabled: c.enabled,
        }
      }
    }
  } else {
    enabledInPreset.forEach((c, idx) => {
      next[idx] = { hw_index: idx, label: c.label, enabled: true }
    })
  }

  draftSlots.value = next
  system.value = preset.montage_system
  saveName.value = preset.builtin ? `${preset.name} (自定义)` : preset.name
  saveDesc.value = preset.description
  activeHwIndex.value = null
  showNotice('info', `已加载方案「${preset.name}」，如需下发至设备请点击「应用布置到设备」`)
}

function handleLoadSelectedPreset(): void {
  if (!selectedPresetObj.value) return
  loadPreset(selectedPresetObj.value)
}

function handleLoadLastUsed(): void {
  if (!lastUsedPresetId.value) return
  const found = store.montages.find((m) => m.id === lastUsedPresetId.value)
  if (!found) {
    showNotice('warn', '未找到上次使用的方案记录')
    return
  }
  selectedPresetId.value = found.id
  loadPreset(found)
}

async function handleSavePreset(): Promise<void> {
  if (!saveName.value.trim()) {
    showNotice('warn', '请先输入方案名称')
    return
  }
  if (enabledSlots.value.length === 0) {
    showNotice('warn', '至少需要启用 1 个电极通道')
    return
  }
  try {
    const existingId =
      selectedPresetObj.value &&
      !selectedPresetObj.value.builtin &&
      selectedPresetObj.value.name === saveName.value.trim()
        ? selectedPresetObj.value.id
        : null
    const saved = await store.saveMontagePreset({
      id: existingId,
      name: saveName.value.trim(),
      description: saveDesc.value.trim(),
      max_channels: effectiveMaxChannels.value,
      montage_system: system.value,
      channels: draftSlots.value,
    })
    selectedPresetId.value = saved.id
    showNotice('info', `方案「${saved.name}」已永久保存到本地 (${store.montagesDir})`)
  } catch (err) {
    showNotice('err', (err as Error).message)
  }
}

async function handleDeletePreset(): Promise<void> {
  if (!selectedPresetObj.value || selectedPresetObj.value.builtin) return
  try {
    const id = selectedPresetObj.value.id
    await store.deleteMontagePreset(id)
    selectedPresetId.value = ''
    showNotice('info', '已删除自定义方案')
  } catch (err) {
    showNotice('err', (err as Error).message)
  }
}

function handleRestoreDefault(): void {
  if (store.isConnected && store.status.default_channel_layout.length > 0) {
    draftSlots.value = store.status.default_channel_layout.map((s) => ({ ...s }))
    showNotice('info', '已恢复为设备出厂默认导联（需点击「应用布置到设备」生效）')
  }
}

function handleClearAll(): void {
  draftSlots.value = buildBlankSlots(effectiveMaxChannels.value)
  activeHwIndex.value = 0
  showNotice('info', '已清空所有槽位，请从左侧头皮图点选电极')
}

async function handleApplyToDevice(): Promise<void> {
  if (enabledSlots.value.length === 0) {
    showNotice('warn', '请至少保留 1 个启用通道后再应用')
    return
  }
  try {
    await store.applyChannelLayout(
      draftSlots.value,
      selectedPresetObj.value?.id ?? null,
    )
    showNotice('info', `已成功应用 ${enabledSlots.value.length} 通道导联到设备与 BDF/LSL`)
  } catch (err) {
    showNotice('err', (err as Error).message)
  }
}

function exportJson(): void {
  const payload = {
    name: saveName.value.trim() || `custom_${effectiveMaxChannels.value}ch`,
    description: saveDesc.value.trim(),
    max_channels: effectiveMaxChannels.value,
    montage_system: system.value,
    channels: draftSlots.value,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], {
    type: 'application/json',
  })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${payload.name.replace(/\s+/g, '_')}.json`
  a.click()
  URL.revokeObjectURL(url)
}

function triggerImport(): void {
  fileInputRef.value?.click()
}

async function onImportFile(evt: Event): Promise<void> {
  const input = evt.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    const text = await file.text()
    const parsed = JSON.parse(text) as Partial<MontagePreset>
    if (!Array.isArray(parsed.channels)) {
      throw new Error('JSON 缺少 channels 字段')
    }
    const preset: MontagePreset = {
      id: '',
      name: parsed.name || file.name.replace(/\.json$/i, ''),
      description: parsed.description || '',
      max_channels: parsed.max_channels || effectiveMaxChannels.value,
      montage_system: parsed.montage_system || '10-10',
      builtin: false,
      updated_at: '',
      channels: parsed.channels,
    }
    loadPreset(preset)
  } catch (err) {
    showNotice('err', `导入 JSON 失败: ${(err as Error).message}`)
  } finally {
    input.value = ''
  }
}

function isScalpElectrode(label: string): boolean {
  return findElectrodeCoord(label) !== null
}
</script>

<template>
  <div class="layout-view">
    <!-- Left Column: Academic Standard Scalp Montage -->
    <div class="left-col card">
      <div class="map-header">
        <div class="map-controls">
          <span class="field-label" style="margin: 0">标准导联体系</span>
          <div class="seg-group">
            <button
              v-for="sys in (['10-20', '10-10', '10-5'] as const)"
              :key="sys"
              class="btn btn-sm"
              :class="{ 'btn-primary': system === sys }"
              @click="setSystem(sys)"
            >
              {{ sys }}
            </button>
          </div>
          <label class="chk">
            <input v-model="showGuides" type="checkbox" @change="saveMontagePrefs" />
            参考线
          </label>
          <label class="chk">
            <input v-model="showLobes" type="checkbox" @change="saveMontagePrefs" />
            脑区底色
          </label>
        </div>

        <div class="quota-badge mono" :class="{ full: remainingSlots === 0 }">
          已布置 {{ enabledSlots.length }} / {{ effectiveMaxChannels }} 通道（剩余 {{ remainingSlots }} 槽位）
        </div>
      </div>

      <div class="map-body">
        <ScalpMontage
          mode="layout"
          :system="system"
          :slots="draftSlots"
          :active-hw-index="activeHwIndex"
          :show-guides="showGuides"
          :show-lobes="showLobes"
          @toggle-electrode="handleToggleElectrode"
          @box-select="handleBoxSelect"
        />
      </div>
    </div>

    <!-- Right Column: Presets + Physical Channel Slot Table -->
    <div class="right-col">
      <!-- Notice Banner -->
      <div v-if="noticeMsg" class="notice" :class="noticeMsg.type">
        {{ noticeMsg.text }}
      </div>

      <!-- Preset Management Card -->
      <div class="card preset-card">
        <div class="card-title-row">
          <span class="field-label" style="margin: 0">电极布置方案（保存 / 下次加载）</span>
          <div v-if="!store.isConnected" class="offline-cap">
            <span>离线规划上限:</span>
            <select
              v-model.number="offlineMaxChannels"
              class="select select-mini"
              @change="saveMontagePrefs"
            >
              <option :value="8">8 ch</option>
              <option :value="16">16 ch</option>
              <option :value="32">32 ch</option>
              <option :value="64">64 ch</option>
              <option :value="128">128 ch</option>
            </select>
          </div>
        </div>

        <div class="preset-row">
          <select v-model="selectedPresetId" class="select">
            <option value="">-- 选择已保存方案或学界模板 --</option>
            <optgroup label="我的保存方案">
              <option
                v-for="p in store.montages.filter((m) => !m.builtin)"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }} ({{ p.channels.filter((c) => c.enabled).length }}ch)
                <template v-if="p.channels.filter((c) => c.enabled).length > effectiveMaxChannels">
                  [超出当前设备上限]
                </template>
              </option>
            </optgroup>
            <optgroup label="学界标准模板">
              <option
                v-for="p in store.montages.filter((m) => m.builtin)"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }} ({{ p.channels.filter((c) => c.enabled).length }}ch)
                <template v-if="p.channels.filter((c) => c.enabled).length > effectiveMaxChannels">
                  [超出当前设备上限]
                </template>
              </option>
            </optgroup>
          </select>

          <button
            class="btn btn-primary btn-sm"
            :disabled="!selectedPresetObj"
            @click="handleLoadSelectedPreset"
          >
            加载方案
          </button>
          <button
            v-if="lastUsedPresetId"
            class="btn btn-sm"
            title="加载此设备型号上次使用过的方案"
            @click="handleLoadLastUsed"
          >
            加载上次
          </button>
          <button
            v-if="selectedPresetObj && !selectedPresetObj.builtin"
            class="btn btn-danger btn-sm"
            @click="handleDeletePreset"
          >
            删除
          </button>
        </div>

        <div class="save-row">
          <input
            v-model="saveName"
            type="text"
            class="input"
            placeholder="输入方案名称（如：运动想象_8导_C3C4）"
          />
          <button class="btn btn-success btn-sm" @click="handleSavePreset">
            保存方案
          </button>
        </div>

        <div class="save-sub-row">
          <input
            v-model="saveDesc"
            type="text"
            class="input"
            placeholder="实验说明/备注（可选）"
          />
          <button class="btn btn-sm" @click="exportJson">导出 JSON</button>
          <button class="btn btn-sm" @click="triggerImport">导入 JSON</button>
          <input
            ref="fileInputRef"
            type="file"
            accept=".json,application/json"
            style="display: none"
            @change="onImportFile"
          />
        </div>
      </div>

      <!-- Hardware Slot Assignment Table -->
      <div class="card slots-card">
        <div class="card-title-row">
          <span class="field-label" style="margin: 0">
            物理通道槽位映射（点击行选中后，再点左侧头皮图可替换该通道）
          </span>
          <div class="slot-tools">
            <button
              v-if="store.isConnected"
              class="btn btn-sm"
              @click="handleRestoreDefault"
            >
              恢复默认
            </button>
            <button class="btn btn-sm" @click="handleClearAll">清空</button>
          </div>
        </div>

        <div class="slots-table-wrap">
          <table class="slots-table">
            <thead>
              <tr>
                <th style="width: 56px">物理槽</th>
                <th style="width: 48px">启用</th>
                <th>电极标签 (支持自定义如 EMG/HEOG)</th>
                <th style="width: 72px">位点</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="slot in draftSlots"
                :key="slot.hw_index"
                :class="{
                  active: activeHwIndex === slot.hw_index,
                  disabled: !slot.enabled,
                }"
                @click="activeHwIndex = activeHwIndex === slot.hw_index ? null : slot.hw_index"
              >
                <td class="mono ch-num">#{{ slot.hw_index + 1 }}</td>
                <td @click.stop>
                  <input v-model="slot.enabled" type="checkbox" />
                </td>
                <td @click.stop>
                  <input
                    v-model="slot.label"
                    type="text"
                    class="input input-cell mono"
                    :disabled="!slot.enabled"
                  />
                </td>
                <td class="mono site-tag">
                  <span v-if="!slot.enabled" class="tag-off">空闲</span>
                  <span v-else-if="isScalpElectrode(slot.label)" class="tag-scalp">10-20</span>
                  <span v-else class="tag-aux">辅助</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="apply-footer">
          <span class="apply-tip">
            <template v-if="!store.isConnected">
              当前未连接设备（可先离线编辑并保存方案，连接设备后一键加载应用）。
            </template>
            <template v-else-if="store.status.state !== 'IDLE'">
              请先停止采集或阻抗检测，再将新导联应用到硬件与 BDF/LSL。
            </template>
            <template v-else>
              应用后，实时波形、电极阻抗与 BDF/LSL 通道将同步更新。
            </template>
          </span>
          <button
            class="btn btn-primary"
            :disabled="!canApplyToDevice"
            @click="handleApplyToDevice"
          >
            应用布置到设备 ({{ enabledSlots.length }} ch)
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.layout-view {
  height: 100%;
  padding: 12px;
  display: grid;
  grid-template-columns: minmax(360px, 1.15fr) minmax(360px, 1fr);
  gap: 12px;
  min-height: 0;
  overflow: hidden;
}

.left-col {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.map-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}

.map-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.seg-group {
  display: inline-flex;
  gap: 4px;
}

.chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  cursor: pointer;
}

.quota-badge {
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  background: var(--notice-info-bg);
  border: 1px solid rgba(56, 189, 248, 0.35);
  color: var(--info-text);
}

.quota-badge.full {
  background: var(--notice-warn-bg);
  border-color: rgba(245, 158, 11, 0.45);
  color: var(--warn-text);
}

.map-body {
  flex: 1;
  min-height: 0;
  padding-top: 8px;
}

.right-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.notice {
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 12px;
}
.notice.info {
  background: var(--notice-info-bg);
  border: 1px solid rgba(56, 189, 248, 0.35);
  color: var(--notice-info-text);
}
.notice.warn {
  background: var(--notice-warn-bg);
  border: 1px solid rgba(245, 158, 11, 0.4);
  color: var(--notice-warn-text);
}
.notice.err {
  background: var(--notice-err-bg);
  border: 1px solid rgba(239, 68, 68, 0.45);
  color: var(--notice-err-text);
}

.preset-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.card-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.offline-cap {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.select-mini {
  width: auto;
  padding: 3px 6px;
  font-size: 12px;
}

.preset-row,
.save-row,
.save-sub-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.slots-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.slot-tools {
  display: flex;
  gap: 6px;
}

.slots-table-wrap {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg-input);
}

.slots-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.slots-table th {
  position: sticky;
  top: 0;
  background: var(--bg-elevated);
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border);
  color: var(--text-secondary);
  font-weight: 600;
}

.slots-table td {
  padding: 4px 8px;
  border-bottom: 1px solid var(--table-divider);
  vertical-align: middle;
}

.slots-table tr {
  cursor: pointer;
}

.slots-table tr:hover {
  background: rgba(56, 189, 248, 0.06);
}

.slots-table tr.active {
  background: rgba(245, 158, 11, 0.14);
}

.slots-table tr.disabled {
  opacity: 0.6;
}

.ch-num {
  color: var(--accent);
  font-weight: 600;
}

.input-cell {
  padding: 3px 6px;
  font-size: 12px;
}

.site-tag {
  font-size: 11px;
}

.tag-scalp {
  color: var(--ok-text);
}
.tag-aux {
  color: var(--warn-text);
}
.tag-off {
  color: var(--text-muted);
}

.apply-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 4px;
}

.apply-tip {
  font-size: 12px;
  color: var(--text-secondary);
}
</style>
