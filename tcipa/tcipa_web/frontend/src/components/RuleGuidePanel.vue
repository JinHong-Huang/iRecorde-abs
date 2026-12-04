<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { Decision, SessionConfig } from '../api/client'

interface PracticeItem {
  row: number
  col: number
  symbol: number
  ideal: Decision
  hint: string
  whyOk: string
  whyWrong: string
  crossRowTrap?: boolean
}

const props = withDefaults(
  defineProps<{
    config: SessionConfig
    ruleImageUrl: string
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
    hint: '第 1 步：看红框——它属于左边前两个【目标】吗？（注意它其实是特殊符号）',
    whyOk: '答对了！红框本身是特殊符号但不是目标，仍选 Ignore。',
    whyWrong: '容易踩坑：虽然它是特殊符号，但它不在左边前两个【目标】中，所以选 Ignore。',
  },
  {
    row: 1,
    col: 2,
    symbol: 0,
    ideal: 'Y',
    hint: '红框是【目标】！第 2 步：看同一行紧挨着的左边 1 格，是不是【特殊】？',
    whyOk: '答对了！红框是目标，且左邻紧挨着特殊符号 → 选 Yes。',
    whyWrong: '当前是目标符号，且紧挨着的左边 1 格正好是特殊符号，应选 Yes。',
  },
  {
    row: 1,
    col: 3,
    symbol: 8,
    ideal: 'I',
    hint: '先看红框：它是左边前两个【目标】之一吗？',
    whyOk: '答对了！不是目标直接跳过（选 Ignore）。注意下一格要换行了！',
    whyWrong: '当前红框是特殊符号而非目标符号，不是目标一律选 Ignore。',
  },
  {
    row: 2,
    col: 1,
    symbol: 1,
    ideal: 'N',
    hint: '已换行到第 2 行第 1 格！红框是【目标】，但本行左边还有格子吗？',
    whyOk: '太棒了！换行后第 1 格没有左邻，绝不跨行看第 1 行末尾 → 选 No。',
    whyWrong: '注意不能跨行！虽然第 1 行最后一格是特殊符号，但第 2 行第 1 格没有同行左邻，固定选 No。',
    crossRowTrap: true,
  },
  {
    row: 2,
    col: 2,
    symbol: 2,
    ideal: 'I',
    hint: '先看红框：它和左边前两个【目标】完全一致吗？（注意方向）',
    whyOk: '答对了！它不在目标符号中，直接按 Ignore 跳过。',
    whyWrong: '仔细看方向：当前符号不是左侧前两个目标符号之一，应选 Ignore。',
  },
  {
    row: 2,
    col: 3,
    symbol: 0,
    ideal: 'N',
    hint: '红框是【目标】！再看紧挨着的左一格，是不是【特殊】？',
    whyOk: '答对了！左邻是普通符号不是特殊符号 → 选 No。',
    whyWrong: '当前是目标符号，但左边紧挨着的是普通符号而不是特殊符号，应选 No。',
  },
]

const activeStep = ref<1 | 2 | 3>(1)
const practiceIndex = ref(0)
const showHint = ref(true)
const feedback = ref<{ kind: 'ok' | 'err'; text: string } | null>(null)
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

const practiceRows = computed(() => [
  PRACTICE_ITEMS.slice(0, 3),
  PRACTICE_ITEMS.slice(3, 6),
])

function blurTarget(evt?: MouseEvent): void {
  if (evt?.currentTarget instanceof HTMLButtonElement) {
    evt.currentTarget.blur()
  }
}

function goStep(step: 1 | 2 | 3, evt?: MouseEvent): void {
  blurTarget(evt)
  activeStep.value = step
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
    feedback.value = { kind: 'ok', text: current.whyOk }
    practiceIndex.value += 1
  } else {
    highlightCrossRowError.value = Boolean(current.crossRowTrap && decision === 'Y')
    feedback.value = { kind: 'err', text: current.whyWrong }
  }
}

function resetPractice(evt?: MouseEvent): void {
  blurTarget(evt)
  practiceIndex.value = 0
  feedback.value = null
  highlightCrossRowError.value = false
}

function onKeyDown(evt: KeyboardEvent): void {
  if (!props.enableKeyboardPractice || activeStep.value !== 3 || evt.repeat || practiceCompleted.value) {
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
    <!-- 顶部 3 步进度导航 -->
    <nav class="step-tabs" aria-label="答题指引步骤">
      <button
        type="button"
        class="step-tab"
        :class="{ active: activeStep === 1, visited: activeStep > 1 }"
        @click="goStep(1, $event)"
      >
        <span class="step-num">1</span>
        <span class="step-label">3 秒看懂规则</span>
      </button>
      <span class="step-sep" aria-hidden="true">→</span>
      <button
        type="button"
        class="step-tab"
        :class="{ active: activeStep === 2, visited: activeStep > 2 }"
        @click="goStep(2, $event)"
      >
        <span class="step-num">2</span>
        <span class="step-label">易错例图排雷</span>
      </button>
      <span class="step-sep" aria-hidden="true">→</span>
      <button
        type="button"
        class="step-tab"
        :class="{ active: activeStep === 3, done: practiceCompleted }"
        @click="goStep(3, $event)"
      >
        <span class="step-num">{{ practiceCompleted ? '✓' : '3' }}</span>
        <span class="step-label">1:1 仿真试做</span>
      </button>
    </nav>

    <!-- 第 1 步：人话概念 + 3 行真实图元公式 + 界面目光示意图 -->
    <section v-if="activeStep === 1" class="step-panel">
      <div class="concept-bar">
        <div class="concept-item">
          <span class="concept-badge target-badge">目标符号（阳性）</span>
          <div class="concept-icons">
            <span class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标1" /></span>
            <span class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标2" /></span>
          </div>
          <span class="concept-desc">左侧前 2 格，是你每次要重点识别的<strong>目标</strong></span>
        </div>
        <div class="concept-item">
          <span class="concept-badge special-badge">特殊符号</span>
          <div class="concept-icons">
            <span class="ref-box special"><img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊" /></span>
          </div>
          <span class="concept-desc">左侧第 3 格（淡黄底），只看它是否紧挨在<strong>目标左边</strong></span>
        </div>
      </div>

      <div class="formula-list">
        <div class="formula-card f-ignore">
          <div class="formula-left">
            <span class="f-index">情况 1</span>
            <div class="f-visual">
              <span class="f-chip chip-red">红框 ≠</span>
              <span class="mini-sym"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标1" /></span>
              <span class="f-or">/</span>
              <span class="mini-sym"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标2" /></span>
            </div>
          </div>
          <div class="formula-mid">
            <strong>红框里不是目标符号</strong> → 直接跳过，不管它前面是什么
            <span class="f-note">（不是目标就按 Ignore，不要按 No）</span>
          </div>
          <div class="formula-right">
            <span class="ans-pill badge-ignore">
              Ignore<span v-if="isKeyboard" class="key-inline">J</span>
            </span>
          </div>
        </div>

        <div class="formula-card f-yes">
          <div class="formula-left">
            <span class="f-index">情况 2</span>
            <div class="f-visual">
              <span class="mini-sym prev-outline"><img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊" /></span>
              <span class="f-plus">+</span>
              <span class="mini-sym red-outline"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标" /></span>
            </div>
          </div>
          <div class="formula-mid">
            <strong>红框是目标，且左邻紧挨着特殊符号</strong> → 命中！
          </div>
          <div class="formula-right">
            <span class="ans-pill badge-yes">
              Yes<span v-if="isKeyboard" class="key-inline">K</span>
            </span>
          </div>
        </div>

        <div class="formula-card f-no">
          <div class="formula-left">
            <span class="f-index">情况 3</span>
            <div class="f-visual">
              <span class="f-chip chip-muted">非特殊 / 行首</span>
              <span class="f-plus">+</span>
              <span class="mini-sym red-outline"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标" /></span>
            </div>
          </div>
          <div class="formula-mid">
            <strong>红框是目标，但左边不是特殊符号</strong>（或在每行第 1 格）
          </div>
          <div class="formula-right">
            <span class="ans-pill badge-no">
              No<span v-if="isKeyboard" class="key-inline">L</span>
            </span>
          </div>
        </div>
      </div>

      <!-- 界面布局与目光顺序示意图 -->
      <div class="mockup-box">
        <div class="mockup-title">正式界面怎么看？（目光 3 步顺序）</div>
        <div class="mockup-grid">
          <div class="mockup-rule">
            <div class="callout-pill">① 先记左边 3 个符号</div>
            <div class="mini-pane-head">对照规则区</div>
            <div class="mini-rule-cols">
              <span>目标</span><span>目标</span><span>特殊</span>
            </div>
            <div class="mini-rule-cells">
              <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标1" /></div>
              <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标2" /></div>
              <div class="ref-box special"><img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊" /></div>
            </div>
          </div>
          <div class="mockup-matrix">
            <div class="callout-row">
              <span class="callout-pill">② 每次只判断红框这 1 格（答完自动右移）</span>
              <span class="callout-pill pill-amber">③ 是目标时，扫一眼紧邻左一格</span>
            </div>
            <div class="mockup-strip">
              <div class="m-cell"><img :src="symbolSrc(2)" alt="格1" /></div>
              <div class="m-cell prev-outline">
                <img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="左邻" />
                <span class="m-tag tag-prev">左邻</span>
              </div>
              <span class="strip-arrow">→</span>
              <div class="m-cell red-outline">
                <img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="红框" />
                <span class="m-tag tag-active">红框</span>
              </div>
              <div class="m-cell"><img :src="symbolSrc(2)" alt="格4" /></div>
            </div>
            <div class="mockup-key-bar mono">
              <template v-if="isKeyboard">
                键盘作答：<code>J</code> Ignore（非目标跳过） &nbsp;|&nbsp; <code>K</code> Yes（目标+前特殊）
                &nbsp;|&nbsp; <code>L</code> No（目标+前非特殊）
              </template>
              <template v-else>
                屏幕按键：黄色 <strong>Ignore</strong>（非目标跳过） &nbsp;|&nbsp; 红色 <strong>Yes</strong>（目标+前特殊）
                &nbsp;|&nbsp; 蓝色 <strong>No</strong>（目标+前非特殊）
              </template>
            </div>
          </div>
        </div>
      </div>

      <div v-if="config.difficulty === 'HARD'" class="hard-banner">
        当前为<strong>困难模式（HARD）</strong>：每一行有独立的对照规则，判断时请对照左侧<strong>蓝框高亮</strong>的对应行。
      </div>
    </section>

    <!-- 第 2 步：左规则常驻 + 右侧 4 个排雷例图 -->
    <section v-else-if="activeStep === 2" class="step-panel">
      <div class="split-layout">
        <aside class="sticky-rule-pane">
          <div class="pane-title">对照规则区</div>
          <div class="pane-sub">图元集：{{ config.symbol_type }}</div>
          <div class="pane-cols">
            <span>目标</span>
            <span>目标</span>
            <span>特殊</span>
          </div>
          <div class="pane-cells">
            <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标1" /></div>
            <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标2" /></div>
            <div class="ref-box special"><img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊" /></div>
          </div>
          <p class="pane-tip">
            正式矩阵里<strong>不会标黄底</strong>，请直接凭形状对照左侧规则栏。
          </p>
        </aside>

        <div class="examples-grid">
          <!-- 例 1 -->
          <article class="example-card">
            <div class="ex-top">
              <span class="ex-title">例 1 · 普通符号</span>
              <span class="ans-pill badge-ignore">
                Ignore<span v-if="isKeyboard" class="key-inline">J</span>
              </span>
            </div>
            <div class="ex-strip">
              <div class="strip-cell-wrap">
                <div class="strip-cell"><img :src="symbolSrc(2)" alt="S2" /></div>
                <span class="cell-tag">&nbsp;</span>
              </div>
              <div class="strip-cell-wrap">
                <div class="strip-cell"><img :src="symbolSrc(8)" alt="S8" /></div>
                <span class="cell-tag">&nbsp;</span>
              </div>
              <div class="strip-cell-wrap">
                <div class="strip-cell is-active"><img :src="symbolSrc(2)" alt="S2" /></div>
                <span class="cell-tag tag-active">当前</span>
              </div>
            </div>
            <p class="ex-caption">
              当前红框不在左侧【目标】中，不管前面是谁，直接按 <strong>Ignore</strong> 跳过。
            </p>
          </article>

          <!-- 例 2：最大误区 -->
          <article class="example-card trap-card">
            <div class="ex-top">
              <span class="ex-title">例 2 · 最大误区：红框本身是特殊符号</span>
              <span class="ans-pill badge-ignore">
                仍选 Ignore<span v-if="isKeyboard" class="key-inline">J</span>
              </span>
            </div>
            <div class="ex-strip">
              <div class="strip-cell-wrap">
                <div class="strip-cell"><img :src="symbolSrc(2)" alt="S2" /></div>
                <span class="cell-tag">&nbsp;</span>
              </div>
              <div class="strip-cell-wrap">
                <div class="strip-cell"><img :src="symbolSrc(0)" alt="S0" /></div>
                <span class="cell-tag">&nbsp;</span>
              </div>
              <div class="strip-cell-wrap">
                <div class="strip-cell is-active"><img :src="symbolSrc(8)" alt="S8" /></div>
                <span class="cell-tag tag-active">当前（是特殊）</span>
              </div>
            </div>
            <p class="ex-caption">
              <strong>最容易错！</strong>特殊符号本身<strong>不是</strong>目标符号，它只在“目标左边”时起作用；红框选到它时直接按 <strong>Ignore</strong>。
            </p>
          </article>

          <!-- 例 3：唯一 Yes -->
          <article class="example-card">
            <div class="ex-top">
              <span class="ex-title">例 3 · 唯一选 Yes 的情况</span>
              <span class="ans-pill badge-yes">
                Yes<span v-if="isKeyboard" class="key-inline">K</span>
              </span>
            </div>
            <div class="ex-strip">
              <div class="strip-cell-wrap">
                <div class="strip-cell"><img :src="symbolSrc(2)" alt="S2" /></div>
                <span class="cell-tag">&nbsp;</span>
              </div>
              <div class="strip-cell-wrap">
                <div class="strip-cell is-prev"><img :src="symbolSrc(8)" alt="S8" /></div>
                <span class="cell-tag tag-prev">看左邻（特殊）</span>
              </div>
              <span class="strip-arrow">→</span>
              <div class="strip-cell-wrap">
                <div class="strip-cell is-active"><img :src="symbolSrc(0)" alt="S0" /></div>
                <span class="cell-tag tag-active">当前（目标）</span>
              </div>
            </div>
            <p class="ex-caption">
              当前红框是【目标】，且紧挨着的左边 1 格正好是【特殊】→ 选 <strong>Yes</strong>。
            </p>
          </article>

          <!-- 例 4：两种 No 同框对比 -->
          <article class="example-card">
            <div class="ex-top">
              <span class="ex-title">例 4 · 两种 No 对比（隔格不算 &amp; 绝不跨行）</span>
              <span class="ans-pill badge-no">
                No<span v-if="isKeyboard" class="key-inline">L</span>
              </span>
            </div>
            <div class="no-compare">
              <div class="no-case">
                <span class="no-case-label">4a 隔格不算</span>
                <div class="ex-strip compact">
                  <div class="strip-cell-wrap">
                    <div class="strip-cell sm"><img :src="symbolSrc(8)" alt="S8" /></div>
                    <span class="cell-tag">太远不算</span>
                  </div>
                  <div class="strip-cell-wrap">
                    <div class="strip-cell sm is-prev"><img :src="symbolSrc(2)" alt="S2" /></div>
                    <span class="cell-tag tag-prev">左邻非特殊</span>
                  </div>
                  <span class="strip-arrow">→</span>
                  <div class="strip-cell-wrap">
                    <div class="strip-cell sm is-active"><img :src="symbolSrc(1)" alt="S1" /></div>
                    <span class="cell-tag tag-active">目标</span>
                  </div>
                </div>
              </div>
              <div class="no-case">
                <span class="no-case-label">4b 换行不跨行</span>
                <div class="two-row-demo">
                  <div class="demo-row">
                    <span class="demo-rnum">第1行</span>
                    <span class="demo-dots">…</span>
                    <div class="strip-cell sm cross-forbid">
                      <img :src="symbolSrc(8)" alt="S8" />
                      <span class="forbid-x">✕</span>
                    </div>
                    <span class="forbid-text">不看上行末尾</span>
                  </div>
                  <div class="demo-row">
                    <span class="demo-rnum">第2行</span>
                    <span class="row-start-marker">行首</span>
                    <div class="strip-cell sm is-active"><img :src="symbolSrc(0)" alt="S0" /></div>
                    <span class="cell-tag tag-active">无左邻 → No</span>
                  </div>
                </div>
              </div>
            </div>
          </article>
        </div>
      </div>

      <details class="legacy-flow">
        <summary>查看原版黑白判断流程图</summary>
        <div class="legacy-img-wrap">
          <img :src="ruleImageUrl" alt="TCIPA 原版判断流程图" class="rule-img" />
        </div>
      </details>
    </section>

    <!-- 第 3 步：1:1 仿真热身试做（2 行 × 3 列） -->
    <section v-else class="step-panel">
      <div class="split-layout">
        <aside class="sticky-rule-pane">
          <div class="pane-title">对照规则区</div>
          <div class="pane-sub">与正式实验 1:1 布局</div>
          <div class="pane-cols">
            <span>目标</span>
            <span>目标</span>
            <span>特殊</span>
          </div>
          <div class="pane-cells">
            <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="目标1" /></div>
            <div class="ref-box"><img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="目标2" /></div>
            <div class="ref-box special"><img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊" /></div>
          </div>
          <p class="pane-tip">
            随时对照上方 3 个符号，不用翻找。
          </p>
        </aside>

        <div class="practice-main">
          <div class="practice-head">
            <div class="practice-title-wrap">
              <strong>仿真试做（2 行 × 3 列，覆盖全部易错点）</strong>
              <span class="progress-chip mono">进度 {{ Math.min(practiceIndex, PRACTICE_ITEMS.length) }} / {{ PRACTICE_ITEMS.length }}</span>
            </div>
            <div class="practice-tools">
              <button class="btn btn-sm" type="button" @click="toggleHint($event)">
                实时思维提示：{{ showHint ? '开' : '关' }}
              </button>
              <button class="btn btn-sm" type="button" @click="resetPractice($event)">
                重置练习
              </button>
            </div>
          </div>

          <div v-if="showHint && currentPracticeItem" class="live-hint">
            <span class="live-hint-tag">引导</span>
            <span>{{ currentPracticeItem.hint }}</span>
          </div>

          <!-- 2 行 × 3 列仿真矩阵 -->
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
              <span class="sim-rnum mono">第{{ rIdx + 1 }}行</span>
              <div
                v-for="(item, cIdx) in rowItems"
                :key="cIdx"
                class="practice-cell"
                :class="{
                  'is-active': !practiceCompleted && rIdx * 3 + cIdx === practiceIndex,
                  'is-done': rIdx * 3 + cIdx < practiceIndex,
                  'cross-err': highlightCrossRowError && rIdx === 0 && cIdx === 2,
                }"
              >
                <img :src="symbolSrc(item.symbol)" :alt="`第${item.row}行第${item.col}格`" />
                <span v-if="rIdx * 3 + cIdx < practiceIndex" class="done-badge">✓</span>
                <span v-if="highlightCrossRowError && rIdx === 0 && cIdx === 2" class="cross-badge">
                  ✕ 不可跨行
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
              <span class="resp-main">Ignore <span v-if="isKeyboard" class="mono">(J)</span></span>
              <span class="resp-sub">非目标跳过</span>
            </button>
            <button
              type="button"
              class="resp-btn btn-yes"
              :class="{ pressed: pressedDecision === 'Y' }"
              :disabled="practiceCompleted"
              @click="submitPractice('Y', $event)"
            >
              <span class="resp-main">Yes <span v-if="isKeyboard" class="mono">(K)</span></span>
              <span class="resp-sub">目标 + 前特殊</span>
            </button>
            <button
              type="button"
              class="resp-btn btn-no"
              :class="{ pressed: pressedDecision === 'N' }"
              :disabled="practiceCompleted"
              @click="submitPractice('N', $event)"
            >
              <span class="resp-main">No <span v-if="isKeyboard" class="mono">(L)</span></span>
              <span class="resp-sub">目标 + 前非特殊</span>
            </button>
          </div>

          <div v-if="practiceCompleted" class="practice-complete">
            <span>6 题仿真试做全部答对！您已完全掌握规则，现在可以开始正式实验。</span>
            <button class="btn btn-sm" type="button" @click="resetPractice($event)">再练一次</button>
          </div>
          <div
            v-else-if="feedback"
            class="practice-feedback"
            :class="feedback.kind === 'ok' ? 'fb-ok' : 'fb-err'"
          >
            {{ feedback.text }}
          </div>

          <p class="practice-note">
            热身练习仅在本地运行，不保存数据、不发送硬件 Trigger，可随时跳过。
          </p>
        </div>
      </div>
    </section>

    <!-- 步骤切换底栏 -->
    <div class="wizard-nav">
      <div>
        <button
          v-if="activeStep > 1"
          class="btn btn-sm"
          type="button"
          @click="goStep((activeStep - 1) as 1 | 2 | 3, $event)"
        >
          ← 上一步
        </button>
      </div>
      <span class="wizard-pos mono">第 {{ activeStep }} / 3 步</span>
      <div>
        <button
          v-if="activeStep === 1"
          class="btn btn-sm btn-step-next"
          type="button"
          @click="goStep(2, $event)"
        >
          下一步：易错例图 →
        </button>
        <button
          v-else-if="activeStep === 2"
          class="btn btn-sm btn-step-next"
          type="button"
          @click="goStep(3, $event)"
        >
          下一步：1:1 仿真试做 →
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.guide-root {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.step-tabs {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 12px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.step-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: #ffffff;
  color: var(--text-sub);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.14s;
}

.step-tab:hover {
  background: #f1f5f9;
}

.step-tab.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}

.step-tab.visited:not(.active) {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}

.step-tab.done:not(.active) {
  border-color: #86efac;
  background: #f0fdf4;
  color: #15803d;
}

.step-num {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.08);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
}

.step-tab.active .step-num {
  background: rgba(255, 255, 255, 0.25);
}

.step-sep {
  color: #94a3b8;
  font-weight: 700;
}

.step-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.concept-bar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.concept-item {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 8px;
}

.concept-badge {
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 700;
}

.target-badge {
  background: #dbeafe;
  color: #1e40af;
}

.special-badge {
  background: #fef08a;
  color: #854d0e;
}

.concept-icons {
  display: inline-flex;
  gap: 4px;
}

.concept-desc {
  font-size: 13px;
  color: var(--text-sub);
}

.ref-box {
  width: 38px;
  height: 38px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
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

.formula-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.formula-card {
  display: grid;
  grid-template-columns: 205px 1fr auto;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: #ffffff;
  border: 1px solid var(--border);
  border-left-width: 4px;
  border-radius: 8px;
}

.formula-card.f-ignore {
  border-left-color: #eab308;
}

.formula-card.f-yes {
  border-left-color: #d9363e;
}

.formula-card.f-no {
  border-left-color: #2468c9;
}

.formula-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.f-index {
  font-size: 11px;
  font-weight: 700;
  color: #64748b;
  white-space: nowrap;
}

.f-visual {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.f-chip {
  padding: 3px 7px;
  border-radius: 5px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.chip-red {
  background: #fee2e2;
  color: #b91c1c;
  border: 1px solid #fca5a5;
}

.chip-muted {
  background: #f1f5f9;
  color: #475569;
  border: 1px solid #cbd5e1;
}

.f-or,
.f-plus {
  font-size: 12px;
  font-weight: 700;
  color: #64748b;
}

.mini-sym {
  width: 34px;
  height: 34px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 3px;
}

.mini-sym img {
  width: 84%;
  height: 84%;
  object-fit: contain;
}

.red-outline {
  outline: 2.5px solid #ff3b30;
  outline-offset: -2px;
  background: #fff5f5;
}

.prev-outline {
  outline: 2px dashed #d97706;
  outline-offset: -2px;
}

.formula-mid {
  font-size: 13px;
  color: #1e293b;
  line-height: 1.45;
}

.f-note {
  display: inline-block;
  margin-left: 4px;
  font-size: 12px;
  color: #92400e;
}

.ans-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.key-inline {
  padding: 0 5px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.35);
  border: 1px solid rgba(15, 23, 42, 0.2);
  font-family: var(--font-mono);
  font-size: 11px;
}

.badge-ignore {
  background: #f2c94c;
  color: #111827;
}

.badge-yes {
  background: #d9363e;
  color: #ffffff;
}

.badge-no {
  background: #2468c9;
  color: #ffffff;
}

.mockup-box {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
}

.mockup-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 10px;
}

.mockup-grid {
  display: grid;
  grid-template-columns: 185px 1fr;
  gap: 14px;
  align-items: center;
}

.mockup-rule {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mini-pane-head {
  text-align: center;
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}

.mini-rule-cols,
.mini-rule-cells {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
  justify-items: center;
  font-size: 11px;
  color: #64748b;
}

.mockup-matrix {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.callout-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.callout-pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 11px;
  font-weight: 600;
}

.callout-pill.pill-amber {
  background: #fffbeb;
  border-color: #fde68a;
  color: #92400e;
}

.mockup-strip {
  display: flex;
  align-items: center;
  gap: 6px;
}

.m-cell {
  position: relative;
  width: 46px;
  height: 46px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
}

.m-cell img {
  width: 80%;
  height: 80%;
  object-fit: contain;
}

.m-tag {
  position: absolute;
  bottom: -16px;
  font-size: 10px;
  font-weight: 700;
  white-space: nowrap;
}

.mockup-key-bar {
  margin-top: 12px;
  font-size: 12px;
  color: #334155;
}

.mockup-key-bar code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-weight: 700;
  color: #1e3a8a;
}

.hard-banner {
  padding: 8px 12px;
  border-radius: 6px;
  background: #eff6ff;
  border: 1px solid #4da3ff;
  color: #1e40af;
  font-size: 13px;
}

/* 第 2 / 3 步共享左右布局 */
.split-layout {
  display: grid;
  grid-template-columns: 185px 1fr;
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
  gap: 6px;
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

.pane-tip {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.45;
  color: #475569;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
}

.examples-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.example-card {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 11px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.trap-card {
  border-color: #fbbf24;
  background: #fffdf5;
}

.ex-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.ex-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.ex-strip {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 6px 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}

.ex-strip.compact {
  padding: 5px 6px;
  gap: 4px;
}

.strip-arrow {
  align-self: center;
  margin-top: -12px;
  font-size: 13px;
  font-weight: 700;
  color: #64748b;
}

.strip-cell-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
}

.strip-cell {
  position: relative;
  width: 44px;
  height: 44px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
}

.strip-cell.sm {
  width: 36px;
  height: 36px;
  padding: 3px;
}

.strip-cell.is-prev {
  outline: 2px dashed #d97706;
  outline-offset: -2px;
}

.strip-cell.is-active {
  outline: 3px solid #ff3b30;
  outline-offset: -2px;
  background: #fff5f5;
}

.strip-cell.cross-forbid {
  border-color: #f87171;
  background: #fef2f2;
}

.strip-cell img {
  max-width: 82%;
  max-height: 82%;
  object-fit: contain;
}

.forbid-x {
  position: absolute;
  top: -6px;
  right: -6px;
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: #dc2626;
  color: #ffffff;
  font-size: 10px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.cell-tag {
  font-size: 11px;
  line-height: 1.2;
  color: #64748b;
  white-space: nowrap;
}

.tag-active {
  color: #dc2626;
  font-weight: 700;
}

.tag-prev {
  color: #b45309;
  font-weight: 600;
}

.ex-caption {
  margin: 0;
  font-size: 12.5px;
  color: #1e293b;
  line-height: 1.45;
}

.no-compare {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.no-case {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.no-case-label {
  font-size: 11px;
  font-weight: 700;
  color: #1d4ed8;
}

.two-row-demo {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 6px 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}

.demo-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.demo-rnum {
  font-size: 11px;
  color: #64748b;
  width: 34px;
}

.demo-dots {
  font-size: 12px;
  color: #94a3b8;
}

.row-start-marker {
  padding: 2px 5px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
  font-size: 10px;
  font-weight: 700;
}

.forbid-text {
  font-size: 11px;
  color: #dc2626;
  font-weight: 600;
}

/* 第 3 步：仿真试做 */
.practice-main {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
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
  gap: 6px;
  padding: 10px 14px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  width: fit-content;
}

.sim-col-head,
.sim-row {
  display: grid;
  grid-template-columns: 46px repeat(3, 60px);
  gap: 6px;
  align-items: center;
  justify-items: center;
}

.sim-col-head {
  font-size: 11px;
  color: #64748b;
}

.sim-row {
  padding: 4px 6px;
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
  width: 56px;
  height: 56px;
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
  min-width: 132px;
  padding: 7px 14px;
  border-radius: 8px;
  border: 2px solid transparent;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  transition: transform 0.08s;
}

.resp-main {
  font-size: 14px;
  font-weight: 700;
}

.resp-sub {
  font-size: 11px;
  opacity: 0.9;
}

.resp-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.resp-btn.pressed {
  transform: scale(0.93);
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

.legacy-flow {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  background: #ffffff;
}

.legacy-flow summary {
  cursor: pointer;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-sub);
}

.legacy-img-wrap {
  margin-top: 10px;
  display: flex;
  justify-content: center;
}

.rule-img {
  max-width: 300px;
  max-height: 340px;
  object-fit: contain;
  border: 1px solid var(--border);
  border-radius: 6px;
}

.wizard-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
}

.wizard-pos {
  font-size: 12px;
  color: var(--text-muted);
}

.btn-step-next {
  background: #eff6ff;
  border-color: #93c5fd;
  color: #1d4ed8;
  font-weight: 600;
}

.btn-step-next:hover {
  background: #dbeafe;
}

@media (max-width: 820px) {
  .concept-bar,
  .mockup-grid,
  .split-layout,
  .examples-grid {
    grid-template-columns: 1fr;
  }

  .formula-card {
    grid-template-columns: 1fr;
    gap: 8px;
  }
}
</style>
