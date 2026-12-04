<script setup lang="ts">
import { computed, ref } from 'vue'
import { useSessionStore } from '../stores/session'

const store = useSessionStore()

const filename = ref('')
const customMarker = ref('EVENT')
const copiedDir = ref(false)

const dataDir = computed(() => store.health?.data_dir || store.status.recordings_dir || '')

async function copyDataDir(): Promise<void> {
  if (!dataDir.value) return
  try {
    await navigator.clipboard.writeText(dataDir.value)
    copiedDir.value = true
    window.setTimeout(() => {
      copiedDir.value = false
    }, 1500)
  } catch {
    store.addLog(`数据目录：${dataDir.value}`)
  }
}
</script>

<template>
  <div class="record-bar">
    <div class="rec-group">
      <template v-if="store.status.capabilities?.supports_bdf">
        <input
          v-model="filename"
          type="text"
          class="input file-input"
          placeholder="BDF 文件名 (自动附带时间戳，留空用设备名)"
          :disabled="!store.isSignal || store.status.bdf.active"
        />
        <button
          v-if="!store.status.bdf.active"
          class="btn btn-primary btn-sm"
          :disabled="!store.isSignal"
          @click="store.startBdf(filename)"
        >
          开始录 BDF
        </button>
        <button
          v-else
          class="btn btn-danger btn-sm"
          @click="store.stopBdf()"
        >
          停止录制 ({{ store.status.bdf.elapsed_sec.toFixed(0) }}s)
        </button>

        <template v-if="store.status.bdf.active">
          <button class="btn btn-sm" @click="store.sendBdfMarker('T1')">T1</button>
          <button class="btn btn-sm" @click="store.sendBdfMarker('T2')">T2</button>
          <input
            v-model="customMarker"
            type="text"
            class="input marker-input"
            placeholder="自定义标记"
          />
          <button
            class="btn btn-sm"
            :disabled="!customMarker.trim()"
            @click="store.sendBdfMarker(customMarker.trim())"
          >
            打标
          </button>
        </template>
      </template>
    </div>

    <div class="rec-group">
      <button
        v-if="store.status.capabilities?.supports_lsl"
        class="btn btn-sm"
        :class="{ 'btn-success': store.status.lsl_active }"
        :disabled="!store.isSignal"
        @click="store.toggleLsl(!store.status.lsl_active)"
      >
        {{ store.status.lsl_active ? 'LSL 推流中 (点击关闭)' : '开启 LSL 推流' }}
      </button>
      <span v-if="store.status.bdf.active && store.status.bdf.path" class="path-tip mono" :title="store.status.bdf.path">
        {{ store.status.bdf.path }}
      </span>
      <button
        v-else-if="dataDir"
        class="data-dir-chip mono"
        :title="`点击复制数据目录路径：${dataDir}（更新软件时保留此文件夹即可保留设置、电极方案与录像）`"
        @click="copyDataDir"
      >
        <span class="data-dir-label">{{ copiedDir ? '已复制路径' : '数据目录' }}:</span>
        <span class="data-dir-path">{{ dataDir }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.record-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  background: var(--bg-panel);
  border-top: 1px solid var(--border);
}

.rec-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.file-input {
  width: 220px;
  padding: 4px 8px;
  font-size: 12px;
}

.marker-input {
  width: 110px;
  padding: 4px 8px;
  font-size: 12px;
}

.path-tip {
  font-size: 11px;
  color: var(--text-secondary);
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.data-dir-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 360px;
  padding: 3px 8px;
  border-radius: 5px;
  border: 1px solid var(--border);
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease;
}

.data-dir-chip:hover {
  border-color: var(--accent);
  color: var(--text-primary);
}

.data-dir-label {
  flex-shrink: 0;
  color: var(--text-muted);
}

.data-dir-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  direction: rtl;
  text-align: left;
}
</style>
