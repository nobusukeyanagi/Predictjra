"""Read-only validation of the public numbering matrix against the actual numbering contract."""
from html.parser import HTMLParser
from pathlib import Path
from core.renewal_layout import CULTIVATION_START,model_count
from core import renewal_layout

class Matrix(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active=False
        self.body=False
        self.rows=[]
        self.roles=[]
        self.read_role=False
        self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=="table" and dict(attrs).get("id")=="lab-theory-matrix":self.active=True
        if not self.active:return
        if tag=="tbody":self.body=True
        if self.body and tag=="tr":self.rows.append([])
        if self.body and tag=="td":self.cell=""
        if self.body and tag=="th" and dict(attrs).get("class")=="lab-matrix-role-cell":
            self.read_role=True;self.cell=""
    def handle_data(self,data):
        if self.cell is not None:self.cell+=data
    def handle_endtag(self,tag):
        if not self.active:return
        if tag=="th" and self.read_role:
            self.roles.append(self.cell.strip());self.cell=None;self.read_role=False
        if tag=="td" and self.cell is not None:
            self.rows[-1].append(self.cell.strip());self.cell=None
        if tag=="tbody":self.body=False
        if tag=="table":self.active=False

root=Path(__file__).resolve().parents[2]
html=(root/"logic-lab.html").read_text(encoding="utf-8")
assert html.index("<strong>理論番号</strong>")<html.index('id="lab-theory-matrix"')<html.index("<h3>4. 親モデルの選定と更新</h3>")
p=Matrix();p.feed(html)
expected=[[f"{m*12+r+1:02d}" for m in range(model_count(CULTIVATION_START))] for r in range(12)]
assert p.rows==expected
cutover=getattr(renewal_layout,"RULE_ALLOCATION_START",None)
counts=renewal_layout.ranked_rule_counts(cutover) if cutover is not None else (2,6,4)
assert p.roles==[f"{label}{i+1}" for label,count in zip(("継承","進化","探索"),counts) for i in range(count)]
assert sorted(int(x) for row in p.rows for x in row)==list(range(1,model_count(CULTIVATION_START)*12+1))
print("PASS policy 12 x 12 theory numbering matrix (144 unique numbers)")

