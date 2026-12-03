import wave, json
from pathlib import Path

with wave.open("voice.wav", "rb") as wf:
    sec = wf.getnframes() / float(wf.getframerate())

slides = [
    ["LIVE DEMO", "カルテ略語3行 → 30秒で3種類の実務ドキュメントを自動生成", ["① 院長確認用：算定・次回予約枠・説明漏れ防止チェックリスト", "② 患者様用：専門用語なしの治療計画書＆費用比較表（5年保証・66,000円自動反映）", "③ 3日後フォロー確認メッセージ：LINE・受付送信用の丁寧な定型ドラフト"]],
    ["PARADIGM SHIFT", "なぜAIを使っても楽にならないのか？｜単発チャット vs ひとりAI部署", ["単発利用：毎回『あなたは歯科医師です』と自費料金・保証をゼロから説明", "ひとりAI部署：医院のルールを1回だけ記憶させ、4つの専門部署を常駐配置", "院長の作業は『毎朝7:30〜7:45の15分承認』だけに集約"]],
    ["ARCHITECTURE", "『ひとりAI部署』を支える2つの仕組み", ["【中核頭脳】医院コンテキスト文書（料金表・保証・説明トーン・医療広告GL禁止事項）", "1. 臨床・説明部署 ／ 2. 教育・マニュアル部署", "3. 学術・論文部署 ／ 4. 広報・掲示部署"]],
    ["DEMO ① 臨床・説明部署", "匿名カルテメモ3行からの自動出力プレビュー（個人情報入力ゼロ）", ["セラミックインレー（推奨）：66,000円税込・5年保証・二次むし歯リスク低減", "保険CAD/CAMインレー（約4,000〜5,000円）・保険CR（約1,500〜2,500円）と自動比較", "そのまま目を通して微修正・PDF化するだけで患者様説明が完了"]],
    ["DEMO ② 教育・論文部署", "新人スタッフ教育SOP＆英語論文30秒データベース化", ["教育部署：箇条書きから手順書(SOP)・NG/OK比較・理解度3問ミニテストを生成", "論文部署：英語アブストラクトを30秒でPICO構造化＆スプレッドシート貼付用1行データ化"]],
    ["GAS AUTOMATION", "Googleスプレッドシート × GAS による『毎朝7:30・15分承認』", ["朝7:30タイマー実行：本日の『要判断』タスクとAI作成ドラフトだけが自動メール配信", "朝7:30〜7:45の15分間で内容を確認してOKを出すだけ"]],
    ["SUMMARY & FREE GIFT", "今日から始める『ひとりAI部署』3ステップ", ["STEP 1：自院のルールをまとめた『医院コンテキスト文書』を作る", "STEP 2：4つの専門部署プロンプトを固定登録する", "STEP 3：概要欄の公式LINEから無料ロードマップを受け取り、第3章プロンプトを1つ試す"]]
]

tpl = """<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8"><style>
body{margin:0;background:#0b1120;color:#f8fafc;font-family:Meiryo,sans-serif;display:flex;flex-direction:column;height:100vh;overflow:hidden}
.top{background:#111827;padding:16px 36px;border-bottom:1px solid #1e293b;display:flex;justify-content:space-between;font-size:18px}
.main{flex:1;display:flex;align-items:center;justify-content:center;padding:40px}
.box{max-width:1360px;width:100%;background:#1e293b;border:2px solid #10b981;border-radius:16px;padding:44px}
.tag{display:inline-block;background:#10b981;color:#052e16;font-weight:700;padding:4px 14px;border-radius:6px;margin-bottom:16px}
h1{font-size:36px;margin:0 0 24px}ul{font-size:24px;line-height:1.9;color:#e2e8f0}
.bar{height:6px;background:#1e293b}.fill{height:100%;background:#10b981;width:0}
</style></head><body>
<div class="top"><span style="color:#10b981;font-weight:700">歯科AIラボ｜ひとりAI部署（@zero_admin_dr）</span><span id="tm">0:00</span></div>
<div class="main"><div class="box"><div class="tag" id="tg"></div><h1 id="tt"></h1><ul id="ul"></ul></div></div>
<div class="bar"><div class="fill" id="pf"></div></div>
<script>
const T = __SEC__, S = __DATA__, AT = [0, 0.08, 0.24, 0.44, 0.66, 0.79, 0.90], t0 = performance.now();
setInterval(() => {
  const e = (performance.now() - t0) / 1000, r = Math.min(e / T, 1);
  document.getElementById("pf").style.width = (r * 100) + "%";
  document.getElementById("tm").textContent = Math.floor(e / 60) + ":" + String(Math.floor(e % 60)).padStart(2, "0");
  let i = 0; for (let k = 0; k < AT.length; k++) if (r >= AT[k]) i = k;
  const c = S[i];
  document.getElementById("tg").textContent = c[0];
  document.getElementById("tt").textContent = c[1];
  document.getElementById("ul").innerHTML = c[2].map(x => "<li>" + x + "</li>").join("");
}, 250);
</script></body></html>"""

html = tpl.replace("__SEC__", f"{sec:.2f}").replace("__DATA__", json.dumps(slides, ensure_ascii=False))
Path("demo_stage.html").write_text(html, encoding="utf-8")
print("HTML_CREATED_OK")
