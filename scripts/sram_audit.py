# SPDX-License-Identifier: Apache-2.0
"""Audit the IHP SRAM contribution with a clean, post-route VCD window.

Use the companion replay driver or supply measurements in the same format.
No design or PDK files are changed. Powers are in mW, times in ps, energies
in pJ and capacitances in pF.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import csv
import json
import math
import re

if __package__:
    from .power_report import read_report
    from .check_clocks import at_corner
else:
    from power_report import read_report
    from check_clocks import at_corner

CONTROLS = ("A_MEN", "A_WEN", "A_REN")
PINS = set(CONTROLS) | {"A_CLK", "A_DOUT", "A_DIN", "A_ADDR", "A_BM"}


def bits(x, width):
    # VCD omits leading zeros and redundant leading unknowns.
    x = x.lower()
    return x.rjust(width, x[0] if x[0] in 'xz' else '0')[::-1]


def pin_events(path):
    """Return just the SRAM port changes, grouped by settled timestamp."""
    scopes, ports, changes = [], {}, {}
    now = None
    with path.open('rb') as f:
        for line in f:
            if line.startswith(b'$scope'):
                scopes.append(line.split()[2].decode())
            elif line.startswith(b'$upscope'):
                scopes.pop()
            elif line.startswith(b'$var') and len(scopes) == 3:
                name = scopes[-1]
                if re.fullmatch(r'lane[01]\.sram(_hi|_lo)?', name):
                    size, sym, pin = line.split()[2:5]
                    pin = pin.decode()
                    if pin in PINS:
                        ports.setdefault(sym, []).append((name, pin, int(size)))
            elif line.startswith(b'$timescale'):
                if f.readline().strip() != b'1ps':
                    raise ValueError("Expected ps")
            elif line.startswith(b'$enddefinitions'):
                break
        for line in f:
            if line.startswith(b'#'):
                if changes:
                    yield now, changes
                    changes = {}
                now = int(line[1:])
            elif line.startswith(b'$dumpoff'):
                raise ValueError("Cut the VCD before the dump-off marker")
            elif line[0] in b'01xz' or line.startswith(b'b'):
                if line.startswith(b'b'):
                    value, sym = line[1:].split()
                else:
                    value, sym = line[:1], line[1:-1]
                if sym in ports:
                    for name, pin, size in ports[sym]:
                        changes.setdefault(name, {})[pin] = bits(value.decode(), size)
    yield now, changes


def code(pins):
    return ''.join(pins[k] for k in CONTROLS)


def measure(path):
    """Recover dwell times, physical accesses and pin direction counts."""
    wave = pin_events(path)
    start, previous = next(wave)
    if len(previous) not in (2, 4) or any(set(p) != PINS for p in previous.values()):
        raise ValueError(f"Missing SRAMs in {path}")
    stats, last, addresses = {}, {}, []
    for name, pins in previous.items():
        if pins["A_CLK"] != '0':
            raise ValueError("Unexpected initial clock state")
        stats[name] = dict(edges=Counter(), dwell=Counter(), changes=Counter(),
                           outputs=Counter(), x_outputs=Counter())
        last[name] = start
    for now, step in wave:
        for name, update in step.items():
            old, s = previous[name], stats[name]
            new = {**old, **update}
            key = code(old)
            if key not in ('000', '101', '110'):
                raise ValueError(f"Unexpected port controls {key} on {name}")
            s['dwell'][key] += now - last[name]
            last[name] = now
            if old['A_CLK'] == '0' and new['A_CLK'] == '1':
                s['edges'][key] += 1
                addr = int(old['A_ADDR'][::-1], 2) if key != '000' else None
                addresses.append((name, now, key, addr))
            for pin, word in update.items():
                if pin == 'A_CLK':
                    if word not in '01':
                        raise ValueError('Indeterminate memory clock')
                    continue
                for i, (a, b) in enumerate(zip(old[pin], word, strict=True)):
                    if a == b or (a in 'xz' and b in 'xz'):
                        continue
                    if pin == 'A_DOUT':
                        kind = 'x_outputs' if a in 'xz' or b in 'xz' else 'outputs'
                        s[kind][str(i)] += 1
                    else:
                        s['changes'][f'{pin}:{a}{b}:{old["A_MEN"]}{new["A_MEN"]}'] += 1
            previous[name] = new
    duration = now - start
    if duration <= 0 or duration % 16666:
        raise ValueError(f"Expected a whole number of clocks in {path}")
    for name, s in stats.items():
        if previous[name]['A_CLK'] != '0':
            raise ValueError(f"Unsettled final falling edge on {name}")
        s['dwell'][code(previous[name])] += now - last[name]
        if sum(s['dwell'].values()) != duration:
            raise ValueError('Incomplete window')
    return duration, stats, addresses


def cross_check(path):
    duration, stats, addresses = measure(path)
    # A second observer runs in Icarus, independently of VCD encoding.
    edge_file = path.with_suffix('') / 'edges.log'
    edges = {q: [] for q in stats}
    for line in edge_file.read_text().splitlines():
        if line.startswith("EDGE "):
            _, time, name, key, addr = line.split()
            edges[name].append((int(time), key, int(addr, 16) if key != '000' else None))
    for name, seen in edges.items():
        expected = [(t, k, a) for n, t, k, a in addresses if n == name]
        # Verilog $time rounds to ns even when %t prints ps.
        if len(seen) != len(expected) or any(
                abs(t - s) > 500 or (k, a) != (mode, addr)
                for (t, k, a), (s, mode, addr) in zip(expected, seen)):
            raise ValueError(f"Simulator access mismatch for {path}, {name}")
    result = {'ps': duration, 'banks': stats}
    path.with_suffix('.counts.json').write_text(json.dumps(result, indent=2) + '\n')
    print(path.parent.name, path.stem, duration // 16666, len(addresses), flush=True)


def tables(path):
    """Read scalar input energies directly, including directional non-clock arcs."""
    text = Path(path).read_text()
    if '1e-12 * J/toggle' not in text or '1nW' not in text:
        raise ValueError('Unexpected units')
    voltage = float(re.search(r'nom_voltage\s*:\s*([\d.]+)', text)[1])
    leakage = float(re.search(r'\bcell_leakage_power\s*:\s*([\d.]+)', text)[1])*1e-6
    arcs = {pin: {} for pin in PINS}
    for section in re.split(r'\bpin\(', text)[1:]:
        pin = section.split(')')[0].split('[')[0]
        if pin not in arcs:
            continue
        for group in section.split('internal_power()')[1:]:
            head = group.split('rise_power')[0]
            match = re.search(r'when\s*:\s*"([^"]+)"', head)
            when = {}
            if match:
                for var in match[1].split('&'):
                    v = var.strip()
                    when[v.lstrip('!')] = '0' if v.startswith('!') else '1'
            values = tuple(float(re.search(edge+r'_power\("scalar"\)\s*\{\s*values\s*\(([\d.]+)\)', group)[1])
                           for edge in ('rise', 'fall'))
            if pin == 'A_CLK':
                if values[1] != 0 or set(when) != set(CONTROLS):
                    raise ValueError('Expected rising-only SRAM clock energy')
                arcs[pin][code(when)] = values[0]
            elif set(when) <= {'A_MEN'}:
                for val in ('0', '1'):
                    if when.get('A_MEN', val) == val:
                        arcs[pin][val] = values
            else:
                raise ValueError(f'Unexpected SRAM condition {when}')
    if any(len(a) != (8 if p == 'A_CLK' else 2) for p, a in arcs.items()):
        raise ValueError('Incomplete IHP power tables')
    return arcs, voltage, leakage


def loads(report):
    """Extract the near-side output loads up to the first receivers only."""
    result = {}
    for row in report.read_text().split('\nOUT ')[1:]:
        name, bit = row.splitlines()[0].split('/A_DOUT[')
        values = re.search(r'Total capacitance: (\S+)', row)[1].split('-')
        pair = [float(v) for v in values]
        if not 0 < min(pair) <= max(pair) <= 0.06401 or 'Number of drivers: 1' not in row:
            raise ValueError(f'Unexpected driver load {row[:120]}')
        result[name, bit[:-1]] = min(pair), max(pair)
    if len(result) != 128:
        raise ValueError('Expected 128 output bits')
    return result


def calc(counts, library, caps):
    arcs, voltage, leakage = library
    ps = counts['ps']
    total = Counter()
    for name, bank in counts['banks'].items():
        p = [sum(t for k, t in bank['dwell'].items() if k[i] == '1') / ps for i in range(3)]
        pulses = sum(bank['edges'].values())
        # Reconstruct the two distinct approximations: independent control
        # probabilities, then their actual joint dwell (still not edge sampled).
        mean = sum(energy * math.prod(x if bit == '1' else 1-x for bit, x in zip(key, p))
                   for key, energy in arcs['A_CLK'].items())
        total['independent'] += pulses * mean
        total['joint'] += pulses * sum(arcs['A_CLK'][k]*t/ps for k, t in bank['dwell'].items())
        total['clock'] += sum(arcs['A_CLK'][k]*n for k,n in bank['edges'].items())
        for record, n in bank['changes'].items():
            pin, transition, men = record.split(':')
            unknown = 'x' in transition or 'z' in transition
            direction = 0 if ('1' == transition[1] or '0' == transition[0]) else 1
            before, after = (arcs[pin][v][direction] for v in men)
            weight = 0.5 if unknown else 1
            total['inputs'] += n * weight * (before + after) / 2
            total['in_low'] += n * (0 if unknown else min(before, after))
            total['in_high'] += n * max(before, after)
            total['sta_inputs'] += n * weight * sum(sum(a) / 2 * (p[0] if key == '1' else 1-p[0])
                                                    for key, a in arcs[pin].items())
        for kind in ('outputs','x_outputs'):
            for bit, n in bank[kind].items():
                lo, hi = caps[name, bit]
                scale = n * 0.5 * voltage**2
                total['out_high'] += scale * hi
                total['outputs'] += scale * hi * (1 if kind == 'outputs' else 0.5)
                if kind == 'outputs':
                    total['out_low'] += scale * lo
    return {k: total[k]*1000/ps for k in ('independent','joint','clock','inputs','sta_inputs',
                                          'in_low','in_high','outputs','out_low','out_high')} | {
        'leakage': len(counts['banks'])*leakage}


def read_rows(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    records = {(r['workload'], r['corner']): r for r in rows}
    cases = Path(__file__).resolve().parents[1] / 'test/power_cases.txt'
    expected = {(line.split()[0], corner) for line in cases.read_text().splitlines()
                for corner in ('typ_1p20V_25C', 'slow_1p08V_125C', 'fast_1p32V_m40C')}
    if len(rows) != len(records) or records.keys() != expected:
        raise ValueError(f"Missing or duplicate workloads in {path}")
    return records


def profile(folder, run):
    cfg = json.loads((run/'resolved.json').read_text())
    macro, = cfg['MACROS'].values()
    results = {}
    for cn in cfg['STA_CORNERS']:
        corner = cn.removeprefix('nom_')
        library = tables(at_corner(macro['lib'],cn))
        caps = loads(folder/('caps-'+corner+'.log'))
        for f in folder.glob('*.counts.json'):
            data = json.loads(f.read_text())
            if set(macro['instances']) != set(data['banks']):
                raise ValueError('Wrong physical memories')
            results[f.name.split('.')[0],corner] = calc(data, library, caps)
    return results


def check_density(path):
    """Compare values at VCD import and output power evaluation in OpenSTA 3.1."""
    imported = {}
    matched = outputs = 0
    instance = None
    with path.open() as f:
        for line in f:
            if line.startswith('read_vcd: ') and ' activity ' in line:
                parts = line.split()
                imported[parts[1]] = float(parts[5])
            elif line.startswith('power: find power '):
                instance = line.split()[-1]
            elif line.startswith('power: switching '):
                parts = line.split()
                _, pin = parts[2].split('/')
                name = instance + '/' + pin
                if name not in imported:
                    raise ValueError(f'{path}: missing VCD density for {name}')
                if '/A_DOUT[' in name:
                    outputs += 1
                # Debug density prints only three significant digits.
                if not math.isclose(imported[name], float(parts[5]), rel_tol=0.0051, abs_tol=1):
                    raise ValueError(f'{path}: activity dropped at {name}')
                matched += 1
    if outputs != 128:
        raise ValueError(f'{path}: incomplete pin check')
    return matched


def verify(folder, key, terms, raw, audit):
    task, corner = key
    path = folder / 'prop' / f'{task}-{corner}.rpt'
    matched = check_density(path)
    pins, propagated = read_report(path)
    if int(raw['annotated_pins']) != pins:
        raise ValueError(f'{path}: annotation mismatch')
    with path.open() as f:
        macro, = (line.split() for line in f if line.startswith('Macro '))
    tests = {
        'clock pulses': (terms['clock'], float(audit['sampled_mW'])),
        'STA clock model': (terms['independent'], float(audit['modeled_mW'])),
        'input internal': (terms['independent']+terms['sta_inputs'], float(macro[1])*1000),
        # The installed reader counts each change involving a vector X
        # as one transition. The independent midpoint uses half weight.
        'output switching': (terms['out_high'], float(macro[2])*1000),
        'macro leakage': (terms['leakage'], float(macro[3])*1000),
        'stock macro': (terms['independent']+terms['sta_inputs']+terms['leakage'],
                        float(raw['macro_mW'])),
    }
    for label, (expect, observed) in tests.items():
        if not math.isclose(expect, observed, abs_tol=1e-6):
            raise ValueError(f'{path}: {label} mismatch {expect} vs {observed} mW')

    # Exclude the entire macro before adding it back once, pin by pin.
    logic = propagated[-1] - propagated[3]
    base = logic + terms['leakage'] + terms['clock']
    estimate = base + terms['inputs'] + terms['outputs']
    chip_leakage = propagated[-2] - float(macro[3])*1000 + terms['leakage']
    switching = propagated[-3] - float(macro[2])*1000 + terms['outputs']
    dynamic = estimate - chip_leakage
    return dict(cycles=int(audit['cycles']), pins=pins, checked=matched,
                pulses=int(audit['pulses']), reads=int(audit['reads']), writes=int(audit['writes']),
                stock=float(raw['total_mW']), edge_only=float(audit['total_mW']),
                # The OpenSTA Clock group is distinct from SRAM A_CLK energy.
                propagated=propagated[-1], clock_tree=propagated[2], logic=logic, **terms,
                minimum=base+terms['in_low']+terms['out_low'],
                maximum=base+terms['in_high']+terms['out_high'],
                estimate=estimate, sram=estimate-logic, dynamic=dynamic,
                chip_leakage=chip_leakage, switching=switching, internal=dynamic-switching)


def compare(folder, control, split, jobs):
    keys = None
    layouts = []
    for tag, run in [('control', control), ('power', split)]:
        p = folder/tag
        raw = read_rows(p/'power.csv')
        audit = read_rows(p/'sram-audit/energy.csv')
        details = profile(p, run)
        if keys is None:
            keys = list(raw)
        if not (raw.keys() == audit.keys() == details.keys() == set(keys)):
            raise ValueError(f'{p}: inconsistent data sets')
        for name in {k[0] for k in keys}:
            ops = Path('sram-audit')/(name+'.json')
            if (p/ops).read_bytes() != (folder/'control'/ops).read_bytes():
                raise ValueError(f'{name}: logical memory transactions differ')
        with ProcessPoolExecutor(jobs) as pool:
            layouts.append(list(pool.map(verify, [p]*len(keys), keys,
                                         [details[k] for k in keys], [raw[k] for k in keys],
                                         [audit[k] for k in keys])))

    records = []
    for (task, corner), before, after in zip(keys, *layouts, strict=True):
        if before['cycles'] != after['cycles']:
            raise ValueError('Window lengths differ')
        row = dict(workload=task, corner=corner, cycles=before['cycles'])
        for field in ('estimate', 'dynamic', 'chip_leakage', 'internal', 'switching', 'sram',
                      'stock', 'edge_only', 'propagated', 'clock_tree', 'logic', 'independent',
                      'joint', 'clock', 'inputs', 'sta_inputs', 'outputs', 'leakage',
                      'minimum', 'maximum', 'pins', 'checked', 'pulses', 'reads', 'writes'):
            for tag, data in [('before', before), ('after', after)]:
                v = data[field]
                if isinstance(v, int):
                    row[f'{field}_{tag}'] = v
                else:
                    row[f'{field}_{tag}_mW'] = f'{v:.9f}'
            if field in ('estimate', 'dynamic', 'stock', 'edge_only'):
                row[f'{field}_change_pct'] = f'{100*(after[field]/before[field]-1):.6f}'
        # Only perturb modeled input/driver uncertainty and SRAM clock energy.
        gap = before['minimum'] - after['maximum']
        row['pin_sensitivity_margin_uW'] = f'{1000*gap:.6f}'
        row['opposing_1pct_margin_uW'] = f"{1000*(gap - .01*(before['clock']+after['clock'])):.6f}"
        records.append(row)
    output = folder/'comparison.csv'
    with output.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=records[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)
    print(f'Verified {len(records)} pairs in {output}')
    for corner in dict.fromkeys(r['corner'] for r in records):
        rows = [r for r in records if r['corner'] == corner]
        old = sum(float(r['estimate_before_mW']) for r in rows) / len(rows)
        new = sum(float(r['estimate_after_mW']) for r in rows) / len(rows)
        lower = sum(float(r['estimate_change_pct']) < 0 for r in rows)
        print(f'{corner}   {old:.6f} -> {new:.6f} mW ({100*(new/old-1):+.2f}%)'
              f'   lower in {lower}/{len(rows)}')
        for row in rows:
            if float(row['estimate_change_pct']) >= 0:
                print(f"    {row['workload']}  {float(row['estimate_change_pct']):+.3f}%")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control', type=Path, required=True)
    parser.add_argument('--split', type=Path, default=Path('runs/wokwi'))
    parser.add_argument('--folder', type=Path, default=Path('test/output/sram-audit/full'))
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args()
    compare(args.folder, args.control, args.split, args.jobs)
