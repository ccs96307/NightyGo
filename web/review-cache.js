/** Checkpoint only completed evaluations, not SGF nodes, model bytes or live trees. */
import {reviewFrames} from './sgf-position.js';
import {APP_VERSION} from './version.js';

const STORAGE_KEY = 'ng.review-cache.v1';
const BATCH_SIZE = 4;
const validRate = value => Number.isFinite(value) && value >= 0 && value <= 1;

export function reviewScope({props}, modelId, modelVersion, gpu, profile) {
  return JSON.stringify([APP_VERSION, modelId, modelVersion, gpu, profile,
    props.SZ, props.KM, props.RU, props.HA]);
}

async function prefixKey(previous, toPlay, events) {
  // History matters for ko and passes. Extend the previous digest only with
  // this node's events, not the full record or its comments and variations.
  const text = previous + JSON.stringify([toPlay, events]);
  if (!globalThis.crypto?.subtle) {
    // Insecure origins may lack Web Crypto. Keep only short exact keys in RAM.
    return text.length <= 2048 ? text : null;
  }
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('');
}

export class ReviewBatchError extends Error {}

export class ReviewCache {
  constructor(storage, limit = 2048) {
    this.limit = limit;
    this.rates = new Map();
    this.dirty = 0;
    try {
      this.storage = storage === undefined ? globalThis.localStorage : storage;
      const raw = this.storage?.getItem(STORAGE_KEY);
      if (!raw || raw.length > 256 * 1024) return;
      const entries = JSON.parse(raw);
      if (!Array.isArray(entries)) return;
      for (const entry of entries.slice(-limit)) {
        if (Array.isArray(entry) && typeof entry[0] === 'string'
            && /^[0-9a-f]{64}$/.test(entry[0]) && validRate(entry[1])) {
          this.rates.set(entry[0], entry[1]);
        }
      }
    } catch { /* Private browsing and corrupt checkpoints must not block reviews. */ }
  }

  flush() {
    if (!this.dirty || !this.storage) return;
    this.dirty = 0;
    try {
      this.storage.setItem(STORAGE_KEY, JSON.stringify([...this.rates]));
    } catch {
      this.storage = null; // Quota or policy: continue in memory.
    }
  }

  remember(key, rate) {
    if (!key) return;
    this.rates.delete(key);
    this.rates.set(key, rate);
    if (this.rates.size > this.limit) this.rates.delete(this.rates.keys().next().value);
  }

  async *samples(line, scope, evaluate, isCurrent = () => true, width = BATCH_SIZE) {
    // Old workers accept four frames; only use B8 after a capability handshake.
    const limit = width === 8 ? 8 : BATCH_SIZE;
    let prefix = scope, offset = 0;
    const pending = [];
    const runBatch = async () => {
      const results = await evaluate(pending.map(({moves, toPlay}) => ({moves, toPlay})), pending[0].move);
      if (!isCurrent()) return [];
      if (!Array.isArray(results) || results.length !== pending.length
          || pending.some((_, i) => !validRate(results[i]?.whiteWinrate))) {
        throw new ReviewBatchError('Incomplete KataGo review batch');
      }
      // Commit atomically only after the whole batch returned for this session.
      const completed = pending.map(({key, index, move, visible}, i) => {
        const wr = results[i].whiteWinrate;
        this.remember(key, wr);
        return {index, move, visible, wr, cached:false};
      });
      if (globalThis.crypto?.subtle && this.storage) {
        this.dirty += pending.length;
        if (this.dirty >= 16) this.flush();
      }
      pending.length = 0;
      return completed;
    };
    try {
      for (const {index, move, visible, toPlay, moves} of reviewFrames(line)) {
        if (!isCurrent()) return;
        if (prefix) prefix = await prefixKey(prefix, toPlay, moves.slice(offset));
        if (!isCurrent()) return;
        offset = moves.length;
        const wr = this.rates.get(prefix);
        if (wr !== undefined) {
          if (pending.length) yield* await runBatch();
          if (!isCurrent()) return;
          this.remember(prefix, wr);
          yield {index, move, visible, wr, cached:true};
        } else {
          // reviewFrames reuses one growing array; snapshot only pending misses.
          pending.push({key:prefix, index, move, visible, toPlay, moves:moves.slice()});
          if (pending.length === limit) yield* await runBatch();
        }
      }
      if (pending.length && isCurrent()) yield* await runBatch();
    } finally {
      this.flush();
    }
  }
}
