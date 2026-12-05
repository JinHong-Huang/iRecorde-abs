<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { Decision, SessionConfig } from '../api/client'
import { useI18n } from '../i18n'

const { L } = useI18n()

interface PracticeItem {
  row: number
  col: number
  symbol: number
  ideal: Decision
  hintZh: string
  hintEn: string
  whyOkZh: string
  whyOkEn: string
  whyWrongZh: string
  whyWrongEn: string
  crossRowTrap?: boolean
}

const props = withDefaults(
  defineProps<{
    config: SessionConfig
    enableKeyboardPractice?: boolean
  }>(),
  {
    enableKeyboardPractice: true,
  },
)

const EXAMPLE_TARGETS: [number, number] = [0, 1]
const EXAMPLE_SPECIAL = 8

const PRACTICE_ITEMS: PracticeItem[] = [
  {
    row: 1,
    col: 1,
    symbol: 8,
    ideal: 'I',
    hintZh: '看红框：它是左侧前两个【目标】之一吗？（注意：它其实是特殊符号，不是目标）',
    hintEn: 'Look at the red frame: is it one of the two [Target] symbols? (Note: it is the Special symbol, not a Target!)',
    whyOkZh: '答对了！红框本身是特殊符号但不是目标 → 选 Ignore 跳过。',
    whyOkEn: 'Correct! Even though it is the Special symbol, it is not a Target → press Ignore.',
    whyWrongZh: '常见误区：特殊符号本身不是【目标】，红框选到它时一律按 Ignore。',
    whyWrongEn: 'Common trap: the Special symbol itself is not a [Target] — always press Ignore.',
  },
  {
    row: 1,
    col: 2,
    symbol: 0,
    ideal: 'Y',
    hintZh: '红框是【目标】！看同行紧邻左一格（橙色虚框），正好是【特殊】→ 选 Yes',
    hintEn: 'Red frame is a [Target]! Its immediate left neighbor (amber outline) is [Special] → press Yes.',
    whyOkZh: '答对了！红框是目标，且左邻紧挨着特殊符号 → 选 Yes。',
    whyOkEn: 'Correct! Red frame is a Target preceded immediately by the Special symbol → Yes.',
    whyWrongZh: '红框是目标符号，且紧挨着的左边 1 格正好是特殊符号，应选 Yes。',
    whyWrongEn: 'This is a Target symbol and the cell directly to its left is the Special symbol — choose Yes.',
  },
  {
    row: 1,
    col: 3,
    symbol: 8,
    ideal: 'I',
    hintZh: '先看红框：它属于左侧前两个【目标】吗？不是就直接跳过。',
    hintEn: 'Check the red frame first: is it one of the two [Target] symbols? If not, skip it.',
    whyOkZh: '答对了！不是目标一律按 Ignore 跳过。注意下一格要换行到第 2 行！',
    whyOkEn: 'Correct! Not a Target → press Ignore. Watch out: the next cell wraps to Row 2!',
    whyWrongZh: '当前红框是特殊符号而非目标符号，不是目标一律选 Ignore。',
    whyWrongEn: 'This cell is the Special symbol, not a Target. Any non-Target is always Ignore.',
  },
  {
    row: 2,
    col: 1,
    symbol: 1,
    ideal: 'N',
    hintZh: '换行到第 2 行第 1 格！红框是【目标】，但本行左边没有格子（绝不跨行看第 1 行末尾）→ 选 No',
    hintEn: 'Wrapped to Row 2 Col 1! Red frame is a [Target], with no left neighbor on this row (never wrap across rows) → press No.',
    whyOkZh: '太棒了！行首没有同行左邻，绝不跨行看上一行末尾 → 选 No。',
    whyOkEn: 'Great! The first cell of a row has no same-row left neighbor — never cross rows → No.',
    whyWrongZh: '注意不能跨行！虽然第 1 行末尾是特殊符号，但第 2 行第 1 格没有同行左邻，固定选 No。',
    whyWrongEn: 'Never cross rows! Row 1 ended with the Special symbol, but Row 2 Col 1 has no same-row left neighbor → No.',
    crossRowTrap: true,
  },
  {
    row: 2,
    col: 2,
    symbol: 2,
    ideal: 'I',
    hintZh: '看红框：它和左侧前两个【目标】完全一致吗？（注意方向）',
    hintEn: 'Check the red frame: does it match either of the two [Target] symbols exactly? (Check orientation)',
    whyOkZh: '答对了！它不在目标符号中，直接按 Ignore 跳过。',
    whyOkEn: 'Correct! It is not one of the Target symbols → press Ignore to skip.',
    whyWrongZh: '仔细看方向：当前符号不是左侧前两个目标符号之一，应选 Ignore。',
    whyWrongEn: 'Look closely at the orientation: it is not a Target symbol → choose Ignore.',
  },
  {
    row: 2,
    col: 3,
    symbol: 0,
    ideal: 'N',
    hintZh: '红框是【目标】！看紧邻左一格（橙色虚框），它是【特殊】符号吗？',
    hintEn: 'Red frame is a [Target]! Look at the immediate left neighbor (amber outline) — is it [Special]?',
    whyOkZh: '答对了！左邻是普通符号不是特殊符号 → 选 No。',
    whyOkEn: 'Correct! Its left neighbor is a regular symbol, not Special → No.',
    whyWrongZh: '当前是目标符号，但左边紧挨着的是普通符号而不是特殊符号，应选 No。',
    whyWrongEn: 'This is a Target symbol, but the cell directly to its left is not the Special symbol → No.',
  },
]

const practiceIndex = ref(0)
const showHint = ref(true)
const feedback = ref<{ kind: 'ok' | 'err'; zh: string; en: string } | null>(null)
const pressedDecision = ref<Decision | null>(null)
const highlightCrossRowError = ref(false)

const isKeyboard = computed(() => props.config.input_mode === 'KEYBOARD')
const practiceCompleted = computed(() => practiceIndex.value >= PRACTICE_ITEMS.length)
const currentPracticeItem = computed(() =>
  practiceCompleted.value ? null : PRACTICE_ITEMS[practiceIndex.value],
)
const activePracticeRow = computed(() =>
  currentPracticeItem.value ? currentPracticeItem.value.row : -1,
)

// When hints are ON and the active cell is a Target with a same-row left neighbor,
// highlight its immediate left cell so participants visually see what to compare.
const leftNeighborHintIndex = computed(() => {
  if (!showHint.value || !currentPracticeItem.value) return -1
  const item = currentPracticeItem.value
  const isTarget = EXAMPLE_TARGETS.includes(item.symbol)
  if (!isTarget || item.col <= 1) return -1
  return practiceIndex.value - 1
})

// Highlight matched target box in the left reference pane when hints are ON.
const matchedTargetPos = computed(() => {
  if (!showHint.value || !currentPracticeItem.value) return -1
  return EXAMPLE_TARGETS.indexOf(currentPracticeItem.value.symbol)
})

const practiceRows = computed(() => [
  PRACTICE_ITEMS.slice(0, 3),
  PRACTICE_ITEMS.slice(3, 6),
])

function blurTarget(evt?: MouseEvent): void {
  if (evt?.currentTarget instanceof HTMLButtonElement) {
    evt.currentTarget.blur()
  }
}

function toggleHint(evt?: MouseEvent): void {
  blurTarget(evt)
  showHint.value = !showHint.value
}

function symbolSrc(symbolId: number): string {
  if (props.config.symbol_type === 'cistercian') {
    return `/assets/figures/cistercian/cistercian-S${symbolId}.png`
  }
  return `/assets/figures/${props.config.symbol_type}-S${symbolId}.png`
}

function triggerPressEffect(d: Decision): void {
  pressedDecision.value = d
  window.setTimeout(() => {
    if (pressedDecision.value === d) pressedDecision.value = null
  }, 140)
}

function submitPractice(decision: Decision, evt?: MouseEvent): void {
  blurTarget(evt)
  if (practiceCompleted.value) return
  triggerPressEffect(decision)

  const current = PRACTICE_ITEMS[practiceIndex.value]
  if (decision === current.ideal) {
    highlightCrossRowError.value = false
    feedback.value = { kind: 'ok', zh: current.whyOkZh, en: current.whyOkEn }
    practiceIndex.value += 1
  } else {
    highlightCrossRowError.value = Boolean(current.crossRowTrap && decision === 'Y')
    feedback.value = { kind: 'err', zh: current.whyWrongZh, en: current.whyWrongEn }
  }
}

function resetPractice(evt?: MouseEvent): void {
  blurTarget(evt)
  practiceIndex.value = 0
  feedback.value = null
  highlightCrossRowError.value = false
}

function onKeyDown(evt: KeyboardEvent): void {
  if (!props.enableKeyboardPractice || evt.repeat || practiceCompleted.value) {
    return
  }
  const tag = (evt.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return

  const key = evt.key.toLowerCase()
  if (key === 'j') {
    evt.preventDefault()
    submitPractice('I')
  } else if (key === 'k') {
    evt.preventDefault()
    submitPractice('Y')
  } else if (key === 'l') {
    evt.preventDefault()
    submitPractice('N')
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="guide-root">
    <div class="split-layout">
      <aside class="sticky-rule-pane">
        <div class="pane-head-inline">
          <div>
            <div class="pane-title">{{ L('对照规则区', 'Reference Rules') }}</div>
            <div class="pane-sub">{{ L('目标=阳性 · 黄底=特殊', 'Target=Positive · Yellow=Special') }}</div>
          </div>
          <div class="pane-grid-wrap">
            <div class="pane-cols">
              <span>{{ L('目标', 'Target') }}</span>
              <span>{{ L('目标', 'Target') }}</span>
              <span class="special-col-lbl">{{ L('特殊', 'Special') }}</span>
            </div>
            <div class="pane-cells">
              <div class="ref-box" :class="{ 'ref-matched': matchedTargetPos === 0 }">
                <img :src="symbolSrc(EXAMPLE_TARGETS[0])" :alt="L('目标1', 'Target 1')" />
              </div>
              <div class="ref-box" :class="{ 'ref-matched': matchedTargetPos === 1 }">
                <img :src="symbolSrc(EXAMPLE_TARGETS[1])" :alt="L('目标2', 'Target 2')" />
              </div>
              <div class="ref-box special">
                <img :src="symbolSrc(EXAMPLE_SPECIAL)" :alt="L('特殊', 'Special')" />
              </div>
            </div>
          </div>
        </div>
        <p class="pane-tip">
          {{ L('正式矩阵中不会标黄底，请直接对照上方 3 个符号形状判断。', 'Real grid cells have no yellow tint — match directly by shape against these 3 symbols.') }}
        </p>
        <p v-if="config.difficulty === 'HARD'" class="pane-hard-tip">
          {{ L('困难模式：正式实验每一行都有独立的对照规则。', 'HARD mode: each row in the formal test has its own rule set.') }}
        </p>
      </aside>

      <div class="practice-main">
        <div class="practice-head">
          <div class="practice-title-wrap">
            <strong>{{ L('1:1 仿真试做（2 行 × 3 列）', '1:1 Interactive Practice (2 × 3 Grid)') }}</strong>
            <span class="progress-chip mono">
              {{ L('进度', 'Progress') }} {{ Math.min(practiceIndex, PRACTICE_ITEMS.length) }} / {{ PRACTICE_ITEMS.length }}
            </span>
          </div>
          <div class="practice-tools">
            <button class="btn btn-sm" type="button" @click="toggleHint($event)">
              {{ L('实时提示：', 'Hints: ') }}{{ showHint ? L('开', 'ON') : L('关', 'OFF') }}
            </button>
            <button class="btn btn-sm" type="button" @click="resetPractice($event)">
              {{ L('重置练习', 'Reset') }}
            </button>
          </div>
        </div>

        <div v-if="showHint && currentPracticeItem" class="live-hint">
          <span class="live-hint-tag">{{ L('提示', 'Hint') }}</span>
          <span>{{ L(currentPracticeItem.hintZh, currentPracticeItem.hintEn) }}</span>
        </div>

        <div class="sim-matrix">
          <div class="sim-col-head">
            <span></span>
            <span class="mono">1</span>
            <span class="mono">2</span>
            <span class="mono">3</span>
          </div>
          <div
            v-for="(rowItems, rIdx) in practiceRows"
            :key="rIdx"
            class="sim-row"
            :class="{ 'row-active': !practiceCompleted && activePracticeRow === rIdx + 1 }"
          >
            <span class="sim-rnum mono">{{ L(`第${rIdx + 1}行`, `R${rIdx + 1}`) }}</span>
            <div
              v-for="(item, cIdx) in rowItems"
              :key="cIdx"
              class="practice-cell"
              :class="{
                'is-active': !practiceCompleted && rIdx * 3 + cIdx === practiceIndex,
                'is-done': rIdx * 3 + cIdx < practiceIndex,
                'is-prev-hint': leftNeighborHintIndex === rIdx * 3 + cIdx,
                'cross-err': highlightCrossRowError && rIdx === 0 && cIdx === 2,
              }"
            >
              <img
                :src="symbolSrc(item.symbol)"
                :alt="L(`第${item.row}行第${item.col}格`, `Row ${item.row} Col ${item.col}`)"
              />
              <span v-if="rIdx * 3 + cIdx < practiceIndex" class="done-badge">✓</span>
              <span v-if="leftNeighborHintIndex === rIdx * 3 + cIdx" class="prev-badge">
                {{ L('看左邻', 'Left') }}
              </span>
              <span v-if="highlightCrossRowError && rIdx === 0 && cIdx === 2" class="cross-badge">
                {{ L('✕ 不可跨行', '✕ No Wrap') }}
              </span>
            </div>
          </div>
        </div>

        <div class="practice-actions">
          <button
            type="button"
            class="resp-btn btn-ignore"
            :class="{ pressed: pressedDecision === 'I' }"
            :disabled="practiceCompleted"
            @click="submitPractice('I', $event)"
          >
            <span class="resp-main">{{ L('忽略 Ignore', 'Ignore') }} <span v-if="isKeyboard" class="mono">(J)</span></span>
            <span class="resp-sub">{{ L('非目标跳过', 'Non-target') }}</span>
          </button>
          <button
            type="button"
            class="resp-btn btn-yes"
            :class="{ pressed: pressedDecision === 'Y' }"
            :disabled="practiceCompleted"
            @click="submitPractice('Y', $event)"
          >
            <span class="resp-main">{{ L('是 Yes', 'Yes') }} <span v-if="isKeyboard" class="mono">(K)</span></span>
            <span class="resp-sub">{{ L('目标 + 左邻特殊', 'Target + Left Special') }}</span>
          </button>
          <button
            type="button"
            class="resp-btn btn-no"
            :class="{ pressed: pressedDecision === 'N' }"
            :disabled="practiceCompleted"
            @click="submitPractice('N', $event)"
          >
            <span class="resp-main">{{ L('否 No', 'No') }} <span v-if="isKeyboard" class="mono">(L)</span></span>
            <span class="resp-sub">{{ L('目标 + 左邻非特殊 / 行首', 'Target + Other / Row Start') }}</span>
          </button>
        </div>

        <div v-if="practiceCompleted" class="practice-complete">
          <span>
            {{
              L(
                '6 题仿真试做全部答对！您已掌握规则，现在可以直接开始正式实验。',
                'All 6 practice trials correct! You are ready to begin the formal experiment.',
              )
            }}
          </span>
          <button class="btn btn-sm" type="button" @click="resetPractice($event)">
            {{ L('再练一次', 'Practice Again') }}
          </button>
        </div>
        <div
          v-else-if="feedback"
          class="practice-feedback"
          :class="feedback.kind === 'ok' ? 'fb-ok' : 'fb-err'"
        >
          {{ L(feedback.zh, feedback.en) }}
        </div>

        <p class="practice-note">
          {{
            L(
              '试做仅在本地运行，不保存数据、不发送硬件 Trigger，可随时跳过直接开始正式实验。',
              'Practice runs locally only — no data is saved and no hardware triggers are sent. You may skip at any time.',
            )
          }}
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.guide-root {
  display: flex;
  flex-direction: column;
}

.split-layout {
  display: grid;
  grid-template-columns: 205px 1fr;
  gap: 14px;
  align-items: start;
}

.sticky-rule-pane {
  background: var(--bg-subtle);
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pane-head-inline {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pane-title {
  text-align: center;
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}

.pane-sub {
  text-align: center;
  font-size: 11px;
  color: var(--text-muted);
}

.pane-grid-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pane-cols,
.pane-cells {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 5px;
  justify-items: center;
  font-size: 11px;
  color: #475569;
  font-weight: 600;
}

.special-col-lbl {
  color: #a16207;
}

.ref-box {
  width: 44px;
  height: 44px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
  transition: outline-color 0.14s, background 0.14s;
}

.ref-box.ref-matched {
  outline: 2.5px solid #2563eb;
  outline-offset: -2px;
  background: #eff6ff;
}

.ref-box.special {
  background: #fefce8;
  border-color: #eab308;
}

.ref-box img {
  width: 84%;
  height: 84%;
  object-fit: contain;
}

.pane-tip {
  margin: 2px 0 0;
  font-size: 11.5px;
  line-height: 1.45;
  color: #475569;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
}

.pane-hard-tip {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.45;
  color: #1e40af;
  background: #eff6ff;
  border: 1px solid #93c5fd;
  border-radius: 6px;
  padding: 6px 8px;
  font-weight: 600;
}

.practice-main {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.practice-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.practice-title-wrap {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 14px;
  color: #0f172a;
}

.progress-chip {
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 12px;
  font-weight: 700;
}

.practice-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.live-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1e3a8a;
  font-size: 13px;
  line-height: 1.45;
}

.live-hint-tag {
  padding: 1px 6px;
  border-radius: 4px;
  background: #2563eb;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  flex-shrink: 0;
}

.sim-matrix {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 16px 16px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  width: fit-content;
  max-width: 100%;
  overflow-x: auto;
}

.sim-col-head,
.sim-row {
  display: grid;
  grid-template-columns: 48px repeat(3, 64px);
  gap: 8px;
  align-items: center;
  justify-items: center;
}

.sim-col-head {
  font-size: 11px;
  color: #64748b;
}

.sim-row {
  padding: 5px 6px;
  border-radius: 6px;
}

.sim-row.row-active {
  outline: 2px solid #4da3ff;
  background: #eff6ff;
}

.sim-rnum {
  font-size: 12px;
  color: #475569;
  font-weight: 600;
}

.practice-cell {
  position: relative;
  width: 60px;
  height: 60px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 5px;
}

.practice-cell.is-active {
  outline: 3px solid #ff3b30;
  outline-offset: -2px;
  background: #fff5f5;
}

.practice-cell.is-done {
  border-color: #86efac;
  background: #f0fdf4;
}

.practice-cell.is-prev-hint {
  outline: 2.5px dashed #d97706;
  outline-offset: -2px;
  background: #fffbeb;
}

.practice-cell.cross-err {
  outline: 2.5px solid #dc2626;
  background: #fef2f2;
}

.practice-cell img {
  max-width: 82%;
  max-height: 82%;
  object-fit: contain;
}

.done-badge {
  position: absolute;
  top: 2px;
  right: 4px;
  font-size: 11px;
  font-weight: 800;
  color: #16a34a;
}

.prev-badge {
  position: absolute;
  bottom: -10px;
  left: 50%;
  transform: translateX(-50%);
  padding: 1px 5px;
  border-radius: 4px;
  background: #d97706;
  color: #ffffff;
  font-size: 10px;
  font-weight: 700;
  white-space: nowrap;
  z-index: 2;
}

.cross-badge {
  position: absolute;
  bottom: -10px;
  left: 50%;
  transform: translateX(-50%);
  padding: 1px 5px;
  border-radius: 4px;
  background: #dc2626;
  color: #ffffff;
  font-size: 10px;
  font-weight: 700;
  white-space: nowrap;
  z-index: 2;
}

.practice-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.resp-btn {
  flex: 1 1 140px;
  padding: 9px 14px;
  border-radius: 8px;
  border: 2px solid transparent;
  cursor: pointer;
  touch-action: manipulation;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  transition: transform 0.08s;
}

.resp-main {
  font-size: 14px;
  font-weight: 700;
}

.resp-sub {
  font-size: 11px;
  opacity: 0.92;
  text-align: center;
}

.resp-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.resp-btn.pressed {
  transform: scale(0.94);
  border-color: #111827;
}

.btn-ignore {
  background: #f2c94c;
  color: #111827;
}

.btn-yes {
  background: #d9363e;
  color: #ffffff;
}

.btn-no {
  background: #2468c9;
  color: #ffffff;
}

.practice-feedback {
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
}

.fb-ok {
  background: #f0fdf4;
  border: 1px solid #86efac;
  color: #166534;
}

.fb-err {
  background: #fef2f2;
  border: 1px solid #fca5a5;
  color: #991b1b;
}

.practice-complete {
  padding: 10px 12px;
  border-radius: 6px;
  background: #dcfce7;
  border: 1px solid #4ade80;
  color: #166534;
  font-size: 13px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.practice-note {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
}

@media (max-width: 820px) {
  .split-layout {
    grid-template-columns: 1fr;
  }

  .pane-head-inline {
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
  }

  .pane-title,
  .pane-sub {
    text-align: left;
  }

  .pane-cols,
  .pane-cells {
    gap: 6px;
  }

  .ref-box {
    width: 40px;
    height: 40px;
  }
}

@media (max-width: 640px) {
  .practice-main {
    padding: 12px;
  }

  .sim-matrix {
    width: 100%;
    align-items: center;
    padding: 10px 8px 14px;
  }

  .sim-col-head,
  .sim-row {
    grid-template-columns: 40px repeat(3, 58px);
    gap: 6px;
  }

  .practice-cell {
    width: 54px;
    height: 54px;
  }

  .practice-actions {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }

  .resp-btn {
    min-width: 0;
    min-height: 56px;
    padding: 8px 6px;
  }

  .resp-main {
    font-size: 13px;
  }

  .resp-sub {
    font-size: 10.5px;
  }
}
</style>
