<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import type { SessionConfig } from '../api/client'
import { useI18n } from '../i18n'
import RuleGuidePanel from './RuleGuidePanel.vue'

const { L } = useI18n()

const props = withDefaults(
  defineProps<{
    config: SessionConfig
    busy: boolean
    hasSession?: boolean
  }>(),
  {
    hasSession: true,
  },
)

const emit = defineEmits<{
  (e: 'begin'): void
  (e: 'abort'): void
}>()

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  if (evt.key === ' ' || evt.key === 'Enter') {
    evt.preventDefault()
    if (!props.busy) {
      if (props.hasSession) emit('begin')
      else emit('abort')
    }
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
          <h2>{{ L('实验前 1:1 仿真试做', 'Pre-Experiment 1:1 Practice') }}</h2>
          <p class="inst-sub">
            {{
              L(
                '直接按正式实验 1:1 界面试答 6 格熟悉规则（支持键盘 J / K / L 或点击按钮）；已熟悉可直接开始正式实验',
                'Try 6 simulated cells in a 1:1 layout of the real task (press J / K / L or tap buttons), or begin the formal test directly.',
              )
            }}
          </p>
        </div>
        <div class="meta-chips">
          <span class="chip">{{ L(`矩阵 ${config.rows}×${config.columns}`, `Grid ${config.rows}×${config.columns}`) }}</span>
          <span class="chip">{{ L(`图元 ${config.symbol_type}`, `Symbols ${config.symbol_type}`) }}</span>
          <span class="chip">{{ L(`难度 ${config.difficulty}`, `Difficulty ${config.difficulty}`) }}</span>
          <span class="chip">{{ L(`时长 ${config.duration_seconds}s`, `Duration ${config.duration_seconds}s`) }}</span>
          <span class="chip">{{ L(`输入 ${config.input_mode}`, `Input ${config.input_mode}`) }}</span>
          <span v-if="config.trigger.mode !== 'off'" class="chip">
            {{ L('打标:', 'Trigger:') }} {{ `${config.trigger.mode} / ${config.trigger.strategy}` }}
          </span>
        </div>
      </div>

      <RuleGuidePanel :config="config" />

      <div class="inst-footer">
        <template v-if="hasSession">
          <button class="btn" type="button" :disabled="busy" @click="emit('abort')">
            {{ L('返回 / 中止 (Esc)', 'Back / Abort (Esc)') }}
          </button>
          <button class="btn btn-primary begin-btn" type="button" :disabled="busy" @click="emit('begin')">
            {{
              busy
                ? L('准备中…', 'Preparing...')
                : L('开始正式实验 (Space / Enter)', 'Start Experiment (Space / Enter)')
            }}
          </button>
        </template>
        <template v-else>
          <span class="preview-note">
            {{
              L(
                '当前为独立试做预览，填写被试信息后即可进入正式实验。',
                'Standalone practice preview — register participant info to begin a formal session.',
              )
            }}
          </span>
          <button class="btn btn-primary begin-btn" type="button" @click="emit('abort')">
            {{ L('前往登记信息 (/start)', 'Go to Registration (/start)') }}
          </button>
        </template>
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
  gap: 12px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}

.begin-btn {
  padding: 11px 24px;
  font-size: 15px;
  font-weight: 600;
}

.preview-note {
  font-size: 13px;
  color: var(--text-sub);
}

@media (max-width: 768px) {
  .inst-wrap {
    padding: 10px 10px 20px;
  }

  .inst-card {
    padding: 14px;
  }

  .inst-header h2 {
    font-size: 18px;
  }

  .inst-footer {
    flex-direction: column-reverse;
    align-items: stretch;
  }

  .begin-btn {
    min-height: 46px;
  }
}
</style>
