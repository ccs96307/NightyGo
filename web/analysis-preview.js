// A display-only LRU. A hit must never skip an engine request or contribute
// visits to the actual tree. Equal stones alone do not imply equal ko history.
export function previewKey({modelId, version, gpu, size, rules, handicap, moves, toPlay,
                            komi, visits, maxSearchTimeMs}) {
  if (!Number.isFinite(komi) || moves.length > 4096) return null;
  const history = moves.map(({op, color, loc}) => [op ?? color, loc]);
  const key = JSON.stringify([modelId, version, gpu, size, rules, handicap, history,
    toPlay, komi, visits, maxSearchTimeMs]);
  return key.length <= 32768 ? key : null;
}

export class AnalysisPreviews {
  #recent = new Map();

  get(key) {
    const snapshot = this.#recent.get(key);
    if (snapshot) this.put(key, snapshot);
    return snapshot;
  }

  put(key, snapshot) {
    if (!key || !snapshot.candidates.length || !snapshot.rootVisits) return;
    // postMessage already cloned the engine data. Rendering only reads it.
    this.#recent.delete(key);
    this.#recent.set(key, snapshot);
    if (this.#recent.size > 32) this.#recent.delete(this.#recent.keys().next().value);
  }

  clear() { this.#recent.clear(); }
}
