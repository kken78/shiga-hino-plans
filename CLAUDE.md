# CLAUDE.md — hino-plans 作業手順書

このリポジトリは滋賀県日野町の計画ダッシュボード集(非公式)。
真実の源は `data/plans/<id>.json`、規範は `PLAN_SCHEMA.md`、
設計判断の経緯は `DESIGN.md`。迷ったらこの順に読む。

**やりとりは必ず日本語で行う**(依頼者の指定)。作業中の説明、最後の報告、コミットメッセージ、
プルリクエストの本文はすべて日本語で書く。PCで実行するコマンドやファイルの場所はフルパス
(`/home/kken78/GitHub/shiga-hino-plans/…`)で書き、ブラウザで開くものは `file:///…` の形で示す。

## 不変の制約(絶対)

1. **捏造禁止**: 原典(PDF等)で確認できない数値・固有名詞・年度は書かない。
   欠けているなら欠けたまま出す。推定は `estimate:true` +根拠必須。
2. **全データブロックに出典**: `source` は文書id+ページ。台帳(§sources)に
   ない文書は参照できない。表示上、連続する同一 source はまとめて1回だけ
   出す(集約は表示のみ・audit は全ブロック個別保持。PLAN_SCHEMA §4 参照)。
3. **vanilla のみ**: フレームワーク・CDN・fetch・外部フォント禁止。
   出力は file:// と GitHub Pages の両方で動く自己完結HTML。
   構造トークンの正典は `templates/tokens.css`(ソースは1ファイル)。
   実行時 fetch せず、ビルド時に各HTMLへインライン展開する(生成物には
   同内容が inline される。これは重複でなく仕様。DESIGN.md ADR-6)。
4. **図表は数値から計算生成**: 座標・バー幅・達成率をデータとして
   手書きしない。それらは render_plan.py の仕事。
5. **スキーマが先**: 語彙を増やしたい場合は PLAN_SCHEMA.md を先に更新し、
   validate → render の順で実装を追従させる。実装先行は禁止。
6. **手抜き禁止**: 検証をスキップしない。エラーを握りつぶさない。
7. **見た目はデザインシステムに従う**(DESIGN.md ADR-8): 文字サイズは `--fs-*` トークンだけで
   指定し(値は共通の部品のトークン6つ 14・16・18・20・24・32px のどれか。32px は数字の札の主の値だけ。14px より小さくしない。DESIGN.md ADR-15・ADR-16)、文字の太さは 400・700・800 だけにし(800 は数字の札の主の値。ADR-16)、SVG の中に文字を置かない。チャートの寸法や画面幅ごとの配置は
   レンダラーと shell.css が決め、計画ごとに調整しない(色も計画ごとに変えない。DESIGN.md ADR-13)。
   色は日野町データポータルの共通の色(hino-portal DESIGN.md 3章。templates/portal/shell.css のトークン)だけを使い、
   増減・向き・良し悪しに色を付けない(ADR-14)。
   これらは validate.mjs(ゲートA)と check_mobile.mjs(ゲートB)が機械的に検査する。
   ポータルの共通の部品の CSS(`templates/portal/shell.css`)だけは、共通の部品のトークン `--portal-fs*` を使う(ADR-12)。
   規則にない場面は、ADR-8「判断の優先順位」(正確さ→読めること→全件にたどり着けること→
   要点が先に見えること→一貫性→見た目の好み)で決め、決めた結果を ADR-8 の表に追記する。

## 新しい計画を1本追加する定型フロー

前提: 原典PDFを `sources_raw/<id>/` に置いてから開始。

```bash
# 0) 計画id を決める(英小文字+数字。PLAN_SCHEMA.md §8)

# 1) 抽出 — PDFを読み、PLAN_SCHEMA.md に従って JSON を起票
#    data/plans/<id>.json
#    - まとめタブ規約(tabs[0]=summary)を守る
#    - 全数値に出典ページ。読めないページの数値は書かない
#    - 図版は figure ブロックで参照。切り出してよい図だけ data/assets/ に置き、地図を下図にした図や
#      人が写った写真は asset を省いた figure(原典へのリンク)にする(「抽出時の判断基準」・ADR-9)

# 2) スキーマ検証
python3 tools/validate_schema.py data/plans/<id>.json

# 3) レンダリング(照合表も同時生成)
python3 tools/render_plan.py <id>
#    → docs/plans/<id>.html
#    → build/audit/<id>.tsv

# 4) 出力検証(既存ハーネス+デザインシステムの静的検査 ADR-8 ゲートA)
node tools/validate.mjs docs/plans/<id>.html
#    実ブラウザでの表示検査(ADR-8 ゲートB。幅360px/1024pxで文字の大きさ・
#    はみ出し・ラベルの重なりを検査)。Playwright が手元に無ければ省略してよい
#    (プルリクエストで GitHub Actions が必ず実行する)
node tools/check_mobile.mjs docs/plans/<id>.html
#    hino-portal の共通の検査(文字の大きさ 14px 以上。DESIGN.md ADR-15。CI でも実行する)
python3 ~/GitHub/hino-portal/shared/check.py --fonts docs/plans/<id>.html
node ~/GitHub/hino-portal/shared/check_mobile.mjs docs/plans/<id>.html

# 5) ハブへ登録
#    data/manifest.json の該当計画に "dashboard": "plans/<id>.html" を追記
python3 tools/build.py          # → docs/index.html 再生成
node tools/validate.mjs docs/index.html   # ハブにもゲートAを適用(ADR-8)

# 6) 検収(DESIGN.md ADR-7 補遺 L の4段)
#    段1 プログラムによる照合(原典PDFが必要。新しい計画は先に --selftest で素通りが2%以下か確かめる):
#        python3 tools/audit_autocheck.py <id> --selftest
#        python3 tools/audit_autocheck.py <id> --apply   # 値・項目名・行の並び・列見出しの位置が合う行を auto:pdftext で記録
#        python3 tools/audit_autocheck.py <id> --ai-items  # 段2の設問 → build/audit/<id>.ai_items.json
#    段2 AI 2人による照合: 段1で一致にならなかった行を、起票の経緯を渡さない AI 2人が別々に、
#        出典ページの画像で行と列の対応まで確かめる。2人とも「一致・確信度 高」の行だけ auto:ai で記録
#        python3 tools/audit_autocheck.py <id> --ai-record A.json B.json  # 取り込み(残りは要人確認:H1)
#        python3 tools/audit_autocheck.py <id> --select    # 要人確認:H2・H4 を付ける
#    段3 文章の点検: 照合表に入らない文章と、原典の中の文章と数値の整合・誤字を AI が突き合わせる。
#        指摘は data/source_issues/<id>.tsv に記録(原典の誤りは43計画が片付いてから町へ一式で提供)
#    段4 人による確認(Claude はここで止まり、依頼者に引き渡す):
#        規則 H1〜H4(ADR-7 補遺 L)で選んだ行と、段3の指摘を人が原典と見比べる
#        python3 tools/audit_worksheet.py <id> --focus   # 要人確認の行だけのワークシート → --import
#        スマホで原典ページの該当箇所を見ながら確認するとき(ADR-7 補遺 M):
#        python3 tools/audit_review.py [<id> ...]        # → build/audit/review/(claude.ai の非公開ページとして公開する)
#        python3 tools/audit_review.py --import <結果.json>  # ページのデータベースの結果を台帳へ(違う=印を外し正しい値を note に)
#        一部の行だけを確かめるとき(補遺 M。「一致」は次の未確認の行へ自動で進むので、範囲を道具に渡す):
#        python3 tools/audit_review.py --keys <キーのファイル>   # 1行に「計画id~照合キー」。種類で絞るときは --btype <種類>(例 figure)
#            # → build/audit/review/subset/(載せた行だけの確認ページ。目次と点検表もその行だけ)
#            # 作ったら、目次の件数が確かめたい行の数と合っているかを見る(指定を誤ると、ほかの計画の行が混ざることがある)
#        python3 tools/audit_review.py --import <結果.json> --keys <キーのファイル>  # 取り込みにも同じ指定を付ける
#            # 範囲の外の行に結果が1件でもあれば、台帳を変えずにその一覧を示して止まる
#        python3 tools/audit_autocheck.py <id> --status  # 完了の判定
#        台帳を変えたら(--import・--reconcile・--ai-record・--select のどれでも)、その計画を作り直して docs/ もコミットする
#        (計画ページとハブに原典との照合の件数が出るため。PLAN_SCHEMA §11・ADR-11。しないと CI の生成物の一致の検査で落ちる):
#        python3 tools/render_plan.py <id> && python3 tools/build.py && python3 tools/check_audit_display.py
#        python3 tools/audit_index.py                    # 全計画の要人確認のワークシートと目次 build/audit/index.html を作る
```

3〜5 はどれか一つでも失敗したら先に進まない。修正して再実行する。

## 資料の表を作る定型の手順(PLAN_SCHEMA §14・DESIGN.md ADR-20)

計画の資料の中の表とグラフを、ページごとに構造にして `data/hyo/<計画id>/<ファイル名>-p<ページ>.json` に持つ。作るのは `data/hyo/pages.tsv` に
あるページ(外部の利用者 hino-context が要るページ)だけ。
```bash
# 1) 材料: 頼まれたページを data/hyo/pages.tsv に足し、材料・束・指示の文・画像を作る命令をリポジトリの外に作る
python3 tools/shiryo_hyo.py --zairyo data/hyo/pages.tsv [--yomi /home/claude/an/hyo-yomi]
#    → <場所>/taba-TT.txt・moji/<キー>.text.txt・.text_raw.txt・shiji-yomite.md・render.sh
#    ページの画像は、原典の PDF のある PC で render.sh を動かして作る(pdftoppm -r 130。sha256 を先に確かめる)
# 2) 読み: 束ごとに、生成AIの読み手2人(a・b。別の文脈)が shiji-yomite.md のとおりに <場所>/out/<a|b>/<束>/<キー>.json を書く
# 3) 取り込みと照合: 2人の読みを照らし、採る条件(§14.3)で data/hyo/ と台帳 data/audit_log/hyo/<計画id>.tsv を書く
python3 tools/shiryo_hyo.py --torikomi <場所>/out/a <場所>/out/b [--date YYYY-MM-DD]
#    分かれた所の一覧 → <場所>/wakare.tsv。両方の読みがそろったページだけを取り込む
python3 tools/shiryo_hyo.py --kensa      # 形・原典の文字との照合・台帳(CI でも行う)
python3 tools/shiryo_hyo.py --ichiran    # build/hyo/ichiran.tsv(資料ごとの数。コミットする)
# 4) 人の確認: 台帳の note が「要人確認:H1/H2/H4」の表を、依頼者が原典のページで確かめる(§14.7)。確かめた表は kihyo を hito に
# 5) 画像: 原典の PDF のある PC で、ページの画像から表とグラフの部分を切り出す(Pillow が要る。zu は切り出さない。§14.8)
python3 tools/shiryo_hyo.py --gazo <ページの画像のフォルダ>
```
文書(PLAN_SCHEMA §14)・道具・データは別のコミットにする。読み手の出力は直さない(分かれた所は人が決める)。

## セッション運用

- **前のセッションの文脈に依存しない**。必要な前提はすべて本書・PLAN_SCHEMA.md・DESIGN.md にあるべきで、
  足りなければ作業の前に本書へ追記する。進行中の作業の状態は、本書の「残タスク」とプルリクエストに書く。
  計画1本の作業も、複数の計画をまとめる作業(下の「並行作業」)もある。
  `/home/kken78/GitHub/hino-wt/PROGRESS.md` は、並行作業の取りまとめ役が途中で切れたときに再開するための一時的なメモに限る。
  作業が終わったら、必要な内容をプルリクエストと本書の「残タスク」に移す。
- **同じ作業ツリーをほかのセッションも使う**ことがある。コミットの前に `git branch --show-current` で作業ブランチに
  いることを確かめる(途中で main に切り替わり、コミットが main に入ったことがある)。自分が作っていないファイル
  (git で管理していないフォルダなど)は、コミットに入れず、消さない。
- **編集の成否は差分プレビューでなく実ファイルで確認**する。コード編集後は
  `python3 -m py_compile <file>`、Markdown等の構造編集後は
  `sed -n '/見出し/,/次の見出し/p' <file>` で該当箇所を実表示してから報告する。
  なおこの環境(penguin)ではターミナル表示・差分プレビューともに長い日本語で
  行頭記号や語句を脱落させることがある。ゆえに実ファイルの成否は本文の目視でなく
  `grep -c "キーワード" <file>`(数字は化けない)で確認する。長い日本語の編集は、この PC でファイルに直接書き
  (Edit や短い Python のスクリプト)、書いたあとに `grep -c` で狙った語句が入ったことを確かめる。
- レンダラーや共通CSSを触った場合は、影響が全計画に及ぶ。
  必ず全計画を再レンダリングして validate を通す:
  ```bash
  for f in data/plans/*.json; do id=$(basename "$f" .json); \
    python3 tools/render_plan.py "$id" && \
    node tools/validate.mjs "docs/plans/$id.html" || exit 1; done
  python3 tools/build.py
  ```
  チャートやブロックの描き方を変えたときは、部品見本 `docs/plans/_charttest.html` を
  幅360pxと1024pxで確かめ、`node tools/check_mobile.mjs docs/plans/*.html` も通す。
- プルリクエストと main への push では、GitHub Actions(`.github/workflows/check.yml`)が
  スキーマ検証・全計画の再生成・生成物の一致確認・ゲートA・ゲートBを自動で実行する。
  生成物(docs/・build/)は JSON から再生成した結果と一致している必要がある。
- **プルリクエストの本文とコミットメッセージに、署名(Co-Authored-By、Generated by など)やセッションへのリンクを付けない**
  (2026-10、依頼者の指定。Claude Code の設定は PR #60)。
- **ポータルの「更新情報」の行**: 資料・データを追加・更新するプルリクエスト(計画の追加など)、ページを公開するプルリクエスト、
  題や URL を変えるプルリクエストでは、`updates.tsv` の先頭に1行足す(date は空、text は「〜を追加しました。」の形)。
  画面の変更やデータの直しだけのプルリクエストでは足さない。決まりは hino-portal の DESIGN.md 2.6(2026-12-04)。
  CI が hino-portal の `tools/updates.py --lint` で形を確かめる。

## 並行作業(複数のエージェントで計画を起票・検収する)

計画をいくつかまとめて起票するときや、検収をやり直すときは、PCの Claude Code を取りまとめ役にして、複数のエージェントで
並行して進める(2026-10、依頼者の指定)。43計画のうち41計画の起票は、この手順で 2026-10-10 に終えた(7バッチ。
記録は PR #30〜#43 にある)。エージェントの定義は `.claude/agents/` にある。
- `plan-builder`: 計画1本の起票・検証・描画・段1・段2の設問づくり
- `audit-checker`: 段2の照合(起票の経緯を知らない係。同じ設問を2人に別々に渡す)
- `text-reviewer`: 段3の文章点検(起票担当とは別の係)
- `issue-triage`: 段3の指摘に「原典の誤りの扱いの基準」を当てはめる係(基準で決まらないものは依頼者に残す)

係を同時に動かすのは20人まで。段2の設問は、計画をまたいで150行以内の束にまとめてよい(key で計画に戻せる)。

**取りまとめ役の手順**(計画をまとめて起票するとき):
1. 準備: `git switch main && git pull`。原典ファイルで、ファイル名(.pdf を除く)が出典idの形
   (`^[a-z][a-z0-9_-]*$`)でないものは、英小文字・数字・`-` だけの名前に変え(数字で始まるものは先頭に `x` を付ける。
   例 `2.pdf`→`x2.pdf`、`marugoto(r5).pdf`→`marugoto-r5.pdf`)、`data/sources_index.tsv` の file 列も直す
   (台帳の id・file の変更は hino-ronten に影響する。「外部の利用者(hino-ronten・hino-context)への連絡」)。まとめ用のブランチ
   (例 `batch-<番号>`)に入れる。
2. 作業ツリー: 計画ごとに `git worktree add /home/kken78/GitHub/hino-wt/<id> -b plan-<id> <まとめ用のブランチ>` を作り、
   `ln -s /home/kken78/GitHub/shiga-hino-plans/sources_raw /home/kken78/GitHub/hino-wt/<id>/sources_raw` でつなぐ。
3. 起票: 全計画について `plan-builder` を同時に動かす(計画id と作業ツリーのフルパスを渡す)。
4. 照合と点検: 起票が終わった計画から、`build/audit/<id>.ai_items.json` を150行以内の束に分け、束ごとに
   `audit-checker` を2人(A・B)別々に動かす。同時に `text-reviewer` を1人動かす。A・B の結果をそれぞれ1つの
   ファイルにまとめ、作業ツリーで次を実行してコミットする。
   ```bash
   python3 tools/audit_autocheck.py <id> --ai-record <A.json> <B.json>
   python3 tools/audit_autocheck.py <id> --select
   python3 tools/audit_autocheck.py <id> --status      # 段4(人)が残るので「未完了」でよい
   python3 tools/render_plan.py <id> && python3 tools/build.py   # 台帳を変えたので作り直す(照合の件数の表示。ADR-11)
   ```
   前回「2人とも一致・確信度 中」だった行(H1)を、確信度が高になるまで聞き直すことはしない(照合が甘くなるため)。
   原典のページを取り違えていたなど、設問が誤っていたときだけやり直す。
4b. 統合の前の手直し: 段3で kind=ダッシュボード とされた誤りと、正しい表記が一つに決まる原典の誤字(ダッシュボードに
   載っているもの)を直し、`data/source_issues/<id>.tsv` の status を「ダッシュボードで対応」、action に内容を書く。
   再生成して値が変わった行は `python3 tools/audit_worksheet.py <id> --reconcile` で台帳を合わせ(同じキーの行は印を
   引き継ぎ、変わった行は未検収になる)、その行だけ `--ai-items` から段2をやり直して `--ai-record`・`--select`。
   台帳を変えたあとは `render_plan.py <id>` → `build.py` で作り直し、docs/ もコミットする(照合の件数の表示。ADR-11)。
   数値・固有名詞・事実関係の誤りの疑いは直さず、プルリクエストの「判断を仰ぐ点」に書く。
   段3の指摘には `issue-triage` を1人ずつ動かし、基準で決まるものを仕分ける。
5. 統合: まとめ用のブランチに各 `plan-<id>` を `git merge --no-ff` で取り込み、新しい計画は `data/manifest.json` に
   `"dashboard": "plans/<id>.html"` を足して `python3 tools/build.py`・`node tools/validate.mjs docs/index.html`。
   プッシュしてプルリクエストを作り(本文に計画ごとの行数・段1/段2/要人確認の件数・段3の指摘件数・判断を仰ぐ点)、
   CI の結果を待つ。マージは依頼者の指示に従う(依頼者が行うと指示されたときは、CI が通ったことを知らせて止まる)。
   マージしたら作業ツリーを片付ける。
6. 進捗: `/home/kken78/GitHub/hino-wt/PROGRESS.md` に、計画ごとの状態(起票・段1・段2・段3・PR番号)を書き足す。
   取りまとめ役のセッションが途中で切れても、新しいセッションがこのファイルから再開できるようにする。

**遅い計画を待たない**: 1本だけ起票が長引いたら(目安1時間)、ほかの計画で手順4〜5を進めてプルリクエストにし、
長引いた計画は終わりしだい別のプルリクエストにする。中断した起票係の書きかけは作業ツリーに残るので、新しい起票係に
「`data/plans/<id>.json` の続きから」と渡して再開できる。

**文字を取り出せない原典(台帳の note に「OCRが必要」)の計画**は、起票の前に取りまとめ役が文字の下書きを作る
(`tesseract-ocr` と `tesseract-ocr-jpn` が必要。無ければ依頼者に `sudo apt install tesseract-ocr tesseract-ocr-jpn` を頼む)。
```bash
d=/home/kken78/GitHub/shiga-hino-plans/sources_raw/<id>; mkdir -p $d/ocr
for f in <OCRが必要なファイルの stem>; do pdftoppm -r 300 -gray -png $d/$f.pdf $d/ocr/$f; \
  for img in $d/ocr/$f-*.png; do tesseract $img ${img%.png} -l jpn --psm 6 2>/dev/null; done; done
```
下書き(`ocr/<stem>-<PDFページ>.txt`)は読み違いを含むので、起票係は内容をつかむのに使い、ダッシュボードに載せる数値は
必ずページ画像で確かめる。下書きは段1(機械照合)には使わない(段1は省き、全行を段2に回す)。

段4(人による確認)と、段3の指摘のうち基準で決まらないものの判断は、依頼者が行う。
エージェントは `tools/`・`templates/`・`PLAN_SCHEMA.md` を変えない。語彙が足りないという報告が集まったら、
取りまとめ役は区切りで依頼者に相談する(スキーマが先。不変の制約5)。

## 原典の誤りの扱いの基準(段3の指摘・H3)

依頼者が kodomo・koutsu・kokyo-kanri で決めた扱いと、2026-10-11 に41計画へ当てはめたときに依頼者が決めた扱い(PR #47〜#49)を
基準にする。status は次の4つのどれかにする(決まるまでは「未判断」)。
1. **対象外**: 指摘された記述・数値がダッシュボードに載っていない。
2. **原典どおり掲載**(注記なし): ダッシュボードが原典のまま載せていて、次のどれかに当たる。
   - ダッシュボードの中だけを見る人には、食い違いが見えない
   - ダッシュボードに載っている値を計算して初めて分かる食い違い(合計・割合・構成比など。例 kokyo-kanri No.2)
   - 指摘の確信度が低い
   - 原典の誤字だが、正しい表記が一つに決まらない
3. **原典どおり掲載(注記)**: 食い違う2つの値や記述が、ダッシュボードの中で両方とも見えている(例 koutsu No.9)。
   事実だけの注記を足す(どちらが正しいかは書かない)。
4. **ダッシュボードで対応**: ダッシュボード側を直したもの、またはダッシュボード側の書き方を依頼者が認めたもの。
   - kind=ダッシュボード の誤りを直した(並行作業の手順4b)
   - 正しい表記が一つに決まる原典の誤字を、正しい表記で載せた
   - 要約・言い換え・正式名称への統一など、原典と違う書き方を依頼者が認めた

`issue-triage` が自分で決めてよいのは 1・2 だけ(TSV の status と action だけを書く)。3・4 はダッシュボードの JSON を
変えるか、依頼者の判断が要るので、「未判断」のまま残し、注記の候補・書き方を変えたものとして報告する。
数値・固有名詞・事実関係の誤りの疑いや、基準のどれに当たるか決めきれないものも、依頼者に残す。
どの扱いでも、指摘は記録に残し、43計画が片付いたあとで町へ一式で提供する。

## 外部の利用者(hino-ronten・hino-context)への連絡

論点ノート(リポジトリ kken78/hino-ronten、2026-10-10 作成)は、計画・議会だより・会議録を横断して計画への言及を台帳にまとめる。
hino-context(論点ノートの作り直し。2026-11)も、このリポジトリを `inputs.lock.json` で固定したコミットで読むだけで、書き込まない。
計画のメタデータ(`data/meta/`。PLAN_SCHEMA §13・DESIGN.md ADR-19)は、hino-context が論点に載せる町の資料の並びを決めるのに読む。
下の事前に知らせる変更は、hino-context にも同じく知らせる(hino-context のリポジトリに書くのではなく、依頼者に知らせる)。
このリポジトリを読むだけで、書き込まない。読むファイルと版は、それぞれのリポジトリの `inputs.lock.json` で固定している
(2026-12-11 の確認。hino-ronten は ae24c58〔2026-11-07〕で、`data/manifest.json`・`data/plans/*.json`・`data/sources_index.tsv`・
`data/fuhyo/fuhyo-r3〜r8.json`・`data/text/`・`data/text_raw/` を読む。hino-context は 4121cad で、`data/plans/*.json`・`data/sources_index.tsv`・
`data/text/`・`data/text_raw/`・`data/audit_log/*.tsv`・`data/fuhyo/`・`data/meta/`・`data/hyo/`・`data/hyo_gazo/` を読む)。
このほか、hino-ronten は `sources_raw/<id>/` の原典PDF を読む(lock の外)。
原典の文字 `data/text/`・`data/text_raw/`(PLAN_SCHEMA §10・DESIGN.md ADR-10。2026-10-26 に依頼者が決めた。2026-10-26 に入れた。PR #78)を作ったあとは、
hino-ronten は計画の文の引用をそれで照らす(計画の JSON の文は平易に書き直したものがあり、引用の照らし先にしない)。

**事前に知らせる変更**(10種類。2026-10-11、依頼者の指定。6 は 2026-10-19、7 は 2026-10-26〔OCR の下書きは 2026-12-12〕、8 は 2026-11-09、9 は 2026-11-30、10 は 2026-12-01 に追加):
1. manifest の name(hino-ronten は照合に使う)
2. 計画の id(変更・追加・削除)
3. manifest の start・end(periodNote を含む)
4. programs の事業の key(`items[].key`)と名前(name)
   (hino-ronten は `node:<id>/<key>` のキーで事業を指す。2026-10-19 に、番号(no)による形から key による形に替えた)
5. 台帳 `data/sources_index.tsv` の id と file
6. 附表(PLAN_SCHEMA §9)の id(`fuhyo-r8`)、事業の key・name・amount、ファイルの置き場所(`data/fuhyo/<id>.json`)
7. 原典の文字(PLAN_SCHEMA §10)の置き場所とファイル名(`data/text/<id>/<名前>.txt`・`data/text_raw/<id>/<名前>.txt`)、作り方(台帳の text_method、`-raw`)、
   台帳の列(text_method・text_date・text_chars)、改正の前の版の行(file の名前の改め方)。OCR の下書き(PLAN_SCHEMA §10.4)の置き場所とファイル名
   (`data/ocr/<id>/<名前>.txt`)、作り方(NDLOCR-Lite の版と画像の解像度)、台帳の列(ocr_method・ocr_date。2026-12-12 に追加)
8. 公共施設等総合管理計画の施設概要の表(PLAN_SCHEMA §12)の id(`kokyo-kanri-202203`)、施設の行の key(`s001`〜)、ファイルの置き場所
   (`data/shisetsu/<id>.json`)
9. 計画のメタデータ(PLAN_SCHEMA §13)の置き場所(`data/meta/<id>.json`)、欄の名前、関係の種類と策定の経過の種類の語彙(§13.5・§13.7)、
   台帳の置き場所(`data/audit_log/meta/<id>.tsv`)、照合の一覧(`build/meta/`)の列(2026-11-30 に追加)
10. 資料の表(PLAN_SCHEMA §14)の置き場所(`data/hyo/<計画id>/<ファイル名>-p<ページ>.json`・`data/hyo/pages.tsv`・`data/hyo_gazo/`)、欄の名前、
   起票の種類(`kihyo`)の値、台帳の置き場所(`data/audit_log/hyo/<計画id>.tsv`)、一覧(`build/hyo/ichiran.tsv`)の列(2026-12-01 に追加)

これらを含むプルリクエストは、本文に「hino-ronten に影響」(9・10 は「hino-context・hino-ronten に影響」)と書いて変更点を挙げ、マージの前に依頼者に知らせる。

**済んだら知らせる作業**(hino-ronten の後の工程の材料になる):
- [x] jisshi(第6次総合計画 実施計画)の主要事業を、事業の単位(programs ブロック。概算事業費を含む)で構造化すること。
  hino-ronten の工程5(資料編)で使う。2026-10-11 に済んだ(PR #54・#56。176事業、key は e001〜e176)。
  hino-ronten には issue #1 で知らせた(2026-10-11)。検収の完了(d0d5f7b)は issue #2 で知らせた
- [ ] sogo6 の検収(OCR した原典での照合。段4 の人による確認は依頼者が行う)と、施策体系の構造化。
  検収は 2026-10-12 に完了(PR #59)。施策体系の構造化はまだ
- [x] 当初予算の附表「主な事業」(令和8年度)を、事業の単位で構造化すること(2026-10-19 に依頼者が、このリポジトリで扱うと決めた)。
  manifest の外に置く(`data/fuhyo/fuhyo-r8.json`。書式は PLAN_SCHEMA §9)。hino-ronten の工程5(資料編)で使う。
  2026-10-19 に済んだ(PR #70〜#74。181事業、key は b001〜b181。検収も完了)。hino-ronten には issue #4 で知らせた(2026-10-19)
- [x] 原典の文字(`data/text/`・`data/text_raw/`。PLAN_SCHEMA §10)を、台帳の PDF の行すべて(41計画と附表)について作ること。
  hino-ronten は、計画の文の引用の照らし先を計画の JSON から原典の文字に替える(hino-ronten の LINK_SCHEMA §13.1・§15.1 の改定)。
  2026-10-26 に済んだ(文書 PR #76、道具 PR #77、データと youho の前の版 PR #78。台帳の PDF の行140と、youho の令和7年3月策定の版
  `honpen-202503`)。その後、附表 令和3〜7年度の行を足し、台帳の PDF の行は146になった(2026-12-11)。
  hino-ronten に知らせたかどうかの記録は、このリポジトリには見つからない(2026-12-11 の調査。hino-ronten の Issue は読めなかった)。
  hino-ronten の `inputs.lock.json`(ae24c58)は `data/text/`・`data/text_raw/` を読んでいる

## 抽出時の判断基準

- どのタブ構成にするかは計画の性格で決める。参考パターン:
  - 指標・目標型(子ども等): まとめ / 現状データ / 調査・評価 / 施策 / 見込み
  - 資産・マネジメント型(公共施設等): まとめ / 現状 / 将来推計 / 課題 / 方針
  - インフラ・ネットワーク型(交通等): まとめ / 背景 / 方針 / 施策 / 目標
- 原典の章立てをなぞるのではなく、住民が知りたい順に再構成する。
  ただし数値・文言の内容は原典に忠実に。
- **原典の明白なタイポ**(誤変換・脱字・衍字)で正しい表記が一意に定まるものは、
  黙って正しい表記に修正してよい(例「体験でえきる」→「体験できる」)。ただし
  数値・固有名詞・事実関係に関わる誤り、または正解が複数あり得るものは勝手に
  直さず、報告して判断を仰ぐ。
- `custom_html` は最後の手段。使ったら `reason` に理由を書き、
  PR/引き渡しメモで明示する(3割超えは設計見直しのサイン。DESIGN.md参照)。
- **programs の事業の key(`items[].key`、例 `e001`)は、一度付けたら変えない**(2026-10、PLAN_SCHEMA programs)。
  事業の並べ替え・名前や番号の直し、また計画の JSON を一から作り直すときも、同じ事業には前の key を引き継ぎ、振り直さない。
  新しく足した事業にだけ `python3 tools/program_keys.py <id>` で key を付ける(付いている key は変えず、使った最大の番号の次から振る)。
  key は外部の利用者(hino-ronten)が事業を指すのに使うことがある。
- **原典から画像を切り出してよいのは、町が作ったとみられる模式図・簡単な図で、他の団体の地図を下図にしていないものに限る**
  (2026-10-18、依頼者の決定。DESIGN.md ADR-9)。地形図や地図を下図にした図、人が写った写真は切り出さず、
  `asset` を省いた figure(原典へのリンク。PLAN_SCHEMA §6-B figure)にする。
- **ライセンス**: データとコードの扱いは、README のライセンス節の区分(プログラム=MIT、データの構造=CC BY 4.0、
  原典から転記した部分=ライセンスの対象外)に従う(2026-10-18、ADR-9)。日野町以外が発行した文書を出典に加えるときは、
  その発行者の利用条件(CC BY、公共データ利用規約など)を確かめ、出典の台帳(`data/sources_index.tsv` の note)か
  `data/source_issues/<id>.tsv` に記録する。

## やってはいけないこと

- docs/ 配下の生成物を手で編集する(必ず data/ と tools/ から生成)
- `templates/portal/`(ポータルの共通の部品の写し)を手で変える(hino-portal の `shared/` の正本を先に変えてから写す。DESIGN.md ADR-12)
- 検証エラーを条件緩和で「直す」(緩和はスキーマ改定の合意が先)
- 出典のない「それらしい」平均値・全国値で空欄を埋める
- 相対年度表記(本年度・今年度・来年度)を書く
- 計画JSONに色やスタイルを書く(`theme`・系列の `c` は廃止。DESIGN.md ADR-13)

## 現状の実装状態(2026-12-12 更新)

**生成の流れ**: `data/plans/<id>.json` → `validate_schema.py` → `render_plan.py`(計画ページ `docs/plans/<id>.html` と
照合表 `build/audit/<id>.tsv`)→ `validate.mjs`(ゲートA)・`check_mobile.mjs`(ゲートB)。ハブ `docs/index.html` は
`data/manifest.json` から `build.py` で作る(テンプレートは `templates/hub.html`。カードはダッシュボードのある計画へ直接リンクする)。
41計画にダッシュボードがある。

**描画**: チャートは6種(`bars` / `stacked_bars` / `stacked_100` / `line` / `pair_bars` / `rank_bars`)、ブロックは21種
(`custom_html` を含む)。2026-10 にデザインシステム(DESIGN.md ADR-8)へ移り、チャートは HTML/CSS の部品(折れ線の線だけ SVG)で描く。
programs ブロックは、事業の key・実施年度・事業費・節の計を持てる(PLAN_SCHEMA programs、2026-10)。
出典表示は連続同一 source をラン末尾に集約する(表示のみ・PLAN_SCHEMA §4)。部品見本は `data/plans/_charttest.json`
(`docs/plans/_charttest.html`。id が `_` 始まりでも全計画ループに乗るので、レンダラーを直すと自動で作り直し・検査される。
manifest には載せない)。

**トークン**: 構造トークン(`--ink`/`--line`/`--card`)は `templates/tokens.css` を単一正典とし、`tools/tokens.py`
(load_tokens/apply_tokens)が render_plan.py / build.py 経由で各ページへ値を入れる(DESIGN.md ADR-6 移行A)。

**計画の JSON の外のデータ**(manifest に載せない。画面の計画ページは作らない):
- 当初予算の附表「主な事業」(PLAN_SCHEMA §9): `data/fuhyo/fuhyo-r3〜r8.json`(令和3〜8年度。事業は計1,031。6年度とも検収が完了)
- 公共施設等総合管理計画の施設概要の表(PLAN_SCHEMA §12・ADR-17): `data/shisetsu/kokyo-kanri-202203.json`(99施設、表21。道具 `tools/shisetsu.py`。
  PR #104〜#106)。照合表658行は全部が未検収
- 計画のメタデータ(PLAN_SCHEMA §13・ADR-19): `data/meta/<id>.json`(項目464。道具 `tools/keikaku_meta.py`。照合の一覧 `build/meta/`)
- 資料の表(PLAN_SCHEMA §14・ADR-20): `data/hyo/<計画id>/<ファイル名>-p<ページ>.json`(260ページ、表・グラフ・図495)と画像 `data/hyo_gazo/`(476枚)。
  道具 `tools/shiryo_hyo.py`。一覧 `build/hyo/ichiran.tsv`
- manifest に載せない計画の原典(PLAN_SCHEMA §10.2。2026-12-13): senryaku1(第1期の総合戦略 令和2年3月改定版の本編)。台帳の行と、原典の文字・OCR の下書きだけを持つ
  (ダッシュボード・計画の JSON・メタデータは作らない)。総合戦略の検証の画面と論点ノートが、計画期間と指標の出どころとして読む。PDF の URL は hino-town-docs の巡回の記録による
- OCR の下書き(PLAN_SCHEMA §10.4・ADR-10。2026-12-12): `data/ocr/<id>/<名前>.txt`(文字の無い原典31ファイル・360ページ。2026-12-13 に senryaku1 を足した。NDLOCR-Lite)と
  台帳の列 ocr_method・ocr_date。道具 `tools/ocr_text.py`(`--torikomi`・`--kensa`。CI でも `--kensa` を行う)。読み違いを含むので数値の出典に使わず、
  引用には別の読みと一致した所だけを使う

**検収**(DESIGN.md ADR-7・補遺 L・補遺 M): 台帳 `data/audit_log/<id>.tsv` が検収状態の真実の源(41計画すべてにある。kyoiku4・security は
照合表の行が無いので0行。附表6年度と施設概要の表にもある。メタデータは `data/audit_log/meta/`、資料の表は `data/audit_log/hyo/`)。
照合表は8列(補遺 E)で、突合キーは内容ハッシュ。値が変われば、その行は未検収へ戻る。段1〜4は上の定型フロー 6。
- `tools/audit_autocheck.py`: 段1の機械照合・`--selftest`・段2の設問と取り込み・H2/H4 の選定・`--status`。
  出典の PDF ページは `sources[].pdf_page_offset`(差が途中で変わる原典は `pdf_page_offsets`)で換算する
- `tools/audit_worksheet.py`: 段4のワークシート(`--focus` で要人確認の行だけ)と台帳の管理(下の手順)
- `tools/audit_index.py`: 全計画の要人確認のワークシートと目次 `build/audit/index.html`
- `tools/audit_review.py`: スマホで原典ページの該当箇所を見ながら段4を行う確認ページ(補遺 M。計画ごとの点検表つき)
- `tools/check_source_issues.py`: 段3の記録 `data/source_issues/<id>.tsv` の形式の検査
- `tools/audit_display.py`: 原典との照合の件数を台帳から数える(PLAN_SCHEMA §11・ADR-11)。render_plan.py(計画ページの上部の1行と
  末尾の節「原典との照合」)と build.py(ハブのカードの「原典との照合 M/N件」)が共用する。台帳が変われば表示も変わる
- `tools/check_audit_display.py`: 照合の件数の表示の検査。全計画で `--status` の件数・H4 の定義・計画ページ・ハブと突き合わせる。
  `--selftest` で数え方の分岐を、`--markdown` で全計画の集計の表を出す。CI でも実行する
- `tools/program_keys.py`: programs の事業に key を付ける
- `tools/pdf_pages.py`: 出典のページの読み取りと、印刷ページ → PDF のページの換算。audit_autocheck.py と render_plan.py
  (`asset` を省いた figure の原典へのリンクの `#page=`。DESIGN.md ADR-9)が共用する

台帳の手順:
```bash
python3 tools/audit_worksheet.py <id> --init          # 台帳のベースライン(初回のみ。そのままコミット)
python3 tools/audit_worksheet.py <id>                 # → build/audit/<id>.worksheet.html(公開しない)
#   ブラウザで開くときはフルパス(file:///…)で開く。ツールが表示する「ブラウザで開く:」の行をそのまま使える
#   ブラウザで原典と突合し「台帳形式でエクスポート」(印は下書き。台帳が正)
python3 tools/audit_worksheet.py <id> --import <file> # 検証(行の一致・key・checked)して台帳を上書き
python3 tools/audit_worksheet.py <id> --sync          # 文章ブロックを足してブロック番号だけずれたとき(検収の印はそのまま)
python3 tools/audit_worksheet.py <id> --reconcile     # 値を直して照合キーが変わったとき(同じキーの行は印を引き継ぎ、変わった行は未検収)
python3 tools/render_plan.py <id> && python3 tools/build.py   # 台帳を変えたら作り直す(照合の件数の表示。ADR-11)
python3 tools/check_audit_display.py                  # 表示の件数が台帳・--status と合っているか
git commit                                            # 台帳と一緒に docs/ もコミットする
```

段4の結果を台帳に取り込むときの決まり(2026-10-19、依頼者の指定。図の12行の確認で、依頼者が確かめていない86行を取り込んだことから):
- 台帳に人の確認として取り込むのは、依頼者が確かめたと明言した行だけにする。確認ページのデータベースに記録があることだけを根拠に、
  依頼者が確かめたと報告したり、取り込んだりしない(記録の確認者の欄は自由に入力する文字で、確かめた人の証明にならない)
- 確認ページの「一致」は次の未確認の行へ自動で進む。確かめる範囲が一部の行だけのときは、定型フロー 6 の段4の手順で、
  --keys か --btype で載せる行を絞った確認ページを作り、取り込むときも --import に同じ指定を付ける。範囲外の行に結果が付いていれば
  道具が台帳を変えずに止まるので、そのときは取り込まずに依頼者に確かめる
- 指示に「止めて報告する」条件があるときは、その後のやりとりで解除されたように読める場合でも、解除してよいかを依頼者に
  確かめてから進む

原典の台帳 `data/sources_index.tsv`(2026-10 作成)は、43計画の掲載ページから取得した原典ファイル1つにつき1行の記録
(file が空欄の行は2通りある。文書を取得できなかった計画は、理由を note に書く。原典PDFの代わりに町の掲載ページ(HTML)を
出典にした行は、note の先頭を「掲載ページ(HTML)」とし、label にページの題、fetched に内容を確かめた日を書く。HTML は保存しないので
bytes・sha256・pages・text_chars は空欄)。列は id / file / label(掲載ページのリンクの文字)/ url /
bytes / sha256 / pages(pdfinfo のページ数)/ text_chars(原典の文字 `data/text/` の空白以外の文字数)/ fetched(取得日。空欄は台帳以前からある原典)/
text_method(原典の文字を作った道具。空欄は作っていない行)/ text_date(原典の文字を作った日)/ ocr_method・ocr_date(OCR の下書きを作った道具と版、作った日。
PLAN_SCHEMA §10.4。2026-12-12 に追加)/ note。
原典PDFそのものは `sources_raw/<id>/` に置き、リポジトリには入れない(.gitignore の対象。同じ版かどうかは url と sha256 で確かめる)。
ファイル名は本編 honpen.pdf(章ごとの分割は honpen-01.pdf …)、概要版 gaiyo.pdf、資料編 shiryo.pdf、それ以外は元のファイル名を英小文字にしたもの。
原典の文字 `data/text/<id>/<file の拡張子を除いた名前>.txt`(PDF から pdftotext で取り出したまま)・`data/text_raw/<id>/<名前>.txt`(`pdftotext -raw`)と、
台帳の列 text_method・text_date を足し、
改正の前の版も台帳と原典の文字に残すと決めた(PLAN_SCHEMA §10・DESIGN.md ADR-10。2026-10-26、依頼者の決定)。2026-10-26 に、台帳の PDF の行すべての
原典の文字と、youho の令和7年3月策定の版(file `honpen-202503.pdf`。計画の JSON の sources からは参照しない)を入れた(PR #78)。
原典を差し替えたときや前の版を足したときは、`extract_text.py` で原典の文字を作り直し、`check_source_text.py` を通してからコミットする。
- `tools/extract_text.py`: 原典の文字を作る(`python3 tools/extract_text.py <id>`、1行だけは `<id>/<file>`、全行は `--all`)。行ごとに
  原典の sha256 が台帳と同じかを確かめてから `data/text/`・`data/text_raw/` を取り出し、台帳の text_chars・text_method・text_date を書く
  (列が無ければ note の前に足す)。原典が無い・sha256 が違う・改ページで区切ったページの数が pages と合わない行が1つでもあれば、何も書かずに止まる
- `tools/check_source_text.py`: 原典の文字の検証(PLAN_SCHEMA §10.2 の4つ。原典の PDF は使わない)。CI(`.github/workflows/check.yml`)でも実行する
- `tools/watch_sources.py`: 町のサイトの巡回(2026-11-06)。台帳の URL の差し替え・取れない、計画の掲載ページの新しい PDF を見つける
  (標準ライブラリだけ。1秒に1件以内。HEAD の Content-Length と Last-Modified で済むものは GET しない)。`.github/workflows/watch.yml` が
  毎週月曜 7:00 JST に実行し、見つけたものを種類ごとに Issue にする(同じ内容の Issue が開いていれば作らない。巡回に失敗したら失敗の Issue)。
  台帳・JSON・検収の台帳・原典の文字は変えない。`keepalive.yml` が毎月1日に定期実行を有効化し直す。手元では
  `python3 tools/watch_sources.py`(約4分)。Issue が来たときの手順は README「町のサイトの巡回」

### 残タスク(2026-12-12 更新)

**いまの状態**: 43計画のうち41計画にダッシュボードがある(kanbatsu・chiiki-nogyo は文書が公開されていないので作らない。
2026-10-10、依頼者の判断。ハブのカードは残す)。41計画とも段1〜3が済み、段3の指摘の扱い(H3)も全件決まった(未判断0件)。
残っている大きな作業は段4(人による確認)。検収が完了した計画と残りは、`python3 tools/audit_index.py`(目次 build/audit/index.html)と
`python3 tools/audit_autocheck.py <id> --status` で確かめる。

**依頼者の確認・判断が要るもの**
- [ ] 段4(人による確認)。kokudoriyou・partner・toshimaster の取り込みは PR #62。2026-12-11 の数(台帳と `--status` で数えた):
  41計画の台帳 15,668行のうち、要人確認の未了は922行(H1 153・H2 106・H4 663)で、31計画に残る。`--status` が完了の計画は10
  (jisshi・kodomo・kokudoriyou・kokyo-kanri・koutsu・partner・senryaku2・sogo6 と、台帳が0行の kyoiku4・security)。
  この数は 2026-11-06(DESIGN.md ADR-11)から変わっていない。
- [ ] 外した画像12枚(DESIGN.md ADR-9)の下図・写真の出どころを担当課に確かめ、問題がないと分かったものから asset を戻す。
- [x] 判断待ちだった7件は、2026-12-12 に依頼者が決めた(確認ページで選んだ。依頼者の決定):
  - taishin の耐震化の目標タブの札「既存住宅のうち耐震性不十分 2,040戸」の時点を、原典 p.13(図表2-11・2-12。2,040戸は平成37年度末の推計)のとおり
    「H37（R7）年度末（推計）」に直した(札の時点 asof だけ。値・名前・補足は変えていない。照合表は変わらない)
  - tokutei-jigyo の図「各役職段階の男女の人数」を、人数の積み上げ棒(stacked_bars)にし、割合であることを書いた注を外した(題・単位・棒が人数で合う。
    割合は、すぐ下の表の「女性割合(％)」の列にある)。図の種類は照合表に入るので、この図の16行が未検収に戻った(前は段1 13行・段2 3行で、人の確認の行は無かった)。
    段1と段2は原典の PDF が要るので PC で行う(「作業として残っているもの」の「PC で行う作業」)
  - youho の2表・bunkazai の1表で数値の列どうしを並べ替えたこと(PR #58)は、いまのまま(表の題が指す数の列を2列目に置く)。DESIGN.md ADR-8 の表に1行足した
  - 表の負の値は、DESIGN.md ADR-14 改定2 のとおり、すべて「△＋絶対値」で出す。原典の印(▲・-)にする表ごとの例外は作らない
  - jisshi の政策の見出しと分野の見出しが同じ見た目で続く点は、いまのまま
  - jisshi の事業名「滋賀県６町共同利用システム更新事業」の全角の「６」は、いまのまま(原典の文字 data/text・data/text_raw でも全角。前にここに書いた
    「原典は半角」は、原典の文字と合わなかった)。原典の PDF の見た目の確認だけが残る(PC。「PC で行う作業」)
  - partner の manifest の期間は、いまのまま(後期計画の R6〜R10。原典 honpen-03 p.1「この計画の期間は、令和 6 年度から令和 10 年度までの 5 年間」)
  - 計画をまたぐ見た目の2点(目標比の棒、増減の矢印の色)は、2026-11-08 に DESIGN.md ADR-14 で済んでいたので、判断待ちの一覧から外した
- [ ] 段3の原典の誤りの指摘を、43計画が片付いたあとで町へ一式で提供する(それまでは個別に伝えない)。
- [x] 原典の文字(PLAN_SCHEMA §10・DESIGN.md ADR-10)について決まったこと(2026-10-26、依頼者の決定):
  - ライセンス(PLAN_SCHEMA §10.6): hino-town-docs の LICENSE-DATA.md と同じ扱い。このリポジトリのライセンスの対象外で、著作権は各資料の
    発行者にある。機械で取り出したもので誤りや欠けがあることがあり、内容は原典で確かめる。DESIGN.md ADR-9 決定1 に書いた。データの段階で
    リポジトリに入れてよい
  - youho の令和7年3月策定の版(PLAN_SCHEMA §10.3): 前の版としてこのリポジトリにも置く(データの段階のあと。hino-town-docs のものは残す)
  - OCR の下書き(`data/ocr/`。PLAN_SCHEMA §10.4): いまは作らない。hino-ronten で sogo6 などを引く必要が出たときに依頼者が決める
    (2026-12-12 に依頼者が入れると決め、入れた。下の「作業として残っているもの」)

**作業として残っているもの**
- [ ] OCR の下書き(PLAN_SCHEMA §10.4。2026-12-12 に30ファイルを入れた):
  - 引用に使うための別の読み(生成AIの読み手がページの画像から書き写した字)の置き場所と形は、まだ決めていない。
  - hino-context・hino-ronten への連絡(事前に知らせる変更の7。台帳の列 ocr_method・ocr_date と置き場所 `data/ocr/`)。
- [ ] PC で行う作業(原典の PDF が要る。2026-12-12 の判断待ちの7件の決定から):
  - tokutei-jigyo の図「各役職段階の男女の人数」の未検収の16行の段1と段2。原典の PDF を sources_raw/tokutei-jigyo/ に置き、
    `python3 tools/audit_autocheck.py tokutei-jigyo --apply` → `--ai-items` → `audit-checker` 2人 → `--ai-record` → `--select` →
    `python3 tools/render_plan.py tokutei-jigyo && python3 tools/build.py && python3 tools/check_audit_display.py`
  - jisshi の事業名「滋賀県６町共同利用システム更新事業」の「６」が、原典の PDF(honpen p.16。PDF の17ページ)の見た目でも全角かの確認
- [ ] 資料の表(PLAN_SCHEMA §14・DESIGN.md ADR-20。2026-12-01 に文書と道具を入れた)。`data/hyo/pages.tsv` の260ページ
  (29計画。2026-12-01 の198ページ、12-02 の55ページ、12-03 の2ページ、12-12 の5ページ)を取り込んだ(表394・グラフ82・図19、計495。数は `build/hyo/ichiran.tsv`)。
  人の確認が済んだのは14表(koutsu)。残っていること:
  - 人の確認。2026-12-13 の数(台帳の note と kihyo で数えた)は、確認待ち166表(H1 67〔yojin 22 を含む〕・H2 63・H4 36)。
    H4 の数は案(資料ごとに1表。`tools/shiryo_hyo.py` の `H4_KAZU`。PLAN_SCHEMA §14.7)のまま、道具が36表に印を付けている。
    分かれた所の一覧は `<場所>/wakare.tsv`(リポジトリの外。2026-12-11 の調査の環境には無かった)。
    2026-12-11 に、koutsu の工程の表(39〜45ページ)の yojin の14表を依頼者が確かめて hito にし、同じページの ai2 の5表の矢印の期間も確かめた
    (PLAN_SCHEMA §14.5・14.7)。採れていない表(yojin)は、残り22(11計画。koutsu は p16-3・p22-2 の2)。
  - 画像の切り出し(`--gazo`)は、表とグラフの476枚が済んだ(PR #120〜#122 と、2026-12-13 の youho の11枚)。残りは `zu` 19 のうち切り出してよいものの判断(人。§14.8)。
  - 計画の JSON の table ブロックと、採った表の値が合わないもの(`python3 tools/shiryo_hyo.py --hikaku` の一覧。2026-12-11 は15ブロック)を人が見る。
  - hino-context・hino-ronten への連絡(事前に知らせる変更の10)。
- [ ] 計画のメタデータ(PLAN_SCHEMA §13・DESIGN.md ADR-19。2026-11-30 に文書と道具を入れた)。材料・束・指示の文は
  `python3 tools/keikaku_meta.py --zairyo`(リポジトリの外の /home/claude/yomi/meta に作る)、取り込みは `--torikomi <束> <a> <b>`、
  読み直しの束は `--naoshi`、hino-ronten の別名と版のつながりを入れ直すときは `--hino-ronten /home/kken78/GitHub/hino-ronten`、
  相手の当て直しは `--ate`、照合の一覧は `--ichiran`。
  2026-11-30 の状態: 束0〜8 と読み直しの束10〜14(21計画。同じ計画は束10〜14 の読みを使う)を取り込んだ。項目は368(根拠 27、自分の位置 32、
  関係 138、年月 41、期間 31、前の計画 12、経過 87。法定か任意かの字は0)。計画どうしの関係(関係と前の計画)は150件で、
  相手を id で指せたものは74件(読み手 54・策定の時点の版 20)、manifest に無い前の期の版に当てたものは10件、版の切り替わりと重なり系列までにしたもの
  (§13.13 の「版の切り替わり」。id は空で、候補 `kouho` に前後の版)は4件(shogai-fukushi7 p.45 の2件、kenko-shokuiku4 p.8 の2件)。総合計画の関連する個別計画(§13.8)は、
  作業ブランチ keikaku-meta-sogo を取り込み、sogo6.json から写した96項目がある(id で指せたもの 15、系列だけ 23。項目は全部で464)。開催の表の行の名前は、道具が
  見出しの会議の名前と引用の回の字から作る形にした(§13.7)。残っていること:
  - 2人の読みが分かれた項目(違いの一覧 /home/claude/yomi/meta/chigai-<束>.tsv。束10〜14 で 133項目。発行者の字の有無だけの違いが多い)を、
    人が原典で決める(決めた項目は `kihyo: "hito"`)。違いの一覧はリポジトリの外にあり、2026-12-11 の調査の環境には残っていなかった
    (data/meta には入っていない。いまは `kihyo` が hito の項目は0)。
  - 人が確かめる行の選び方(DESIGN.md ADR-19)と、台帳の人の確認。
  - hino-context・hino-ronten への連絡(事前に知らせる変更の9)。
- [ ] 公共施設等総合管理計画の施設概要の表(PLAN_SCHEMA §12・DESIGN.md ADR-17)の検収。文書(PR #104)、道具とデータ(validate_schema.py の §12 の検証、
  `tools/shisetsu.py`、検収の道具の直し、見本 `data/shisetsu/_shisetsutest.json`、check.yml の行、`data/shisetsu/kokyo-kanri-202203.json`〔99行〕、
  台帳のベースライン、README のライセンスの表。PR #105)、数の直し(PR #106)は main に入っている。残っていること: 台帳の658行
  (全部が未検収)の段1〜3(段1と段2は原典の PDF のある PC で行う。段3の記録 `data/source_issues/kokyo-kanri-202203.tsv` はまだ無い)。そのあと段4(依頼者)。
- [ ] 系列が5つを超えるチャート13枚を分ける(いまは6つめ以降に縞を付けた仮の形。段階6(グラフの描き方)で行う。ADR-14)
- [ ] 用語の説明(橋の健全度、水道の経営指標など)。原典を見ないと書けないので、原典のある PC で行う。
- [ ] kodomo と kokyo-kanri の計画の JSON の出典 honpen の url が町の掲載ページのままなので、本編の PDF の URL に直す
  (台帳 `data/sources_index.tsv` の url はすでに PDF。koutsu は ADR-9 の作業で直した)。
- [x] README の古い記述(定型フロー)を直す。計画数と kodomo の検収状況は、照合の状況の表示(ADR-11 段B)のプルリクエストで直した。
  定型フローと数は、2026-12-12 の文書の整理のプルリクエストで直した。
- [ ] hino-ronten への連絡(「外部の利用者(hino-ronten・hino-context)への連絡」の節):
  - sogo6 の施策体系の構造化が済んだら知らせる(jisshi の構造化と検収は issue #1・#2、附表の構造化と検収は issue #4 で知らせ済み)
  - 原典の文字(`data/text/`・`data/text_raw/`)と youho の前の版が入ったこと(PR #78)を知らせる。知らせたかどうかの記録は、このリポジトリには
    見つからない(hino-ronten の `inputs.lock.json`〔ae24c58〕は `data/text/`・`data/text_raw/` を読んでいる。2026-12-11 の調査)
  - 事業へ直接リンクする仕組み(id とタブ・折りたたみを開く処理)は、hino-ronten で必要と決まったときに別に行う
  - 附表 令和3〜7年度(fuhyo-r3〜r7)の検収の完了と、本文の3事業(fuhyo-r5 b048・fuhyo-r6 b064・fuhyo-r7 b176)の字の直し
    (PR #94)は、hino-ronten の issue #7 で知らせた(2026-11-06)
  - 附表の読みの注(`sic`。PLAN_SCHEMA §9。PR #95)が入ったことは、hino-ronten の issue #8 で知らせた(2026-11-06)
  - 施設概要の表(PLAN_SCHEMA §12)のデータが入ったら、表の id・key・置き場所を知らせる(hino-ronten の lock を上げるのは hino-ronten の作業)。
    データは PR #105 で入った。hino-ronten の `inputs.lock.json`(ae24c58)は `data/shisetsu/` を読んでいない(2026-12-11 の調査)
- [ ] ハブを幅320pxで見ると、計画カード(`.plan-card.in-band`)のためにページが10px横にずれる(ゲートBは360px以上を検査)。
- [ ] 論点4 デザイントークン統一の移行B(フォント・見た目の変化): rem 化と本文の底上げ(15→16px 等)。
  移行Aとは別のコミット群にして bisect できるようにする。全計画の再描画と目視が要る。

**完了(主なもの。詳しい経緯は git の履歴とプルリクエスト)**
- [x] tools/build.py(Phase 2。ハブを data/manifest.json から生成)、デザイントークン統一の移行A(ADR-6)、
  デザインシステム(ADR-8)、検収の仕組み(ADR-7・補遺 L、tools/audit_autocheck.py・audit_worksheet.py・audit_index.py)
- [x] kodomo・koutsu・kokyo-kanri の起票と検収(2026-10-10 まで。段4も完了)。kodomo は Phase 1(2026-07)に旧ハブの
  埋め込みから6タブを逆抽出して語彙を固め、原典との照合(886行)を 2026-10-10 に終えた
- [x] 残り36計画の起票(2026-10-10、バッチ1〜7、PR #30〜#43)。本編の判断・OCR の扱いは各プルリクエストに記録
- [x] 人の確認を減らす仕上げ(2026-10-11、PR #45〜#49): 文字データにない値を段2へ回し(要人確認 2,229→1,244行)、
  段3の指摘を依頼者の基準で仕分けて未判断を0件にした。段4の目次(PR #50)
- [x] hino-ronten との取り決め(PR #51)、12計画の計画期間を manifest に反映(PR #53)、ハブの年表の目盛り(PR #52)
- [x] programs の事業の key と、実施年度・事業費・節の計(PR #54)。jisshi の主要事業を事業の単位に(PR #56)
- [x] 出典の PDF ページの差を範囲ごとに持てるようにした(pdf_page_offsets。shogai-keikaku。PR #57)
- [x] 点検で見つかった問題のうち JSON で直せるものを33計画で直した(PR #58。照合表の行は変えていない)
- [x] 原典の文字(DESIGN.md ADR-10。2026-10-26): 決まり(PR #76)、道具 `tools/extract_text.py`・`tools/check_source_text.py`(PR #77)、
  台帳の PDF の行140の `data/text/`・`data/text_raw/` と台帳の列、youho の令和7年3月策定の版、検証の CI と README のライセンスの節(PR #78)
