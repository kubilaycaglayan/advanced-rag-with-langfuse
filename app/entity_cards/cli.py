"""Entity cards only: inspect the contract, freeze sources, or explicitly build."""
import argparse
import json
from pathlib import Path
from app.corpus_config import corpus_data_dir, corpus_id
from app.entity_cards.build import Limits, atomic_json, build, request_reservation, windows_from_sources
from app.entity_cards.contract import effective_prompt
from app.entity_cards.provider import OllamaExtractor
from app.entity_cards.validation import source_inventory


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('contract', help='print effective prompt, no inference')
    inventory = sub.add_parser('inventory', help='export existing passages read-only')
    inventory.add_argument('--pipeline', default='v2.19')
    inventory.add_argument('--output', type=Path, required=True)
    for command in ('prepare', 'build'):
        p = sub.add_parser(command)
        p.add_argument('--inventory', type=Path, required=True)
        p.add_argument('--model', required=True)
        p.add_argument('--digest', required=True)
        p.add_argument('--max-windows', type=int)
        p.add_argument('--identities', type=Path, help='reviewed old-ID -> canonical-ID corrections')
        if command == 'build':
            p.add_argument('--confirm-inference', action='store_true', help='requires explicit user approval of this run')
            for name in ('requests','tokens','seconds','storage-bytes'):
                p.add_argument('--max-'+name, type=int, required=True)
    args = parser.parse_args(argv)
    if args.command == 'contract':
        print(effective_prompt())
        return 0
    if args.command == 'inventory':
        from app.entity_cards.inventory import live_inventory
        atomic_json(args.output, live_inventory(args.pipeline))
        return 0
    inventory = json.loads(args.inventory.read_text())
    if inventory['corpus'] != corpus_id():
        raise ValueError('wrong source corpus')
    sources = source_inventory(inventory['passages'])
    windows = windows_from_sources(sources)
    if args.max_windows is not None:
        if args.max_windows <= 0: raise ValueError('max-windows must be positive')
        windows = windows[:args.max_windows]
    if args.command == 'prepare':
        print(json.dumps({'windows': len(windows), 'initial_requests': len(windows), 'maximum_attempts': 3*len(windows),
                          'initial_token_upper_bound': sum(request_reservation(w, args.model) for w in windows),
                          'note': 'No inference. Identity candidate context also consumes budget during builds.'}, indent=2))
        return 0
    if not args.confirm_inference:
        parser.error('build requires --confirm-inference after user approval')
    # Verify current collection/corpus and selected source text without rebuilding anything.
    from app.entity_cards.inventory import live_inventory
    from app.entity_cards.artifacts import verify_sources
    actual = live_inventory(inventory['pipeline'])
    for key in ('corpus_checksum','collection'):
        if actual[key] != inventory[key]: raise ValueError('source identity changed: '+key)
    verify_sources({'sources': {pid: row for w in windows for pid, row in w.items()}}, source_inventory(actual['passages']))
    model = {'provider': 'ollama', 'name': args.model, 'digest': args.digest}
    manifest = build(sources=sources, model=model, collection=inventory['collection'], corpus=inventory['corpus'],
                     corpus_checksum=inventory['corpus_checksum'], root=corpus_data_dir(), provider=OllamaExtractor(args.model,args.digest),
                     limits=Limits(args.max_requests,args.max_tokens,args.max_seconds,args.max_storage_bytes), max_windows=args.max_windows,
                     corrections=json.loads(args.identities.read_text()) if args.identities else None)
    print(json.dumps(manifest, indent=2))
    return 0
