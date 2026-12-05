<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ChannelSlot, ImpedanceChannelStatus } from '../api/client'
import {
  LOBE_LABELS,
  LOBE_LABELS_EN,
  findElectrodeCoord,
  getElectrodesBySystem,
  normalizeElectrodeName,
  type ElectrodeCoord,
  type MontageSystem,
} from '../data/montage1020'
import { useI18n } from '../i18n'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()
const { L, isEn } = useI18n()

const props = withDefaults(
  defineProps<{
    mode: 'layout' | 'impedance'
    system?: MontageSystem
    slots: ChannelSlot[]
    activeHwIndex?: number | null
    impedanceValues?: (number | null)[]
    impedanceStatuses?: ImpedanceChannelStatus[]
    impedanceActive?: boolean
    impedanceStale?: boolean
    impedanceWaiting?: boolean
    impedanceFlashing?: boolean
    impedanceBadgeText?: string
    impedanceBadgeTone?: 'live' | 'waiting' | 'warn' | 'error' | 'idle'
    showGuides?: boolean
    showLobes?: boolean
  }>(),
  {
    system: '10-10',
    activeHwIndex: null,
    impedanceValues: () => [],
    impedanceStatuses: () => [],
    impedanceActive: false,
    impedanceStale: false,
    impedanceWaiting: false,
    impedanceFlashing: false,
    impedanceBadgeText: '',
    impedanceBadgeTone: 'idle',
    showGuides: true,
    showLobes: false,
  },
)

const emit = defineEmits<{
  (e: 'toggle-electrode', name: string): void
  (e: 'box-select', names: string[]): void
  (e: 'select-slot', hwIndex: number): void
}>()

const svgRef = ref<SVGSVGElement | null>(null)
type ScalpImpLevel = 'good' | 'ok' | 'warn' | 'bad' | 'open' | 'pending' | 'idle'

const hovered = ref<{
  name: string
  coord: ElectrodeCoord
  slot: ChannelSlot | null
  impOhm: number | null
  impLevel?: ScalpImpLevel
} | null>(null)

// Map normalized electrode name -> assigned ChannelSlot
const assignedMap = computed(() => {
  const map = new Map<string, ChannelSlot>()
  for (const slot of props.slots) {
    if (!slot.enabled) continue
    const norm = normalizeElectrodeName(slot.label)
    if (!map.has(norm)) {
      map.set(norm, slot)
    }
  }
  return map
})

// Layout nodes: union of chosen system grid + any assigned 10-10/10-5 electrodes outside that system
const layoutNodes = computed(() => {
  const base = getElectrodesBySystem(props.system)
  const seen = new Set(base.map((b) => b.name))
  const extra: ElectrodeCoord[] = []
  for (const slot of props.slots) {
    if (!slot.enabled) continue
    const coord = findElectrodeCoord(slot.label)
    if (coord && !seen.has(coord.name)) {
      seen.add(coord.name)
      extra.push(coord)
    }
  }
  return [...base, ...extra]
})

// Impedance nodes: only enabled slots that map to scalp coordinates
const impedanceNodes = computed(() => {
  const enabledSlots = props.slots.filter((s) => s.enabled)
  const list: {
    slot: ChannelSlot
    coord: ElectrodeCoord
    ohm: number | null
    level: ScalpImpLevel
    kohmText: string
  }[] = []
  enabledSlots.forEach((slot, enabledIdx) => {
    const coord = findElectrodeCoord(slot.label)
    if (!coord) return
    const ohm =
      enabledIdx < props.impedanceValues.length ? props.impedanceValues[enabledIdx] : null
    const rawStatus =
      enabledIdx < props.impedanceStatuses.length ? props.impedanceStatuses[enabledIdx] : undefined
    let level: ScalpImpLevel = 'idle'
    let kohmText = '--'
    if (ohm !== null && Number.isFinite(ohm)) {
      const k = ohm / 1000
      kohmText = k >= 1000 ? `${(k / 1000).toFixed(1)}M` : `${k.toFixed(1)}k`
      if (k < 10) level = 'good'
      else if (k < 30) level = 'ok'
      else if (k < 50) level = 'warn'
      else level = 'bad'
    } else if (rawStatus === 'pending' || props.impedanceWaiting) {
      level = 'pending'
      kohmText = '...'
    } else if (rawStatus === 'open') {
      level = 'open'
      kohmText = L('开路', 'OPEN')
    } else {
      level = 'idle'
      kohmText = '--'
    }
    list.push({ slot, coord, ohm, level, kohmText })
  })
  return list
})

const nodeRadius = computed(() => {
  if (props.mode === 'impedance') return 11.5
  if (props.system === '10-5') return 7.6
  if (props.system === '10-10') return 9.6
  return 11.5
})

// Rubber-band box selection state in layout mode
const dragStart = ref<{ x: number; y: number } | null>(null)
const dragCurr = ref<{ x: number; y: number } | null>(null)
const suppressClick = ref(false)

function clientToSvg(clientX: number, clientY: number): { x: number; y: number } | null {
  const svg = svgRef.value
  if (!svg) return null
  const ctm = svg.getScreenCTM()
  if (!ctm) return null
  const pt = svg.createSVGPoint()
  pt.x = clientX
  pt.y = clientY
  const transformed = pt.matrixTransform(ctm.inverse())
  return { x: transformed.x, y: transformed.y }
}

const selectionRect = computed(() => {
  if (!dragStart.value || !dragCurr.value) return null
  const x = Math.min(dragStart.value.x, dragCurr.value.x)
  const y = Math.min(dragStart.value.y, dragCurr.value.y)
  const w = Math.abs(dragCurr.value.x - dragStart.value.x)
  const h = Math.abs(dragCurr.value.y - dragStart.value.y)
  if (w < 4 && h < 4) return null
  return { x, y, w, h }
})

function onSvgPointerDown(evt: PointerEvent): void {
  if (props.mode !== 'layout' || evt.button !== 0) return
  if ((evt.target as HTMLElement)?.closest('.el-node')) return
  const pt = clientToSvg(evt.clientX, evt.clientY)
  if (!pt) return
  dragStart.value = pt
  dragCurr.value = pt
  suppressClick.value = false
}

function onSvgPointerMove(evt: PointerEvent): void {
  if (!dragStart.value) return
  const pt = clientToSvg(evt.clientX, evt.clientY)
  if (!pt) return
  dragCurr.value = pt
}

function onSvgPointerUp(): void {
  if (!dragStart.value || !dragCurr.value) {
    dragStart.value = null
    dragCurr.value = null
    return
  }
  const rect = selectionRect.value
  if (rect && rect.w >= 8 && rect.h >= 8) {
    suppressClick.value = true
    const hits = layoutNodes.value
      .filter(
        (n) =>
          n.x >= rect.x &&
          n.x <= rect.x + rect.w &&
          n.y >= rect.y &&
          n.y <= rect.y + rect.h,
      )
      .map((n) => n.name)
    if (hits.length > 0) {
      emit('box-select', hits)
    }
    window.setTimeout(() => {
      suppressClick.value = false
    }, 50)
  }
  dragStart.value = null
  dragCurr.value = null
}

function handleNodeClick(name: string): void {
  if (suppressClick.value) return
  if (props.mode === 'layout') {
    emit('toggle-electrode', name)
  } else {
    const slot = assignedMap.value.get(name)
    if (slot) emit('select-slot', slot.hw_index)
  }
}

const palette = computed(() => {
  const light = store.theme === 'light'
  return {
    headFill: light ? 'rgba(241, 245, 249, 0.85)' : 'rgba(15, 23, 42, 0.55)',
    noseEarFill: light ? '#f8fafc' : 'rgba(15, 23, 42, 0.8)',
    headStroke: light ? '#64748b' : '#94a3b8',
    earStroke: light ? '#64748b' : '#64748b',
    guideStroke: light ? 'rgba(100, 116, 139, 0.25)' : 'rgba(148, 163, 184, 0.22)',
    orientText: light ? '#475569' : '#64748b',
    lobeOpacity: light ? 0.16 : 0.22,
    nodeUnassignedFill: light ? '#ffffff' : 'rgba(15, 23, 42, 0.92)',
    nodeUnassignedStroke: light ? '#94a3b8' : '#475569',
    nodeUnassignedText: light ? '#334155' : '#cbd5e1',
    nodeAssignedFill: '#0284c7',
    nodeAssignedStroke: light ? '#0369a1' : '#7dd3fc',
    nodeAssignedText: '#ffffff',
    nodeActiveStroke: '#f59e0b',
    impUnknown: light ? '#64748b' : '#475569',
    impOpenFill: light ? '#334155' : '#1e293b',
    impOpenStroke: '#ef4444',
    impOpenSub: '#fca5a5',
    impPendingFill: light ? '#0284c7' : '#0c4a6e',
    impPendingStroke: '#38bdf8',
    impNodeStroke: light ? '#ffffff' : '#e2e8f0',
    selFill: light ? 'rgba(2, 132, 199, 0.14)' : 'rgba(56, 189, 248, 0.16)',
    selStroke: light ? '#0284c7' : '#38bdf8',
  }
})

function impColor(level: ScalpImpLevel): string {
  switch (level) {
    case 'good':
      return '#16a34a'
    case 'ok':
      return '#65a30d'
    case 'warn':
      return '#d97706'
    case 'bad':
      return '#dc2626'
    case 'open':
      return palette.value.impOpenFill
    case 'pending':
      return palette.value.impPendingFill
    default:
      return palette.value.impUnknown
  }
}

function impStroke(level: ScalpImpLevel): string {
  if (level === 'open') return palette.value.impOpenStroke
  if (level === 'pending') return palette.value.impPendingStroke
  return palette.value.impNodeStroke
}

function impHoverDescription(ohm: number | null, level?: ScalpImpLevel): string {
  if (ohm !== null && Number.isFinite(ohm)) {
    const k = ohm / 1000
    const formatted = k >= 1000 ? `${(k / 1000).toFixed(2)} MΩ` : `${k.toFixed(1)} kΩ`
    const grade =
      level === 'good'
        ? L('良好 (<10 kΩ)', 'Good (<10 kΩ)')
        : level === 'ok'
          ? L('达标 (10–30 kΩ)', 'Pass (10–30 kΩ)')
          : level === 'warn'
            ? L('一般 (30–50 kΩ)', 'Fair (30–50 kΩ)')
            : L('偏高 (≥50 kΩ)', 'High (≥50 kΩ)')
    return L(`${formatted}（已检测 · ${grade}）`, `${formatted} (Detected · ${grade})`)
  }
  if (level === 'open') return L('未检测到接触（电极开路/脱落）', 'No contact detected (Open / Lead-off)')
  if (level === 'pending') return L('等待设备返回首帧阻抗数据…', 'Waiting for first impedance frame…')
  return L('未开始检测', 'Not started')
}
</script>

<template>
  <div class="scalp-wrap">
    <div v-if="mode === 'impedance' && impedanceBadgeText" class="scalp-badge" :class="impedanceBadgeTone">
      <span class="scalp-badge-dot" :class="{ flashing: impedanceFlashing }" />
      <span>{{ impedanceBadgeText }}</span>
    </div>
    <svg
      ref="svgRef"
      viewBox="-145 -150 290 295"
      class="scalp-svg"
      @pointerdown="onSvgPointerDown"
      @pointermove="onSvgPointerMove"
      @pointerup="onSvgPointerUp"
      @pointerleave="onSvgPointerUp"
    >
      <defs>
        <clipPath id="head-clip">
          <circle cx="0" cy="0" r="100" />
        </clipPath>
      </defs>

      <!-- Optional Brain Lobe Translucent Regions -->
      <g v-if="showLobes" clip-path="url(#head-clip)" :opacity="palette.lobeOpacity">
        <!-- Frontal -->
        <path d="M -100 -100 L 100 -100 L 100 -34 L -100 -34 Z" fill="#38bdf8" />
        <!-- Central -->
        <path d="M -68 -34 L 68 -34 L 68 24 L -68 24 Z" fill="#a78bfa" />
        <!-- Temporal Left & Right -->
        <path d="M -100 -34 L -68 -34 L -68 48 L -100 48 Z" fill="#f59e0b" />
        <path d="M 68 -34 L 100 -34 L 100 48 L 68 48 Z" fill="#f59e0b" />
        <!-- Parietal -->
        <path d="M -68 24 L 68 24 L 68 68 L -68 68 Z" fill="#34d399" />
        <!-- Occipital -->
        <path d="M -100 68 L 100 68 L 100 100 L -100 100 Z" fill="#f472b6" />
      </g>

      <!-- Head Base Fill -->
      <circle cx="0" cy="0" r="100" :fill="palette.headFill" />

      <!-- Optional 10-20 Reference Guides -->
      <g v-if="showGuides" :stroke="palette.guideStroke" stroke-width="0.9" fill="none">
        <circle cx="0" cy="0" r="50" stroke-dasharray="3 3" />
        <circle cx="0" cy="0" r="25" stroke-dasharray="2 3" />
        <line x1="0" y1="-100" x2="0" y2="100" />
        <line x1="-100" y1="0" x2="100" y2="0" />
      </g>

      <!-- Nasion (Nose Up) -->
      <path
        d="M -14 -99 L 0 -118 L 14 -99"
        :fill="palette.noseEarFill"
        :stroke="palette.earStroke"
        stroke-width="2"
        stroke-linejoin="round"
      />

      <!-- Left & Right Ears -->
      <path
        d="M -100 -18 C -112 -18, -114 18, -100 18"
        :fill="palette.noseEarFill"
        :stroke="palette.earStroke"
        stroke-width="2"
      />
      <path
        d="M 100 -18 C 112 -18, 114 18, 100 18"
        :fill="palette.noseEarFill"
        :stroke="palette.earStroke"
        stroke-width="2"
      />

      <!-- Head Outer Circle -->
      <circle cx="0" cy="0" r="100" fill="none" :stroke="palette.headStroke" stroke-width="2" />

      <!-- Anatomical Orientation Labels -->
      <g :fill="palette.orientText" font-size="8" font-family="ui-monospace, monospace" text-anchor="middle">
        <text x="0" y="-124">{{ L('NASION (前)', 'NASION (Front)') }}</text>
        <text x="0" y="134">{{ L('INION (后)', 'INION (Back)') }}</text>
        <text x="-129" y="3">{{ L('L (左)', 'L (Left)') }}</text>
        <text x="129" y="3">{{ L('R (右)', 'R (Right)') }}</text>
      </g>

      <!-- LAYOUT MODE NODES -->
      <g v-if="mode === 'layout'">
        <g
          v-for="node in layoutNodes"
          :key="node.name"
          class="el-node"
          :transform="`translate(${node.x}, ${node.y})`"
          @click.stop="handleNodeClick(node.name)"
          @mouseenter="
            hovered = {
              name: node.name,
              coord: node,
              slot: assignedMap.get(node.name) ?? null,
              impOhm: null,
            }
          "
          @mouseleave="hovered = null"
        >
          <circle
            :r="nodeRadius"
            :fill="
              assignedMap.has(node.name)
                ? palette.nodeAssignedFill
                : palette.nodeUnassignedFill
            "
            :stroke="
              activeHwIndex !== null && assignedMap.get(node.name)?.hw_index === activeHwIndex
                ? palette.nodeActiveStroke
                : assignedMap.has(node.name)
                  ? palette.nodeAssignedStroke
                  : palette.nodeUnassignedStroke
            "
            :stroke-width="
              activeHwIndex !== null && assignedMap.get(node.name)?.hw_index === activeHwIndex
                ? 2.4
                : assignedMap.has(node.name)
                  ? 1.7
                  : 1.1
            "
          />
          <text
            text-anchor="middle"
            dominant-baseline="central"
            :font-size="system === '10-5' ? 4.8 : system === '10-10' ? 5.8 : 6.8"
            :font-weight="assignedMap.has(node.name) ? '700' : '500'"
            :fill="assignedMap.has(node.name) ? palette.nodeAssignedText : palette.nodeUnassignedText"
            style="pointer-events: none; user-select: none"
          >
            {{ node.name }}
          </text>
          <!-- Physical channel index badge (#1, #2, ...) -->
          <g
            v-if="assignedMap.has(node.name)"
            :transform="`translate(${nodeRadius * 0.72}, ${-nodeRadius * 0.72})`"
            style="pointer-events: none"
          >
            <circle r="4.8" fill="#f59e0b" stroke="#0f172a" stroke-width="0.9" />
            <text
              text-anchor="middle"
              dominant-baseline="central"
              font-size="4.6"
              font-weight="700"
              fill="#0f172a"
            >
              {{ assignedMap.get(node.name)?.hw_index ?? 0 }}
            </text>
          </g>
        </g>
      </g>

      <!-- IMPEDANCE MODE NODES -->
      <g v-else :class="{ 'imp-dimmed': impedanceStale || (!impedanceActive && impedanceBadgeTone === 'idle' && impedanceBadgeText !== '') }">
        <g
          v-for="item in impedanceNodes"
          :key="`${item.slot.hw_index}-${item.coord.name}`"
          class="el-node"
          :class="{
            'node-pending': item.level === 'pending',
            'node-flash': impedanceFlashing && (item.level === 'good' || item.level === 'ok' || item.level === 'warn' || item.level === 'bad'),
          }"
          :transform="`translate(${item.coord.x}, ${item.coord.y})`"
          @click.stop="handleNodeClick(item.coord.name)"
          @mouseenter="
            hovered = {
              name: item.slot.label,
              coord: item.coord,
              slot: item.slot,
              impOhm: item.ohm,
              impLevel: item.level,
            }
          "
          @mouseleave="hovered = null"
        >
          <circle
            v-if="impedanceFlashing && (item.level === 'good' || item.level === 'ok' || item.level === 'warn' || item.level === 'bad')"
            :r="nodeRadius + 3.2"
            fill="none"
            :stroke="impColor(item.level)"
            stroke-width="1.4"
            opacity="0.7"
          />
          <circle
            :r="nodeRadius"
            :fill="impColor(item.level)"
            :stroke="impStroke(item.level)"
            :stroke-width="item.level === 'open' || item.level === 'pending' ? 1.7 : 1.4"
            :stroke-dasharray="item.level === 'open' || item.level === 'pending' ? '2.8 1.8' : undefined"
          />
          <text
            y="-2"
            text-anchor="middle"
            dominant-baseline="central"
            font-size="6.0"
            font-weight="700"
            fill="#ffffff"
            style="pointer-events: none"
          >
            {{ item.slot.label }}
          </text>
          <text
            y="5.2"
            text-anchor="middle"
            dominant-baseline="central"
            font-size="4.6"
            :fill="item.level === 'open' ? palette.impOpenSub : '#f1f5f9'"
            :font-weight="item.level === 'open' ? '700' : '500'"
            style="pointer-events: none"
          >
            {{ item.kohmText }}
          </text>
        </g>
      </g>

      <!-- Rubber-band selection rectangle -->
      <rect
        v-if="selectionRect"
        :x="selectionRect.x"
        :y="selectionRect.y"
        :width="selectionRect.w"
        :height="selectionRect.h"
        :fill="palette.selFill"
        :stroke="palette.selStroke"
        stroke-width="1.2"
        stroke-dasharray="3 2"
      />
    </svg>

    <div class="hover-bar mono">
      <template v-if="hovered">
        <span>{{ L('位点', 'Site') }}: <strong>{{ hovered.name }}</strong></span>
        <span>{{ L('脑区', 'Lobe') }}: {{ isEn ? LOBE_LABELS_EN[hovered.coord.lobe] : LOBE_LABELS[hovered.coord.lobe] }}</span>
        <span>{{ L('半球', 'Hemi') }}: {{ hovered.coord.hemi === 'L' ? L('左脑', 'Left') : hovered.coord.hemi === 'R' ? L('右脑', 'Right') : L('中线', 'Midline') }}</span>
        <span v-if="hovered.slot">
          {{ L('硬件通道', 'HW Ch') }}: <strong>CH{{ hovered.slot.hw_index }}</strong>
        </span>
        <span v-if="mode === 'impedance'">
          {{ L('阻抗', 'Impedance') }}: {{ impHoverDescription(hovered.impOhm, hovered.impLevel) }}
        </span>
      </template>
      <template v-else>
        <span v-if="mode === 'layout'">
          {{ L('提示：点击电极分配/取消槽位；按住空白处拖拽可框选批量分配。', 'Tip: Tap electrodes to assign/remove; drag on empty space to box-select.') }}
        </span>
        <span v-else>
          {{ L('标准 10-20 / 10-10 头皮俯视图（鼻尖朝上，左脑在左）。', 'Standard 10-20 / 10-10 top-down scalp map (nose up, left on left).') }}
        </span>
      </template>
    </div>
  </div>
</template>

<style scoped>
.scalp-wrap {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  min-height: 0;
  gap: 8px;
}

.scalp-badge {
  position: absolute;
  top: 4px;
  left: 4px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  border: 1px solid var(--border);
  background: var(--bg-elevated);
  color: var(--text-secondary);
}

.scalp-badge.live {
  border-color: rgba(34, 197, 94, 0.45);
  background: rgba(34, 197, 94, 0.14);
  color: var(--ok-text);
}

.scalp-badge.waiting {
  border-color: rgba(56, 189, 248, 0.45);
  background: var(--notice-info-bg);
  color: var(--notice-info-text);
}

.scalp-badge.warn {
  border-color: rgba(245, 158, 11, 0.45);
  background: var(--notice-warn-bg);
  color: var(--notice-warn-text);
}

.scalp-badge.error {
  border-color: rgba(239, 68, 68, 0.55);
  background: var(--notice-err-bg);
  color: var(--notice-err-text);
}

.scalp-badge-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  transition: transform 0.25s ease, box-shadow 0.25s ease;
}

.scalp-badge-dot.flashing {
  transform: scale(1.35);
  box-shadow: 0 0 0 4px rgba(34, 197, 94, 0.35);
}

.imp-dimmed {
  opacity: 0.72;
  transition: opacity 0.2s ease;
}

.node-pending {
  animation: imp-wait-pulse 1.3s ease-in-out infinite;
}

@keyframes imp-wait-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

.scalp-svg {
  width: 100%;
  height: 100%;
  max-height: 540px;
  user-select: none;
  touch-action: none;
}

.el-node {
  cursor: pointer;
}

.el-node:hover circle:first-child {
  filter: brightness(1.2);
}

.hover-bar {
  width: 100%;
  min-height: 28px;
  padding: 5px 10px;
  border-radius: 6px;
  background: var(--bg-input);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 11px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

@media (max-width: 768px) {
  .scalp-svg {
    max-height: 380px;
  }

  .scalp-badge {
    font-size: 10px;
    padding: 3px 8px;
  }
}
</style>
