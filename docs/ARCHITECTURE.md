# Predictjra 現行構成

## 責務と依存関係

| 領域 | 主な入口 | 依存・保存先 |
|---|---|---|
| 01 最新データ取得 | scripts/run_update_races_safe.py, recover_results.py | predict_engine.py → production shim → jra/baseline_v68.py |
| 02 競走データ補完 | scripts/raw_racing_data.py | build_history_cache.py, raw_acquisition_gate.py, history_cache/raw_racing |
| 03 理論研究 | scripts/continuous_lab.py | theory_lab.py, integrated_research.py, index_research.py, raw_racing_research.py, promotion_gate.py |
| 04 予想再構築 | scripts/production_replay.py | 採用イベント・固定スナップショット・再構築キャッシュ |
| 05 ページ公開 | scripts/build_prediction_lists.py, build_race_catalogue.cjs, build_lab_dashboard.py | 公開用の予想・研究データだけを生成 |
| 06 研究期間拡張 | scripts/research_extension.py | research_period.py, build_history_cache.py, research_extension |
| 07 競走格補完 | scripts/race_grade_backfill.py | 検証済み格を history_cache/race_grades に保存 |

- scripts/core/policy.py：共通の研究期間・指標・再取得間隔等。
- scripts/jra/baseline_v68.py：固定基準ロジック。直接変更しない。
- scripts/prediction_logic_candidate.py / prediction_logic_production.py：研究・本番の個別入口。
- scripts/logic_lab.py、single_win_d2.py、single_win_d3.py は現役依存先があるため保持。世代番号やファイルの古さだけで削除しない。
- 研究・採用・予想データの既存パスとCLIの互換性を維持する。

## 公開フロントエンド

- index.html / logic-lab.html：画面構造と共通ヘッダー。公開時の内容ハッシュでCSS・JSのバージョンを揃える。
- assets/prediction-core.js：予想一覧表示に必要な既存予想の参照・回収率・枠番計算。ブラウザとNodeの公開ビルドが共用する。予想理論の研究・採用を行わない。
- app.js：予想一覧の描画・操作・遅延取得。最新2開催日を先行表示し、年度別集計を追加。折りたたみ中は表を生成しない。
- logic-lab.js：研究結果・進捗・履歴の描画。取得内容に応じて該当セクションだけ更新。
- styles.css / logic-lab.css：共通・研究固有の表示定義。

## 公開データ契約

- data/race_lists/recent.json：直近2開催日の先行表示。
- data/race_lists/catalogue.json：全公開年度の成績、日別成績、対応月ファイルの一覧。v2は直近日付のみを収録し、詳細は同じ版のrecent.jsonから再利用する。先行取得が失敗・版違いの場合はカタログ指定の月別ファイルから復旧する。
- data/race_lists/shards/YYYY-MM-HASH.json：内容ハッシュ付き月別詳細。開催日を開く場合のみ取得し、同一ファイルは再利用。
- 先行表示と一覧の公開版が一致することを確認する。旧公開版との混在を避ける。
- 従来のlive.json・月別JSON・元の公開レースファイルは移行・障害時の互換性のため保持する。
- 公開ビルド時は全レース・開催日・回収率を照合。格以外の予想一覧の内容も照合する。

## 検証と変更管理

- scripts/test_prediction_frontend.cjs：集計、購入条件、遅延描画の挙動。
- scripts/test_current_ui.py：現行の9列・枠番・判定マーク・同着表示・モーダル廃止・レイアウト。
- scripts/run_regression_tests.py --profile quick / full：モデル・データ・現行UIの回帰テスト。
- docs/legacy-ui-tests/：廃止仕様・過去のUI契約の履歴。現行テストの実行対象外。
- 変更の際は研究中のチェックポイント・保存済み事実・採用イベントを改変しない。大規模なファイル移動は依存関係を確認して段階的に行う。

2026-12-11: 公開データの分割・キャッシュ・UI責務分離・テスト整理。研究計算の意味を変更しない。

2026-12-11: 新規研究ラウンドでは完了開催日の全入力・過去年度のGitツリーを識別し、訂正時は新しいsourceCommitを採用する。既存計画は変更しない。新規plan/reportのresearchManifestには生成時コード・依存バージョン・方針・理論設定指紋を記録する（実行環境の完全固定とは別）。

採用・再構築の保存契約：採用イベントはコード・依存版の記録を持ち、記録済みファイル変更時は推論を拒否する。完全な旧環境実行は未実装。再構築は正規データを変更せず、入力署名・予想指紋で版を分離し、manifestのsnapshotIdから旧版を参照できる。これは再構築完了の記録であり公開成功時刻の証明ではない。

研究画面の年度境界・理論数・検証グループ数は公開dashboardのperiodsに含む共通policy値を参照する。旧dashboard向けの既定値は残す。PagesビルドでPython精算／研究評価とJavaScript集計の固定入力照合を行う。旧指数フォールバックは保存予想欠落時の互換経路として残す。

2026-12-11: ブラウザ旧指数表の固定札幌サンプルおよびその初期人気計算を廃止。予想が欠落した旧データは当該レース自身のメタデータだけを参照する。公開カタログ生成時に全対象レースの利用経路をLEGACY INDEX AUDITとして記録する。固定サンプルを必要とする実データがあれば公開を停止する。

共通処理の責務：core/research_metrics.pyは評価の純粋計算を担当し、build_lab_dashboard.pyは公開集計を担当する（旧importの再公開は互換用）。core/json_io.pyは必須／任意JSONの読込、厳密なJSONの保存、同一ディレクトリの一時ファイルによる原子的置換を担当する。既存のインデント、キー順、改行、サイズ制限は呼出側で指定する。通信再試行やデータ版の移行は別責務とする。

通信共通層 core/http_io.py はHTTP応答の読込と文字コード取得、公開JSON比較の共通ヘッダーを提供する。取得元固有の上限・文字コードの推定・再試行・照合は呼出側の責務。core/schema_versions.py は独立した既存データ契約の版識別子をまとめ、改修だけで版を変更しない。

## ソース記述・命名規則

- Pythonはsnake_case、JavaScriptはcamelCase、共通定数はUPPER_SNAKE_CASE。Pythonは4スペース、JavaScriptは既存の2スペースを基本とする。新規共通関数は役割と入出力の境界を明示する。
- 保存済みJSONキー・公開API・CLI引数・理論識別子は互換契約であり、表記統一を理由に変更しない。固定基準ロジックの改変や無関係な大量整形は行わない。
- 全回帰テストは03理論研究の手動full_regressionで独立ジョブとして起動できる。通常研究のテストキャッシュと継続処理は維持する。静的監査はPython AST、Node構文、ファイル参照を検査する。CSS候補は動的参照を含むため削除根拠にしない。

結合テストでは一時ディレクトリの合成レースだけを使い、採用イベントから固定報告照合・再構築・公開・R0復帰までの処理を検査する。モデル推論の一部と取得は固定fixtureで代替する。別の監視テストでは実際の区間計算・復帰判定を用い、本番設定や正規レースデータは書き換えない。

全回帰専用実行は通常研究と別のconcurrencyグループを使い、研究ジョブと自動継続を起動しない。手動full_regressionまたは[full-regression]を含む明示的な保守コミットで実行する。

公開成果物は明示許可されたUI・予想データ・画像だけを配置する。内部採用コード指紋・過去設定・再構築グループ署名は公開dashboardに含めない。公開前にaudit_public_artifact.pyで全ファイルと公開イベントのキーを検査し容量も計測する。既存ブラウザ互換の元レースJSONは残す。

## データ復元

`python scripts/restore_data_snapshot.py <commit> <repository外の新規ディレクトリ>` でコミット済みdata/を検証付き復元する。元リポジトリ・作業ツリーは変更しない。Git blob指紋とファイルSHA256を検証し、snapshot-manifest.jsonに記録する。コミット前データ・Gitリポジトリ自体の消失は保護できないため、外部保管は別途必要。公開用HTMLの日付・年度・件数はエスケープする。

## 容量・保存方針と権限

- 07競走格補完の既存監視でstorage_audit.pyを実行し、コミット済みツリー容量・同一blobの論理重複・大容量ファイル・研究完了/未報告ディレクトリを計測する。750 MiB全体、400 MiB研究、80 MiB単一ファイルは暫定警告値であり、書込みを止めない。Git履歴全体の容量とは異なる。
- 計画・報告・採用判定・固定データ識別子・再構築manifestと対応グループ・進行中チェックポイントは保全する。latest/report等の同一blob参照は互換性のため維持する。未報告ディレクトリは中断中の研究を含むため、削除候補とみなさない。削除や履歴書換えは別途依存検証・復元確認後に判断する。
- Pagesのビルドはcontents/pages読取、公開ジョブだけpages書込とOIDC、通知はactions読取に限定。研究/補完の継続ジョブはactions書込のみ。データ保存ジョブの必要権限は維持。

公開容量の暫定警告は200 MiB（成果物全体）と256 KiB（recent+catalogueの非圧縮合計）。軽量一覧は頭数が確定して全表示馬番をカバーできる場合のみ冗長な枠番を除去し、元JSONは保持する。保守回帰runnerの`--profile changed --changed-from <base>`はコミット済み差分を対象に、文書・HTML/CSSだけの限定ケースを縮小し、それ以外は全件検証する。通常Actionsのテストを省略しない。

## 研究ラウンド境界での保守停止

scripts/research_maintenance.jsonのpauseAfterRoundを指定すると、そのラウンドの評価・報告・採用判定・保存まで完了した後、次ラウンド開始前に停止する。定期起動でも評価を開始しない。nullで再開する。停止中は研究のstale警告のみ抑制し、失敗などは監視を維持する。途中ラウンドや過去報告は変更しない。

## 165完了後の保守（第1段階）

新規研究計画のresearchManifest v2は実際の追跡対象コード内容、Python、数値計算依存版、プラットフォーム、スレッド設定を固定し、各sliceで照合する。差異時は停止し、旧環境を自動復元しない。年度別の選馬予想は日付・レースID・本命対抗・相手・除外馬の順序付きSHA256指紋を記録し、採用時の研究再構築で照合する。既存の報告、採用条件、理論数、166の未開始状態を維持する。

## 選馬年度スコアの再利用

新規研究はwalk_forward_scoresで開催日単位の事前スコアを生成し、理論選択・精算から分離する。同一年度の全入力、実行環境、モデル系統集合、学習日程が一致した時だけgzip JSONを再利用する。結果ラベルが付いたスコア、指紋不一致、順序違い、破損、上限超過はキャッシュミス。Git研究履歴へ保存せずActionsキャッシュで最大8年度/条件ファイルを保持する。各ファイルは圧縮64MiB、展開256MiB以下。予想指紋と精算の一致は合成テストで検証し、実年度の効果は再開後に計測する。指数研究側は別対応。

指数研究は年度をまたぐwalk-forward学習を維持し、全期間の順序付きレース・原データGitツリー・モデル設定（選択専用minWinRatioを除く）・実行環境・学習閾値の一致時のみ確率3系列を再利用する。実際の予想・精算は政策ごとに毎回実行。別のActionsキャッシュに最大8ファイル（各圧縮64MiB/展開256MiB）を保持し、破損・馬番や順序・項目・値の不一致は再計算する。モデル変更が多い指数側の実際のヒット率は再開後に測定する。

保守停止状態は公開dashboardのstate=pausedとmaintenance.pausedで明示し、全回帰等のActions稼働より優先する。新規採用時には研究実行環境との一致を検証し、採用後の推論はPython・数値計算依存版・実コード・プラットフォームの相違を拒否する。ライブの採用理論学習・推論時は数値スレッド数2に制限する。旧版環境を自動再現するものではなく、環境更新時の復元手順が残る。

進捗表示は生成・4研究区分・採用判定の単一連結バーと、独立した本番反映枠。保存済み理論年検証割合で塗り、実行中の工程だけ未完了領域をアニメーション表示。停止・reduced-motionでは静止する。馬番枠色は色相の区別を維持して有彩色HSL彩度50%を基準に統一し、全8枠で文字コントラスト4.5以上を検証する。保守ベンチマークは実データR165の2022年を一時領域で再計算し、保存済み年度/月別精算・cold/warm指紋を照合する。通常の研究や保存済み結果は変更しない。

枠色は有彩色のHSL彩度を約65%へ変更（無彩色2枠は維持）。全枠の文字コントラスト4.5以上の自動検査を維持する。研究精算ではadd_manyにより同一予想の払戻を一回計算して年度/月別集計、指数の学習前共通予想へ配分する。購入金額・回収額・的中・上限付き回収額の意味は変えない。

## 数値実行環境の固定

成功したrun48733732573のCPython 3.13.18、scikit-learn 1.8.0、numpy 2.5.5、scipy 1.18.1、pandas 3.1.2、joblib 1.6.0、threadpoolctl 3.8.0を固定する。requirements.txtを共通参照し、01/02/03/04/06の計算ジョブは同一Pythonパッチ版を使用する。CIで実インストール版と固定値を照合する。OSやBLASバイナリ自体を完全固定するものではなく、依存更新は研究境界で再現性を確認して行う。R165/2022年のキャッシュ実測は66.09秒→26.93秒（2.45倍）、保存済み精算と予想指紋一致。現行ラウンドは停止したまま。
