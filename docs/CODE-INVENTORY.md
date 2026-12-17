# 依存関係監査・整理記録

2026-12-17。初回の全追跡対象ソース監査は [01 ページ公開の実行記録](https://github.com/nobusukeyanagi/predictjra/actions/runs/49977251844) で正常終了。245ファイル・985静的参照を確認した。

静的分類は自動削除の根拠ではない。研究ランタイム指紋には scripts 内の非テストPythonが含まれるため、研究ラウンド途中に移動・削除・編集しない。

## 個別確認対象

| ファイル | 保持・整理方針 |
|---|---|
| optimize_single_win_d2.py / single_win_d2.py | 互換CLI・import入口。test_project_layout.py の契約に基づき維持 |
| scripts/optimize_single_win_d2.py / scripts/optimize_single_win_d3.py | D2/D3研究の手動再現用。現行研究と分離候補 |
| scripts/prediction_logic.py | 互換import入口。維持 |
| scripts/benchmark_index_cache.py / scripts/benchmark_research_cache.py | 手動性能測定用。通常実行と分離候補 |
| scripts/check_index_public_trial.py / scripts/check_index_replay.py / scripts/check_next_research_round.py | 実データ・再現性確認用。検証専用として整理候補 |
| scripts/migrate_public_round_numbers.py | 番号移行用。再実行要否と保存契約を確認後に整理 |
| scripts/publish_history_archive.py / scripts/publish_history_archive.sh / scripts/publish_resumable_year.sh | 保存・公開の手動入口候補。外部参照と復旧手順を確認 |
| scripts/renewal_rule_cutover.py | 研究方式移行用。旧計画の再現・参照を確認後に整理 |
| scripts/renewal_v2_boundary_trial.py / scripts/renewal_v2_speed_trial.py | 導入時の検証用。検証専用として分離候補 |
| scripts/reselect_unified_main.py / scripts/resettle_all.py | 過去理論・結果の手動再集計候補。保存データへの影響を確認 |

全18ファイルについて、上記は静的監査からの用途仮分類であり、個別の実行経路・動的参照・再現契約の完全確認前には削除しない。

## 実施済み

- 旧並列処理移行用の一時的な置換処理を撤去。現行02が参照する入口と将来の安全な境界切替フックは維持。
- 06の全回帰後に再実行されていた7件のテストを整理。全回帰に含まれるため検証範囲は維持。独立した構成検証ジョブも維持。
- 研究計算、研究設定、計画・報告・採用イベントは変更しない。

## 旧研究方式の検証コード分離

[archived-rehearsals](archived-rehearsals/README.md) に8ファイルを移すための一時処理を準備した。全6本の現行ワークフローに直接参照がないことを確認済み。実行直前にも全アクティブソースの参照・元ファイルのblob指紋を検査する。凍結済みラウンドは変更せず、次の未凍結境界でのみ移動・コミットし、一時処理自身も撤去する。旧試験成果物依存のCLIを通常回帰の対象から外す一方、現行の回帰・移行互換テストは維持する。

### L294停止前の追加調査

旧3ヒートの `test_renewal_rule_public_v2.py` と `test_renewal_rule_state_v2.py` は、移動予定の `renewal_v2_trial.py` を参照し、廃止済みActionsの実測成果物が必須である。これらも同じアーカイブ対象とし、計10ファイルとする。現行の配分・単一系統・凍結計画の検証は残す。

番号移行用 `migrate_public_round_numbers.py` とR267専用移行CLIは過去の境界限定処理。ベンチマーク2件、実データ確認3件、予想再集計・保存CLIは現在も手動保守に使用し得るため、移動は停止後の精査対象とする。互換入口は保持する。

06の構成確認ジョブで、予定するアーカイブのファイル指紋と外部静的参照を読み取り専用で検査する。停止設定が有効な間は自動移動されない。L294完了後、L295未凍結・保守停止を確認してから別コミットで整理する。

### L294確定後の整理

L294の確定、L295の計画未作成、停止境界294を確認。事前検証が正常終了した10ファイルを元のGit blobのまま `docs/archived-rehearsals/` へ移動し、移行専用の一時フックを撤去した。研究状態・履歴・採用イベント・停止設定は維持する。旧理論の再現用coreモジュールは変更しない。

06の旧R201専用preflightは当時の停止条件（R200停止）に依存しており、現行の保守停止では実行できない。旧構成を `docs/archived-workflows/maintenance-r201-preflight.yml` に保管し、現行preflightを直近の確定ラウンドの監査・隔離再現に更新した。保存済み108理論・採用判定・引継ぎ・停止条件を照合し、選出モデルの12理論を再計算、選出理論の予想指紋を独立再現する。全108理論を新規に計算する試験ではない。既存の旧実データ検証CLIは今回保持し、現行preflightの結果確認後に別途分離候補とする。

### 追加のアーカイブと保持方針

R201導入時の実データ検証8件と完了済みの移行CLI2件を追加分離。合計20件を元のblobで保全する。現行preflightの実データ再現、全回帰、隔離復元・停止検証は維持する。アーカイブ済み入口の誤参照・誤実行を防止する検証を追加した。

次の手動保守・研究支援入口は、現行の自動運用から独立するが、機能そのものは廃止されていないため現位置に保持する。

- 性能・再現性調査：benchmark_index_cache.py、benchmark_research_cache.py、check_index_public_trial.py、check_index_replay.py、check_next_research_round.py、test_renewal_rule_compat.py（実行対象と引数を明示して使用）。
- 予想・保存保守：publish_history_archive.py / .sh、publish_resumable_year.sh、reselect_unified_main.py、resettle_all.py（本番データへの書込可能性があり、必要時のみ独立した手順で実施）。
- 既存互換入口：ルートのD2関連、scripts/prediction_logic.py、D2/D3最適化ツール。既存利用者との契約を壊さない。

過去の採用理論は記録されたGit revisionと依存環境から再現する。今回のソース整理に伴い、新規ラウンドのランタイム指紋は変わるが、過去の指紋・凍結計画・採用イベントは更新しない。

### 再開前の確認条件

L295を凍結・開始する前に、現行ソースの全回帰、公開画面、データ復元、保守停止、アーカイブ参照禁止、直近確定ラウンドの実データ再現がすべて成功していることを確認する。実行中の検証は成功とみなさない。停止設定294は再開の明示指示まで変更しない。ランタイム指紋が変わるため、旧キャッシュが利用できない場合がある。研究方式・評価・保存契約は変更しない。
