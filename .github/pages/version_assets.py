"""Stamp public HTML with the exact corresponding asset content hash."""
from pathlib import Path
import hashlib, re, sys
root = Path(sys.argv[1])
for filename, names in (
    ("index.html", ("styles.css", "assets/prediction-core.js", "app.js")),
    ("logic-lab.html", ("styles.css", "logic-lab.css", "logic-lab.js")),
):
    page = root / filename
    html = page.read_text(encoding="utf-8")
    for name in names:
        digest = hashlib.sha256((root / name).read_bytes()).hexdigest()[:16]
        pattern = r'(?<=\="./)' + re.escape(name) + r'(?:\?v=[^"]*)?(?=")'
        html, count = re.subn(pattern, name + "?v=" + digest, html)
        if count != 1:
            raise RuntimeError(f"Unexpected asset reference count: {filename}: {name}: {count}")
    page.write_text(html, encoding="utf-8")
