# HA Display

A small Home Assistant dashboard for the **LilyGO TTGO TM** (ESP32 with a 2.4" 320×240
screen), built with ESPHome. It is read-only: three rooms' climate, air quality and the power
use of one metered plug, with history pulled from Home Assistant's recorder.

| Rooms | Temperature | Energy |
|---|---|---|
| ![Rooms](docs/screen-rooms.png) | ![Temperature](docs/screen-temperature.png) | ![Energy](docs/screen-energy.png) |

(Rendered from the real display code with demo data by `tools/screenshots.py`, pixel for
pixel what the panel shows.)

| Page | Shows |
|---|---|
| Rooms | Three cards: temperature, humidity, a 24 h sparkline with its range; PM2.5 and VOC index; power now |
| Temperature | 7-day chart of the three rooms, with legend, midnights and day names |
| Energy | Power now, kWh today, 24 h power, kWh for each of the last 7 days |

The pages rotate by themselves: the first for 20 s, the others for 10 s (`dwell_first`,
`dwell_other`). The indicator at the top right has one pill per page; the current one fills
up as its time runs out. A short press steps back (upper button) or forward (lower button).
Holding either button for 1.5 s pins the current page: its pill turns solid with a pin
beside it, the rotation stops, and the pin survives a reboot. Holding again unpins. The dot
at the far right is green while Home Assistant is connected.

## How it gets its data

Live values are ordinary `homeassistant` sensors. The history is not kept on the device:
when HA connects, and every 10 min after, the panel calls `recorder.get_statistics`
(5-minute means for the last 24 h, thinned to one point per 15 min by a response template on
HA's side; hourly means of the room temperatures for the last 7 days; daily `change` for the
energy sensor). So:

- The entities need a `state_class` (`measurement`, or `total_increasing` for energy), or the
  recorder keeps no statistics for them.
- In HA, allow the device to perform actions: *Settings > Devices & services > ESPHome >
  your device > Configure > Allow the device to perform Home Assistant actions*.

## Setup

```sh
python3 -m venv .venv && .venv/bin/pip install esphome
cp example.yaml my-panel.local.yaml      # *.local.yaml is gitignored
```

In your copy, set the entity ids and room names, and create a `secrets.yaml` beside it with
`wifi_ssid`, `wifi_password` and `api_encryption_key` (32 random bytes, base64:
`openssl rand -base64 32`). Then flash it over USB the first time, over Wi-Fi afterwards:

```sh
.venv/bin/esphome run my-panel.local.yaml --device /dev/ttyUSB0
.venv/bin/esphome run my-panel.local.yaml           # OTA
```

and add the device in HA (ESPHome integration; by IP if discovery does not reach it).

Everything in the `substitutions:` block of [`panel/dashboard.yaml`](panel/dashboard.yaml)
can be overridden from your config:

| Substitutions | What |
|---|---|
| `room1_temp` … `room3_hum`, `pm25`, `voc`, `power`, `energy` | Entity ids |
| `room1_name` … `room3_name`, `room1_icon` …, `power_name` | Labels; icons are [Material Design Icons](https://pictogrammers.com/library/mdi/) codepoints |
| `day_names`, `month_names`, `decimal_separator`, `txt_*` | Language. E.g. Portuguese: `day_names: '"dom", "seg", "ter", "qua", "qui", "sex", "sáb"'`, `decimal_separator: ","`, `txt_now: agora` |
| `room1_color` … `energy_color` | Accent colours |
| `dwell_first`, `dwell_other` | Rotation times, ms |
| `upside_down` | `true` for a board mounted upside down: turns the picture 180° and swaps the buttons, so the upper one still steps back |
| `btn_up_name`, `btn_down_name` | The buttons' entity names in HA |

To use the panel from ESPHome's dashboard (e.g. the ESPHome Device Builder app in HA), copy
your config and the `panel/` folder into its config folder (`/config/esphome/`).

## The board

<img src="docs/board.jpg" alt="The panel running on a TTGO TM" width="50%">

The **LilyGO TTGO TM** ("Music Album") is an ESP32 web-radio board: 2.4" ST7789 TFT,
PCM5102A stereo DAC on a headphone jack, microSD slot, CP2104 USB-serial. Some units have no
brand on the front; the display pins match KaRadio32's
[`ttgotm.csv`](https://github.com/karawin/Ka-Radio32/blob/master/boards/ttgotm.csv) exactly.
The pins below were recovered from a KaRadio32 firmware and confirmed by probing one board.

Links:

- [LilyGO TTGO-TM-ESP32 on GitHub](https://github.com/LilyGO/TTGO-TM-ESP32): examples, schematic (`TM_v1.0.1.pdf`)
- [Pin map, TM v1.0.1](https://github.com/LilyGO/TTGO-TM-ESP32/raw/master/Image/TMV1.0.1.jpg)
- [Official product page (lilygo.cn)](http://www.lilygo.cn/prod_view.aspx?FId=t3%3A50032%3A3&Id=1157&TypeId=50032)
- [TinyTronics listing](https://www.tinytronics.nl/shop/en/platforms/lilygo-ttgo-tm-music-esp32-with-2.4-inch-tft-display) (spec list: ST7789, PCM5102A, CP2104 or CH9102)
- [KaRadio32 board file `ttgotm.csv`](https://github.com/karawin/Ka-Radio32/blob/master/boards/ttgotm.csv), and LilyGO's [KaRadio32 fork](https://github.com/Xinyuan-LilyGO/Ka-Radio32)

| Part | Detail |
|---|---|
| SoC | ESP32-D0WDQ6, dual core 240 MHz, 4 MB flash, **no PSRAM** |
| USB | CP2104 USB-UART (auto-reset via DTR/RTS works) |
| Display | 2.4" ST7789, 320×240, SPI write-only (MISO not wired) |
| Display pins | CLK 18, MOSI 23, CS 5, DC 16, RESET 17 |
| Display setup | colour order **RGB**; landscape = MADCTL 0x60 (`swap_xy` + `mirror_x`). ESPHome's ILI9341 init (power/gamma registers) turns this ST7789 into noise, so the config uses `model: CUSTOM` with only a software reset; 20 MHz SPI |
| Backlight | always on, no control pin |
| Buttons | vertical row, top to bottom: **reset**, **GPIO36** (active high), **GPIO39** (active low), a fourth that did nothing on the board probed. LilyGO's v1.0.1 pin map says IO37, IO38, IO39, RST; 37/38 were not probed |
| Audio | PCM5102A DAC to the headphone jack, no speaker (unused). I2S per LilyGO: LRCK 25, BCK 26, DIN 19 |
| microSD | CS 13, MOSI 15, SCK 14, MISO 2 (unused) |

Notes:

- GPIO36 has only a weak pull-down: it reads as released ~0.6 s after the finger lifts, so a
  short press acts on release, and quick double presses can be lost.
- GPIO36/39 can glitch low briefly when Wi-Fi is on (ESP32 errata): both are debounced.
- With no PSRAM a full 16-bit frame buffer (150 KB) does not fit: the display draws in
  quarter-screen stripes (`buffer_size: 25%`), a full redraw takes ~0.2 s.
- Opening the serial port resets the board.

## Files

| File | What |
|---|---|
| `panel/dashboard.yaml` | The ESPHome package: hardware, HA sensors, history requests, pages |
| `example.yaml` | A device config using it: entities, names, Wi-Fi, API key, OTA |
| `tools/screenshots.py` | Renders the three pages to `docs/screen-*.png` |

## Screenshots

```sh
.venv/bin/python tools/screenshots.py                          # demo data, example.yaml
HA_TOKEN=... .venv/bin/python tools/screenshots.py my-panel.local.yaml --ha http://homeassistant.local:8123
```

Takes the display code, fonts and colours from the config unchanged and builds them for the
PC (ESPHome `host` platform, headless `sdl` display, `snapshot.take`), with template sensors
holding demo values, or HA's current values and the same statistics the panel fetches
(`--ha` with a long-lived access token, or `--ssh host` on HA OS with the SSH app). Needs the
SDL2 development files (`libsdl2-dev`, or `sdl2-compat-devel` on Fedora) and ImageMagick.
