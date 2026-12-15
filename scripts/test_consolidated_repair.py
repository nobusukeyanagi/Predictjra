"""Static contracts of the consolidated data-repair coordinator."""
from pathlib import Path
import re
root=Path(__file__).resolve().parents[1]
s=(root/".github/workflows/raw-racing.yml").read_text()
jobs=s.split("\njobs:\n",1)[1]
assert set(re.findall(r"^  ([a-z-]+):$",jobs,re.M))=={"raw","continue","grades","exclude-debut","health","fixed-period-repair","observe"}
assert "exclude-debut:\n    needs: grades" in jobs
assert "group: predictjra-data-writer" in jobs
assert "research_extension.py --repair-active" in jobs
assert "17,47 * * * *" in s
assert "raw_only=true" in s
assert "scripts/research_forward.py" in jobs
print("PASS consolidated parallel data repair jobs")
