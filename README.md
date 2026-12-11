# YANAGI SYSTEM FOR JRA

中央競馬の予想・回収率検証・継続的な理論研究を行うシステム。

- [予想ページ](https://nobusukeyanagi.github.io/Predictjra/)
- [予想理論研究](https://nobusukeyanagi.github.io/Predictjra/logic-lab.html)
- [構成と保守方針](docs/ARCHITECTURE.md)
- [過去の開発・運用記録](docs/README-history.md)
- [D2モデルの記録](docs/SINGLE_WIN_D2.md)
- [D3モデルの記録](docs/SINGLE_WIN_D3.md)

## 自動運用

| Actions | 役割 |
|---|---|
| 01 最新データ取得 | 最新予想・結果・欠損結果取得、手動の過去データ検証 |
| 02 競走データ補完 | 確定済みレースの事実データ取得・欠損補完 |
| 03 理論研究 | 独立した4区分で理論を生成・評価・採用判定 |
| 04 予想再構築 | 採用理論による公開用予想再計算 |
| 05 ページ公開 | GitHub Pages への公開 |
| 06 研究期間拡張 | 採用数に応じた過去年の取得・検証 |
| 07 競走格補完 | 全公開レースの格・競走条件を少量ずつ取得・保存 |

研究期間は2022～2024年から開始し、採用研究理論が1件増えるごとに検証済みの過去年を追加する。判定期間は2025年以降。途中のラウンドは固定スナップショットで完了させる。

選出は研究評価の1位のみ。単勝・三連単回収率の平均で評価し、研究・判定評価の両方が採用理論を上回ることを採用条件とする。本番適用可能性・同一期間比較等の運用ガードも維持する。過去成績は将来の収益を保証しない。

## 保守

`python scripts/run_regression_tests.py --profile quick` / `--profile full`

設定の共通定義は `scripts/core/policy.py`、固定JRA基準ロジックは `scripts/jra/baseline_v68.py`。基準スナップショットは変更せず、新バージョンを別モジュールとして検証する。保存データ、公開パス、既存CLI入口は維持する。
