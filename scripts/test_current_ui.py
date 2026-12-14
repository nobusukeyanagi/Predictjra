"""Current prediction UI contract; independent of obsolete index-modal versions."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.js").read_text(encoding="utf-8")
CORE = (ROOT / "assets/prediction-core.js").read_text(encoding="utf-8")
CSS = (ROOT / "styles.css").read_text(encoding="utf-8")
HTML = (ROOT / "index.html").read_text(encoding="utf-8")

def main():
    assert "index-modal" not in APP + CORE + CSS
    assert "race-detail-trigger" not in APP + CSS
    assert "prediction-core.js" in HTML and "app.js" in HTML
    assert HTML.index("prediction-core.js") < HTML.index("app.js")
    assert 'rel="stylesheet"' in HTML and "Date.now()" not in HTML
    assert "grid-template-columns: minmax(160px, 1fr) 420px 30px;" in CSS
    assert ".overall-card {" in CSS and "border-radius: 0;" in CSS
    assert "border: 3px solid var(--hit);" in CSS
    assert "予想対象外" in APP and "predictionDisabledDetail" in CORE
    assert "if (debut) return 'payout-miss';" in APP
    for role in ("main","second"):
        assert f".horse-box.result-role-{role}::before" in CSS
    assert "result-role-danger" not in APP + CSS
    assert ".race-table thead .column-row th:nth-child(2){text-align:center!important" in CSS
    for token in ("width: 14px;","height: 14px;","border-radius: 50%;",
                  "min-height: 27px","width: 27px !important;","height: 27px !important;"):
        assert token in CSS, token
    assert "border: 1.2px solid var(--hit);" in CSS
    for token in ("trifecta-result-stack","trifecta-result-line","trifecta-payout-stack",
                  "trifecta-payout-row","win-payout-stack","win-payout-row","multi-payout-row"):
        assert token in APP and token in CSS, token
    assert "triHit && triRate != null ? percent(triRate) : ''" in APP
    labels = ["レース","クラス","本命","対抗","相手","結果","判定","単勝","三連単"]
    assert "".join(f"<th>{label}</th>" for label in labels) in APP
    widths = [96,60,54,54,168,156,66,90,126]
    assert sum(widths)==870
    assert "--race-table-width: 870px;" in CSS
    for n,width in enumerate(widths,1):
        pattern = rf"\.race-table th:nth-child\({n}\),\s*\.race-table td:nth-child\({n}\)\s*\{{[^}}]*?width:\s*{width}px\s*!important"
        assert re.search(pattern,CSS), (n,width)
    assert "width:calc(var(--race-table-width) + 4px)" in CSS
    assert "#app .table-scroll { scrollbar-width:none; }" in CSS
    assert "#app .table-scroll::-webkit-scrollbar { display:none; }" in CSS
    assert ".year-days[hidden]" in CSS
    assert "DAY_METADATA" in APP and "fetchMonth" in APP
    # WCAG normal text contrast and consistent HSL saturation for chromatic frames.
    import colorsys
    def luminance(hex_color):
        rgb=[int(hex_color[i:i+2],16)/255 for i in (0,2,4)]
        return sum(w*(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4) for w,c in zip((.2126,.7152,.0722),rgb))
    for n in range(1,9):
        match=re.search(rf"\.frame-{n}\s*\{{\s*background:\s*#([0-9a-f]{{6}});\s*color:\s*#([0-9a-f]{{6}});",CSS)
        assert match,n
        bg,fg=match.groups()
        if n==7:assert fg=='ffffff', 'Orange frame must use white text'
        lo,hi=sorted((luminance(bg),luminance(fg)))
        assert (hi+.05)/(lo+.05)>=4.5,(n,bg,fg)
        if n>=3:
            saturation=colorsys.rgb_to_hls(*[int(bg[i:i+2],16)/255 for i in (0,2,4)])[2]
            assert abs(saturation-.80)<.02,(n,saturation)
    print("PASS all eight frame contrast ratios >= 4.5 and chromatic saturation ~= 80%")
    print("Current prediction UI: columns, role marks, payouts, layout and lazy loading OK")

if __name__=="__main__":
    main()
