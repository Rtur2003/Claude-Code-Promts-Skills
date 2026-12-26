"""Rules for a device in the field: battery, updates over the air, and sizes and numbers that do not fit."""

import re

import apei_code

OTA = {"esp_https_ota", "esp_https_ota_begin", "esp_ota_begin", "esp_ota_set_boot_partition"}
OTA_OBJECTS = {"ArduinoOTA": {"begin"}, "ESPhttpUpdate": {"update"}, "httpUpdate": {"update"}, "ElegantOTA": {"begin"}, "AsyncElegantOTA": {"begin"}}
SLEEPS = re.compile(r"^(deepSleep\w*|esp_deep_sleep\w*|esp_light_sleep\w*|lightSleep|LowPower|powerDown|powerSave|sleep_mode|sleep_cpu|esp_pm_configure|__WFI|system_deep_sleep|systemSleep|goToSleep|setAutoLightSleep|enterSleep|deep_sleep)$")
DEEP = re.compile(r"(?i)deep_?sleep")
WAKES = re.compile(r"^(esp_sleep_enable_\w+|esp_deep_sleep_enable\w*|gpio_wakeup_enable|esp_deep_sleep|touchSleepWakeUp\w*|ulp_\w+|esp_deep_sleep_try)$")
BATTERY = re.compile(r"(?i)batter(?!y-?backed)|\blipo\b|18650|\bvbat|coin.?cell|solar")
# Somebody switches the device off, so staying off is right. In a comment "off" has to be about the whole device.
SWITCHED_OFF = re.compile(r"(?i)power_?(?:ing_?)?(?:off|down)|shut_?(?:ting_?)?(?:down|off)|hibernat|(?:turn|switch)_?(?:off|down)|(?:batt?|battery|vbat|voltage)_?(?:is_?|too_?|level_?|voltage_?)*(?:low|empty|critical|dead|flat)|(?:low|empty|critical|dead|flat)_?(?:batt?|battery|vbat|voltage)(?![a-z])")
SAYS_OFF = re.compile(r"(?i)\b(?:(?:power(?:ing|ed|s)?|shut(?:ting|s)?|switch(?:ing|ed|es)?|turn(?:ing|ed|s)?)[ -]?(?:it |(?:the |this )?(?:device|board|system|chip|unit|esp\w*) )?(?:off|down)\b(?!\s+(?:the\s+|all\s+)?(?!the\b|all\b|device|board|system|chip|unit|esp|complete|until|when|if|on|because|after|for|to|and|by|here|now|so|with)\w)"
                      r"|shutdown\b|hibernat\w*|battery (?:is |level |voltage )?(?:too |very |critically )?(?:low|empty|critical|dead|flat)\b|(?:low|empty|critical|dead|flat) battery\b)")
RADIO = re.compile(r"^(WiFi|BLEDevice|NimBLEDevice|LoRa)$|^esp_wifi_start$|^esp_bt_\w+$")
ONE_SLOT = {"huge_app.csv", "no_ota.csv", "noota_3g.csv", "noota_ffat.csv", "noota_3gffat.csv"}
LOCAL = re.compile(r"(?i)^http://(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|[\w-]+\.local\b|[\w-]+(:\d+)?(/|$))")
SIZED = {"snprintf": 1, "vsnprintf": 1, "fgets": 1, "strlcpy": 2, "strncpy": 2, "memset": 2, "memcpy": 2, "strftime": 1}  # position of the size of the first argument
SIGNING = {"CONFIG_BOOT_SIGNATURE_KEY_FILE", "CONFIG_MCUBOOT_SIGNATURE_KEY_FILE", "SB_CONFIG_BOOT_SIGNATURE_KEY_FILE"}


class DeviceRules:
    """Mixed into Project, which gives `add`, `sources`, `boards`, `define`, and `value`."""

    def device(self):
        for unit in self.boards.units.values():
            if unit.sources:
                self.unit(unit)
        for source in self.sources:
            self.overflow(source)
            self.pointers(source)
            self.overrun(source)
            self.clock(source)

    # --- one device ------------------------------------------------------------------------------------------------------

    def unit(self, unit):
        found = {}  # (receiver, name): [(source, position)]
        for source in unit.sources:
            for i, name, receiver in source.calls(0, len(source.tokens)):
                found.setdefault((receiver, name), []).append((source, i))
        names = {n for _, n in found} | {r for r, _ in found}
        sleeps = any(SLEEPS.match(n) for n in names)
        deep = any(DEEP.search(n) for n in names)
        battery = deep or any(BATTERY.search(s.raw) for s in unit.sources)
        arduino = any(s.name.endswith((".ino", ".pde")) for s in unit.sources) or "Arduino.h" in unit.includes or any("arduino" in t for n, t in unit.texts.items() if n.endswith("platformio.ini"))
        if unit.chips & {"esp32", "esp8266"}:
            self.power(unit, found, names, sleeps, deep, battery)
        self.update(unit, found, names, arduino)
        for name, text in unit.texts.items():
            for match in re.finditer(r"(?m)^[ \t]*((?:SB_)?CONFIG_\w+)=\"?([^\"\n]*?)\"?[ \t]*$", text):
                if match.group(1) in SIGNING and re.search(r"(^|/)root-(rsa-\d+|ec-p256|ed25519)(-pkcs8)?\.pem$", match.group(2)):
                    self.report.add("HIGH", "public-signing-key", name, text.count("\n", 0, match.start()) + 1, f"`{match.group(2)}` is the sample key that MCUboot publishes with its private half. Anybody can sign firmware that your devices accept. "
                                    "Make your own with `imgtool keygen` and keep the private key out of the repository.", allow_in=text.splitlines())

    def power(self, unit, found, names, sleeps, deep, battery):
        level = "MEDIUM" if battery else "LOW"
        for (receiver, name), places in found.items():
            source, i = places[0]
            words = [t.text for t in source.tokens[i:source.close.get(i + 1, i) + 1]]
            off = receiver == "WiFi" and name == "setSleep" and set(words) & {"false", "WIFI_PS_NONE"} or name == "esp_wifi_set_ps" and "WIFI_PS_NONE" in words or name == "setSleepMode" and "WIFI_NONE_SLEEP" in words
            if off and battery:
                self.add("MEDIUM", "radio-always-on", source, source.tokens[i].line, "This keeps the radio awake all the time instead of only for the beacons of the router. On a battery leave modem sleep on, and switch it off only while something urgent is sent.")
        if deep and "esp_deep_sleep_start" in names and not any(WAKES.match(n) for n in names):
            source, i = next((place for place in found.get(("", "esp_deep_sleep_start"), ()) if not self.on_purpose(*place)), (None, 0))
            if source:
                self.add("MEDIUM", "sleep-without-wakeup", source, source.tokens[i].line, "The device goes to deep sleep and no wake-up source is set, so only the reset button brings it back. Call `esp_sleep_enable_timer_wakeup` or another `esp_sleep_enable_...` before.")
        radio, waited = any(RADIO.match(n) for n in names), False
        for source in unit.sources:
            for function in source.functions:
                for i in range(function.start, function.stop):
                    word = source.text(i)
                    if word == "delay" and function.name == "loop" and source.text(i + 1) == "(" and source.text(i - 1) not in (".", "->") and radio and not sleeps and not waited:
                        length = self.value(source.tokens[i + 2:source.close.get(i + 1, i)], source)
                        if length and length >= 10_000:
                            waited = True
                            self.add(level, "awake-while-waiting", source, source.tokens[i].line, f"The chip and its radio stay on for the {length / 1000:,.0f} seconds of this `delay`, about 30 mA on an ESP32 even with modem sleep. "
                                     "On a battery use deep sleep and do the work in `setup()`; it draws microamperes, about 5 on an ESP32. On mains power accept it.")
                    elif word == "while" and source.text(i + 1) == "(":
                        self.wait_for_wifi(source, function, i, level)

    @staticmethod
    def on_purpose(source, i):
        """True when this call switches the device off: the function, a condition around the call, or a comment says so."""
        line, lines = source.tokens[i].line, source.raw.split("\n")
        first = line
        for function in source.functions:
            if function.start <= i < function.stop:
                if SWITCHED_OFF.search(function.name):
                    return True
                first = source.tokens[function.args[0]].line
                around = [start for start, stop in source.close.items() if function.start <= start < i < stop and source.text(start) == "{"]
                for end in (at - 1 for at in (*around, i) if source.text(at - 1) == ")"):  # `if (batteryLow) {`, also without the bracket
                    if any(SWITCHED_OFF.search(t.text) for t in source.tokens[source.open.get(end, end):end] if t.kind == "name"):
                        return True
        notes = [re.sub(r"^.*?(//|/\*)", "", lines[line - 1]) if re.search(r"//|/\*", lines[line - 1]) else ""]
        for top in {line, first}:  # the comments right above the call and above the function
            while top > 1 and re.match(r"\s*(//|/\*|\*)", lines[top - 2]):
                top -= 1
                notes.append(lines[top - 1])
        return any(SAYS_OFF.search(note) for note in notes)

    def wait_for_wifi(self, source, function, i, level):
        end = source.close.get(i + 1, i + 1)
        condition = [t.text for t in source.tokens[i + 2:end]]
        if condition not in (["WiFi", ".", "status", "(", ")", "!=", "WL_CONNECTED"], ["WiFi", ".", "status", "(", ")", "!=", "3"], ["!", "WiFi", ".", "isConnected", "(", ")"]):
            return
        start = end + 1
        stop = source.close.get(start, start) if source.text(start) == "{" else source.end_of(start)
        body = {t.text for t in source.tokens[start:stop]}
        if body & {"break", "return", "millis", "goto", "++", "--", "+=", "-=", "throw"} or any(re.search(r"(?i)restart|reset|sleep|timeout|elapsed|expired", w) for w in body):
            return
        self.add(level, "wifi-wait-forever", source, source.tokens[i].line, "This loop ends only when WiFi connects. When the router is off or the password changed, the device hangs here with the radio on until the battery is empty. Give up after some seconds, then sleep or carry on without a network.")

    # --- updates -------------------------------------------------------------------------------------------------------------

    def update(self, unit, found, names, arduino):
        uses = [places[0] for (receiver, name), places in found.items() if name in OTA and not receiver or name in OTA_OBJECTS.get(receiver, ())]
        for (receiver, name), places in found.items():
            source, i = places[0]
            line = source.tokens[i].line
            if receiver == "ArduinoOTA" and name == "begin" and not {("ArduinoOTA", "setPassword"), ("ArduinoOTA", "setPasswordHash")} & set(found):
                self.add("MEDIUM", "ota-no-password", source, line, "Everybody in the same network can put other firmware on this device: `ArduinoOTA` has no password. Call `ArduinoOTA.setPassword(...)` before `begin()`, with a value that is not in the repository.")
            elif receiver in ("ElegantOTA", "AsyncElegantOTA") and name == "begin" and len(source.arguments(i + 1)) == 1 and (receiver, "setAuth") not in found:
                self.add("MEDIUM", "ota-no-password", source, line, f"Everybody in the same network can upload firmware at `/update`. Pass a user name and a password to `{receiver}.begin`.")
            elif receiver in ("ESPhttpUpdate", "httpUpdate") and name == "update" and not {"installSignature", "setPublicKey"} & names:
                for place, at in places:
                    self.plain_update(place, at, place.tokens[at:place.close.get(at + 1, at)])
        if not uses:
            return
        source, i = uses[0]
        line = source.tokens[i].line
        if any(n in OTA for n in names):
            for place in unit.sources:
                if any(t.text in OTA for t in place.tokens):
                    for k, token in enumerate(place.tokens):
                        if token.text == "url" and place.text(k - 1) == "." and place.text(k + 1) == "=":
                            self.plain_update(place, k, place.tokens[k:k + 3])
        self.slots(unit, source, line)
        if "esp32" in unit.chips and not arduino and any(n in OTA for n in names) and unit.options:
            on = {k for k, v in unit.options.items() if v == "y"}
            waits = on & {"CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE", "CONFIG_BOOTLOADER_APP_ROLLBACK_CONFIRM_BY_APP"}
            confirmed = "esp_ota_mark_app_valid_cancel_rollback" in names
            if waits and not confirmed:
                self.add("HIGH", "ota-never-confirmed", source, line, "Rollback is switched on, but nothing calls `esp_ota_mark_app_valid_cancel_rollback()`. Every update then runs once, and the next restart brings the old version back. Call it after the new version has reached your server.")
            elif not waits and not confirmed and not on & {"CONFIG_BOOTLOADER_APP_ROLLBACK", "CONFIG_BOOTLOADER_APP_ROLLBACK_CONFIRM_ON_STARTUP"} and self.boards.idf(unit) < (6, 2):
                self.add("MEDIUM", "ota-no-rollback", source, line, "An update that starts and then crashes stays on the device: up to ESP-IDF 6.1 rollback is off by default. Set `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`, and call `esp_ota_mark_app_valid_cancel_rollback()` after the new version has proved that it can fetch the next update.")

    def plain_update(self, source, i, tokens):
        for token in tokens:
            text = token.text if token.kind == "string" else self.define_text(token.text, source) if token.kind == "name" else ""
            url = (text or "").strip().strip('"')
            if url.lower().startswith("http://") and "localhost" not in url:
                self.add("MEDIUM" if LOCAL.match(url) else "HIGH", "ota-over-http", source, source.tokens[i].line, "The firmware is fetched over plain HTTP and nothing checks a signature, so whoever sits in the network installs their own. Use https with the certificate of your server, or signed images.")
                return

    def slots(self, unit, source, line):
        """The partition table has to have room for a second image."""
        named = []
        for name, text in unit.texts.items():
            if name.endswith("platformio.ini"):
                named += [(m.group(1), name) for m in re.finditer(r"(?m)^[ \t]*board_build\.partitions[ \t]*=[ \t]*([^\s;]+)", text)]
                if named and len(named) < len(re.findall(r"(?m)^\[env:", text)):
                    return  # other builds of the same file use the default table, which has two
            elif "PartitionScheme=" in text:
                named += [(m.group(1) + ".csv", name) for m in re.finditer(r"PartitionScheme=(\w+)", text)]
        custom = unit.options.get("CONFIG_PARTITION_TABLE_CUSTOM_FILENAME") if unit.options.get("CONFIG_PARTITION_TABLE_CUSTOM") == "y" else None
        if custom:
            named.append((custom, "sdkconfig"))
        single = any(unit.options.get(k) == "y" for k in ("CONFIG_PARTITION_TABLE_SINGLE_APP", "CONFIG_PARTITION_TABLE_SINGLE_APP_LARGE"))
        for table, where in named:
            rows = self.boards.table(unit, table)
            if rows is None and table.rsplit("/", 1)[-1] in ONE_SLOT or rows and any(r[1:2] == ["app"] for r in rows) and not any(len(r) > 2 and r[1] in ("app", "0", "0x00") and re.match(r"(?i)ota_\d+|0x1\d", r[2]) for r in rows):
                single, table = True, table
                break
        else:
            table = "the single-app partition table"
        if single:
            self.add("HIGH", "ota-one-slot", source, line, f"There is no second place for the new image: `{table}` has no OTA partition, so every update fails. Choose a table with `ota_0` and `ota_1`. Devices that are already out there need a cable for this change.")

    # --- numbers and sizes ----------------------------------------------------------------------------------------------------

    def overflow(self, source):
        """A product of constants that does not fit its type: 60 * 60 * 1000000 microseconds are more than an int holds."""
        small = source.chips == {"avr"}
        rows = [(source.tokens, None)]
        for match in re.finditer(r"(?m)^[ \t]*#[ \t]*define[ \t]+\w+[ \t]+([^\n]*\*[^\n]*)$", source.raw):
            rows.append((apei_code.tokenize(match.group(1), "cpp"), source.raw.count("\n", 0, match.start()) + 1))
        for tokens, line in rows:
            i = 0
            while i < len(tokens) - 2:
                if tokens[i + 1].text != "*" or tokens[i].kind not in ("number", "name") or i and tokens[i - 1].text in ("*", "/", "%", ")", ".", "->", "::", "<<", "]", "sizeof", "~"):
                    i += 1
                    continue
                parts, at = [tokens[i]], i + 1
                while at + 1 < len(tokens) and tokens[at].text == "*" and tokens[at + 1].kind in ("number", "name"):
                    parts.append(tokens[at + 1])
                    at += 2
                if at < len(tokens) and tokens[at].text in ("(", ".", "->", "[", "::") and len(parts) > 1:
                    parts.pop()  # the last one is a call or a member
                value, limit = 1, 0
                for part in parts:
                    text = part.text if part.kind == "number" else (self.define_text(part.text, source) or "").strip("() \t")
                    match = re.fullmatch(r"(0[xX][\da-fA-F]+|\d+)([uUlL]*)", text)
                    if not match or len(match.group(1)) > 1 and match.group(1)[0] == "0" and match.group(1)[1] not in "xX":
                        break
                    number, suffix = int(match.group(1), 0), match.group(2).lower()
                    value *= number
                    limit = max(limit, self.limit(number, suffix, small))
                    if value > limit and limit > 2**31 and "0x" in "".join(self.define_text(p.text, source) or p.text for p in parts).lower():
                        break  # unsigned numbers of a cipher wrap on purpose
                    if value > limit:
                        kind = {32767: "int of 16 bits", 65535: "unsigned int of 16 bits", 2**31 - 1: "int of 32 bits", 2**32 - 1: "unsigned int of 32 bits"}.get(limit)
                        if kind:
                            shown = " * ".join(p.text for p in parts)
                            self.add("HIGH", "constant-overflow", source, line or part.line, f"`{shown}` does not fit into an {kind} ({limit:,}), so the result is another number: a sleep or interval that is far too short, or negative. Write `{parts[0].text}{'UL' if limit < 2**31 - 1 else 'ULL'}` for the first factor.")
                        break
                i = at

    @staticmethod
    def limit(number, suffix, small):
        if "ll" in suffix:
            return 2**63 - 1
        unsigned, wide = "u" in suffix, "l" in suffix
        if small and not wide and number <= (65535 if unsigned else 32767):
            return 65535 if unsigned else 32767
        if number <= (2**32 - 1 if unsigned else 2**31 - 1):
            return 2**32 - 1 if unsigned else 2**31 - 1
        return 2**63 - 1

    def pointers(self, source):
        """`snprintf(buf, sizeof(buf), ...)` where buf is a parameter: the size of a pointer, 4."""
        for function in source.functions:
            head = [t.text for t in source.tokens[function.args[0]:function.args[1]]]
            taken = {head[k + 1] for k in range(len(head) - 1) if head[k] == "*" and head[k + 2:k + 3] in ([], [","], ["="])} | {head[k - 1] for k in range(1, len(head)) if head[k] == "[" and head[k - 1] != "("}
            if not taken:
                continue
            for i, name, receiver in source.calls(function.start, function.stop):
                if name in SIZED and not receiver and len(parts := source.arguments(i + 1)) > SIZED[name]:
                    first, size = ([t.text for t in source.tokens[slice(*parts[k])]] for k in (0, SIZED[name]))
                    if len(first) == 1 and first[0] in taken and size == ["sizeof", "(", first[0], ")"] and not self.hidden(source, function, i, first[0]):
                        self.add("HIGH", "sizeof-pointer", source, source.tokens[i].line, f"`{first[0]}` is a parameter, so `sizeof({first[0]})` is the size of a pointer (4 bytes, 2 on AVR), not of the buffer. `{name}` stops after that. Pass the size of the buffer as a parameter.")

    def hidden(self, source, function, i, name):
        """A block around position i declares an array with the name of the parameter: `char line[160];`"""
        return any(source.text(k) == name and source.text(k + 1) == "[" and not any(a < k < b < i for a, b in source.close.items() if source.text(a) == "{" and a >= function.start) for k in self.declarations(source, function.start, i)[1])

    def overrun(self, source):
        """Constant sizes only: an index past the end, a loop with one round too many, a size that is larger than the array."""
        outside, depth = {}, 0
        limits = [(f.start, f.stop) for f in source.functions]
        for i, token in enumerate(source.tokens):
            if token.text in "{}" and token.kind == "op":
                depth += 1 if token.text == "{" else -1
            elif depth <= 0 and token.text in SIZES and source.tokens[i + 1].kind == "name" and source.text(i + 2) == "[" if i + 2 < len(source.tokens) else False:
                self.array(source, i, outside)
        for (start, stop), function in zip(limits, source.functions):
            arrays, declared = self.declarations(source, start, stop)
            known = {**outside, **dict.fromkeys(t.text for t in source.tokens[function.args[0]:function.args[1]]), **arrays}
            if not any(known.values()):
                continue
            for i in range(start, stop):
                name = source.text(i)
                if i in declared:
                    continue
                if name in SIZED and source.text(i + 1) == "(" and source.text(i - 1) not in (".", "->"):
                    parts = source.arguments(i + 1)
                    if len(parts) > SIZED[name]:
                        first = [t.text for t in source.tokens[slice(*parts[0])]]
                        size = self.value(source.tokens[slice(*parts[SIZED[name]])], source)
                        if len(first) == 1 and known.get(first[0]) and size and size > known[first[0]][0] * known[first[0]][1]:
                            self.add("HIGH", "buffer-overrun", source, source.tokens[i].line, f"`{name}` may write {size:,} bytes into `{first[0]}`, which has {known[first[0]][0] * known[first[0]][1]:,}. What lies behind it is overwritten. Use `sizeof({first[0]})`.")
                elif known.get(name) and source.text(i + 1) == "[" and source.text(i - 1) not in (".", "->", "&", "::", "sizeof"):
                    end = source.close.get(i + 1, i + 1)
                    index = self.value(source.tokens[i + 2:end], source, zero=True)
                    if index is not None and index >= known[name][0] and source.text(end + 1) != "[" and "sizeof" not in (source.text(i - 2), source.text(i - 1)):
                        self.add("HIGH", "buffer-overrun", source, source.tokens[i].line, f"`{name}[{index}]` lies behind the end of `{name}`, which has {known[name][0]} elements (0 to {known[name][0] - 1}).")
                elif name == "for" and source.text(i + 1) == "(":
                    self.rounds(source, i, known)

    def declarations(self, source, start, stop):
        """({name: (elements, bytes of each) or None}, positions of the declared names) of a function. None: a pointer, or a size that is not known."""
        arrays, places, at, first = {}, set(), start, start
        for i in range(start, stop):
            fresh = i > start and source.tokens[i].line != source.tokens[i - 1].line
            after_directive, first = fresh and source.text(first) == "#", i if fresh else first
            if i == start or after_directive or source.text(i - 1) in (";", "{", "}", "(", ")", ":") or source.text(i - 1) in ("static", "const", "volatile"):
                at = i
                while source.text(at) in ("static", "const", "volatile", "register", "unsigned", "signed", "struct", "constexpr", "IRAM_ATTR", "DRAM_ATTR"):
                    at += 1
                if source.tokens[at].kind != "name" or source.text(at) in ("return", "delete", "else", "case", "goto", "new", "throw") or not (source.tokens[at + 1].kind == "name" or source.text(at + 1) == "*"):
                    continue
                kind, k = source.text(at), at + 1
                while k < stop:
                    pointer = source.text(k) == "*"
                    k += pointer
                    if source.tokens[k].kind != "name":
                        break
                    name = source.text(k)
                    places.add(k)
                    if source.text(k + 1) == "[" and kind in SIZES and not pointer:
                        self.array(source, k - 1, arrays, SIZES[kind])
                    else:
                        arrays[name] = None
                    k += 1
                    while k < stop and source.text(k) not in (",", ";", ")"):
                        k = source.close.get(k, k) + 1
                    if source.text(k) != ",":
                        break
                    k += 1
        return arrays, places

    def array(self, source, i, arrays, width=0):
        end = source.close.get(i + 2, i + 2)
        count = self.value(source.tokens[i + 3:end], source)
        name = source.text(i + 1)
        if source.text(end + 1) == "[" or count is None:
            arrays[name] = None  # two dimensions, or a size that is not known
        elif name not in arrays or arrays[name]:
            arrays[name] = max(arrays.get(name) or (0, 0), (count, width or SIZES[source.text(i)]))

    def rounds(self, source, i, known):
        """for (int k = 0; k <= 10; k++) a[k] with int a[10]"""
        end = source.close.get(i + 1, i + 1)
        head = [t.text for t in source.tokens[i + 2:end]]
        if head.count(";") != 2:
            return
        first = head.index(";")
        second = head.index(";", first + 1)
        test = source.tokens[i + 2 + first + 1:i + 2 + second]
        if len(test) < 3 or test[0].kind != "name" or test[1].text not in ("<", "<=") or head[second + 1:] not in ([test[0].text, "++"], ["++", test[0].text]):
            return
        last = self.value(test[2:], source)
        if last is None:
            return
        last -= test[1].text == "<"
        counter = test[0].text
        body = (end + 2, source.close.get(end + 1, end + 1)) if source.text(end + 1) == "{" else (end + 1, source.end_of(end + 1))
        words = [t.text for t in source.tokens[slice(*body)]]
        if {"break", "return", "if"} & set(words):
            return
        for k in range(*body):
            name = source.text(k)
            if known.get(name) and source.text(k - 1) not in (".", "->", "::", "&") and [source.text(k + 1), source.text(k + 2), source.text(k + 3)] == ["[", counter, "]"] and last >= known[name][0]:
                self.add("HIGH", "buffer-overrun", source, source.tokens[i].line, f"This loop runs to {last}, but `{name}` ends at {known[name][0] - 1}. The last round touches what lies behind it. " + ("Write `<` instead of `<=`." if test[1].text == "<=" else "Take the limit from the array."))
                return

    def clock(self, source):
        """`millis() > last + interval` goes wrong when the sum passes the largest number, after 49.7 days."""
        places = []
        for i, token in enumerate(source.tokens):
            if token.text != "millis" or source.text(i + 1) != "(" or source.text(i - 1) in (".", "->"):
                continue
            after, words = source.text(i + 3), []
            if after in (">", ">=", "<", "<="):
                at = i + 4
                while at < len(source.tokens) and source.text(at) not in (")", "&&", "||", ";", ",", "?"):
                    words.append(source.text(at))
                    at = source.close.get(at, at) + 1
            elif source.text(i - 1) in (">", ">=", "<", "<="):
                at = i - 2
                while at >= 0 and source.text(at) not in ("(", "&&", "||", ";", ",", "=", "return"):
                    words.append(source.text(at))
                    at = source.open.get(at, at) - 1
            if "+" in words and "-" not in words and source.text(i - 1) != "-" and after != "-":
                places.append(token.line)
        if places:
            more = f" ({len(places)} places in this file)" if len(places) > 1 else ""
            self.add("LOW", "millis-overflow", source, places[0], f"`millis()` starts again at 0 after 49.7 days, and a sum that passes the end is small{more}. The wait then ends at once or takes 49 days. Subtract instead: `millis() - last >= interval` is right across the end.")


SIZES = {"char": 1, "byte": 1, "int8_t": 1, "uint8_t": 1, "u8": 1, "bool": 1, "int16_t": 2, "uint16_t": 2, "int32_t": 4, "uint32_t": 4, "float": 4, "int": 4, "int64_t": 8, "uint64_t": 8, "double": 8}
