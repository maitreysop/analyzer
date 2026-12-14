/**
 * Thin API client over the analyzer JSON endpoints.
 *
 * The Flask backend is API-only; every piece of dashboard data comes
 * from here, so the frontend can also run against `npm run dev` with
 * Vite's proxy pointing at the Flask server.
 */

async function getJson(url) {
  const response = await fetch(url);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.error || `${response.status} ${response.statusText}`);
  }
  return body;
}

/** @returns {Promise<string[]>} the provider's symbol universe */
export function fetchSymbols() {
  return getJson("/api/stocks/symbols").then((b) => b.symbols);
}

/** @returns {Promise<object[]>} one analysis dict per symbol */
export function fetchScan(stress = 0) {
  return getJson(`/api/stocks/scan?stress=${stress}`).then((b) => b.analyses);
}

/** @returns {Promise<object>} advances/declines summary */
export function fetchBreadth() {
  return getJson("/api/stocks/breadth").then((b) => b.breadth);
}

/** @returns {Promise<object>} global macro-stress metrics */
export function fetchStress() {
  return getJson("/api/stocks/stress").then((b) => b.stress);
}

/**
 * Raw OHLCV candles for one symbol, oldest first, normalized to the
 * shape lightweight-charts expects (`time` instead of `date`).
 * @param {string} symbol
 * @param {number} [days]
 * @returns {Promise<{time: string, open: number, high: number, low: number, close: number, volume: number}[]>}
 */
export function fetchHistory(symbol, days) {
  const query = days ? `?days=${days}` : "";
  return getJson(
    `/api/stocks/history/${encodeURIComponent(symbol)}${query}`,
  ).then((b) =>
    b.candles.map((c) => ({
      time: c.date,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
      volume: c.volume,
    })),
  );
}

/** Project the channel midline onto each candle time for charting. */
export function channelOverlay(analysis, candles) {
  if (!analysis || !analysis.channel) return null;
  const { slope, intercept } = analysis.channel;
  const start = analysis.channel.start ?? 0;
  return candles.map((candle, i) => ({
    time: candle.time,
    value: slope * (start + i) + intercept,
  }));
}
