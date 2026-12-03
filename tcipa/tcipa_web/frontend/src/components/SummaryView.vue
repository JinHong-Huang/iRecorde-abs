<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import type { SummaryPayload } from '../api/client'

defineProps<{
  summary: SummaryPayload
}>()

const emit = defineEmits<{
  (e: 'done'): void
}>()

function onKeyDown(evt: KeyboardEvent): void {
  if (evt.repeat) return
  if (evt.key === ' ' || evt.key === 'Enter' || evt.key === 'Escape') {
    evt.preventDefault()
    emit('done')
  }
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onUnmounted(() => window.removeEventListener('keydown', onKeyDown))
</script>

<template>
  <div class="sum-wrap">
    <div class="sum-card card">
      <div class="sum-head">
        <div>
          <span class="status-tag" :class="summary.status === 'completed' ? 'ok' : 'warn'">
            {{ summary.status === 'completed' ? '实验已完成' : '实验已中止（已完成试次已保存）' }}
          </span>
          <h2>实验结果摘要 · {{ summary.participant?.name || '被试' }}</h2>
        </div>
        <button class="btn btn-primary" type="button" @click="emit('done')">
          返回开始界面 (Space / Enter)
        </button>
      </div>

      <div class="kpi-grid">
        <div class="kpi">
          <span class="kpi-label">完成试次 / 页数</span>
          <span class="kpi-val mono">{{ summary.total_trials }} 题 / {{ summary.page_count }} 页</span>
        </div>
        <div class="kpi">
          <span class="kpi-label">总正确率</span>
          <span class="kpi-val mono">{{ summary.accuracy_pct.toFixed(1) }}%</span>
        </div>
        <div class="kpi">
          <span class="kpi-label">平均反应时 (RT)</span>
          <span class="kpi-val mono">{{ (summary.mean_rt_seconds * 1000).toFixed(1) }} ms</span>
        </div>
        <div class="kpi">
          <span class="kpi-label">在线 Hurst (H / R²)</span>
          <span class="kpi-val mono">
            {{ summary.hurst.fit ? `${summary.hurst.fit.slope.toFixed(3)} / ${summary.hurst.fit.r2?.toFixed(3) ?? '--'}` : '--' }}
          </span>
        </div>
      </div>

      <div class="two-col">
        <section class="sub-box">
          <h3>各决策分类表现</h3>
          <table class="tbl">
            <thead>
              <tr>
                <th>理想判决</th>
                <th>题数</th>
                <th>正确数</th>
                <th>正确率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="key in (['I', 'Y', 'N'] as const)" :key="key">
                <td class="mono"><strong>{{ key }}</strong></td>
                <td class="mono">{{ summary.per_decision[key].total }}</td>
                <td class="mono">{{ summary.per_decision[key].correct }}</td>
                <td class="mono">{{ summary.per_decision[key].accuracy_pct }}%</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="sub-box">
          <h3>硬件打标统计 ({{ summary.trigger.mode }})</h3>
          <div class="trig-stats mono">
            <div>已发送: <strong>{{ summary.trigger.stats.sent }}</strong></div>
            <div>间隔保护跳过: <strong>{{ summary.trigger.stats.throttled }}</strong></div>
            <div>发送异常: <strong>{{ summary.trigger.stats.error }}</strong></div>
            <div>未开启/离线: <strong>{{ summary.trigger.stats.skipped_off }}</strong></div>
          </div>

          <h3 style="margin-top: 14px">数据文件下载</h3>
          <div class="dl-links">
            <a
              v-for="(fname, label) in summary.files"
              :key="fname"
              class="btn btn-sm"
              :href="`/api/files/${encodeURIComponent(fname)}`"
              :download="fname"
            >
              下载 {{ label }} ({{ fname }})
            </a>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sum-wrap {
  max-width: 1020px;
  margin: 0 auto;
  padding: 28px 20px;
}

.sum-card {
  padding: 26px 28px;
}

.sum-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}

.sum-head h2 {
  margin: 6px 0 0;
  font-size: 20px;
}

.status-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}

.status-tag.ok {
  background: #dcfce7;
  color: #166534;
}

.status-tag.warn {
  background: #fef3c7;
  color: #92400e;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}

@media (max-width: 760px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.kpi-label {
  font-size: 12px;
  color: var(--text-sub);
}

.kpi-val {
  font-size: 18px;
  font-weight: 700;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}

@media (max-width: 760px) {
  .two-col {
    grid-template-columns: 1fr;
  }
}

.sub-box h3 {
  margin: 0 0 10px;
  font-size: 14px;
}

.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.tbl th,
.tbl td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
}

.trig-stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  font-size: 12px;
  padding: 10px 12px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 6px;
}

.dl-links {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
</style>
