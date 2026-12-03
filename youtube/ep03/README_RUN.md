# 歯科AIラボ（@zero_admin_dr）新エピソード自動制作ガイド

`C:\zero_admin_dr\youtube\pipeline\run_episode.py` を使い、台本設定ファイル（`episode_config.json`）を差し替えるだけで **音声合成・OBS自動録画・本編MP4合成・サムネイル生成・縦型ショート3本生成** を一貫実行できます。

> **安全設計**:
> - すべての音声・画像・中間ファイル・最終MP4は Windows「コントロールされたフォルダーアクセス」対策として `%USERPROFILE%\Downloads\dr_pipeline_staging` を経由してから各エピソードの `main\` および `shorts\` フォルダへ安全に移動されます。
> - 既存の `C:\zero_admin_dr\youtube\ep01` および `C:\zero_admin_dr\youtube\ep02` は読み取り専用保護されており、本パイプラインから変更されることはありません。

---

## 新エピソード作成の 3 ステップ

### ステップ 1：フォルダをコピーする
`C:\zero_admin_dr\youtube\ep03` を丸ごとコピーし、新しいエピソード番号のフォルダを作成します（例：`ep04`）。

```powershell
Copy-Item -Path C:\zero_admin_dr\youtube\ep03 -Destination C:\zero_admin_dr\youtube\ep04 -Recurse
```

※ 専用のアニメーション付きステージ画面を使いたい場合は、同フォルダ（または `main\` 配下）に `stage_<episode_id>.html`（例：`stage_ep4.html`）を配置すると自動で優先使用されます。未配置の場合は `narration_segments` から自動で 1920x1080 スライド HTML が生成されます。

---

### ステップ 2：`episode_config.json` を編集する
新フォルダ内の `episode_config.json` を開き、以下の項目を新エピソード用に差し替えます。

| キー | 内容 |
| --- | --- |
| `episode_id` | エピソード識別子（例：`"ep4"`）※出力ファイル名・OBSシーン名に使用 |
| `title` | 動画タイトル |
| `voice` | 既定は `speaker_id: 13`（青山龍星 ノーマル）・`speed_scale: 1.08` |
| `thumbnail` | サムネイル上段 `sub_copy`（アンバー）・下段 `main_copy`（白＋`highlight_text` エメラルド強調） |
| `narration_segments` | チャプターごとのナレーション配列（VOICEVOX 読み上げ＆SRT 字幕自動同期） |
| `shorts` | 縦型ショート 3 本分の設定（`short_id` / `hook_line1` / `hook_line2` / `source_time_range` / `narration_text`） |

編集後、まずはドライランで JSON バリデーションと出力計画を確認します。

```powershell
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step all --dry-run
```

---

### ステップ 3：`run_episode.py` を実行する

#### 全工程を一括実行（VOICEVOX / OBS は未起動なら自動起動）
```powershell
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step all
```

#### 工程ごとに個別実行したい場合
```powershell
# 1. 音声WAV + SRT字幕 + チャプター時刻JSON のみ生成
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step voice

# 2. OBS自動録画のみ実行（main\<ep_id>_raw_screen.mp4 を出力）
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step record

# 3. 本編MP4合成（字幕焼き込み）+ サムネイルPNG生成のみ実行
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step compose

# 4. 縦型ショート動画（1080x1920 セーフゾーン準拠）3本を一括生成
python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step shorts
```

---

## 出力ファイル一覧（例：`ep03`）

- `main\ep3_voice_full.wav`（本編 VOICEVOX 音声）
- `main\ep3_subtitles.srt`（本編タイムスタンプ同期字幕）
- `main\ep3_chapters_timing.json`（チャプター開始・終了秒一覧）
- `main\ep3_raw_screen.mp4`（OBS 録画映像）
- `main\ep3_final_draft.mp4`（本編最終ドラフト MP4）
- `main\ep3_thumbnail.png`（1280x720 サムネイル）
- `shorts\<short_id>_vertical.mp4`（1080x1920 縦型ショート ×3 本、見出し PNG・WAV・SRT 含む）
