# MagicAnki

Context-aware Apple Magic Mouse gestures, zone paths, and shortcuts for Anki on macOS.

MagicAnki uses macOS `MultitouchSupport.framework` directly via Python `ctypes` with **no external dependencies**, targeting exclusively external Apple Magic Mouse hardware while leaving your built-in MacBook trackpad completely unaffected.

## Requirements

- **OS**: macOS
- **Hardware**: Apple Magic Mouse (Bluetooth)
- **Anki**: Anki 23.10+ (PyQt6)

## Key Features

- **1-Finger Ergonomic Zones**: `Left`, `Middle`, `Right`, `Above Apple`, and `On Apple` mapped to the actual capacitive touch area of the Magic Mouse.
- **Gestures, Physical Clicks & Combos**:
  - Light taps (`1F_TAP_*`), directional swipes (`1F_SWIPE_*`), holds (`1F_HOLD_*`), and physical clicks (`1F_CLICK_*`) triggered only while a finger is touching the Magic Mouse surface.
  - Timed multi-step combos (e.g. double tap on Apple logo) with zero-lag dispatch when no longer combo shares the prefix.
  - Continuous multi-zone paths (e.g. `PATH: MIDDLE -> RIGHT -> LEFT`).
- **Context-Aware Profiles**: Separate rules per native Anki screen (`Review` with optional `Question` / `Answer` split, `Browser`, `Overview`, `Deck Browser`).
- **Safe Focus Guard**: Automatically suspends remote gestures in popups, dialogs (e.g. Edit Note / Add Cards), and text input fields. Includes a quick toggle shortcut (`⌘⇧M` by default).
- **Live Recorder & Visual Calibration**: Record gestures and shortcuts directly in **Tools → MagicAnki Options...**, visualize touches in real time, and calibrate zone boundaries and timing thresholds.
- **Customizable HUD**: Optional floating overlay with configurable position, duration, font size, text color, and background color.

## Installation

1. Download `MagicAnki-<version>.ankiaddon` from the [Releases](https://github.com/atturk/anki-MagicAnki/releases) page.
2. Double-click the `.ankiaddon` file (or open **Anki → Tools → Add-ons → Install from file...**).
3. Restart Anki and configure via **Tools → MagicAnki Options...**.

## Local Build

To build the `.ankiaddon` package locally:

```bash
python3 scripts/build.py
```

The generated archive will be placed in `dist/MagicAnki-<version>.ankiaddon`.
