"""Which chip is a source file for? Reads the build files next to it and in the folders above, up to the top of the repository."""

import re
from collections import Counter
from pathlib import Path

import apei_report

NAMES = {"esp8266": "ESP8266", "esp32": "ESP32", "avr": "8-bit AVR", "stm32": "STM32", "rp2040": "RP2040", "nrf": "nRF", "samd": "SAMD", "zephyr": "Zephyr board", "other": "another board"}
PLATFORMS = {"espressif8266": "esp8266", "espressif32": "esp32", "atmelavr": "avr", "atmelmegaavr": "avr", "ststm32": "stm32", "raspberrypi": "rp2040", "nordicnrf52": "nrf", "nordicnrf51": "nrf", "atmelsam": "samd"}
CORES = {"esp8266": "esp8266", "esp32": "esp32", "avr": "avr", "megaavr": "avr", "stm32": "stm32", "rp2040": "rp2040", "mbed_rp2040": "rp2040", "samd": "samd", "nrf52": "nrf", "mbed_nano": "nrf"}
FILES = {"platformio.ini", "sdkconfig", "sketch.yaml", "sketch.yml", "prj.conf", "CMakeLists.txt", "arduino.json", "idf_component.yml"}
VALUE = re.compile(r"(?m)^[ \t]*((?:SB_)?CONFIG_\w+)=(.*?)[ \t]*$")


def is_board_file(name):
    short = name.rsplit("/", 1)[-1]
    return short in FILES or short.startswith("sdkconfig.") or short.endswith((".ioc", ".conf")) and "/" not in short


def chips_of(name, text):
    """The chip families that a build file names, or None when the file says nothing about it."""
    short = name.rsplit("/", 1)[-1]
    if short == "platformio.ini":
        text = re.sub(r"(?m)[ \t]*[;#].*$", "", text)
        found = {PLATFORMS.get(re.split(r"[@/]", re.sub(r"^platformio/", "", p.strip()))[0], "") for p in re.findall(r"(?m)^[ \t]*platform[ \t]*=[ \t]*(.+)$", text)}
        for url, chip in (("espressif32", "esp32"), ("espressif8266", "esp8266"), ("atmelavr", "avr"), ("raspberrypi", "rp2040"), ("ststm32", "stm32")):
            if re.search(r"(?m)^[ \t]*platform[ \t]*=[ \t]*https?://\S*" + url, text):
                found.add(chip)
        return (found - {""}) or None
    if short.startswith("sdkconfig"):
        return {"esp32"}
    if short in ("sketch.yaml", "sketch.yml", "arduino.json"):
        cores = {CORES.get(core, "other") for core in re.findall(r"(?:fqbn|board)\"?\s*:\s*\"?[\w.-]+:([\w.-]+):", text)}
        return cores or None
    if short.endswith(".ioc"):
        return {"stm32"}
    if short == "CMakeLists.txt":
        if "tools/cmake/project.cmake" in text or re.search(r"\bidf_component_register\b", text):
            return {"esp32"}
        if re.search(r"(?i)find_package\(\s*Zephyr", text):
            return {"zephyr"}
        return {"rp2040"} if "pico_sdk_init" in text else None
    if short == "prj.conf":
        return {"zephyr"}
    return {"esp32"} if short == "idf_component.yml" else None


class Unit:
    """The part of a project that one set of build files belongs to."""

    def __init__(self, key):
        self.key, self.chips, self.origin, self.options, self.texts, self.includes, self.sources = key, set(), "", {}, {}, "", []

    def read(self, name, text):
        self.texts[name] = text
        found = chips_of(name, text)
        if found:
            self.chips |= found
            self.origin = self.origin or name.rsplit("/", 1)[-1]
        if name.rsplit("/", 1)[-1].startswith("sdkconfig") or name.endswith(".conf"):
            for key, value in VALUE.findall(text):
                self.options.setdefault(key, value.strip('"'))


class Boards:
    def __init__(self, base, names):
        self.units, self.base = {}, Path(base)
        self.sketches = {n.rsplit("/", 1)[0] if "/" in n else "" for n in names if n.lower().endswith((".ino", ".pde"))}
        found = [(n.rsplit("/", 1)[0] if "/" in n else "", n, base / n) for n in names if is_board_file(n)]
        folder, above = Path(base).resolve(), 0
        while not (folder / ".git").exists() and folder.parent != folder and above < 8:  # `check_firmware.py src/`: the build file is one folder up
            folder, above = folder.parent, above + 1
            for path in sorted(folder.iterdir()) if folder.is_dir() else ():
                if is_board_file(path.name) and path.is_file():
                    found.append(("../" * above, path.as_posix(), path))
            if any(k.startswith("../") and self.useful(k, found) for k, _, _ in found):
                break
        for key, name, path in found:
            text = apei_report.read_text(path, 2_000_000)
            if text is not None and (chips_of(name, text) or "conf" in name.rsplit("/", 1)[-1]):
                self.units.setdefault(key, Unit(key)).read(name, text)

    @staticmethod
    def useful(key, found):
        return any(k == key and chips_of(name, apei_report.read_text(path, 2_000_000) or "") for k, name, path in found)

    def unit(self, name):
        """The unit of a source file: the nearest folder with build files that name a chip. A folder with an .ino file is a device of its own."""
        parts = name.split("/")[:-1]
        for depth in range(len(parts), -1, -1):
            folder = "/".join(parts[:depth])
            unit = self.units.get(folder)
            if unit and unit.chips:
                return unit
            if folder in self.sketches:
                parent = self.unit(folder) if folder else None
                unit = self.units.setdefault(folder, Unit(folder))
                if parent and parent.origin:
                    unit.chips, unit.origin, unit.options, unit.texts = set(parent.chips), parent.origin, parent.options, {**parent.texts, **unit.texts}
                return unit
        outside = sorted((k for k in self.units if k.startswith("../") and self.units[k].chips), key=len)
        return self.units[outside[0]] if outside else self.units.setdefault("", Unit(""))

    def table(self, unit, name):
        """The rows of a partition table of the project, or None when it is not here."""
        for path in (self.base / unit.key / name, *(Path(t).parent / name if Path(t).is_absolute() else self.base / Path(t).parent / name for t in unit.texts)):
            text = apei_report.read_text(path, 100_000) if path.is_file() else None
            if text is not None:
                return [[cell.strip() for cell in line.split(",")] for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        return None

    def idf(self, unit):
        """The ESP-IDF version that `dependencies.lock` pins, or (0, 0)."""
        path = self.base / unit.key / "dependencies.lock"
        text = apei_report.read_text(path, 500_000) if path.is_file() else ""
        found = re.search(r"(?m)^  idf:\n(?:    .*\n)*?    version: *['\"]?(\d+)\.(\d+)", text or "")
        return (int(found.group(1)), int(found.group(2))) if found else (0, 0)

    def guess(self):
        """Units without a build file: the includes have to do."""
        for unit in self.units.values():
            if unit.chips or not unit.sources:
                continue
            raw = unit.includes
            if re.search(r"<ESP8266\w*\.h>", raw) and not re.search(r"<WiFi\.h>|esp_intr_alloc\.h", raw):
                unit.chips = {"esp8266"}
            elif re.search(r"esp_\w+\.h|<WiFi\.h>|driver/\w+\.h|freertos/FreeRTOS\.h", raw):
                unit.chips = {"esp32"}
            elif re.search(r"<avr/|<util/atomic", raw):
                unit.chips = {"avr"}
            unit.origin = "the includes" if unit.chips else ""

    def describe(self):
        """One line for the report: what the rules for a certain chip were based on."""
        counted, unknown = Counter(), 0
        for unit in self.units.values():
            if unit.sources and unit.chips:
                counted[" and ".join(NAMES[c] for c in sorted(unit.chips)), unit.origin] += len(unit.sources)
            else:
                unknown += len(unit.sources)
        parts = [f"{chips} from {origin} ({count} file{'s' if count > 1 else ''})" for (chips, origin), count in counted.most_common(4)]
        text = "Chip: " + ", ".join(parts) + (", and others" if len(counted) > 4 else "") + "." if parts else ""
        if unknown:
            text += (" " if text else "") + f"{'For ' + str(unknown) + ' file(s) no' if parts else 'No'} board was found (platformio.ini, sketch.yaml, sdkconfig, .ioc), so what depends on the chip was not checked there: code in IRAM, torn reads, the unit of stack sizes, 16-bit numbers."
        return text
