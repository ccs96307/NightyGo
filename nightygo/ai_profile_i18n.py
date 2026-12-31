"""AI Studio controls and profile validation in the five NightyGo locales."""

PROFILE_ROWS = (
    ("AI search profile", "AI search profile", "AI 搜尋設定", "AI 搜索设置", "AI探索設定", "AI 탐색 설정"),
    ("Search budget", "Search budget", "搜尋次數", "搜索次数", "探索回数", "탐색 횟수"),
    ("Search time limit", "Search time limit", "搜尋時間上限", "搜索时间上限", "探索時間の上限", "탐색 제한 시간"),
    ("{visits} visits · {preset}", "{visits} visits · {preset}", "{visits} 次 · {preset}", "{visits} 次 · {preset}", "{visits} 回 · {preset}", "{visits}회 · {preset}"),
    ("Fast", "Fast", "快速", "快速", "高速", "빠르게"),
    ("Deep", "Deep", "深入", "深入", "詳細", "깊게"),
    ("{seconds} seconds", "{seconds} seconds", "{seconds} 秒", "{seconds} 秒", "{seconds} 秒", "{seconds}초"),
    ("Apply profile", "Apply profile", "套用設定", "应用设置", "設定を適用", "설정 적용"),
    ("Import JSON…", "Import JSON…", "匯入 JSON…", "导入 JSON…", "JSONを読み込む…", "JSON 가져오기…"),
    ("Apply and export JSON…", "Apply and export JSON…", "套用並匯出 JSON…", "应用并导出 JSON…", "適用してJSONに保存…", "적용 후 JSON 내보내기…"),
    ("AI profile applied.", "AI profile applied.", "已套用 AI 搜尋設定。", "已应用 AI 搜索设置。", "AI探索設定を適用しました。", "AI 탐색 설정을 적용했습니다."),
    ("AI profile applied and exported.", "AI profile applied and exported.", "已套用並匯出 AI 搜尋設定。", "已应用并导出 AI 搜索设置。", "AI探索設定を適用して保存しました。", "AI 탐색 설정을 적용하고 내보냈습니다."),
    ("Could not save the AI profile.", "Could not save the AI profile.", "無法儲存 AI 搜尋設定。", "无法保存 AI 搜索设置。", "AI探索設定を保存できません。", "AI 탐색 설정을 저장하지 못했습니다."),
    ("Could not open the AI profile.", "Could not open the AI profile.", "無法開啟 AI 設定檔。", "无法打开 AI 设置文件。", "AI設定ファイルを開けません。", "AI 설정 파일을 열지 못했습니다."),
    ("AI profile exceeds 64 KiB.", "AI profile exceeds 64 KiB.", "AI 設定檔超過 64 KiB。", "AI 设置文件超过 64 KiB。", "AI設定ファイルが64 KiBを超えています。", "AI 설정 파일이 64 KiB를 초과합니다."),
    ("The AI profile is not valid JSON.", "The AI profile is not valid JSON.", "AI 設定檔不是有效的 JSON。", "AI 设置文件不是有效的 JSON。", "AI設定ファイルが有効なJSONではありません。", "AI 설정 파일이 올바른 JSON이 아닙니다."),
    ("The AI profile must be a JSON object.", "The AI profile must be a JSON object.", "AI 設定檔必須是 JSON 物件。", "AI 设置文件必须是 JSON 对象。", "AI設定はJSONオブジェクトである必要があります。", "AI 설정은 JSON 객체여야 합니다."),
    ("Unsupported AI profile format or version.", "Unsupported AI profile format or version.", "不支援此 AI 設定檔格式或版本。", "不支持此 AI 设置文件格式或版本。", "このAI設定の形式またはバージョンには対応していません。", "지원하지 않는 AI 설정 형식 또는 버전입니다."),
    ("Search visits must be 32, 128, or 512.", "Search visits must be 32, 128, or 512.", "搜尋次數必須是 32、128 或 512。", "搜索次数必须为 32、128 或 512。", "探索回数は32、128、512のいずれかです。", "탐색 횟수는 32, 128, 512 중 하나여야 합니다."),
    ("Search time must be 5, 15, or 30 seconds.", "Search time must be 5, 15, or 30 seconds.", "搜尋時間必須是 5、15 或 30 秒。", "搜索时间必须为 5、15 或 30 秒。", "探索時間は5、15、30秒のいずれかです。", "탐색 시간은 5초, 15초, 30초 중 하나여야 합니다."),
)
