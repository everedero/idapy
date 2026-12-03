# Python control script for Ida Wave

Python remote control script for Ida Wave over BLE.

## Installation

Bleak is used to control the host Bluetooth.

```
pip install bleak
```

## Usage

First, retrieve your device BLE address.
It should start by A4:C1:38, which is "Telink Semiconductor (Taipei)".

The complete script options can be printed:

```
python3 idawave.py --help
```

Launch a script, then press on the device power button until the LED blinks.

Exemple:
```
python3 idawave.py square square 3 2
```

This will run the device with both motors in square mode, with power level 3 (out of 10) and
during 2 seconds.

More customizations options are available through the command line.

## Side note

If you are the original manufacturer, please know that I am still mad that you made an open API,
nerd customizable device FOR MEN and never made an equivalent for women.
