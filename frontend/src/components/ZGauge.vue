<script setup>
/**
 * Horizontal −3σ…+3σ gauge with the current z-score marked.
 * Pure CSS — the position is a linear map of z onto the strip.
 */
import { computed } from "vue";

const props = defineProps({
  z: { type: Number, default: 0 },
});

const PIVOT = -1.5;
const PANIC = -1.1;
const MOM_LO = 0.05;
const MOM_HI = 0.7;

const pct = computed(() => ((Math.max(-3, Math.min(3, props.z)) + 3) / 6) * 100);

const zone = computed(() => {
  const z = props.z;
  if (z <= PIVOT) return { label: "SNIPER PIVOT", cls: "sniper" };
  if (z <= PANIC) return { label: "SNIPER PANIC", cls: "panic" };
  if (z >= MOM_LO && z <= MOM_HI) return { label: "MOMENTUM ZONE", cls: "momentum" };
  return { label: "NEUTRAL", cls: "neutral" };
});
</script>

<template>
  <div class="gauge">
    <div class="strip">
      <div class="zone sniper-zone"></div>
      <div class="zone momentum-zone"></div>
      <div class="zero"></div>
      <div class="marker" :style="{ left: pct + '%' }">
        <span class="z-value">{{ z.toFixed(2) }}σ</span>
      </div>
    </div>
    <div class="labels">
      <span>−3σ</span>
      <span class="zone-label" :class="zone.cls">{{ zone.label }}</span>
      <span>+3σ</span>
    </div>
  </div>
</template>

<style scoped>
.gauge {
  margin-top: 14px;
}
.strip {
  position: relative;
  height: 14px;
  background: #263238;
  border-radius: 7px;
  overflow: visible;
}
.zone {
  position: absolute;
  top: 0;
  height: 100%;
}
.sniper-zone {
  left: 0;
  width: 25%; /* −3σ…−1.5σ */
  background: rgba(239, 83, 80, 0.35);
  border-radius: 7px 0 0 7px;
}
.momentum-zone {
  left: 50.8%; /* +0.05σ…+0.7σ */
  width: 10.8%;
  background: rgba(38, 166, 154, 0.35);
}
.zero {
  position: absolute;
  left: 50%;
  top: -3px;
  height: 20px;
  width: 2px;
  background: #b0bec5;
}
.marker {
  position: absolute;
  top: -6px;
  transform: translateX(-50%);
  width: 4px;
  height: 26px;
  background: #eceff1;
  border-radius: 2px;
}
.z-value {
  position: absolute;
  top: -20px;
  left: 50%;
  transform: translateX(-50%);
  font-size: 0.8rem;
  font-weight: 700;
  white-space: nowrap;
}
.labels {
  display: flex;
  justify-content: space-between;
  color: #90a4ae;
  font-size: 0.75rem;
  margin-top: 6px;
}
.zone-label {
  font-weight: 700;
}
.zone-label.sniper {
  color: #ef5350;
}
.zone-label.panic {
  color: #ff8a65;
}
.zone-label.momentum {
  color: #26a69a;
}
.zone-label.neutral {
  color: #90a4ae;
}
</style>
