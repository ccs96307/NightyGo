// KaTrain's default trainer point-loss bands (katrain/config.json and gui/theme.py).
// Both scores are expected points from the player-to-move perspective.
export const POINT_LOSS_BANDS = [
  {minimum:12,  range:'≥12',    color:'#72216b', ink:'#ffffff'},
  {minimum:6,   range:'6–12',   color:'#cc0000', ink:'#ffffff'},
  {minimum:3,   range:'3–6',    color:'#e6661a', ink:'#16110b'},
  {minimum:1.5, range:'1.5–3',  color:'#f2f200', ink:'#171707'},
  {minimum:0.5, range:'0.5–1.5',color:'#abe62e', ink:'#102503'},
  {minimum:0,   range:'<0.5',   color:'#1e9600', ink:'#061900'},
];
export const TOP_MOVE_RING = '#0ac8fa';

export function candidateMark(rootLead, candidate, bestLoc, existingChild = false) {
  const known = Number.isFinite(rootLead) && Number.isFinite(candidate.scoreLead);
  const loss = known ? Math.max(0, rootLead - candidate.scoreLead) : null;
  const band = known ? POINT_LOSS_BANDS.find(item => loss >= item.minimum) : null;
  const best = candidate.loc === bestLoc;
  const tentative = candidate.visits < 25 && !best && !existingChild;
  return {loss, band, best, tentative};
}

export function formatPointLoss(loss) {
  // Keep a loss just below a band boundary consistent with the marker color.
  const rounded = loss.toFixed(1);
  const reachesNextBand = POINT_LOSS_BANDS.some(band => band.minimum === Number(rounded) && loss < band.minimum);
  return (reachesNextBand ? '<' : '') + rounded;
}

export function drawCandidateMark(ctx, x, y, step, dpr, candidate, rank, mark) {
  if (!mark.band) return;
  const radius = step * (mark.tentative ? .32 : .46);
  ctx.save();
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.fillStyle = mark.band.color;
  ctx.globalAlpha = mark.tentative ? .62 : 1;
  ctx.fill();
  ctx.globalAlpha = 1;
  ctx.strokeStyle = 'rgba(26,31,37,.55)';
  ctx.lineWidth = Math.max(dpr * .8, step * .027);
  ctx.stroke();
  if (mark.best) {
    ctx.beginPath();
    ctx.arc(x, y, radius - ctx.lineWidth, 0, 2 * Math.PI);
    ctx.lineWidth = Math.max(dpr * 1.6, step * .065);
    ctx.strokeStyle = TOP_MOVE_RING;
    ctx.stroke();
  }
  if (!mark.tentative) {
    const cellWidth = step / dpr;
    const compact = cellWidth < 27;
    // KaTrain omits the percent sign on close intersections so that the decimal stays readable.
    const rate = (candidate.winrate * 100).toFixed(1);
    const value = compact ? String(rank) : cellWidth < 40 ? rate : rate + '%';
    ctx.font = '750 ' + Math.min(dpr * (compact ? 16 : 20), step * (compact ? .53 : .35)) + 'px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = mark.band.ink;
    ctx.fillText(value, x, y, radius * 1.78);
  }
  ctx.restore();
}
