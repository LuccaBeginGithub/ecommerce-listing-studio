import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / 'resources' / 'demo'
TABLE = ROOT / 'abo-supplier-sample.xlsx'


def demo_output(product, settings):
    manifest = ROOT / 'demo.json'
    if not manifest.is_file():
        return None
    record = json.loads(manifest.read_text(encoding='utf-8')).get(product['id'],{})
    if record.get('attribution'):
        product['attribution']=record['attribution']
    drafts = record.get('drafts',{})
    selected = settings['platforms']
    return {key:drafts[key] for key in selected} if all(key in drafts for key in selected) else None
