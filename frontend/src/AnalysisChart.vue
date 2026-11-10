<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ChartSpec } from './types'

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])
const props = defineProps<{ spec: ChartSpec }>()
const host = ref<HTMLDivElement>()
let chart: echarts.ECharts | undefined
let observer: ResizeObserver | undefined

function draw() {
  if (!chart) return
  chart.setOption({
    color: ['#26765b', '#d7a34c', '#669da0'],
    tooltip: { trigger: 'axis', renderMode: 'richText' },
    legend: { bottom: 0 },
    grid: { top: 24, right: 20, bottom: 65, left: 72, containLabel: true },
    xAxis: { type: 'category', data: props.spec.x, axisLine: { lineStyle: { color: '#cbd5ce' } }, axisLabel: { color: '#66776d', hideOverlap: true } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#edf1eb' } }, axisLabel: { color: '#66776d' } },
    series: props.spec.series.map(series => ({ ...series, type: props.spec.type === 'line' ? 'line' : 'bar', smooth: false, barMaxWidth: 48, itemStyle: { borderRadius: [4, 4, 0, 0] } })),
  }, true)
}

onMounted(() => {
  if (!host.value) return
  chart = echarts.init(host.value)
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(host.value)
  draw()
})
watch(() => props.spec, draw, { deep: true })
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose() })
</script>

<template>
  <section class="chart-card">
    <h3>{{ spec.title }}</h3>
    <div ref="host" class="chart" role="img" :aria-label="spec.title" />
  </section>
</template>
