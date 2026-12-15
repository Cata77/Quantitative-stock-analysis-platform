"""Rebuild the 1.10.0 golden fixture: the 1.9.0 prepared rows scored by model 1.10.0.

Model 1.10.0 scores prepared rows exactly as 1.9.0; only the facts it reads (SEC mapping
sec-us-gaap-v6) and their preparation (canonical-preparation-v9, tested in tests/test_model_v110.py)
differ. The prepared rows are therefore the frozen 1.9.0 ones, and the expected results differ
from 1.9.0 only by the model version and manifest checksum.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'research-engine/src'))
from quant_research.model.flexible import score  # noqa: E402

source = ROOT / 'research-engine/fixtures/model-v1.9/prepared.json'
prepared = json.loads(source.read_text(encoding='utf-8'))
out = Path(__file__).resolve().parent
(out / 'prepared.json').write_text(json.dumps(prepared, indent=2) + '\n', newline='\n')
expected = score(copy.deepcopy(prepared['rows']), as_of=prepared['as_of'], version='1.10.0')
(out / 'expected.json').write_text(json.dumps(expected, indent=2) + '\n', newline='\n')
