"""Exact operational Discord message formatting."""
from discord_health import format_health, URL
alerts=[{"message":"01 ページ公開：連続失敗 3回"},{"message":"02 理論研究：長時間実行・待機（153分）"}]
assert format_health(alerts,"nobusukeyanagi/predictjra")==(
    "🏇JRA予想研究が正常に稼働していません⚠️\n"
    "01 ページ公開：連続失敗 3回\n"
    "02 理論研究：長時間実行・待機（153分）\n"
    +URL+"\nhttps://github.com/nobusukeyanagi/predictjra/actions")
print("PASS operational Discord message formatting")
