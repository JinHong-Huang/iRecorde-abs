<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { MonitorClient, type MonitorSnapshot } from '../api/client'

const canvasRef = ref<HTMLCanvasElement | null>(null)
const snap = ref<MonitorSnapshot | null>(null)
const wsOk = ref(false)
let client: MonitorClient | null = null

function drawHurstPlot(): void {
  const canvas = canvasRef.value
  const current = snap.value
  if (!canvas || !current) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const dpr = window.devicePixelRatio || 1
  const rect = canvas.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  canvas.width = Math.floor(rect.width * dpr)
  canvas.height = Math.floor(rect.height * dpr)

  ctx.save()
  ctx.scale(dpr, dpr)

  const w = rect.width
  const h = rect.height
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, w, h)

  const padL = 56
  const padR = 20
  const padT = 22
  const padB = 38
  const pw = Math.max(20, w - padL - padR)
  const ph = Math.max(20, h - padT - padB)

  const xs = current.hurst.log_scales
  const ys = current.hurst.log_statistics
  const fit = current.hurst.fit

  let xmin = xs.length ? Math.min(...xs) : 0
  let xmax = xs.length ? Math.max(...xs) : 1
  const fittedVals = fit ? [fit.slope * xmin + fit.intercept, fit.slope * xmax + fit.intercept] : []
  const allY = [...ys, ...fittedVals]
  let ymin = allY.length ? Math.min(...allY) : 0
  let ymax = allY.length ? Math.max(...allY) : 1

  const xPad = Math.max((xmax - xmin) * 0.08, 0.06)
  const yPad = Math.max((ymax - ymin) * 0.1, 0.06)
  xmin -= xPad
  xmax += xPad
  ymin -= yPad
  ymax += yPad

  const toX = (v: number) => padL + ((v - xmin) / (xmax - xmin)) * pw
  const toY = (v: number) => padT + ph - ((v - ymin) / (ymax - ymin)) * ph

  // Grid & ticks
  ctx.strokeStyle = '#e2e8f0'
  ctx.lineWidth = 1
  ctx.fillStyle = '#64748b'
  ctx.font = '11px ui-monospace, monospace'
  for (let i = 0; i <= 4; i++) {
    const gx = padL + (i / 4) * pw
    ctx.beginPath()
    ctx.moveTo(gx, padT)
    ctx.lineTo(gx, padT + ph)
    ctx.stroke()
    ctx.textAlign = 'center'
    ctx.textBaseline = 'top'
    ctx.fillText((xmin + (i / 4) * (xmax - xmin)).toFixed(2), gx, padT + ph + 6)

    const gy = padT + ph - (i / 4) * ph
    ctx.beginPath()
    ctx.moveTo(padL, gy)
    ctx.lineTo(padL + pw, gy)
    ctx.stroke()
    ctx.textAlign = 'right'
    ctx.textBaseline = 'middle'
    ctx.fillText((ymin + (i / 4) * (ymax - ymin)).toFixed(2), padL - 6, gy)
  }

  ctx.strokeStyle = '#94a3b8'
  ctx.strokeRect(padL, padT, pw, ph)

  // Scatter points
  ctx.fillStyle = '#2458a6'
  for (let i = 0; i < xs.length; i++) {
    ctx.beginPath()
    ctx.arc(toX(xs[i]), toY(ys[i]), 3, 0, Math.PI * 2)
    ctx.fill()
  }

  // Fit line
  if (fit && xs.length >= 2) {
    const x0 = xs[0]
    const x1 = xs[xs.length - 1]
    ctx.strokeStyle = '#dc2626'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(toX(x0), toY(fit.slope * x0 + fit.intercept))
    ctx.lineTo(toX(x1), toY(fit.slope * x1 + fit.intercept))
    ctx.stroke()
  }

  ctx.restore()
}

watch(snap, () => drawHurstPlot(), { deep: true })

onMounted(() => {
  client = new MonitorClient(
    (s) => {
      snap.value = s
    },
    (ok) => {
      wsOk.value = ok
    },
  )
  client.connect()
})

onUnmounted(() => {
  client?.close()
})
</script>

<template>
  <div class="mon-shell">
    <div class="mon-header card">
      <div>
        <h2>TCIPA 实时监控分屏</h2>
        <div class="sub mono">
          状态: {{ snap?.state ?? '--' }} ·
          被试: {{ snap?.participant?.name ?? '未开始' }} ·
          第 {{ snap?.page_number ?? 0 }} 页 ·
          WS: <span :class="wsOk ? 'ok' : 'err'">{{ wsOk ? '已连接' : '重连中' }}</span>
        </div>
      </div>
      <div class="kpi-strip">
        <div class="m-kpi">
          <span>已完成</span>
          <strong class="mono">{{ snap?.stats.total_trials ?? 0 }} 题</strong>
        </div>
        <div class="m-kpi">
          <span>正确率</span>
          <strong class="mono">{{ snap?.stats.accuracy_pct?.toFixed(1) ?? '0.0' }}%</strong>
        </div>
        <div class="m-kpi">
          <span>平均 RT</span>
          <strong class="mono">{{ ((snap?.stats.mean_rt_seconds ?? 0) * 1000).toFixed(1) }} ms</strong>
        </div>
        <div class="m-kpi">
          <span>Hurst H ({{ snap?.hurst.fit_method ?? 'L2' }})</span>
          <strong class="mono">{{ snap?.hurst.fit ? snap.hurst.fit.slope.toFixed(4) : '--' }}</strong>
        </div>
        <div class="m-kpi">
          <span>R² / MSE</span>
          <strong class="mono">
            {{ snap?.hurst.fit?.r2 !== null && snap?.hurst.fit?.r2 !== undefined ? snap.hurst.fit.r2.toFixed(4) : '--' }}
            /
            {{ snap?.hurst.mse !== null && snap?.hurst.mse !== undefined ? snap.hurst.mse.toFixed(5) : '--' }}
          </strong>
        </div>
      </div>
    </div>

    <div class="mon-grid">
      <section class="card plot-card">
        <div class="sec-head">
          <h3>在线修正 R/S 双对数拟合 (log10(m) vs log10(R/S))</h3>
          <span class="mono sec-sub">
            m={{ snap?.hurst.count ?? 0 }} · 有效点={{ snap?.hurst.points ?? 0 }} · MAE={{ snap?.hurst.mae?.toFixed(5) ?? '--' }}
          </span>
        </div>
        <canvas ref="canvasRef" class="hurst-canvas" />
      </section>

      <section class="card trig-card">
        <div class="sec-head">
          <h3>硬件打标实时事件流</h3>
          <span class="mono sec-sub">
            {{ snap?.trigger.mode ?? 'off' }} · 发送 {{ snap?.trigger.stats.sent ?? 0 }} · 保护跳过 {{ snap?.trigger.stats.throttled ?? 0 }}
          </span>
        </div>
        <div class="event-list mono">
          <div
            v-for="(ev, idx) in (snap?.trigger.recent_events ?? []).slice().reverse()"
            :key="idx"
            class="ev-row"
          >
            <span class="ev-time">{{ ev.time }}</span>
            <span class="ev-code">T{{ ev.code }}</span>
            <span class="ev-label">{{ ev.label }}</span>
            <span class="ev-st" :class="ev.status">{{ ev.status }}</span>
          </div>
          <div v-if="!snap?.trigger.recent_events?.length" class="empty">暂无打标事件</div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.mon-shell {
  max-width: 1280px;
  margin: 0 auto;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.mon-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
}

.mon-header h2 {
  margin: 0 0 4px;
  font-size: 18px;
}

.sub {
  font-size: 12px;
  color: var(--text-sub);
}

.sub .ok {
  color: var(--success);
  font-weight: 700;
}

.sub .err {
  color: var(--danger);
  font-weight: 700;
}

.kpi-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.m-kpi {
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11px;
  color: var(--text-sub);
}

.m-kpi strong {
  font-size: 15px;
  color: var(--text-main);
}

.mon-grid {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 16px;
}

@media (max-width: 900px) {
  .mon-grid {
    grid-template-columns: 1fr;
  }
}

.sec-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 10px;
}

.sec-head h3 {
  margin: 0;
  font-size: 14px;
}

.sec-sub {
  font-size: 11px;
  color: var(--text-sub);
}

.hurst-canvas {
  width: 100%;
  height: 360px;
  display: block;
  border: 1px solid var(--border);
  border-radius: 6px;
}

.event-list {
  height: 360px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
}

.ev-row {
  display: grid;
  grid-template-columns: 88px 46px 1fr 78px;
  gap: 8px;
  align-items: center;
  padding: 5px 8px;
  border-radius: 5px;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
}

.ev-code {
  font-weight: 700;
  color: var(--primary);
}

.ev-st {
  text-align: center;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 11px;
}

.ev-st.sent {
  background: #dcfce7;
  color: #166534;
}

.ev-st.throttled {
  background: #fef3c7;
  color: #92400e;
}

.ev-st.error {
  background: #fee2e2;
  color: #991b1b;
}

.ev-st.off,
.ev-st.disconnected {
  background: #e2e8f0;
  color: #475569;
}

.empty {
  color: var(--text-muted);
  padding: 20px;
  text-align: center;
}
</style>
