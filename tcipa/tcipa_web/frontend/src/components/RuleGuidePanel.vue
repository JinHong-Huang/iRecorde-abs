<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { Decision, SessionConfig } from '../api/client'

interface ExampleCard {
  id: string
  title: string
  answer: Decision
  answerLabel: string
  keyCap: string
  symbols: number[]
  activeIndex: number
  prevIndex: number | null
  rowStart: boolean
  caption: string
  extraNote?: string
}

interface PracticeItem {
  symbol: number
  ideal: Decision
  whyOk: string
  whyWrong: string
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

const EXAMPLES: ExampleCard[] = [
  {
    id: 'ignore',
    title: '例 1 · 非阳性符号',
    answer: 'I',
    answerLabel: 'Ignore',
    keyCap: 'J',
    symbols: [2, 8, 2],
    activeIndex: 2,
    prevIndex: null,
    rowStart: false,
    caption: '当前格不在【阳性】中 → 选 Ignore',
    extraNote: '提示：即使当前格是特殊符号，只要不是阳性同样选 Ignore',
  },
  {
    id: 'yes',
    title: '例 2 · 阳性 + 前一格是特殊',
    answer: 'Y',
    answerLabel: 'Yes',
    keyCap: 'K',
    symbols: [2, 8, 0],
    activeIndex: 2,
    prevIndex: 1,
    rowStart: false,
    caption: '当前格为【阳性】，且左邻紧挨着【特殊】→ 选 Yes',
  },
  {
    id: 'no-prev',
    title: '例 3 · 阳性 + 前一格非特殊',
    answer: 'N',
    answerLabel: 'No',
    keyCap: 'L',
    symbols: [8, 2, 1],
    activeIndex: 2,
    prevIndex: 1,
    rowStart: false,
    caption: '当前格为【阳性】，但紧挨着的左邻不是【特殊】（更前面的不算）→ 选 No',
  },
  {
    id: 'no-first',
    title: '例 4 · 行首边界（无前一格）',
    answer: 'N',
    answerLabel: 'No',
    keyCap: 'L',
    symbols: [0, 8, 2],
    activeIndex: 0,
    prevIndex: null,
    rowStart: true,
    caption: '每行第 1 格没有前一个符号，不可跨行看上一行末尾 → 固定选 No',
  },
]

const PRACTICE_ITEMS: PracticeItem[] = [
  {
    symbol: 0,
    ideal: 'N',
    whyOk: '正确！行首第 1 格为阳性且无左邻 → 选 No',
    whyWrong: '当前是阳性符号，但位于行首第 1 格、没有前一格，应选 No',
  },
  {
    symbol: 2,
    ideal: 'I',
    whyOk: '正确！当前不是阳性符号 → 选 Ignore',
    whyWrong: '当前符号不在【阳性】中，直接选 Ignore',
  },
  {
    symbol: 8,
    ideal: 'I',
    whyOk: '正确！即使当前格是特殊符号，它不是阳性 → 仍选 Ignore',
    whyWrong: '容易混淆：虽然它是特殊符号，但第 1 步只看当前是否为阳性符号，不是阳性就选 Ignore',
  },
  {
    symbol: 1,
    ideal: 'Y',
    whyOk: '正确！当前是阳性，且左邻正好是特殊符号 → 选 Yes',
    whyWrong: '当前是阳性符号，且紧挨着的左一格是特殊符号，应选 Yes',
  },
  {
    symbol: 0,
    ideal: 'N',
    whyOk: '正确！当前是阳性，但紧挨着的左一格不是特殊符号 → 选 No',
    whyWrong: '当前是阳性，但紧邻的左一格是阳性而非特殊符号（隔一格的不算），应选 No',
  },
]

const practiceIndex = ref(0)
const feedback = ref<{ kind: 'ok' | 'err'; text: string } | null>(null)
const pressedDecision = ref<Decision | null>(null)

const isKeyboard = computed(() => props.config.input_mode === 'KEYBOARD')
const practiceCompleted = computed(() => practiceIndex.value >= PRACTICE_ITEMS.length)

function symbolSrc(symbolId: number): string {
  if (props.config.symbol_type === 'cistercian') {
    return `/assets/figures/cistercian/cistercian-S${symbolId}.png`
  }
  return `/assets/figures/${props.config.symbol_type}-S${symbolId}.png`
}

function decisionBadgeClass(d: Decision): string {
  if (d === 'I') return 'badge-ignore'
  if (d === 'Y') return 'badge-yes'
  return 'badge-no'
}

function triggerPressEffect(d: Decision): void {
  pressedDecision.value = d
  window.setTimeout(() => {
    if (pressedDecision.value === d) pressedDecision.value = null
  }, 140)
}

function submitPractice(decision: Decision, evt?: MouseEvent): void {
  if (evt?.currentTarget instanceof HTMLButtonElement) {
    evt.currentTarget.blur()
  }
  if (practiceCompleted.value) return
  triggerPressEffect(decision)

  const current = PRACTICE_ITEMS[practiceIndex.value]
  if (decision === current.ideal) {
    feedback.value = { kind: 'ok', text: current.whyOk }
    practiceIndex.value += 1
  } else {
    feedback.value = { kind: 'err', text: current.whyWrong }
  }
}

function resetPractice(evt?: MouseEvent): void {
  if (evt?.currentTarget instanceof HTMLButtonElement) {
    evt.currentTarget.blur()
  }
  practiceIndex.value = 0
  feedback.value = null
}

function onKeyDown(evt: KeyboardEvent): void {
  if (!props.enableKeyboardPractice || evt.repeat || practiceCompleted.value) return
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
    <!-- Section 1: 两步决策速查条 -->
    <section class="guide-section">
      <div class="sec-head">
        <h3>两步判断规则</h3>
        <span class="input-hint mono">
          <template v-if="isKeyboard">
            当前作答方式（键盘）：<code>J</code> = Ignore &nbsp;|&nbsp; <code>K</code> = Yes &nbsp;|&nbsp;
            <code>L</code> = No
          </template>
          <template v-else>
            当前作答方式（屏幕按钮）：黄 <strong>Ignore</strong> &nbsp;|&nbsp; 红 <strong>Yes</strong>
            &nbsp;|&nbsp; 蓝 <strong>No</strong>
          </template>
        </span>
      </div>

      <div class="steps-grid">
        <div class="step-card">
          <div class="step-tag">第 1 步 · 看当前红框</div>
          <p class="step-q">当前红框选中的符号，是不是左侧的<strong>阳性符号</strong>？</p>
          <div class="step-branch">
            <span class="branch-cond">不是阳性符号</span>
            <span class="arrow">→</span>
            <span class="ans-pill badge-ignore">
              Ignore<span v-if="isKeyboard" class="key-inline">J</span>
            </span>
          </div>
          <p class="step-tip">
            补充提醒：即使当前格是<strong>特殊符号</strong>，只要它不在阳性符号中，也选 Ignore。
          </p>
        </div>

        <div class="step-card">
          <div class="step-tag">第 2 步 · 是阳性时，看同一行左邻 1 格</div>
          <p class="step-q">确认当前是阳性符号后，只看<strong>同一行紧挨着的左边 1 格</strong>：</p>
          <div class="step-branches">
            <div class="step-branch">
              <span class="branch-cond">左邻是特殊符号</span>
              <span class="arrow">→</span>
              <span class="ans-pill badge-yes">
                Yes<span v-if="isKeyboard" class="key-inline">K</span>
              </span>
            </div>
            <div class="step-branch">
              <span class="branch-cond">左邻不是特殊（或无左邻）</span>
              <span class="arrow">→</span>
              <span class="ans-pill badge-no">
                No<span v-if="isKeyboard" class="key-inline">L</span>
              </span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="config.difficulty === 'HARD'" class="hard-banner">
        当前为<strong>困难模式（HARD）</strong>：每一行有独立的阳性与特殊符号，判断时请对照左侧<strong>蓝框高亮</strong>的对应行。
      </div>
    </section>

    <!-- Section 2: 真实图元 4 例对照 -->
    <section class="guide-section">
      <div class="sec-head sec-head-wrap">
        <h3>真实图元 4 例对照（当前图元集：{{ config.symbol_type }}）</h3>
        <div class="shared-rule-bar">
          <span class="rule-bar-label">本例规则：</span>
          <div class="mini-rule-item">
            <span class="mini-rule-tag">阳性</span>
            <div class="mini-rule-box">
              <img :src="symbolSrc(EXAMPLE_TARGETS[0])" alt="阳性符号1" />
            </div>
            <div class="mini-rule-box">
              <img :src="symbolSrc(EXAMPLE_TARGETS[1])" alt="阳性符号2" />
            </div>
          </div>
          <div class="mini-rule-item">
            <span class="mini-rule-tag special-tag">特殊</span>
            <div class="mini-rule-box special">
              <img :src="symbolSrc(EXAMPLE_SPECIAL)" alt="特殊符号" />
            </div>
          </div>
        </div>
      </div>

      <div class="examples-grid">
        <article v-for="ex in EXAMPLES" :key="ex.id" class="example-card">
          <div class="ex-top">
            <span class="ex-title">{{ ex.title }}</span>
            <span class="ans-pill" :class="decisionBadgeClass(ex.answer)">
              {{ ex.answerLabel }}<span v-if="isKeyboard" class="key-inline">{{ ex.keyCap }}</span>
            </span>
          </div>

          <div class="ex-strip">
            <span v-if="ex.rowStart" class="row-start-marker">行首</span>
            <template v-for="(sym, idx) in ex.symbols" :key="idx">
              <span
                v-if="ex.prevIndex !== null && idx === ex.activeIndex"
                class="strip-arrow"
                aria-hidden="true"
              >
                →
              </span>
              <div class="strip-cell-wrap">
                <div
                  class="strip-cell"
                  :class="{
                    'is-active': idx === ex.activeIndex,
                    'is-prev': idx === ex.prevIndex,
                    'is-special': sym === EXAMPLE_SPECIAL,
                  }"
                >
                  <img :src="symbolSrc(sym)" :alt="`示例符号 S${sym}`" />
                </div>
                <span v-if="idx === ex.activeIndex" class="cell-tag tag-active">
                  {{ ex.rowStart ? '第 1 格 · 当前' : '当前' }}
                </span>
                <span v-else-if="idx === ex.prevIndex" class="cell-tag tag-prev">前一格</span>
                <span v-else class="cell-tag">&nbsp;</span>
              </div>
            </template>
          </div>

          <p class="ex-caption">{{ ex.caption }}</p>
          <p v-if="ex.extraNote" class="ex-extra">{{ ex.extraNote }}</p>
        </article>
      </div>
    </section>

    <!-- Section 3: 5 格快速试做 -->
    <section class="guide-section practice-section">
      <div class="sec-head sec-head-wrap">
        <div>
          <h3>5 格快速试做（热身练习）</h3>
          <p class="practice-sub">沿用上方「本例规则」：阳性为前两个符号，特殊为淡黄底符号</p>
        </div>
        <button class="btn btn-sm" type="button" @click="resetPractice($event)">重置练习</button>
      </div>

      <div class="practice-stage">
        <div class="practice-row-wrap">
          <div class="practice-col-nums">
            <span
              v-for="(_, idx) in PRACTICE_ITEMS"
              :key="idx"
              class="p-col-num mono"
            >
              {{ idx + 1 }}
            </span>
          </div>
          <div class="practice-cells">
            <div
              v-for="(item, idx) in PRACTICE_ITEMS"
              :key="idx"
              class="practice-cell"
              :class="{
                'is-active': !practiceCompleted && idx === practiceIndex,
                'is-done': idx < practiceIndex,
              }"
            >
              <img :src="symbolSrc(item.symbol)" :alt="`练习第 ${idx + 1} 格`" />
              <span v-if="idx < practiceIndex" class="done-badge">✓</span>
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
            Ignore <span v-if="isKeyboard" class="btn-key mono">(J)</span>
          </button>
          <button
            type="button"
            class="resp-btn btn-yes"
            :class="{ pressed: pressedDecision === 'Y' }"
            :disabled="practiceCompleted"
            @click="submitPractice('Y', $event)"
          >
            Yes <span v-if="isKeyboard" class="btn-key mono">(K)</span>
          </button>
          <button
            type="button"
            class="resp-btn btn-no"
            :class="{ pressed: pressedDecision === 'N' }"
            :disabled="practiceCompleted"
            @click="submitPractice('N', $event)"
          >
            No <span v-if="isKeyboard" class="btn-key mono">(L)</span>
          </button>
        </div>
      </div>

      <div v-if="practiceCompleted" class="practice-complete">
        <span>5 题全部答对！您已掌握答题规则，可以直接开始正式实验。</span>
        <button class="btn btn-sm" type="button" @click="resetPractice($event)">再练一次</button>
      </div>
      <div
        v-else-if="feedback"
        class="practice-feedback"
        :class="feedback.kind === 'ok' ? 'fb-ok' : 'fb-err'"
      >
        {{ feedback.text }}
      </div>

      <p class="practice-note">热身练习仅用于熟悉规则，不保存数据、不发送硬件 Trigger，可随时跳过。</p>
    </section>

    <!-- Section 4: 可折叠原版流程图 -->
    <details class="legacy-flow">
      <summary>查看原版黑白判断流程图</summary>
      <div class="legacy-img-wrap">
        <img :src="ruleImageUrl" alt="TCIPA 原版判断流程图" class="rule-img" />
      </div>
    </details>
  </div>
</template>

<style scoped>
.guide-root {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.guide-section {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.sec-head-wrap {
  flex-wrap: wrap;
}

.sec-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
}

.input-hint {
  font-size: 12px;
  color: var(--text-sub);
}

.input-hint code {
  padding: 1px 6px;
  border-radius: 4px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-family: var(--font-mono);
  font-weight: 700;
  color: #1e3a8a;
}

.steps-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 780px) {
  .steps-grid,
  .examples-grid {
    grid-template-columns: 1fr;
  }
}

.step-card {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.step-tag {
  font-size: 12px;
  font-weight: 700;
  color: #1d4ed8;
}

.step-q {
  margin: 0;
  font-size: 13px;
  color: var(--text-main);
  line-height: 1.5;
}

.step-branches {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.step-branch {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}

.branch-cond {
  color: var(--text-sub);
}

.arrow {
  color: #64748b;
  font-weight: 700;
}

.step-tip {
  margin: 2px 0 0;
  font-size: 12px;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 6px;
  padding: 6px 8px;
  line-height: 1.45;
}

.hard-banner {
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #eff6ff;
  border: 1px solid #4da3ff;
  color: #1e40af;
  font-size: 13px;
}

.ans-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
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

.shared-rule-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 6px 12px;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
}

.rule-bar-label {
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}

.mini-rule-item {
  display: flex;
  align-items: center;
  gap: 5px;
}

.mini-rule-tag {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
}

.mini-rule-tag.special-tag {
  color: #854d0e;
}

.mini-rule-box {
  width: 34px;
  height: 34px;
  border: 1px solid #d1d5db;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 3px;
}

.mini-rule-box.special {
  background: #fefce8;
}

.mini-rule-box img {
  width: 85%;
  height: 85%;
  object-fit: contain;
}

.examples-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.example-card {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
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

.row-start-marker {
  align-self: center;
  padding: 2px 5px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
  font-size: 11px;
  font-weight: 700;
  margin-top: -14px;
}

.strip-arrow {
  align-self: center;
  margin-top: -14px;
  font-size: 14px;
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
  width: 44px;
  height: 44px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
}

.strip-cell.is-special {
  background: #fefce8;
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

.strip-cell img {
  max-width: 82%;
  max-height: 82%;
  object-fit: contain;
}

.cell-tag {
  font-size: 11px;
  line-height: 1.2;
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
  font-size: 13px;
  color: #1e293b;
  line-height: 1.45;
}

.ex-extra {
  margin: 0;
  font-size: 12px;
  color: #92400e;
  line-height: 1.4;
}

.practice-section {
  background: #ffffff;
}

.practice-sub {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text-sub);
}

.practice-stage {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.practice-row-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.practice-col-nums,
.practice-cells {
  display: grid;
  grid-template-columns: repeat(5, 52px);
  gap: 6px;
}

.p-col-num {
  text-align: center;
  font-size: 11px;
  color: #64748b;
}

.practice-cell {
  position: relative;
  width: 52px;
  height: 52px;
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

.practice-cell img {
  max-width: 82%;
  max-height: 82%;
  object-fit: contain;
}

.done-badge {
  position: absolute;
  top: 2px;
  right: 3px;
  font-size: 11px;
  font-weight: 800;
  color: #16a34a;
  line-height: 1;
}

.practice-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.resp-btn {
  min-width: 112px;
  height: 40px;
  border-radius: 8px;
  border: 2px solid transparent;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: transform 0.08s;
}

.resp-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.resp-btn.pressed {
  transform: scale(0.93);
  border-color: #111827;
}

.btn-key {
  font-size: 12px;
  font-weight: 600;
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
  margin-top: 10px;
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
  margin-top: 10px;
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
  margin: 8px 0 0;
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
  font-size: 13px;
  font-weight: 600;
  color: var(--text-sub);
}

.legacy-img-wrap {
  margin-top: 10px;
  display: flex;
  justify-content: center;
}

.rule-img {
  max-width: 320px;
  max-height: 360px;
  object-fit: contain;
  border: 1px solid var(--border);
  border-radius: 6px;
}
</style>
