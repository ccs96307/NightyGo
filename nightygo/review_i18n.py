"""Translations for the desktop review timeline."""

ROWS = (
    ("{count} cached", "{count} cached", "沿用 {count} 個快取局面", "复用 {count} 个缓存局面",
     "{count} 局面を再利用", "캐시된 {count}개 국면 사용"),
    ("Move {number} · White win rate {rate:.1f}%", "Move {number} · White win rate {rate:.1f}%",
     "第 {number} 手 · 白方勝率 {rate:.1f}%", "第 {number} 手 · 白方胜率 {rate:.1f}%",
     "{number} 手目 · 白の勝率 {rate:.1f}%", "{number}수 · 백 승률 {rate:.1f}%"),
    ("Move {number} · Win-rate swing {swing:.1f} pp", "Move {number} · Win-rate swing {swing:.1f} pp",
     "第 {number} 手 · 勝率變化 {swing:.1f} 個百分點", "第 {number} 手 · 胜率变化 {swing:.1f} 个百分点",
     "{number} 手目 · 勝率の変動 {swing:.1f} ポイント", "{number}수 · 승률 변화 {swing:.1f}%p"),
    ("No swing above 12 percentage points", "No swing above 12 percentage points",
     "沒有超過 12 個百分點的勝率變化", "没有超过 12 个百分点的胜率变化",
     "勝率の変動はすべて 12 ポイント以内です", "12%p 초과 승률 변화 없음"),
    ("Review stopped · {completed}/{total} positions", "Review stopped · {completed}/{total} positions",
     "覆盤已停止 · 已完成 {completed}/{total} 個局面", "复盘已停止 · 已完成 {completed}/{total} 个局面",
     "レビューを停止 · {completed}/{total} 局面", "복기 중지 · {completed}/{total} 국면"),
    ("No win rate returned for move {number}", "No win rate returned for move {number}",
     "第 {number} 手未取得勝率", "第 {number} 手未取得胜率",
     "{number} 手目の勝率を取得できませんでした", "{number}수의 승률을 가져오지 못했습니다"),
)
