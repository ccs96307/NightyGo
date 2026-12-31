// A cold browser can report no default adapter before its GPU process is ready.
// Probe the high-performance path used for analysis, then the browser default.
export async function requestGpuAdapter(gpu, pause = ms => new Promise(resolve => setTimeout(resolve, ms))) {
  let lastError;
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt) await pause(250);
    for (const options of [{powerPreference: 'high-performance'}, undefined]) {
      try {
        const adapter = await gpu.requestAdapter(options);
        if (adapter) return adapter;
      } catch (error) {
        lastError = error;
      }
    }
  }
  if (lastError) throw lastError;
  return null;
}
