# 実験の記録と分析のしかた（EXPERIMENTS）

目的：「何が・なぜ伸びたか」を要素ごとに分かるようにし、次の企画に反映する。

## 各動画に付けるラベル（videos/<id>/meta.json）
- participants：参加者の型（colors / countries / animals …）と人数
- rule：ルールの型（survival_ring / split_multiply / layered_escape …）
- hook：冒頭3秒の型（burst / question_text / instant_elimination …）
- length_s：長さ
- ending：終わり方（winner / full_ranking / comment_prompt …）
- title / description / hashtags
- platform ごとの投稿時刻
- 仮説：この動画で確かめたいこと（例：「国にすると完走率が上がる」）

## 集める数字（results/<date>.json、毎日自動収集）
- YouTube：再生回数、平均視聴率（完走率に近い指標）、視聴維持のグラフ（冒頭3秒の離脱）、高評価、コメント数、登録者増減、スワイプされずに見られた割合（取れる範囲で）
- Instagram：再生回数、リーチ、保存、シェア、コメント

## 分析のルール
- 一度に変える要素はなるべく1〜2個にして、比較できるようにする。
- 数本だけで決めつけない。差がはっきりするまで同じ型を数本出す。
- 学びはPLAYBOOK.mdの「学びのログ」と原則に反映し、IDEAS.mdの状態を更新する。
- 外部のトレンド（伸びている物理シミュ動画の型）も定期的に調べ、IDEAS.mdに足す。
