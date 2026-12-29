"""Reparse the exact synthetic stress-test input using the offline viewer in Node.js."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import bench_report

# Only compact line patches cross the pipe. Each expanded file is hashed in JS,
# then compared with the digest independently calculated by the Python importer.
DRIVER = r"""
const fs = require("node:fs")
const hash = raw => require("node:crypto").createHash("sha256").update(raw).digest("hex")
const batch = JSON.parse(fs.readFileSync(0,"utf8"))
const slots = ['A1','A2','B1','B2','R1','R2','L1','L2']
function entry(name,patch) {
  let text=batch.base[name]
  if(patch[name]) {
    const [i,line]=patch[name]
    const rows=text.split("\n")
    rows[i]=line
    text=rows.join("\n")
  }
  return {name:name+'.s1p',text,sha256:hash(text)}
}
function firstDiff(a,b,path) {
  if(a===b) return null
  if(typeof a==='number'&&typeof b==='number'&&Number.isFinite(b)) {
    const eps=path.endsWith('_mhz')?1e-9:path.endsWith('gamma')?1e-11:1e-9
    if(Math.abs(a-b)<=eps) return null
  }
  if(a&&b&&typeof a==='object'&&typeof b==='object'&&
     Array.isArray(a)===Array.isArray(b)&&Object.keys(a).length===Object.keys(b).length) {
    for(const k of Object.keys(a)){
      const err=firstDiff(a[k],b[k],path+'.'+k)
      if(err) return err
    }
    return null
  }
  return path
}
function values(set) {
  const {warnings,...stats}=set.summary
  return stats
}
const mismatches=[]
for(const {id,patch,expected} of batch.cases){
  try {
    const files=slots.map(s=>entry(s,patch))
    const board=Sweep.inspect(files.slice(0,6),batch.facts.plane,null,true)
    const load=Sweep.inspect(files.slice(6),batch.facts.load_plane,batch.facts.load_role,true)
    const decision=Bench.evaluate(board,load,batch.facts,true)
    const diff=firstDiff(expected,{board:values(board),load:values(load),decision},"result")
    if(diff) mismatches.push(id+" "+diff)
  }catch(e){
    mismatches.push(id+" "+String(e.message).slice(0,180))
  }
  if(mismatches.length>=10) break
}
process.stdout.write(JSON.stringify({cases:batch.cases.length,mismatches,node:process.version}))
"""


def stats(group):
    """The UI and CLI use different sentences for the same codes and limits."""
    return {k: v for k, v in group.summary.items() if k != "warnings"}


class BrowserBatch:
    def __init__(self, clean, facts):
        if not shutil.which("node"):
            raise RuntimeError("Install Node.js to use --browser")
        if facts.get("kind") != "synthetic":
            raise ValueError("Only synthetic regression cases are accepted")
        self.base = {k: v.raw.decode("ascii") for k, v in clean.items()}
        self.cases = []
        self.facts = facts

    def add(self, label, sample, changes=None, index=None):
        patch = {}
        for k, item in (changes or {}).items():
            # Use the generated header length for both Touchstone versions.
            # Matching byte digests will also catch a patch at the wrong row.
            i = int(index) + item.data_offset
            patch[k] = (i, item.raw.splitlines()[i].decode("ascii"))
        self.cases.append(
            dict(
                id=label,
                patch=patch,
                expected=dict(
                    board=stats(sample.board),
                    load=stats(sample.load),
                    decision=sample.decision,
                ),
            )
        )

    def compare(self):
        source = "\n".join(
            bench_report.section("script", key)
            for key in ("sweep-core", "decision-core")
        )
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "compare.cjs"
            js.write_text(source + "\n" + DRIVER, encoding="utf8")
            proc = subprocess.run(
                ["node", str(js)],
                input=json.dumps(
                    dict(base=self.base, facts=self.facts, cases=self.cases),
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                capture_output=True,
                check=True,
                text=True,
                encoding="utf8",
                timeout=180,
            )
        result = json.loads(proc.stdout)
        if result["cases"] != len(self.cases) or result["mismatches"]:
            raise ValueError(f"Viewer and CLI diverged: {result['mismatches']!r}")
        return result
