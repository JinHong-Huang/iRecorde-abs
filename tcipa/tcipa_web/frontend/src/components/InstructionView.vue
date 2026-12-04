<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import type { SessionConfig } from '../api/client'
import RuleGuidePanel from './RuleGuidePanel.vue'

const props = defineProps<{
  config: SessionConfig
  ruleImageUrl: string
  busy: boolean
}>()

const emit = defineEmits<{
  (e: 'begin'): void
  (e: 'abort'): void
}>()

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  if (evt.key === ' ' || evt.key === 'Enter') {
    evt.preventDefault()
    if (!props.busy) emit('begin')
  } else if (evt.key === 'Escape') {
    evt.preventDefault()
    if (!props.busy) emit('abort')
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
  <div class="inst-wrap">
    <div class="inst-card card">
      <div class="inst-header">
        <div>
          <h2>实验前答题指引</h2>
          <p class="inst-sub">按下方 3 步快速看懂规则并仿真热身；已熟悉规则可直接开始正式实验</p>
        </div>
        <div class="meta-chips">
          <span class="chip">矩阵 {{ config.rows }}×{{ config.columns }}</span>
          <span class="chip">图元 {{ config.symbol_type }}</span>
          <span class="chip">难度 {{ config.difficulty }}</span>
          <span class="chip">时长 {{ config.duration_seconds }}s</span>
          <span class="chip">输入 {{ config.input_mode }}</span>
          <span class="chip">
            打标:
            {{
              config.trigger.mode === 'off'
                ? '关闭'
                : `${config.trigger.mode} / ${config.trigger.strategy}`
            }}
          </span>
        </div>
      </div>

      <RuleGuidePanel :config="config" :rule-image-url="ruleImageUrl" />

      <div class="inst-footer">
        <button class="btn" type="button" :disabled="busy" @click="emit('abort')">
          返回 / 中止 (Esc)
        </button>
        <button class="btn btn-primary begin-btn" type="button" :disabled="busy" @click="emit('begin')">
          {{ busy ? '准备中…' : '开始正式实验 (Space / Enter)' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.inst-wrap {
  min-height: 100%;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 20px 24px 28px;
  background: var(--bg-page);
}

.inst-card {
  max-width: 1060px;
  width: 100%;
  margin: auto 0;
  padding: 22px 26px;
}

.inst-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border);
}

.inst-header h2 {
  margin: 0;
  font-size: 20px;
  color: #0f172a;
}

.inst-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-sub);
}

.meta-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip {
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-sub);
}

.inst-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}

.begin-btn {
  padding: 11px 24px;
  font-size: 15px;
  font-weight: 600;
}
</style>
