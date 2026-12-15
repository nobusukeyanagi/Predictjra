"""Static contracts of the consolidated data-repair coordinator."""
from pathlib import Path
import re
root=Path(__file__).resolve().parents[1]
s=(root/".github/workflows/raw-racing.yml").read_text()
jobs=s.split("\njobs:\n",1)[1]
assert set(re.findall(r"^  ([a-z-]+):$",jobs,re.M))=={"raw","continue","grades","exclude-debut","fixed-period-repair","live-repair"}
assert "exclude-debut:\n    needs: grades" in jobs
assert "group: predictjra-data-writer" in jobs
assert "research_extension.py --repair-active" in jobs
assert "17 20 * * 0" in s
assert "raw_only=true" in s
assert "repair_origin=true" in jobs
assert "scripts/research_forward.py" in (root/".github/workflows/update-races.yml").read_text()
print("PASS consolidated parallel data repair jobs")
