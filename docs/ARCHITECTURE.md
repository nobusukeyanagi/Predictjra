# YANAGI SYSTEM FOR JRA 現行構成

2026-12-17時点。過去の設計・移行・実測記録は [ARCHITECTURE-history.md](ARCHITECTURE-history.md) に保全する。

## 1. 責務と依存関係

| 領域 | 主な入口 | 責務 |
|---|---|---|
| 01 ページ公開 | .github/pages/preflight.sh, build.sh | 公開成果物のみを生成し、検証後に公開 |
| 02 理論研究 | scripts/renewal_operational.py | 研究計画、モデル別検証、採用判定、原子的なラウンド確定 |
| 03 予想再構築 | scripts/production_replay.py | 採用イベントに対応する公開用予想の再計算 |
| 04 最新データ取得 | scripts/run_update_races_safe.py, update_races.py | 最新開催・予想・結果の保存、運用監視 |
| 05 競走データ補完 | scripts/raw_racing_data.py, race_grade_backfill.py | 事実データ・欠損・格・研究期間の補完 |
| 06 システム保守 | scripts/renewal_recovery.sh, run_regression_tests.py, restore_data_snapshot.py | 研究復旧、回帰・復元・隔離検証 |

現行Actionsは上記6件のみ。公開と研究は独立しており、研究ラウンドの次回起動を公開完了で待たせない。採用時の予想再構築・通知等の連携条件は各ワークフローを正とする。

## 2. 理論研究

- 研究期間：2020～2024年固定。判定期間：2025年以降の確定済みレース。新馬戦は除外。
- 1ラウンド108理論（9モデル×12共通ルール）。L281以降は単一系統。
- L290以降のモデル：継承3、進化3、育成0～2、探索1～3。ルール：継承2、進化6、探索4。
- 継承モデルは高評価・安定性・独自性の3役割。育成元は直前ラウンドの育成・探索系統から研究評価順に選定し、継承モデルと同一の系統を除く。ルールは研究評価順で選定する。
- 選出理論は研究評価1位。研究評価・判定評価の両方で採用理論を上回ることを採用条件とし、保存・再現・公開の整合性検証を維持する。
- 理論番号はL、ルール番号はR。L290以降はモデル単位の12連番。過去ラウンドの番号は変更しない。

### 主な研究コード

`scripts/core/renewal_allocation.py`、`renewal_generation.py`、`renewal_rule_policy.py` がモデル・ルール生成方針を担う。`renewal_operational_v2.py`、`renewal_rule_round_v2.py`、`renewal_worker.py`、`renewal_rule_boundary_v2.py`、`renewal_session.py` が計画・検証・確定処理を担う。確定済み境界・報告・採用イベントと凍結済み計画は保存対象とする。

`scripts/core/research_runtime.py` は追跡対象Pythonソース、依存パッケージ、Python版、実行環境の指紋を確認する。ラウンド途中で計算コードや依存を変更しない。旧理論の再現と現行研究の依存を確認してから整理する。

## 3. 公開処理

- `index.html` / `app.js`：予想・結果・年度別集計。
- `logic-lab.html` / `logic-lab.js`：研究結果・採用判定・進捗・履歴・方針。
- `styles.css` / `logic-lab.css`：共通・研究固有の表示。
- `assets/prediction-core.js`：ブラウザ・公開ビルドで共用する予想表示と集計。

01と06の公開検証は同じ `.github/pages/preflight.sh` / `build.sh` を使用する。生成物は `_site` に限定し、研究状態を書き換えない。公開ファイルの許可一覧、HTMLとJS/CSSの内容ハッシュ、公開成果物監査を維持する。

`scripts/build_lab_dashboard.py` が公開集計の原型を作成し、`.github/pages/dashboard_pipeline.py` が以下を順に実施する。

1. 経過時間、継承ルール、継承・育成モデル表示の補完。
2. 保存された番号・評価・研究履歴の監査。
3. 公開用L/R番号の正規化と検証。
4. 確定済み計画に基づく候補理論の系譜補完。

独立した表示補助処理は `.github/pages` に置く。研究ランタイムに含めない。

### 公開データ契約

予想ページは `data/race_lists/recent.json`、`catalogue.json`、内容ハッシュ付き月別shardを使用する。旧live・月別JSON・元レースJSONは互換性のため保持する。先行表示とカタログ・詳細の版一致、全レースの整合性、研究評価と精算の一致を検証する。

研究ページは `data/logic-lab.json` の集計を参照する。公開成果物には許可されたデータのみを含め、未公開研究入力・内部コード・秘密情報を配布しない。

## 4. 検証と保守

- 01：構造・番号・データ・公開成果物の検証、ソース変更時のPC／スマートフォン検証。
- 06：15分ごとの研究復旧監視、週次の復元訓練。手動regression（回帰・復元）、acceptance（回帰・復元・画面・停止検証）、preflight（最新確定ラウンドの保存・実データ隔離再現検証）。
- `python scripts/run_regression_tests.py --profile quick` または `--profile full`：ローカル／保守用回帰検証。
- `python scripts/restore_data_snapshot.py <commit> <repository外の新規ディレクトリ>`：コミット済みデータを指紋照合付きで復元する。元リポジトリを変更しない。

停止時は `scripts/research_maintenance.json` の `pauseAfterRound` を指定し、当該ラウンド確定後の境界で停止する。再開はnull。停止・復旧・研究計画の検証を迂回しない。

## 5. 変更管理

- Pythonはsnake_case、JavaScriptはcamelCase、定数はUPPER_SNAKE_CASE。既存の保存データキー・CLI・理論番号は互換契約として扱う。
- 現行処理・歴史的互換処理・試験専用処理を区別する。古さや参照文字列の不足だけでは削除しない。
- 研究途中の計算コード変更、大規模ファイル移動、依存更新は避ける。必要な場合は凍結前の境界で回帰検証する。
- 誤ったデータでの公開を防ぐ検証は削減しない。正確性の検証と表示仕様の検証は分離する。
- 公開・保守・研究・データ更新の各ジョブに必要最小限の権限を割り当てる。

過去の詳細な測定結果・設計経緯は [構成・保守の過去記録](ARCHITECTURE-history.md)、[開発・運用記録](README-history.md)、[D2モデル](SINGLE_WIN_D2.md)、[D3モデル](SINGLE_WIN_D3.md) を参照。

## 6. コード整理時の依存関係監査

ソース変更時の01ページ公開では、従来の構文・参照監査に加え、`.github/pages/dependency_inventory.py` で追跡対象コードを分類する。Pythonの相対import、Actionsから呼ばれる共通シェル・Python、HTMLからの静的参照を追跡し、現行運用、保守・検証、間接・旧互換、要確認の候補をログに出力する。動的参照や外部CLI、過去の凍結済み理論の再現は静的解析だけでは判定できないため、自動削除しない。

個別の依存関係監査結果・整理候補は [CODE-INVENTORY.md](CODE-INVENTORY.md) を参照。

完了済みの導入・移行・旧実測CLIは [archived-rehearsals](archived-rehearsals/README.md) に保全する。現行の自動検証と再現用coreモジュールは維持し、手動保守入口の区分は [CODE-INVENTORY.md](CODE-INVENTORY.md) に記録する。
