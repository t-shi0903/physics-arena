# オーナーにお願いしたい作業（手順書）

Claudeが代わりにできない作業だけを、ここに書きます。終わったらチャットで「できた」と伝えてください。

---
## ⑦ Facebook・Instagram の鍵を作り直す（2026-12-11、約5分）【✅ 2026-12-13 完了：原因は Meta 開発者アカウントのブロック。オーナーが認証して解除し、鍵はそのままで接続OK（ops-social-test の video=check で確認）】
2026-12-11 00:47 UTC 公開の Short（Matchday 4）から、Facebook/Instagram への転載が「Cannot call API for app … on behalf of user …」（鍵が無効）で失敗しています。
Claude アプリ内ブラウザの Facebook もログアウト状態でした（セキュリティでセッションが切れると、ページの鍵も無効になります）。YouTube には影響ありません。
1. Claude デスクトップアプリ内のブラウザで https://www.facebook.com にログイン（本人確認・警告が出たらその指示に従う）。
2. チャットで「ログインした」と伝える → Claude がグラフAPIエクスプローラで新しいページの鍵を作ります。
3. Claude が案内する画面で GitHub の `META_PAGE_TOKEN` を差し替える（鍵はチャットに貼らない）。
差し替え後、Claude が ops-social-test で試し投稿して確認します。

---
## ⑥ サムネのクリック率を測るAPIを有効にする（2026-12-10、約1分）【✅ 2026-12-10 完了】
サムネの自動実験（pipeline/thumbs.py）は動いています（12-07l の長尺でサムネが日替わりで切り替わり中）。勝ち負けを決めるクリック率を取るには、Google Cloud で「YouTube Reporting API」を1回オンにする必要があります。
1. YouTube用のGoogleアカウントで https://console.developers.google.com/apis/api/youtubereporting.googleapis.com/overview?project=943017862032 を開く。
2. 「有効にする」を押す。以上です（鍵や許可の作り直しは不要）。
有効にすると、次の collect（1日2回）が自動でレポートを申し込み、約2日後から過去30日分を含めてデータが届きます。

---
## ⑤ Facebook・Instagram にも自動投稿する準備（2026-12-09 オーナー了承「そっちで全部やって」）【✅ 2026-12-09 完了：試し投稿で両方に出ることを確認】
- 作ったもの：Facebookページ facebook.com/PhysicsArenaShorts（ID 1554161387775140）、Instagram @physicsarena.shorts（ID 17841476306650278）とリンク済み、Meta開発者アプリ「Physics Arena Poster」（ID 1457108289932999、開発モードのままでOK）。ページ用の鍵は期限なし。
- ⚠ Meta の「データアクセス期限」が約90日（2027-03-09ごろ）。投稿が失敗し始めたら、グラフAPIエクスプローラで鍵を作り直して `META_PAGE_TOKEN` を差し替える（Claudeが案内します）。
- 任意：Facebookページと Instagram のアイコンを YouTube と同じ画像に（スマホアプリから1分）。
仕組み（pipeline/social.py）は完成済み。YouTube で公開された時刻に、同じ Short を Facebook ページと Instagram に自動で出します（無料・公式API）。本人にしかできないのは次の2つだけです。

1. **Facebook アカウントを作る（約5分）**：Claude デスクトップアプリ内のブラウザで https://www.facebook.com/r.php を開いて登録（本名・生年月日。メールは YouTube 用の Gmail で可）。届いた確認コードを入れて、ログインしたままにしてください。
   - ここから先（Facebook ページ作成、Instagram physicsarena.shorts のプロアカウント化とリンク、開発者アプリとトークンの発行）は Claude がそのブラウザで行います。途中でログインや本人確認が出たらお願いします。
2. **GitHub に3つの値を登録（約3分）**：Claude が表示した値を https://github.com/t-shi0903/physics-arena/settings/secrets/actions →「New repository secret」で登録。
   - `META_PAGE_ID`、`META_PAGE_TOKEN`、`META_IG_USER_ID`
   - トークンは秘密情報です。チャットに貼らず、GitHub にだけ入れてください。

登録が済むと、次に公開される Short から Facebook／Instagram にも出ます（失敗しても YouTube には影響しません。結果は videos/<id>/result.json の `social`）。

---
## ① YouTubeの許可を更新（コメント投稿・自動返信のため）【✅ 2026-12-07 完了】
所要時間は約5〜10分です。PCでの作業をおすすめします。

### A. 使っている「クライアントID」と「シークレット」を確認する
1. https://console.cloud.google.com/apis/credentials を開く（YouTube用のGoogleアカウントでログイン。上部のプロジェクトが、前回作ったものになっているか確認）。
2. 「OAuth 2.0 クライアント ID」にある、前回作ったクライアントをクリックする。
3. **承認済みのリダイレクト URI** に `https://developers.google.com/oauthplayground` が入っているか確認する（無ければ追加して保存）。
4. 画面に表示される **クライアントID** と **クライアントシークレット** を控える。シークレットが見られない場合は「シークレットを追加」で新しく作る。
   ※ 新しいシークレットを作った場合は、手順Dで `YT_CLIENT_SECRET` も更新します。

### B. 公開ステータスを確認する（重要：トークンが7日で切れるのを防ぐ）
1. https://console.cloud.google.com/auth/audience （「OAuth 同意画面」→「対象」）を開く。
2. 公開ステータスが **「テスト中」なら「アプリを公開」→「本番環境」** にする。
   - テスト中のままだと、7日ごとにトークンが切れて自動投稿が止まります。
   - 「Googleの確認が必要」と出ても、自分だけで使う分にはそのまま使えます（ログイン時に「このアプリは確認されていません」と出たら、「詳細」→「（安全ではないページ）に移動」で進む）。

### C. 新しいリフレッシュトークンを取る
1. https://developers.google.com/oauthplayground を開く。
2. 右上の **歯車** →「**Use your own OAuth credentials**」にチェック → Aのクライアントの ID とシークレットを入力する。
3. 左の「Input your own scopes」の欄に、次の1行をそのまま貼る（スペース区切りで3つ）：
   ```
   https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly
   ```
4. 「**Authorize APIs**」を押す → Physics Arena のYouTubeアカウントを選ぶ → 全部許可する。
5. 「Step 2」で「**Exchange authorization code for tokens**」を押す。
6. 表示された **Refresh token** をコピーする（他の人やチャットには貼らないでください）。

### D. GitHubに貼る
1. https://github.com/t-shi0903/physics-arena/settings/secrets/actions を開く。
2. `YT_REFRESH_TOKEN` の鉛筆マーク（Update）を押す → Cの Refresh token を貼る →「Update secret」を押す。
3. Aで新しいシークレットを作った場合だけ、`YT_CLIENT_SECRET` も同じように更新する。
4. チャットで「できた」と伝える → Claudeが自動返信を試しに動かして確認します。

---
## ✅ 完了（2026-12-07）：YouTubeの電話番号認証、チャンネルのアイコン・バナー

## ④ 返信を毎回その場で考えるための「Claude APIキー」を登録（約5分・有料だがごく少額）【✅ 2026-12-09 確認：キー登録済み、返信に使われています】
2026-12-08 オーナー依頼「毎回返信を考えて答えれるように」のため。仕組みは作ってあり（`pipeline/smartreply.py`）、キーを入れるとすぐ動きます。キーが無い間は今の決まった一言から選びます。
- 費用：返信1件あたり約1円（今のコメント数なら月100円未満）。claude.ai のプランとは別の、使った分だけの支払いです。
1. https://platform.claude.com を開いてログイン（claude.ai とは別のアカウント登録になる場合があります）。
2. 「Billing」でクレジットを追加（最低額でOK。例：5ドル）。心配なら「Limits」で月の上限を低く設定。
3. 「API Keys」→「Create Key」→ 名前は physics-arena-replies など → 表示されたキー（sk-ant- で始まる）をコピー。
4. GitHub の https://github.com/t-shi0903/physics-arena/settings/secrets/actions を開く →「New repository secret」。
5. Name に `ANTHROPIC_API_KEY`、Secret に3のキーを貼って「Add secret」。
6. チャットで「APIキー入れた」と伝えてください（Claudeが試験して確認します）。

## ② 週に1回、1本だけ見て感想を書く（任意・1分）
- チャンネルで最新の動画を1本見て、`FEEDBACK.md` に1行書くか、チャットで「Physics Arenaのことで：〇〇は微妙、△△はおもろい」と伝えるだけでOKです。
- プランナーが次の分析で読んで、作り方に反映します（数字より早く方向を直せます）。

## ③ 気が向いたら：コメントにハート・固定（任意）
- 目安は `ENGAGEMENT.md` の「オーナーが手動でやるなら」を見てください。
