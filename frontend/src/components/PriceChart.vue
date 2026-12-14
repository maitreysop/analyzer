<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import { createChart, CandlestickSeries, LineSeries } from "lightweight-charts";

const props = defineProps({
  candles: { type: Array, default: () => [] },
  channel: { type: Object, default: null },
  bands: { type: Boolean, default: true },
});

const el = ref(null);
let chart = null;
let candleSeries = null;
let midSeries = null;
let upperSeries = null;
let lowerSeries = null;
let resizeObserver = null;

function overlay(slope, intercept, offset, shift) {
  return props.candles.map((c, i) => ({
    time: c.time,
    value: slope * (i + offset) + intercept + (shift || 0),
  }));
}

function render() {
  if (!chart) return;
  // lightweight-charts requires { time, open, high, low, close }; the
  // api client normalizes this, but guard anyway so a bad payload
  // surfaces as an empty chart, not a crashed watcher.
  const valid = props.candles.every((c) => typeof c.time === "string");
  candleSeries.setData(valid ? props.candles : []);
  if (props.channel) {
    const { slope, intercept, std } = props.channel;
    // the channel is fitted over exactly this candle window
    const offset = 0;
    midSeries.setData(overlay(slope, intercept, offset, 0));
    if (props.bands) {
      upperSeries.setData(overlay(slope, intercept, offset, 2 * std));
      lowerSeries.setData(overlay(slope, intercept, offset, -2 * std));
    } else {
      upperSeries.setData([]);
      lowerSeries.setData([]);
    }
  } else {
    midSeries.setData([]);
    upperSeries.setData([]);
    lowerSeries.setData([]);
  }
  chart.timeScale().fitContent();
}

onMounted(() => {
  chart = createChart(el.value, {
    autoSize: true,
    layout: {
      background: { color: "#1c2a33" },
      textColor: "#90a4ae",
      attributionLogo: false, // hide the TradingView logo watermark
    },
    grid: {
      vertLines: { color: "#263238" },
      horzLines: { color: "#263238" },
    },
  });
  candleSeries = chart.addSeries(CandlestickSeries, {
    upColor: "#26a69a",
    downColor: "#ef5350",
    wickUpColor: "#26a69a",
    wickDownColor: "#ef5350",
    borderVisible: false,
  });
  const line = (color, width, dashed) =>
    chart.addSeries(LineSeries, {
      color,
      lineWidth: width,
      lineStyle: dashed ? 2 : 0,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
  midSeries = line("#42a5f5", 2, false);
  upperSeries = line("#78909c", 1, true);
  lowerSeries = line("#78909c", 1, true);
  render();
  resizeObserver = new ResizeObserver(() => chart.applyOptions({}));
  resizeObserver.observe(el.value);
});

onBeforeUnmount(() => {
  resizeObserver?.disconnect();
  chart?.remove();
  chart = null;
});

watch(() => [props.candles, props.channel], render, { deep: false });
</script>

<template>
  <div ref="el" class="chart"></div>
</template>

<style scoped>
.chart {
  width: 100%;
  height: 380px;
}
</style>
