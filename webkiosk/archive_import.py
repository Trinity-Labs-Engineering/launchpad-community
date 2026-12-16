"""Offline archive compatibility and additive library import.

Never read dependencies from the live library when converting an archive.
Virtual routing is translated only when the audible component order is exact.
"""
from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
import re
import shutil
import uuid

from webkiosk.asset_provenance import write_json_atomic
from webkiosk.file_manager import FileManagerError

LIBRARIES = {'presets', 'songs', 'setlists', 'pedalboards', 'real-pedals', 'NAM', 'IR'}


def documents(root: Path):
    for folder in sorted(LIBRARIES - {'NAM', 'IR'}):
        for path in sorted((root / folder).rglob('*.json')):
            try:
                value = json.loads(path.read_text())
            except (ValueError, OSError) as exc:
                raise FileManagerError(f'Cannot read {path.name}: {exc}') from exc
            if not isinstance(value, dict):
                raise FileManagerError(f'Invalid library document: {path.name}')
            yield path, value


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def flatten_route(value):
    """Find Pre/Mid/Post sites with the same physical-then-virtual sequence."""
    if value.get('virtual_route') is not None:
        return None
    iov, misc = value.get('route_iov'), value.get('route_misc')
    code = value.get('state_code')
    if not isinstance(iov, int) or not isinstance(misc, int) or not isinstance(code, str) or len(code) != 8:
        raise FileManagerError('Legacy routing is incomplete; cannot preserve its sound automatically.')
    if any(c not in '012345' for c in code):
        raise FileManagerError('Invalid legacy route topology.')
    enabled = [not iov & 8 and '1' in code, not iov & 2 and '2' in code]
    if not any(enabled):
        return {'v1': 0, 'v2': 0}
    expected, physical = [], []
    for segment in (code[:5], code[5:]):
        old, slots = [], []
        # Firmware compacts the assigned physical identities before filling unused positions.
        for c in segment:
            if c == '0':
                continue
            loop = int(c)
            active = loop > 2 or not misc & (64 if loop == 1 else 128)
            slots.append(f'L{loop}' if active else None)
            if active:
                old.append(f'L{loop}')
            if loop <= 2 and enabled[loop - 1]:
                old.append(f'V{loop}')
        expected.append(old)
        physical.append(slots)
    # Prefer downstream sites when bypassed pedals make several sites sound
    # identical. Legacy virtual stages followed their physical loop anchors.
    for positions in itertools.product((3, 2, 1, 6, 5, 4, 0), repeat=2):
        if any(bool(positions[i]) != bool(enabled[i]) for i in range(2)):
            continue
        actual = []
        for bus, (capacity, mid) in enumerate(((5, 2), (3, 1))):
            slots = physical[bus] + [None] * (capacity - len(physical[bus]))
            sequence = []
            for index in range(capacity + 1):
                site = {0: bus * 3 + 1, mid: bus * 3 + 2, capacity: bus * 3 + 3}.get(index)
                for channel, position in enumerate(positions):
                    if site == position:
                        sequence.append(f'V{channel + 1}')
                if index < capacity and slots[index]:
                    sequence.append(slots[index])
            actual.append(sequence)
        if actual == expected:
            return dict(zip(('v1', 'v2'), positions))
    raise FileManagerError('This legacy route cannot be placed at Pre/Mid/Post without changing effect order. Import cancelled.')


def validate_sound_dependencies(root: Path, docs):
    """Reject incomplete sound bundles before any live file is changed.

    Resolve only inside the selected archive, never against installed models:
    otherwise a missing file can accidentally bind to a different live preset.
    """
    def require_file(owner, reference):
        if not isinstance(reference, str) or not reference.strip():
            return
        if '/houston/data/' in reference:
            target = root / reference.split('/houston/data/', 1)[1]
        else:
            target = owner.parent / reference
        target = target.resolve()
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            raise FileManagerError(f'{owner.relative_to(root)}: missing archived sound dependency {reference}. Import cancelled.')

    mixed = 0
    for path, value in docs:
        if value.get('type') == 'Preset':
            for reference in value.get('data', []):
                if isinstance(reference, str) and reference.endswith('.json'):
                    require_file(path, reference)
        if value.get('type') != 'VirtualConfig':
            continue
        for pedal in value.get('pedals', []):
            if not isinstance(pedal, dict):
                raise FileManagerError(f'{path.name}: invalid virtual pedal.')
            metadata = pedal.get('metadata') or {}
            stages = metadata.get('amp_stage_config') or {}
            head, nam, ir = (stages.get(stage) or {} for stage in ('head', 'nam', 'ir'))
            if (head.get('modelId') or head.get('tubeIndex', 18) != 18) and (nam.get('fileA') or nam.get('fileB')):
                mixed += 1
            if pedal.get('enabled', True) is False:
                continue
            require_file(path, metadata.get('nam_path'))
            if nam.get('enabled', True):
                require_file(path, nam.get('fileA'))
                if nam.get('dualMode'):
                    require_file(path, nam.get('fileB'))
            if ir.get('enabled') and not ir.get('modelId'):
                require_file(path, ir.get('cabFile') or ir.get('micFile'))
    return mixed


def prune_incomplete_presets(root: Path):
    """Remove incomplete incoming bundles in staging, never from the live library."""
    docs = list(documents(root))
    failures = {}
    for path, value in docs:
        try:
            validate_sound_dependencies(root, [(path, value)])
        except FileManagerError as exc:
            if 'missing archived sound dependency' not in str(exc):
                raise
            failures[path.resolve()] = str(exc).replace(' Import cancelled.', '')

    def resolve(owner, reference):
        if '/houston/data/' in reference:
            return (root / reference.split('/houston/data/', 1)[1]).resolve()
        return (owner.parent / reference).resolve()

    skipped = []
    removed = set()
    # Partially saved/deleted bundles can contain configs but no preset manifest.
    presets = root / 'presets'
    for bundle in sorted(presets.iterdir()) if presets.exists() else []:
        if bundle.is_dir() and not (bundle / 'preset.json').is_file():
            skipped.append({'name': bundle.name, 'path': str(bundle.relative_to(root)),
                            'reason': 'Missing preset.json manifest.'})
            removed.add((bundle / 'preset.json').resolve())
            shutil.rmtree(bundle)
    # Iterate so presets sharing a dependency in another removed bundle are skipped too.
    pending = [(p, v) for p, v in docs if v.get('type') == 'Preset']
    while True:
        changed = False
        for path, value in list(pending):
            reasons = [reason for dependency, reason in failures.items()
                       if dependency.is_relative_to(path.parent.resolve())]
            for ref in value.get('data', []):
                if isinstance(ref, str) and ref.endswith('.json'):
                    target = resolve(path, ref)
                    if target in failures:
                        reasons.append(failures[target])
                    elif not target.is_file():
                        reasons.append(f'Missing archived preset dependency: {ref}')
            if not reasons:
                continue
            skipped.append({'name': value.get('name') or path.parent.name,
                            'path': str(path.relative_to(root)), 'reason': reasons[0]})
            removed.add(path.resolve())
            if path.parent == presets:
                path.unlink()
            else:
                shutil.rmtree(path.parent)
            pending.remove((path, value))
            changed = True
        if not changed:
            break
    # Keep surviving song references and retain the default preset when possible.
    for path, value in docs:
        if value.get('type') != 'Song' or not path.exists():
            continue
        refs = value.get('data', [])
        kept = [i for i, ref in enumerate(refs)
                if not isinstance(ref, str) or resolve(path, ref) not in removed]
        if len(kept) != len(refs):
            old_default = value.get('default_preset_slot', 1) - 1
            value['data'] = [refs[i] for i in kept]
            value['default_preset_slot'] = kept.index(old_default) + 1 if old_default in kept else 1
            write_json(path, value)
    return skipped


def compatibility(root: Path, *, flatten=False):
    skipped = prune_incomplete_presets(root)
    docs = list(documents(root))
    mixed = validate_sound_dependencies(root, docs)
    legacy = []
    converted = {}
    for path, value in docs:
        if str(value.get('type', '')).lower() == 'firmware' and value.get('virtual_route') is None:
            try:
                route = flatten_route(value)
            except FileManagerError as exc:
                raise FileManagerError(f'{path.relative_to(root)}: {exc}') from exc
            legacy.append(str(path.relative_to(root)))
            if flatten:
                value['virtual_route'] = route
                order = {}
                for bus, segment, capacity in (('A', value['state_code'][:5], 5), ('B', value['state_code'][5:], 3)):
                    assigned = [int(c) for c in segment if c != '0']
                    order[bus] = assigned + [i for i in range(1, capacity + 1) if i not in assigned]
                value['physical_order'] = order
                converted[path.resolve()] = (route, order)
                for fragment in value.get('firm_data') or []:
                    if isinstance(fragment, dict) and fragment.get('kind') == 'acp_audio_route_fragment':
                        fragment['virtual_route'] = route
                        fragment['physical_order'] = order
                write_json(path, value)
        if str(value.get('type', '')).lower() == 'preset' and not (path.parent / 'fw/firmware.json').exists():
            # Unknown embedded formats must not be silently accepted as compatible.
            if value.get('virtual_route') is None:
                raise FileManagerError(f'{path.parent.name}: unsupported embedded preset format; no firmware dependency.')
    if flatten:
        positions = (None, 'A-pre', 'A-mid', 'A-post', 'B-pre', 'B-mid', 'B-post')
        for path, value in docs:
            if str(value.get('type', '')).lower() != 'preset':
                continue
            conversion = converted.get((path.parent / 'fw/firmware.json').resolve())
            if conversion is None:
                continue
            route, order = conversion
            value['virtual_route'] = route
            value['physical_order'] = order
            ui = value.setdefault('metadata', {}).setdefault('ui_state', {})
            ui['virtual_loop_positions'] = {'1': positions[route['v1']], '2': positions[route['v2']]}
            write_json(path, value)
    return {'skippedPresets': skipped, 'skippedPresetCount': len(skipped), 'legacyAmpCount': mixed, 'legacyCount': len(legacy), 'requiresFlatten': bool(legacy), 'legacyFiles': legacy}


def stable_setlists(root: Path):
    """Resolve old MIDI references against this archive's own saved map."""
    docs = list(documents(root))
    songs = {}
    for path, value in docs:
        if value.get('type') == 'Song':
            songs.setdefault(value.get('name'), []).append(path)
    midi = root / 'midi/map.md'
    addresses = {}
    if midi.exists():
        for line in midi.read_text().splitlines():
            match = re.match(r'^(\d+,\d+): Load Song: (.*)$', line)
            if match:
                addresses[match[1]] = songs.get(match[2], [])
    changes = {}
    for path, value in docs:
        if value.get('type') != 'Setlist':
            continue
        refs = value.get('data', [])
        if not isinstance(refs, list):
            raise FileManagerError(f'Invalid setlist: {path.name}')
        changed = False
        for index, ref in enumerate(refs):
            if isinstance(ref, str) and re.fullmatch(r'\d+,\d+', ref):
                matches = addresses.get(ref, [])
                if len(matches) != 1:
                    raise FileManagerError(f'{path.name}: legacy song address {ref} is missing or ambiguous.')
                refs[index] = os.path.relpath(matches[0], path.parent)
                changed = True
        if changed:
            value['schema_version'] = '3.0'
            changes[path] = value
    return changes


def _nam_merge_entries(base: Path):
    """Keep the NAM role directories recognised by Houston's audio loader."""
    for entry in sorted(base.iterdir()):
        if entry.name == 'manifest.json':
            continue  # Collection references are merged after file names are allocated.
        role = re.fullmatch(r'(Amps|Pedals)(?:-import-\d+)*', entry.name)
        if entry.is_dir() and role:
            for path in sorted(entry.rglob('*')):
                if path.is_file():
                    yield path, Path('NAM') / role[1] / path.relative_to(entry)
        else:
            yield entry, Path('NAM') / entry.name


def _merged_nam_manifest(source: Path, destination: Path, mapping):
    """Preserve collection ownership when incoming model filenames change."""
    incoming = source / 'NAM/manifest.json'
    if not incoming.is_file():
        return None

    def read(path):
        if not path.exists():
            return {'version': 1, 'collections': []}
        try:
            value = json.loads(path.read_text())
            if not isinstance(value, dict) or not isinstance(value.get('collections'), list):
                raise ValueError('expected a collection manifest')
            return value
        except (OSError, ValueError) as exc:
            raise FileManagerError(f'Cannot merge NAM manifest {path.name}: {exc}') from exc

    result = read(destination / 'NAM/manifest.json')
    collections = result['collections']
    for collection in read(incoming)['collections']:
        if not isinstance(collection, dict) or not isinstance(collection.get('files'), list):
            continue
        files = []
        for reference in collection['files']:
            if not isinstance(reference, str):
                continue
            target = mapping.get(Path(os.path.normpath(source / 'NAM' / reference)))
            if target is not None and target.is_relative_to(destination / 'NAM'):
                files.append(target.relative_to(destination / 'NAM').as_posix())
        if not files:
            continue
        identifier = collection.get('id')
        existing = next((item for item in collections
                         if isinstance(item, dict) and item.get('id') == identifier), None)
        identity = ('name', 'source', 'origin', 'sourceArchive')
        if (existing is not None and isinstance(existing.get('files'), list)
                and all(existing.get(key) == collection.get(key) for key in identity)):
            existing['files'] = list(dict.fromkeys([*existing['files'], *files]))
        else:
            used_ids = {item.get('id') for item in collections if isinstance(item, dict)}
            number = 1
            unique_id = identifier
            while unique_id in used_ids:
                unique_id = f'{identifier}-import-{number}'
                number += 1
            collections.append({**collection, 'id': unique_id, 'files': files})
    return result


def merge_libraries(source: Path, destination: Path):
    """Stage collision-safe bundles and rewrite their internal references before commit."""
    for path, value in stable_setlists(source).items():
        write_json(path, value)
    for folder in LIBRARIES:
        base = destination / folder
        if base.is_symlink() or any(path.is_symlink() for path in base.rglob('*')):
            raise FileManagerError('Cannot merge into a symbolic-link library.')
    current_setlists = stable_setlists(destination)
    mapping = {}
    reserved = set()
    for folder in sorted(LIBRARIES):
        base = source / folder
        if not base.exists():
            continue
        entries = (_nam_merge_entries(base) if folder == 'NAM' else
                   ((entry, entry.relative_to(source)) for entry in sorted(base.iterdir())))
        for entry, relative in entries:
            target = destination / relative
            number = 1
            while target.exists() or target.is_symlink() or target in reserved:
                target = destination / relative.parent / f'{entry.stem}-import-{number}{entry.suffix}'
                number += 1
            reserved.add(target)
            files = sorted(entry.rglob('*')) if entry.is_dir() else [entry]
            for path in files:
                if path.is_file():
                    mapping[path] = target / path.relative_to(entry) if entry.is_dir() else target
    nam_manifest = _merged_nam_manifest(source, destination, mapping)
    nam_collections = {
        str(destination / 'NAM' / reference): collection.get('id')
        for collection in (nam_manifest or {}).get('collections', [])
        if isinstance(collection, dict) and isinstance(collection.get('files'), list)
        for reference in collection['files'] if isinstance(reference, str)
    }
    ids = {}
    docs = list(documents(source))
    existing_ids = {value.get('id') for _, value in documents(destination) if isinstance(value.get('id'), str)}
    for _, value in docs:
        if value.get('type') in ('Preset', 'Song', 'Setlist', 'Pedalboard', 'RealPedal'):
            identifier = value.get('id')
            if isinstance(identifier, str) and identifier in existing_ids:
                ids[identifier] = f'{identifier}-import-{uuid.uuid4().hex[:8]}'

    def rewrite(value, owner, key=''):
        if isinstance(value, dict):
            result = {k: rewrite(v, owner, k) for k, v in value.items()}
            path = result.get('path')
            collection_id = nam_collections.get(path) if isinstance(path, str) else None
            if collection_id:
                if key in {'folderA', 'folderB'}:
                    result['id'] = collection_id
                if 'collectionId' in result:
                    result['collectionId'] = collection_id
            return result
        if isinstance(value, list):
            return [rewrite(v, owner, key) for v in value]
        if not isinstance(value, str):
            return value
        if value in ids and key in {'id', 'songId', 'song_id'}:
            return ids[value]
        candidate = None
        if '/houston/data/' in value:
            candidate = source / value.split('/houston/data/', 1)[1]
        elif value.startswith(str(source) + '/'):
            candidate = Path(value)
        elif not value.startswith('/'):
            candidate = Path(os.path.normpath(owner.parent / value))
            if key in {'relative_path', 'relativePath'}:
                folder = owner.relative_to(source).parts[0]
                candidate = source / folder / value
        if candidate in mapping:
            target = mapping[candidate]
            if key in {'relative_path', 'relativePath'}:
                return str(target.relative_to(destination / candidate.relative_to(source).parts[0]))
            return str(target)
        return value

    for path, value in docs:
        if path in mapping:
            value = rewrite(value, path)
            if 'path' in value:
                value['path'] = str(mapping[path])
            write_json(path, value)
    # Existing models and presets are never overwritten. Setlist references and
    # NAM collection metadata are restored byte-for-byte on any failure.
    added, directories, backups = [], [], {}

    def prepare_parent(target):
        for parent in [target.parent, *target.parent.parents]:
            if parent == destination.parent:
                break
            if parent.is_symlink():
                raise FileManagerError('Cannot merge into a symbolic-link library.')
        missing = []
        parent = target.parent
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for parent in reversed(missing):
            parent.mkdir()
            directories.append(parent)

    try:
        for path, value in current_setlists.items():
            backups[path] = path.read_bytes()
            write_json(path, value)
        for path, target in mapping.items():
            prepare_parent(target)
            # Exclusive creation protects against a collision appearing after planning.
            with target.open('xb') as output:
                added.append(target)
                with path.open('rb') as incoming:
                    shutil.copyfileobj(incoming, output)
        if nam_manifest is not None:
            target = destination / 'NAM/manifest.json'
            prepare_parent(target)
            if target.exists():
                backups[target] = target.read_bytes()
            else:
                added.append(target)
            write_json_atomic(target, nam_manifest)
        return len(added)
    except Exception:
        for path in reversed(added):
            path.unlink(missing_ok=True)
        for path, content in backups.items():
            path.write_bytes(content)
        for path in reversed(directories):
            path.rmdir()
        raise
