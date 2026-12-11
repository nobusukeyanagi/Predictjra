# Predictjra 現行構成

- `scripts/core/policy.py`: 研究期間・評価指標・検証間隔・再取得間隔の共通設定。
- `scripts/jra/baseline_v68.py`: 既存JRA予想ロジックの固定スナップショット。直接編集せず、新しい候補は別バージョンにする。
- `scripts/prediction_logic_candidate.py` / `prediction_logic_production.py`: 検証・本番の個別入口。研究理論の採用は別途 promotion_gate が管理する。
- `continuous_lab.py` / `integrated_research.py` / `theory_lab.py`: 継続研究・4区分の理論生成。旧 `logic_lab.py` は集計・結果検証等の現役依存先のため保持。
- `raw_racing_data.py` / `build_history_cache.py` / `research_extension.py`: 競走データ補完・履歴再構築・研究期間拡張。
- `promotion_gate.py` / `production_replay.py`: 採用・復帰・公開予想再構築。
- `single_win_d2.py` / `single_win_d3.py`: 現役モデルの依存先。世代名のみを理由に削除しない。
- 6本のActionsと保存済み研究・予想データのパスは維持する。

2026-12-11: 機能・予想式を変えない構造整理。既存CLI入口・テストは互換性のため維持する。
