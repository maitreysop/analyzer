<script setup>
import { computed, onMounted, ref } from "vue";
import {
  fetchBreadth,
  fetchHistory,
  fetchScan,
  fetchStress,
  fetchSymbols,
} from "./api.js";
import PriceChart from "./components/PriceChart.vue";
import ZGauge from "./components/ZGauge.vue";

const symbols = ref([]);
const selected = ref("");
const scan = ref([]);
const breadth = ref(null);
const stress = ref(null);
const candles = ref([]);
const error = ref("");
const loading = ref(false);

const selectedAnalysis = computed(
  () => scan.value.find((a) => a.symbol === selected.value) || null,
);

const channel = computed(() => {
  if (!selectedAnalysis.value) return null;
  return selectedAnalysis.value.channel;
});

function pctChange(row) {
  if (!row.last_close) return null;
  return ((row.price / row.last_close - 1) * 100).toFixed(2);
}

async function selectSymbol(symbol) {
  selected.value = symbol;
  loading.value = true;
  try {
    // exactly the 200-candle window the channel is fitted over
    candles.value = await fetchHistory(symbol, 200);
  } catch (exc) {
    error.value = exc.message;
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  try {
    const [syms, scanData, breadthData, stressData] = await Promise.all([
      fetchSymbols(),
      fetchScan(),
      fetchBreadth(),
      fetchStress(),
    ]);
    symbols.value = syms;
    scan.value = scanData;
    breadth.value = breadthData;
    stress.value = stressData;
    if (syms.length) await selectSymbol(syms[0]);
  } catch (exc) {
    error.value = exc.message;
  }
});
</script>

<template>
  <div class="wrap">
    <h1>analyzer · stock dashboard</h1>
    <p class="sub">
      Vue 3 + Vite frontend over the analyzer JSON API —
      <a href="/api/stocks/scan">/api/stocks/scan</a>
    </p>

    <div v-if="error" class="error">Error: {{ error }}</div>

    <div class="grid" v-else>
      <section class="panel full">
        <div class="controls">
          <label for="symbol"><strong>Symbol:</strong></label>
          <select
            id="symbol"
            :value="selected"
            @change="selectSymbol($event.target.value)"
          >
            <option v-for="sym in symbols" :key="sym" :value="sym">
              {{ sym }}
            </option>
          </select>
          <span v-if="loading" class="sub">loading…</span>
        </div>

        <p class="quote" v-if="selectedAnalysis">
          <strong>{{ selectedAnalysis.symbol }}</strong>
          ₹{{ selectedAnalysis.price.toFixed(2) }}
          <template v-if="selectedAnalysis.last_close">
            <span :class="selectedAnalysis.price >= selectedAnalysis.last_close ? 'up' : 'down'">
              {{ selectedAnalysis.price >= selectedAnalysis.last_close ? "▲" : "▼" }}
              {{ pctChange(selectedAnalysis) }}%
            </span>
          </template>
          <span v-if="selectedAnalysis.signal" class="chip" :class="selectedAnalysis.signal.name.toLowerCase()">
            {{ selectedAnalysis.signal.name }}
          </span>
          <span class="sub">{{ selectedAnalysis.signal?.reason }}</span>
        </p>

        <PriceChart :candles="candles" :channel="channel" />
        <ZGauge
          v-if="selectedAnalysis && selectedAnalysis.z_score !== null"
          :z="selectedAnalysis.z_score"
        />
      </section>

      <section class="panel" v-if="stress">
        <h2>Macro stress</h2>
        <p>
          Score: <strong>{{ stress.score.toFixed(2) }}</strong> —
          <span :class="stress.halted || stress.paused ? 'down' : 'up'">
            {{ stress.halted ? "HALT (stay flat)" : stress.paused ? "PAUSE (no new entries)" : "trading allowed" }}
          </span>
        </p>
        <table>
          <thead>
            <tr><th>Component</th><th class="num">z-score</th></tr>
          </thead>
          <tbody>
            <tr v-for="(z, name) in stress.components" :key="name">
              <td>{{ name }}</td>
              <td class="num">{{ z.toFixed(2) }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="panel" v-if="breadth">
        <h2>Market breadth</h2>
        <p>
          Advances <strong>{{ breadth.advances }}</strong> ·
          Declines <strong>{{ breadth.declines }}</strong> ·
          Unchanged <strong>{{ breadth.unchanged }}</strong>
        </p>
        <p>
          A/D ratio {{ breadth.ratio.toFixed(2) }} ·
          {{ breadth.pct.toFixed(0) }}% advancing —
          <span :class="breadth.is_healthy ? 'up' : 'down'">
            {{ breadth.is_healthy ? "healthy" : "not healthy" }}
          </span>
        </p>
      </section>

      <section class="panel full">
        <h2>Universe scan</h2>
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th class="num">Price</th>
              <th class="num">Chg %</th>
              <th class="num">z</th>
              <th>Crossover</th>
              <th class="num">Avg vol</th>
              <th>Signal</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in scan"
              :key="row.symbol"
              :class="{ selected: row.symbol === selected }"
              @click="selectSymbol(row.symbol)"
            >
              <td>{{ row.symbol }}</td>
              <td class="num">{{ row.price.toFixed(2) }}</td>
              <td class="num" :class="(pctChange(row) || 0) >= 0 ? 'up' : 'down'">
                {{ pctChange(row) === null ? "—" : (pctChange(row) > 0 ? "+" : "") + pctChange(row) }}
              </td>
              <td class="num">{{ row.z_score === null ? "—" : row.z_score.toFixed(2) }}</td>
              <td>{{ row.crossover ? "✔" : "" }}</td>
              <td class="num">{{ Math.round(row.avg_volume).toLocaleString() }}</td>
              <td>
                <span v-if="row.signal" class="chip" :class="row.signal.name.toLowerCase()">
                  {{ row.signal.name }}
                </span>
                <span v-else class="chip none">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>
  </div>
</template>
