"""Rebuild the 1.11.0 golden fixture: the 1.10.0 prepared rows scored by model 1.11.0.

Model 1.11.0 reads the same facts and the same preparation (canonical-preparation-v9) as 1.10.0.
Only the combination of the available metrics changes (manifest: missing_component_policy), so the
complete scores of the fixture are those of 1.10.0 and the partial ones differ.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'research-engine/src'))
from quant_research.model.flexible import score  # noqa: E402

source = ROOT / 'research-engine/fixtures/model-v1.10/prepared.json'
prepared = json.loads(source.read_text(encoding='utf-8'))
out = Path(__file__).resolve().parent
(out / 'prepared.json').write_text(json.dumps(prepared, indent=2) + '\n', newline='\n')
expected = score(copy.deepcopy(prepared['rows']), as_of=prepared['as_of'], version='1.11.0')
(out / 'expected.json').write_text(json.dumps(expected, indent=2) + '\n', newline='\n')
