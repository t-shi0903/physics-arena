# Autopilot — 不調の分析→対策→比較→採用を人の指示なしで回す（owner 2026-12-14）

オーナー：「こういう問題があるときはその都度分析して対策するのも自動化したい」。両チャンネル（Physics Arena /
Physics Lab 3D）に効く。

## 役割分担
| 段階 | 誰が | どこ |
|---|---|---|
| 再生の初動を30分ごとに記録 | GitHub Actions（Claude不要） | `early.py snapshot`（produce / produce-lab） |
| 不調の検出（描画版の不調・直近3本中2本不調・直近6本の急落・バズなし） | Actions | `autopilot.detect()` |
| 原因候補のスイッチ（lever）を選び、半分ずつ ON/OFF で出す | Actions | `autopilot.step()` → `assign()`（produce が描画直前に呼ぶ） |
| 勝ち負けの判定（公開~3時間後の伸び）→ 勝った設定を以後全部に固定 | Actions | `early.ab_decision()`、各腕6本で差なし→既定 |
| 負けた設定で予約済みの Short を作り直す（公開前のみ、1日2本まで、旧版は非公開で残す） | Actions | produce.yml 最終ステップ → ops-withdraw |
| **試せるスイッチが尽きた不調・バズなし** の原因分析と **新しい対策（新スイッチ）** の実装 | Claude 定期タスク（12時間ごと） | 下の手順 |

状態：`results/autopilot.json`（lab は `channels/lab/results/autopilot.json`）。一覧：`python pipeline/autopilot.py`。

## Claude 定期タスクの手順（todo が空なら何もしないで終わる）
1. `python pipeline/autopilot.py todo` と `PA_CHANNEL=lab python channels/lab/pipeline/autopilot.py todo`
   （lab は `bash pipeline/lab_root.sh` 後）を見る。両方 `[]` なら **すぐ終了**（使用量節約）。
2. todo の不調ごとに：`python pipeline/review.py` の「初動チェック」「自動対策」、不調動画と普通の動画の
   `videos/<id>/sheet.jpg`、Studio の「視聴を続けた」(early.py studio) を見て、原因の仮説を1つ決める
   （ANALYSIS_METHOD.md：別の説明を潰す）。**外部情報も必ず見る**（オーナー 2026-12-15）：`research/EXTERNAL.md` と
   `research/competitor_watch.md`、加えてその不調に絞った Web 検索を3回まで（YouTube 公式・分析会社・同ジャンルの
   伸びている競合）。外部の主張は仮説として自分のデータと照合し、EXTERNAL.md に1行足す。EXTERNAL.md に「候補 lever」
   として残っているものがあれば、それを先に実装してよい。
3. 仮説を **1つのスイッチ** として実装する：レンダラ側は `spec.<key>` を読む（無ければ今の動作）、タイトル等は
   `META_FN` に関数を足す。`autopilot.LEVERS` に登録（label は `<name>_ab`、arms[0]＝新しい側、default＝今の動作、
   channel、since）。画面の変更なら1本描画して確認、`python tests/flag_respect.py`。
4. todo からその項目を消す（`results/autopilot.json` の `todo`）。次の produce 実行で A/B が自動で始まる。
5. ANALYSIS.md に1行（何を疑い、何を試すか）。main に push。
6. plateau（バズなし）は内容の問題：新しいフォーマット/ネタは planner と同じ方針で、スイッチにできるもの
   （例：フック文の型、開始3秒の見せ方）だけここで作る。7日に1回まで。

## 人の確認が要るもの（自動ではしない）
動画の削除、**公開済み**動画の変更、投稿本数・時刻・長尺本数など計画の変更、お金がかかること。
→ ANALYSIS.md「オーナーへのお願い」と OWNER_TODO.md に書く。

## ルール
- オーナーが OK した改善は「手動開始テスト」（LEVERS の `manual=True`、`load()` で開始）。自動テストの上限2つには数えず、
  main は slot 2（4本ずつ交互）。3D 描画に効くものは `at_queue=True`（lab3dgen が並べる時に腕を決め、描画済みの項目には付けない）。
  2026-12-19：`qhook`（2D 問い＋約16秒）、`guess`（3D 予想の呼びかけ）。レポートに腕ごとのコメント/いいね per 1k も出る。
- 画面の変更は必ず lever（半分ずつ）で出す（CLAUDE.md）。同時に走る A/B は2つまで、交差配置（0番は1本ごと、
  1番は2本ごとに交互）なので効果を分けられる。
- 新チャンネルは公開 Short 5本までは判定しない（基準が無い）。
