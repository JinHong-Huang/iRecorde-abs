<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ChannelSlot, LastUsedLayout, MontagePreset } from '../api/client'
import { findElectrodeCoord, normalizeElectrodeName, type MontageSystem } from '../data/montage1020'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'
import ScalpMontage from './ScalpMontage.vue'

const OFFLINE_DRAFT_STORAGE_KEY = 'econexg-offline-layout-v1'

const store = useSessionStore()
const { L } = useI18n()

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
const offlineDirty = ref(false)
const lastRestoredNoticeKey = ref('')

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

const activeDeviceKey = computed(() =>
  store.isConnected ? store.status.device_key ?? '' : store.settings.device.device_key ?? '',
)

const activeSubtype = computed(() =>
  store.isConnected ? store.status.subtype ?? '' : store.settings.device.subtype ?? '',
)

const currentDeviceLookupKey = computed(() => {
  if (!activeDeviceKey.value) return ''
  return activeSubtype.value
    ? `${activeDeviceKey.value}:${activeSubtype.value}`
    : activeDeviceKey.value
})

const lastUsedPresetId = computed(() => {
  const key = currentDeviceLookupKey.value
  if (!key) return null
  return (
    store.lastUsedMontages[key] ??
    store.lastUsedMontages[activeDeviceKey.value] ??
    null
  )
})

const lastUsedLayout = computed<LastUsedLayout | null>(() => {
  const key = currentDeviceLookupKey.value
  if (key && store.lastUsedLayouts[key]) {
    return store.lastUsedLayouts[key]
  }
  if (activeDeviceKey.value && store.lastUsedLayouts[activeDeviceKey.value]) {
    return store.lastUsedLayouts[activeDeviceKey.value]
  }
  return null
})

const selectedPresetObj = computed<MontagePreset | null>(() => {
  return store.montages.find((m) => m.id === selectedPresetId.value) ?? null
})

function buildBlankSlots(count: number): ChannelSlot[] {
  return Array.from({ length: count }, (_, idx) => ({
    hw_index: idx,
    label: `CH${idx}`,
    enabled: false,
  }))
}

function slotsMatchPreset(slots: ChannelSlot[], preset: MontagePreset | null): boolean {
  if (!preset) return false
  const a = slots
    .filter((s) => s.enabled)
    .map((s) => `${s.hw_index}:${normalizeElectrodeName(s.label)}`)
    .sort()
  const b = preset.channels
    .filter((s) => s.enabled)
    .map((s) => `${s.hw_index}:${normalizeElectrodeName(s.label)}`)
    .sort()
  if (a.length !== b.length) return false
  return a.every((item, idx) => item === b[idx])
}

function saveOfflineDraft(slots: ChannelSlot[], presetId = ''): void {
  try {
    const payload = {
      max_channels: slots.length,
      preset_id: presetId,
      updated_at: Date.now(),
      channels: slots.map((s) => ({
        hw_index: s.hw_index,
        label: s.label,
        enabled: s.enabled,
      })),
    }
    localStorage.setItem(OFFLINE_DRAFT_STORAGE_KEY, JSON.stringify(payload))
  } catch {
    // ignore storage errors
  }
}

function loadOfflineDraft(): {
  max_channels: number
  preset_id: string
  updated_at: number
  channels: ChannelSlot[]
} | null {
  try {
    const raw = localStorage.getItem(OFFLINE_DRAFT_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!parsed || !Array.isArray(parsed.channels) || parsed.channels.length === 0) return null
    return parsed
  } catch {
    return null
  }
}

function fitChannelsToSlots(channels: ChannelSlot[], maxCh: number): ChannelSlot[] {
  const next = buildBlankSlots(maxCh)
  const enabledInSrc = channels.filter((c) => c.enabled)
  const fitsByIndex = enabledInSrc.every((c) => c.hw_index >= 0 && c.hw_index < maxCh)
  if (fitsByIndex) {
    for (const c of channels) {
      if (c.hw_index >= 0 && c.hw_index < maxCh) {
        next[c.hw_index] = {
          hw_index: c.hw_index,
          label: c.label,
          enabled: c.enabled,
        }
      }
    }
  } else {
    enabledInSrc.slice(0, maxCh).forEach((c, idx) => {
      next[idx] = { hw_index: idx, label: c.label, enabled: true }
    })
  }
  return next
}

function tryRestoreOfflineLayout(): void {
  if (store.isConnected || offlineDirty.value) return
  const targetCh = offlineMaxChannels.value
  const backendLayout = lastUsedLayout.value
  const localDraft = loadOfflineDraft()

  const backendFits =
    backendLayout !== null &&
    backendLayout.channels.filter((c) => c.enabled).length <= targetCh &&
    backendLayout.channels.some((c) => c.enabled)
  const localFits =
    localDraft !== null &&
    localDraft.max_channels === targetCh &&
    localDraft.channels.some((c) => c.enabled)

  const backendTime = backendLayout?.updated_at ? Date.parse(backendLayout.updated_at) || 0 : 0
  const localTime = localDraft?.updated_at ?? 0

  if (backendFits && (!localFits || backendTime >= localTime)) {
    draftSlots.value = fitChannelsToSlots(backendLayout.channels, targetCh)
    selectedPresetId.value = backendLayout.preset_id ?? ''
    return
  }
  if (localFits && localDraft) {
    draftSlots.value = fitChannelsToSlots(localDraft.channels, targetCh)
    selectedPresetId.value = localDraft.preset_id ?? ''
    return
  }
  if (draftSlots.value.length !== targetCh) {
    draftSlots.value = buildBlankSlots(targetCh)
  }
}

function syncFromConnectedDevice(): void {
  if (store.isConnected && store.status.channel_layout.length > 0) {
    draftSlots.value = store.status.channel_layout.map((s) => ({ ...s }))
    selectedPresetId.value = store.status.active_preset_id ?? ''
    if (store.status.max_channels > 32 && system.value === '10-20') {
      system.value = '10-5'
    }
    activeHwIndex.value = null
    offlineDirty.value = false

    if (store.status.extra?.restored_layout) {
      const name = String(store.status.extra.restored_layout_name ?? L('上次电极布置', 'Previous Layout'))
      const sig = `${currentDeviceLookupKey.value}:${store.status.channels.join(',')}`
      if (lastRestoredNoticeKey.value !== sig) {
        lastRestoredNoticeKey.value = sig
        showNotice(
          'info',
          L(
            `已自动恢复此设备上次使用的电极布置「${name}」（${store.status.channels.length} 通道）`,
            `Auto-restored last used layout "${name}" (${store.status.channels.length} ch)`,
          ),
        )
      }
    }
  }
}

const connectedLayoutSignature = computed(() => {
  if (!store.isConnected) return 'disconnected'
  const layoutSig = store.status.channel_layout
    .map((s) => `${s.hw_index}:${s.enabled ? 1 : 0}:${s.label}`)
    .join('|')
  return `${store.status.device_key ?? ''}:${store.status.subtype ?? ''}:${store.status.active_preset_id ?? ''}:${layoutSig}`
})

watch(
  connectedLayoutSignature,
  (sig) => {
    if (sig !== 'disconnected') {
      syncFromConnectedDevice()
    } else {
      lastRestoredNoticeKey.value = ''
      tryRestoreOfflineLayout()
    }
  },
  { immediate: true },
)

watch(
  () => [store.lastUsedLayouts, currentDeviceLookupKey.value] as const,
  () => {
    if (!store.isConnected) {
      tryRestoreOfflineLayout()
    }
  },
  { deep: true },
)

watch(offlineMaxChannels, (nextCount) => {
  if (store.isConnected) return
  if (offlineDirty.value) {
    const next = buildBlankSlots(nextCount)
    for (let i = 0; i < Math.min(nextCount, draftSlots.value.length); i++) {
      next[i] = { ...draftSlots.value[i], hw_index: i }
    }
    draftSlots.value = next
    saveOfflineDraft(next, selectedPresetId.value)
  } else {
    tryRestoreOfflineLayout()
  }
  activeHwIndex.value = null
})

function markOfflineChanged(): void {
  if (!store.isConnected) {
    offlineDirty.value = true
    const matched = slotsMatchPreset(draftSlots.value, selectedPresetObj.value)
      ? selectedPresetId.value
      : ''
    saveOfflineDraft(draftSlots.value, matched)
  }
}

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
    markOfflineChanged()
    const clearedHw = draftSlots.value[existingIdx].hw_index
    showNotice('info', L(`已取消通道 CH${clearedHw} (${norm})`, `Cleared CH${clearedHw} (${norm})`))
    return
  }

  // If user selected a specific physical slot row, assign/replace that slot directly
  if (activeHwIndex.value !== null && activeHwIndex.value < draftSlots.value.length) {
    const slot = draftSlots.value[activeHwIndex.value]
    slot.label = norm
    slot.enabled = true
    markOfflineChanged()
    showNotice('info', L(`已将 CH${slot.hw_index} 设为 ${norm}`, `Assigned CH${slot.hw_index} to ${norm}`))
    const nextDisabled = draftSlots.value.find((s) => !s.enabled)
    activeHwIndex.value = nextDisabled ? nextDisabled.hw_index : null
    return
  }

  // Otherwise auto-assign to first free slot
  const freeSlot = draftSlots.value.find((s) => !s.enabled)
  if (!freeSlot) {
    showNotice(
      'warn',
      L(
        `已达到当前设备上限 (${effectiveMaxChannels.value} 通道)。请先取消一个已选电极，或在右侧点击指定通道行进行替换。`,
        `Reached device limit (${effectiveMaxChannels.value} ch). Unselect an electrode or pick a row to replace.`,
      ),
    )
    return
  }
  freeSlot.label = norm
  freeSlot.enabled = true
  markOfflineChanged()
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
      L(
        `框选了 ${unassigned.length} 个未分配电极，但当前仅剩 ${freeSlots.length} 个空闲通道槽位，请缩小框选范围。`,
        `Selected ${unassigned.length} unassigned electrodes, but only ${freeSlots.length} free slot(s) remain.`,
      ),
    )
    return
  }

  unassigned.forEach((name, idx) => {
    freeSlots[idx].label = normalizeElectrodeName(name)
    freeSlots[idx].enabled = true
  })
  markOfflineChanged()
  showNotice('info', L(`已批量分配 ${unassigned.length} 个电极`, `Assigned ${unassigned.length} electrode(s)`))
}

function loadPreset(preset: MontagePreset): void {
  const enabledInPreset = preset.channels.filter((c) => c.enabled)
  if (enabledInPreset.length > effectiveMaxChannels.value) {
    showNotice(
      'err',
      L(
        `方案「${preset.name}」需要 ${enabledInPreset.length} 个通道，超过当前设备上限 (${effectiveMaxChannels.value} 通道)，无法加载。`,
        `Preset "${preset.name}" requires ${enabledInPreset.length} ch, exceeding limit (${effectiveMaxChannels.value} ch).`,
      ),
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
  saveMontagePrefs()
  saveName.value = preset.builtin ? `${preset.name} (${L('自定义', 'Custom')})` : preset.name
  saveDesc.value = preset.description
  activeHwIndex.value = null
  markOfflineChanged()
  showNotice(
    'info',
    L(
      `已加载方案「${preset.name}」，如需下发至设备请点击「应用布置到设备」`,
      `Loaded preset "${preset.name}". Click "Apply to Device" to activate.`,
    ),
  )
}

function handleLoadSelectedPreset(): void {
  if (!selectedPresetObj.value) return
  loadPreset(selectedPresetObj.value)
}

function handleLoadLastUsed(): void {
  if (lastUsedLayout.value) {
    const layout = lastUsedLayout.value
    const enabledCount = layout.channels.filter((c) => c.enabled).length
    if (enabledCount > effectiveMaxChannels.value) {
      showNotice(
        'err',
        L(
          `上次布置需要 ${enabledCount} 个通道，超过当前上限 (${effectiveMaxChannels.value} 通道)。`,
          `Last layout needs ${enabledCount} ch, exceeding limit (${effectiveMaxChannels.value} ch).`,
        ),
      )
      return
    }
    draftSlots.value = fitChannelsToSlots(layout.channels, effectiveMaxChannels.value)
    selectedPresetId.value = layout.preset_id ?? ''
    if (layout.montage_system) {
      system.value = layout.montage_system
      saveMontagePrefs()
    }
    activeHwIndex.value = null
    markOfflineChanged()
    const displayName = layout.preset_name || L('上次自定义布置', 'Previous Custom Layout')
    showNotice(
      'info',
      L(
        `已加载「${displayName}」(${enabledCount} ch)，点击「应用布置到设备」生效`,
        `Loaded "${displayName}" (${enabledCount} ch). Click "Apply to Device" to activate.`,
      ),
    )
    return
  }
  if (!lastUsedPresetId.value) return
  const found = store.montages.find((m) => m.id === lastUsedPresetId.value)
  if (!found) {
    showNotice('warn', L('未找到上次使用的方案记录', 'Last used preset record not found'))
    return
  }
  selectedPresetId.value = found.id
  loadPreset(found)
}

async function handleSavePreset(): Promise<void> {
  if (!saveName.value.trim()) {
    showNotice('warn', L('请先输入方案名称', 'Please enter a preset name'))
    return
  }
  if (enabledSlots.value.length === 0) {
    showNotice('warn', L('至少需要启用 1 个电极通道', 'At least 1 channel must be enabled'))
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
    showNotice(
      'info',
      L(
        `方案「${saved.name}」已永久保存到本地 (${store.montagesDir})`,
        `Preset "${saved.name}" saved locally (${store.montagesDir})`,
      ),
    )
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
    showNotice('info', L('已删除自定义方案', 'Deleted custom preset'))
  } catch (err) {
    showNotice('err', (err as Error).message)
  }
}

function handleRestoreDefault(): void {
  if (store.isConnected && store.status.default_channel_layout.length > 0) {
    draftSlots.value = store.status.default_channel_layout.map((s) => ({ ...s }))
    selectedPresetId.value = ''
    showNotice(
      'info',
      L(
        '已恢复为设备出厂默认导联（需点击「应用布置到设备」生效）',
        'Restored factory default layout (click "Apply to Device" to activate)',
      ),
    )
  }
}

function handleClearAll(): void {
  draftSlots.value = buildBlankSlots(effectiveMaxChannels.value)
  selectedPresetId.value = ''
  activeHwIndex.value = 0
  markOfflineChanged()
  showNotice('info', L('已清空所有槽位，请从左侧头皮图点选电极', 'Cleared all slots; tap electrodes on the scalp map'))
}

async function handleApplyToDevice(): Promise<void> {
  if (enabledSlots.value.length === 0) {
    showNotice('warn', L('请至少保留 1 个启用通道后再应用', 'Keep at least 1 enabled channel before applying'))
    return
  }
  try {
    const matchedPresetId = slotsMatchPreset(draftSlots.value, selectedPresetObj.value)
      ? (selectedPresetObj.value?.id ?? null)
      : null
    await store.applyChannelLayout(draftSlots.value, matchedPresetId)
    selectedPresetId.value = matchedPresetId ?? ''
    saveOfflineDraft(draftSlots.value, matchedPresetId ?? '')
    showNotice(
      'info',
      L(
        `已成功应用并记住 ${enabledSlots.value.length} 通道导联（下次连接此设备将自动恢复）`,
        `Applied & saved ${enabledSlots.value.length}-ch layout (auto-restored next connect)`,
      ),
    )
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
      throw new Error(L('JSON 缺少 channels 字段', 'JSON missing channels field'))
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
    showNotice('err', L(`导入 JSON 失败: ${(err as Error).message}`, `JSON import failed: ${(err as Error).message}`))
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
          <span class="field-label" style="margin: 0">{{ L('标准导联体系', 'Montage System') }}</span>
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
            {{ L('参考线', 'Guides') }}
          </label>
          <label class="chk">
            <input v-model="showLobes" type="checkbox" @change="saveMontagePrefs" />
            {{ L('脑区底色', 'Lobes') }}
          </label>
        </div>

        <div class="quota-badge mono" :class="{ full: remainingSlots === 0 }">
          {{
            L(
              `已布置 ${enabledSlots.length} / ${effectiveMaxChannels} 通道（剩余 ${remainingSlots} 槽位）`,
              `Assigned ${enabledSlots.length} / ${effectiveMaxChannels} ch (${remainingSlots} free)`,
            )
          }}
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
          <span class="field-label" style="margin: 0">{{ L('电极布置方案（保存 / 下次加载）', 'Montage Presets (Save / Load)') }}</span>
          <div v-if="!store.isConnected" class="offline-cap">
            <span>{{ L('离线规划上限:', 'Offline cap:') }}</span>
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
            <option value="">{{ L('-- 选择已保存方案或学界模板 --', '-- Select saved or standard preset --') }}</option>
            <optgroup :label="L('我的保存方案', 'My Saved Presets')">
              <option
                v-for="p in store.montages.filter((m) => !m.builtin)"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }} ({{ p.channels.filter((c) => c.enabled).length }}ch)
                <template v-if="p.channels.filter((c) => c.enabled).length > effectiveMaxChannels">
                  {{ L('[超出当前设备上限]', '[Exceeds limit]') }}
                </template>
              </option>
            </optgroup>
            <optgroup :label="L('学界标准模板', 'Standard Templates')">
              <option
                v-for="p in store.montages.filter((m) => m.builtin)"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }} ({{ p.channels.filter((c) => c.enabled).length }}ch)
                <template v-if="p.channels.filter((c) => c.enabled).length > effectiveMaxChannels">
                  {{ L('[超出当前设备上限]', '[Exceeds limit]') }}
                </template>
              </option>
            </optgroup>
          </select>

          <button
            class="btn btn-primary btn-sm"
            :disabled="!selectedPresetObj"
            @click="handleLoadSelectedPreset"
          >
            {{ L('加载方案', 'Load') }}
          </button>
          <button
            v-if="lastUsedLayout || lastUsedPresetId"
            class="btn btn-sm"
            :title="
              L(
                `加载上次使用过的布置：${lastUsedLayout?.preset_name || '上次自定义布置'}`,
                `Load last used layout: ${lastUsedLayout?.preset_name || 'Previous Custom Layout'}`,
              )
            "
            @click="handleLoadLastUsed"
          >
            {{ L('加载上次', 'Last Used') }}
          </button>
          <button
            v-if="selectedPresetObj && !selectedPresetObj.builtin"
            class="btn btn-danger btn-sm"
            @click="handleDeletePreset"
          >
            {{ L('删除', 'Delete') }}
          </button>
        </div>

        <div class="save-row">
          <input
            v-model="saveName"
            type="text"
            class="input"
            :placeholder="L('输入方案名称（如：运动想象_8导_C3C4）', 'Preset name (e.g. MI_8ch_C3C4)')"
          />
          <button class="btn btn-success btn-sm" @click="handleSavePreset">
            {{ L('保存方案', 'Save') }}
          </button>
        </div>

        <div class="save-sub-row">
          <input
            v-model="saveDesc"
            type="text"
            class="input"
            :placeholder="L('实验说明/备注（可选）', 'Notes / description (optional)')"
          />
          <button class="btn btn-sm" @click="exportJson">{{ L('导出 JSON', 'Export JSON') }}</button>
          <button class="btn btn-sm" @click="triggerImport">{{ L('导入 JSON', 'Import JSON') }}</button>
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
            {{ L('物理通道槽位映射（点击行选中后，再点左侧头皮图可替换该通道）', 'Physical Channel Slots (select a row, then tap scalp map to replace)') }}
          </span>
          <div class="slot-tools">
            <button
              v-if="store.isConnected"
              class="btn btn-sm"
              @click="handleRestoreDefault"
            >
              {{ L('恢复默认', 'Default') }}
            </button>
            <button class="btn btn-sm" @click="handleClearAll">{{ L('清空', 'Clear') }}</button>
          </div>
        </div>

        <div class="slots-table-wrap">
          <table class="slots-table">
            <thead>
              <tr>
                <th style="width: 56px">{{ L('物理槽', 'Slot') }}</th>
                <th style="width: 48px">{{ L('启用', 'On') }}</th>
                <th>{{ L('电极标签 (支持自定义如 EMG/HEOG)', 'Electrode Label (e.g. Fp1 / EMG / HEOG)') }}</th>
                <th style="width: 72px">{{ L('位点', 'Type') }}</th>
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
                <td class="mono ch-num">#{{ slot.hw_index }}</td>
                <td @click.stop>
                  <input v-model="slot.enabled" type="checkbox" @change="markOfflineChanged" />
                </td>
                <td @click.stop>
                  <input
                    v-model="slot.label"
                    type="text"
                    class="input input-cell mono"
                    :disabled="!slot.enabled"
                    @input="markOfflineChanged"
                  />
                </td>
                <td class="mono site-tag">
                  <span v-if="!slot.enabled" class="tag-off">{{ L('空闲', 'Free') }}</span>
                  <span v-else-if="isScalpElectrode(slot.label)" class="tag-scalp">10-20</span>
                  <span v-else class="tag-aux">{{ L('辅助', 'Aux') }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="apply-footer">
          <span class="apply-tip">
            <template v-if="!store.isConnected">
              {{ L('当前未连接设备（可先离线编辑并保存方案，连接设备后一键加载应用）。', 'Not connected — you can plan & save presets offline and apply once connected.') }}
            </template>
            <template v-else-if="store.status.state !== 'IDLE'">
              {{ L('请先停止采集或阻抗检测，再将新导联应用到硬件与 BDF/LSL。', 'Stop acquisition or impedance check before applying a new layout.') }}
            </template>
            <template v-else>
              {{ L('应用后，实时波形、电极阻抗与 BDF/LSL 通道将同步更新。', 'Applying syncs live waveforms, impedance map, and BDF/LSL channels.') }}
            </template>
          </span>
          <button
            class="btn btn-primary"
            :disabled="!canApplyToDevice"
            @click="handleApplyToDevice"
          >
            {{ L('应用布置到设备', 'Apply to Device') }} ({{ enabledSlots.length }} ch)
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

@media (max-width: 960px) {
  .layout-view {
    grid-template-columns: 1fr;
    overflow-y: auto;
    padding: 10px;
  }

  .left-col {
    min-height: 360px;
  }

  .slots-table-wrap {
    max-height: 320px;
  }

  .preset-row,
  .save-row,
  .save-sub-row {
    flex-wrap: wrap;
  }

  .preset-row .select,
  .save-row .input,
  .save-sub-row .input {
    flex: 1 1 180px;
  }

  .apply-footer {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>
