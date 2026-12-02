<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ChannelSlot } from '../api/client'
import {
  LOBE_LABELS,
  findElectrodeCoord,
  getElectrodesBySystem,
  normalizeElectrodeName,
  type ElectrodeCoord,
  type MontageSystem,
} from '../data/montage1020'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()

const props = withDefaults(
  defineProps<{
    mode: 'layout' | 'impedance'
    system?: MontageSystem
    slots: ChannelSlot[]
    activeHwIndex?: number | null
    impedanceValues?: (number | null)[]
    showGuides?: boolean
    showLobes?: boolean
  }>(),
  {
    system: '10-10',
    activeHwIndex: null,
    impedanceValues: () => [],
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
const hovered = ref<{
  name: string
  coord: ElectrodeCoord
  slot: ChannelSlot | null
  impOhm: number | null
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
    level: 'good' | 'warn' | 'bad' | 'unknown'
    kohmText: string
  }[] = []
  enabledSlots.forEach((slot, enabledIdx) => {
    const coord = findElectrodeCoord(slot.label)
    if (!coord) return
    const ohm =
      enabledIdx < props.impedanceValues.length ? props.impedanceValues[enabledIdx] : null
    let level: 'good' | 'warn' | 'bad' | 'unknown' = 'unknown'
    let kohmText = '--'
    if (ohm !== null && Number.isFinite(ohm)) {
      const k = ohm / 1000
      kohmText = `${k.toFixed(1)}k`
      if (k < 10) level = 'good'
      else if (k < 50) level = 'warn'
      else level = 'bad'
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
    impNodeStroke: light ? '#ffffff' : '#e2e8f0',
    selFill: light ? 'rgba(2, 132, 199, 0.14)' : 'rgba(56, 189, 248, 0.16)',
    selStroke: light ? '#0284c7' : '#38bdf8',
  }
})

function impColor(level: 'good' | 'warn' | 'bad' | 'unknown'): string {
  switch (level) {
    case 'good':
      return '#16a34a'
    case 'warn':
      return '#d97706'
    case 'bad':
      return '#dc2626'
    default:
      return palette.value.impUnknown
  }
}
</script>

<template>
  <div class="scalp-wrap">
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
        <text x="0" y="-124">NASION (前)</text>
        <text x="0" y="134">INION (后)</text>
        <text x="-129" y="3">L (左)</text>
        <text x="129" y="3">R (右)</text>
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
              {{ (assignedMap.get(node.name)?.hw_index ?? 0) + 1 }}
            </text>
          </g>
        </g>
      </g>

      <!-- IMPEDANCE MODE NODES -->
      <g v-else>
        <g
          v-for="item in impedanceNodes"
          :key="`${item.slot.hw_index}-${item.coord.name}`"
          class="el-node"
          :transform="`translate(${item.coord.x}, ${item.coord.y})`"
          @click.stop="handleNodeClick(item.coord.name)"
          @mouseenter="
            hovered = {
              name: item.slot.label,
              coord: item.coord,
              slot: item.slot,
              impOhm: item.ohm,
            }
          "
          @mouseleave="hovered = null"
        >
          <circle
            :r="nodeRadius"
            :fill="impColor(item.level)"
            :stroke="palette.impNodeStroke"
            stroke-width="1.4"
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
            font-size="4.7"
            fill="#f1f5f9"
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
        <span>位点: <strong>{{ hovered.name }}</strong></span>
        <span>脑区: {{ LOBE_LABELS[hovered.coord.lobe] }}</span>
        <span>半球: {{ hovered.coord.hemi === 'L' ? '左脑' : hovered.coord.hemi === 'R' ? '右脑' : '中线' }}</span>
        <span v-if="hovered.slot">
          硬件通道: <strong>CH{{ hovered.slot.hw_index + 1 }}</strong>
        </span>
        <span v-if="mode === 'impedance'">
          阻抗: {{ hovered.impOhm !== null ? `${(hovered.impOhm / 1000).toFixed(1)} kΩ` : '未测量/断开' }}
        </span>
      </template>
      <template v-else>
        <span v-if="mode === 'layout'">
          提示：点击电极分配/取消槽位；按住空白处拖拽可框选批量分配。
        </span>
        <span v-else>
          标准 10-20 / 10-10 头皮俯视图（鼻尖朝上，左脑在左）。
        </span>
      </template>
    </div>
  </div>
</template>

<style scoped>
.scalp-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  min-height: 0;
  gap: 8px;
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
  gap: 12px;
}
</style>
