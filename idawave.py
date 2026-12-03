#!/usr/bin/env python3
"""
Drive an IdaWave 2-channel device over BLE.

CTRL write: 0a 12 <ch> <mode> 03e8 03e8 <A> <B>   (0a 12 <ch> 00 = channel off)
  ch 1 = vibration motor, ch 2 = movement motor (variable speed, follows A/B too)
  A = peak level, B = trough level (0 = off), 0-100; A > 100 clamps to 100; B > A is ignored by the device.
  continuous follows A.
  t1 = bytes 4-5, t2 = bytes 6-7 (big-endian u16, app sends 1000/1000), timed by feel:
    square:   t1 = A phase, t2 = B phase, ~2 ms/unit (1000 -> 2 s)
    triangle: t1 = rise, t2 = fall, ~4 ms/unit at A-B = 100, scales with A-B (fixed ramp speed)
    ramp up/down: t1 = ramp, t2 = pause at B, ~2 ms/unit at A-B = 100, scales with A-B (pause likely too)
  Writing off to a channel at start can twitch it; off channels only get the final stop.
"""
import argparse, asyncio
from bleak import BleakClient

U = lambda x: f'0000{x:04x}-0000-1000-8000-00805f9b34fb'
UNLOCK, CTRL, BATT, VOLT = U(0x0A11), U(0xFFF2), U(0x2A19), U(0x0A0A)
ADDR = 'A4:C1:38:D0:87:2E'                    # default device BLE address
KEY = bytes.fromhex('aed738d1a57830d4')        # one unit's key, used when the device won't hand one out
MODES = {'off': 0, 'square': 2, 'triangle': 4, 'rampdown': 6, 'rampup': 7, 'continuous': 8}  # labelled by feel on ch1
OFFSET = {1: 25, 2: 10}  # app's peak-over-trough per channel, copied from captures

def cmd(ch, mode, level, a=None, b=None, t1=1000, t2=1000):
    if not mode:
        return off(ch)
    lb = 30 + 5 * (level - 1)
    a = lb + OFFSET[ch] if a is None else a
    b = lb if b is None else b
    return bytes([0x0A, 0x12, ch, mode, *t1.to_bytes(2, 'big'), *t2.to_bytes(2, 'big'), a, b])

def off(ch):
    return bytes([0x0A, 0x12, ch, 0x00])

def pick_key(state, saved):
    """Key to write after reading UNLOCK, like the official app: None if already unlocked."""
    if state.hex().startswith('010000'):
        return None
    if state.hex().startswith('000000'):  # locked, not offering a key: try the saved one
        return saved
    return bytes(state)                   # pairing: the device hands out its own key

# self-check against bytes sniffed from the official app
assert cmd(1, 8, 1) == bytes.fromhex('0a12010803e803e8371e')
assert cmd(2, 8, 10) == bytes.fromhex('0a12020803e803e8554b')
assert off(2) == bytes.fromhex('0a120200') == cmd(2, 0, 5)
assert cmd(1, 2, 1, t1=500)[4:8] == bytes.fromhex('01f403e8')
assert cmd(1, 8, 1, a=0x50) == bytes.fromhex('0a12010803e803e8501e')
assert pick_key(bytes.fromhex('0100000000000000'), KEY) is None
assert pick_key(bytes(8), KEY) == KEY
assert pick_key(KEY, b'x') == KEY

async def unlock(c, saved_key):
    key = pick_key(await c.read_gatt_char(UNLOCK), saved_key)
    if key:
        if key != saved_key:
            print(f'device key: {key.hex()} (pass --key {key.hex()} to reuse it)')
        await c.write_gatt_char(UNLOCK, key, response=True)
        if (await c.read_gatt_char(UNLOCK))[0] != 1:
            raise SystemExit('unlock rejected: press the power button until the LED blinks, then retry')

async def watch_battery(c):
    await c.start_notify(BATT, lambda _, d: print(f'battery {d[0]}%'))
    await c.start_notify(VOLT, lambda _, d: print(f'voltage {int.from_bytes(d, "big")} mV'))

async def send(c, data):
    await c.write_gatt_char(CTRL, data, response=False)

async def start(c, mode1, mode2, level, a=None, b=None, t1=1000, t2=1000):
    for ch, mode in ((1, mode1), (2, mode2)):
        if mode:  # off channels get nothing until the final stop
            await send(c, cmd(ch, mode, level, a, b, t1, t2))

async def stop(c):
    for ch in (1, 2):
        await send(c, off(ch))
    print('stopped')

async def main(a):
    async with BleakClient(a.addr) as c:
        await unlock(c, a.key)
        await watch_battery(c)
        try:
            await start(c, a.mode1, a.mode2, a.level, a.a, a.b, a.t1, a.t2)
            print(f'running ch1 mode {a.mode1}, ch2 mode {a.mode2}, level {a.level} for {a.duration}s')
            await asyncio.sleep(a.duration)
        finally:
            await stop(c)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--addr', default=ADDR,
                   help="Device BLE address")
    p.add_argument('--key', type=bytes.fromhex, default=KEY,
                   help='8-byte unlock key (hex), used if the device does not hand one out')
    p.add_argument('mode1', type=MODES.get, choices=MODES.values(), metavar='|'.join(MODES),
                   help='Vibration mode')
    p.add_argument('mode2', type=MODES.get, choices=MODES.values(), metavar='|'.join(MODES),
                   help='Movement mode')
    p.add_argument('--a', type=int, choices=range(256), metavar='0-255',
                   help='Peak level, in percent relative to power level')
    p.add_argument('--t1', type=int, default=1000,
                   help='First phase duration for mode1')
    p.add_argument('--t2', type=int, default=1000,
                   help='Second phase duration for mode1')
    p.add_argument('--b', type=int, choices=range(256), metavar='0-255',
                   help='Lowest level, in percent relative to power level')
    p.add_argument('level', type=int, nargs='?', default=1, choices=range(1, 11),
                   help="Power level")
    p.add_argument('duration', type=float, nargs='?', default=5,
                   help="Timeout before stopping")
    try:
        asyncio.run(main(p.parse_args()))
    except KeyboardInterrupt:
        pass
