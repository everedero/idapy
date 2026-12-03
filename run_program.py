#!/usr/bin/env python3
"""
Play a CSV program (';'-separated, one step per row) on an IdaWave over one BLE connection.

Columns: duration;vibration mode;movement mode;power;min power coeff;max power coeff;
         first period time (ms);second period time (ms)
  duration: seconds, blank = run until Ctrl-C
  power: level 1-10, coeffs: trough/peak in % of that level's default peak
  periods: ms, converted to device units with MS_PER_UNIT
"""
import argparse, asyncio, csv
from bleak import BleakClient
from idawave import ADDR, KEY, MODES, OFFSET, cmd, off, unlock, watch_battery, send, stop

MS_PER_UNIT = {'triangle': 4}  # by feel, see idawave.py docstring; other modes ~2 ms/unit

def num(s, default=None):
    return float(s) if s.strip() else default

def step(row):
    """CSV row -> (duration or None, ch1 bytes or None, ch2 bytes or None); None bytes = channel off."""
    level = int(num(row['power'], 1))
    lo, hi = num(row['min power coeff']), num(row['max power coeff'])
    t1, t2 = num(row['first period time (ms)']), num(row['second period time (ms)'])
    out = []
    for ch, name in ((1, row['vibration mode']), (2, row['movement mode'])):
        mode = MODES[name.strip()]
        if not mode:
            out.append(None)
            continue
        peak = 30 + 5 * (level - 1) + OFFSET[ch]
        ms = MS_PER_UNIT.get(name.strip(), 2)
        units = lambda t: 1000 if t is None else round(t / ms)
        out.append(cmd(ch, mode, level,
                       None if hi is None else round(peak * hi / 100),
                       None if lo is None else round(peak * lo / 100),
                       units(t1), units(t2)))
    return num(row['duration']), *out

def load(path):
    with open(path, newline='') as f:
        return list(csv.DictReader(f, delimiter=';'))

async def main(a):
    rows = load(a.program)
    steps = [step(r) for r in rows]  # parse everything before touching the device
    async with BleakClient(a.addr) as c:
        await unlock(c, a.key)
        await watch_battery(c)
        prev = (None, None)
        try:
            for i, (row, (duration, *chans)) in enumerate(zip(rows, steps), 1):
                for ch, (new, old) in enumerate(zip(chans, prev), 1):
                    if new:
                        await send(c, new)
                    elif old:  # was on, now off
                        await send(c, off(ch))
                prev = chans
                print(f"step {i}/{len(steps)}: {row['vibration mode']}/{row['movement mode']} "
                      f"power {row['power'] or '-'} for {duration or '+inf '}s")
                await (asyncio.sleep(duration) if duration else asyncio.Event().wait())
        finally:
            await stop(c)

# self-check against sample_program.csv-style rows
_r = lambda s: dict(zip(['duration', 'vibration mode', 'movement mode', 'power', 'min power coeff',
                         'max power coeff', 'first period time (ms)', 'second period time (ms)'], s.split(';')))
assert step(_r('30;continuous;off;1;0;100;;')) == (30, cmd(1, 8, 1, 55, 0), None)
assert step(_r('30;square;off;2;0;100;2000;1000'))[1] == cmd(1, 2, 2, 60, 0, 1000, 500)
assert step(_r('30;triangle;off;1;0;100;2000;2000'))[1] == cmd(1, 4, 1, 55, 0, 500, 500)
assert step(_r('30;continuous;continuous;2;0;100;;'))[2] == cmd(2, 8, 2, 45, 0)
assert step(_r('10;off;off;;;;;')) == (10, None, None)
assert step(_r(';continuous;off;5;;;;')) == (None, cmd(1, 8, 5), None)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('program', nargs='?', default='sample_program.csv', help='CSV program file')
    p.add_argument('--addr', default=ADDR, help='Device BLE address')
    p.add_argument('--key', type=bytes.fromhex, default=KEY,
                   help='8-byte unlock key (hex), used if the device does not hand one out')
    try:
        asyncio.run(main(p.parse_args()))
    except KeyboardInterrupt:
        pass
