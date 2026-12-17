# 旧研究方式の隔離検証コード

旧3ヒート方式とR246前後の導入検証は完了済み。ここは履歴保存用で、現行の02 理論研究・06 システム保守の実行対象ではない。

下記10ファイルは、L294確定後の保守停止中に元の内容を変更せず scripts/ からこのディレクトリへ移した。移行前のコードを再実行する場合は、当時の対応するGitコミットを別作業ディレクトリに取得し、当時の依存環境と隔離データ・成果物を用いること。現行環境での直接実行を保証しない。

| ファイル | 当時の用途 |
|---|---|
| renewal_v2_trial.py | 3ヒート導入時の実データ試験 |
| renewal_v2_boundary_trial.py | 旧方式の境界・採用判定の実測 |
| renewal_v2_speed_trial.py | 旧ルール生成の高速化同一性確認 |
| test_renewal_v2_e2e.py | R246～248の3ヒート連続実測 |
| test_renewal_v2_e2e_dashboard.py | 上記実測の旧ダッシュボード生成 |
| test_renewal_v2_e2e_browser.cjs | 旧親ルール表のブラウザ検証 |
| test_renewal_operational_v2.py | 旧試験成果物を用いた引継ぎ・保存試験 |
| test_renewal_cutover_diagnosis.py | 移行時の限定ラウンド診断 |
| test_renewal_rule_public_v2.py | 旧3ヒートの親ルール公開契約 |
| test_renewal_rule_state_v2.py | 旧3ヒートの成果物引継ぎ・再開検証 |

現行のモデル・ルール生成、採用判定、凍結計画、旧理論再現に必要な core モジュールは保持する。現行のテストは scripts/ に残し、過去試験の記録だけを分離する。

## R201導入時の実データ隔離検証・完了済み移行

L294確定後の保守停止中に、以下のファイルも元のGit blobを保ったまま分離。旧実データ隔離検証はR200停止とR201未開始を要求するため、現行preflightでの使用を終了した。移行用CLIはそれぞれ当時の一度限りの停止境界を要求する。現行の検証および `scripts/core/renewal_rule_cutover.py` は保持する。

- `test_renewal_adopted_runtime_real.py`
- `test_renewal_coordinator_real.py`
- `test_renewal_handoff_real.py`
- `test_renewal_inference_real.py`
- `test_renewal_persistence_real.py`
- `test_renewal_report_real.py`
- `test_renewal_round_real.py`
- `test_renewal_worker_real.py`
- `migrate_public_round_numbers.py`
- `renewal_rule_cutover.py`
