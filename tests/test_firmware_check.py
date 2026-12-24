"""Tests for plugins/apei-apps/skills/firmware-check. Nothing is compiled; the map files are written here."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mobile_release import AppCase, load_app  # noqa: E402
from test_scripts import call_main, write  # noqa: E402

tool = load_app("firmware-check", "check_firmware")
ESP = "#include <freertos/FreeRTOS.h>\n"


class FirmwareCase(AppCase):
    tool = tool

    def source(self, code, name="src/main.cpp", **files):
        self.check({name: code, **files})
        return self.found


class Handlers(FirmwareCase):
    def test_blocking_calls(self):
        code = "volatile bool hit;\nvoid onPress() {{ {} hit = true; }}\nvoid setup() {{ attachInterrupt(digitalPinToInterrupt(2), onPress, FALLING); }}\nvoid loop() {{ if (hit) delay(20); }}\n"
        self.assertEqual({("HIGH", "blocking-in-isr")}, self.source(code.format("delay(50);")))
        self.assertEqual({("MEDIUM", "print-in-isr")}, self.source(code.format('Serial.println("x");')))
        self.assertEqual({("HIGH", "heap-in-isr")}, self.source(code.format("char* p = (char*)malloc(9);")))
        self.assertEqual({("HIGH", "blocking-in-isr")}, self.source(code.format("unsigned long t = millis(); while (millis() - t < 50) {}")))
        for quiet in ("", "// delay(50);\n", 'const char* s = "delay(50)";', "sensor.delay(3);"):
            with self.subTest(quiet):
                self.assertFalse(self.source(code.format(quiet)))

    def test_ways_to_register(self):
        for code in ("ISR(TIMER1_COMPA_vect) { delay(5); }", "void EXTI0_IRQHandler(void) { sleep_ms(5); }", "void HAL_UART_RxCpltCallback(UART_HandleTypeDef *h) { osDelay(5); }",
                     "void f() { attachInterrupt(2, []() IRAM_ATTR { delay(5); }, RISING); }", "static void h(void *a) { vTaskDelay(5); }\nvoid f() { gpio_isr_handler_add(PIN, h, NULL); }",
                     "void tick() { delay(5); }\nvoid setup() { Timer1.attachInterrupt(tick); }"):
            with self.subTest(code):
                self.assertEqual({("HIGH", "blocking-in-isr")}, self.source(code))
        self.assertEqual({("MEDIUM", "blocking-in-isr")}, self.source("void EXTI0_IRQHandler(void) { HAL_Delay(5); }"))
        self.assertFalse(self.source("void helper() { delay(5); }\nvoid loop() { helper(); }"))

    def test_called_function(self):
        code = "void pause_it() {{ {}delay(5); }}\nvoid tick() {{ pause_it(); }}\nvoid setup() {{ attachInterrupt(2, tick, RISING); }}\n"
        self.assertEqual({("MEDIUM", "blocking-in-isr")}, self.source(code.format("")))
        self.assertFalse(self.source(code.format("if (xPortInIsrContext()) return; ")))

    def test_freertos_calls(self):
        code = ESP + "static void IRAM_ATTR h(void *arg) {{ {} }}\nvoid f() {{ gpio_isr_handler_add(4, h, 0); }}\nvoid task(void *a) {{ xSemaphoreGive(s); }}\n"
        self.source(code.format("xSemaphoreGive(s);"))
        self.assertEqual([(f["severity"], f["line"]) for f in self.rule("not-from-isr")], [("HIGH", 2)])
        self.assertIn("xSemaphoreGiveFromISR", self.output)
        self.assertFalse(self.source(code.format("BaseType_t w = 0; xSemaphoreGiveFromISR(s, &w); portYIELD_FROM_ISR(w);")))
        self.assertEqual({("HIGH", "print-in-isr")}, self.source(code.format('ESP_LOGI(TAG, "x");')))
        self.assertFalse(self.source(code.format('ESP_EARLY_LOGI(TAG, "x");')))

    def test_iram(self):
        code = ESP + "void {} h(void *arg) {{ }}\nvoid f() {{ esp_intr_alloc(ETS_GPIO, {}, h, 0, 0); }}\n"
        self.assertEqual({("HIGH", "handler-not-in-iram")}, self.source(code.format("", "ESP_INTR_FLAG_IRAM")))
        self.assertFalse(self.source(code.format("IRAM_ATTR", "ESP_INTR_FLAG_IRAM")))
        self.assertFalse(self.source(code.format("", "ESP_INTR_FLAG_LEVEL1")))
        arduino = "#include <ESP8266WiFi.h>\n{}\nvoid tick() {{ }}\nvoid setup() {{ attachInterrupt(2, tick, RISING); }}\n"
        self.assertEqual({("HIGH", "handler-not-in-iram")}, self.source(arduino.format("")))
        self.assertFalse(self.source(arduino.format("void tick() IRAM_ATTR;")))

    def test_branches_of_the_preprocessor(self):
        code = "#ifdef A\nvoid IRAM_ATTR tick() {\n#else\nvoid tick() {\n#endif\n n++; }\nvoid setup() { attachInterrupt(2, tick, RISING); }\nvoid loop() { delay(5); }\n#if 0\nvoid USART_IRQHandler() { delay(5); }\n#endif\n"
        self.assertFalse(self.source(code))


class Shared(FirmwareCase):
    CODE = "{} hits;\nvoid tick() {{ hits++; }}\nvoid setup() {{ attachInterrupt(2, tick, RISING); }}\nvoid loop() {{ {} }}\n"

    def test_volatile(self):
        self.assertEqual({("MEDIUM", "shared-not-volatile")}, self.source(self.CODE.format("int", "show(hits);")))
        self.assertEqual({("HIGH", "shared-not-volatile")}, self.source(self.CODE.format("bool", "while (!hits) {} hits = false;")))
        for kind, use in (("volatile int", "show(hits);"), ("std::atomic<int>", "show(hits);"), ("int", "show(1);"), ("int", "noInterrupts(); int copy = hits; interrupts(); show(copy);"), ("int", "int hits = 3; show(hits);")):
            with self.subTest(kind=kind, use=use):
                self.assertFalse(self.source(self.CODE.format(kind, use)))

    def test_torn_read_on_avr(self):
        code = "#include <avr/interrupt.h>\n" + self.CODE
        self.assertEqual({("MEDIUM", "torn-read")}, self.source(code.format("volatile uint32_t", "show(hits);")))
        self.assertFalse(self.source(code.format("volatile uint8_t", "show(hits);")))
        self.assertFalse(self.source(code.format("volatile uint32_t", "ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { copy = hits; }")))
        self.assertFalse(self.source(self.CODE.format("volatile uint32_t", "show(hits);")))


class Boards(FirmwareCase):
    """The chip decides several rules, so it has to be found from every folder that somebody names."""
    HANDLER = "void tick() { n++; }\nvoid setup() { attachInterrupt(2, tick, RISING); }\n"
    TORN = "#include <Arduino.h>\nvolatile uint32_t hits;\nvoid tick() { hits++; }\nvoid setup() { attachInterrupt(2, tick, RISING); }\nvoid loop() { show(hits); }\n"

    def test_board_above_the_folder(self):
        for name, text in (("platformio.ini", "[env:d1]\nplatform = espressif8266@4.2.1\nboard = d1_mini\n"), ("sketch.yaml", "profiles:\n  a:\n    fqbn: esp8266:esp8266:nodemcuv2\n"), ("sketch.yaml", "default_fqbn: esp8266:esp8266:d1_mini\n")):
            for place in ([], ["src"], ["src/main.cpp"], ["src/deep"]):
                with self.subTest(name=name, place=place):
                    write(self.root, {name: text, "src/deep/more.cpp": self.HANDLER.replace("tick", "tock")})
                    self.assertEqual(self.check({"src/main.cpp": self.HANDLER}, *place), 1)
                    self.assertEqual({("HIGH", "handler-not-in-iram")}, self.found)
                    self.assertIn(f"ESP8266 from {name}", self.output)
            (self.root / name).unlink()

    def test_other_boards(self):
        self.assertEqual(self.check({"platformio.ini": "[env:uno]\nplatform = atmelavr\n", "src/a.cpp": self.TORN}, "src"), 0)
        self.assertEqual({("MEDIUM", "torn-read")}, self.found)
        self.check({"platformio.ini": "[env:x]\nplatform = espressif32\n; platform = atmelavr\n"}, "src")
        self.assertFalse(self.found)
        self.assertIn("ESP32 from platformio.ini", self.output)
        (self.root / "platformio.ini").unlink()
        self.check({}, "src")
        self.assertIn("No board was found", self.output)
        for name, text, chip in (("CMakeLists.txt", "include($ENV{IDF_PATH}/tools/cmake/project.cmake)", "ESP32"), ("sdkconfig.defaults", 'CONFIG_IDF_TARGET="esp32c6"\n', "ESP32"), ("prj.conf", "CONFIG_GPIO=y\n", "Zephyr board"), ("board.ioc", "Mcu.Family=STM32F4\n", "STM32")):
            with self.subTest(name):
                self.check({name: text}, "src")
                self.assertIn(f"{chip} from {name}", self.output)
                (self.root / name).unlink()

    def test_two_devices_in_one_repository(self):
        self.check({"a/platformio.ini": "[env]\nplatform = espressif8266\n", "a/src/m.cpp": self.HANDLER, "b/platformio.ini": "[env]\nplatform = espressif32\n", "b/src/m.cpp": self.HANDLER})
        self.assertEqual({f["path"] for f in self.data["findings"]}, {"a/src/m.cpp"})


class Field(FirmwareCase):
    """Battery and updates over the air."""
    WIFI = "#include <WiFi.h>\nvoid setup() {{ WiFi.begin(a, b); {} }}\nvoid loop() {{ {} }}\n// {}\n"

    def test_battery(self):
        self.assertEqual({("MEDIUM", "awake-while-waiting")}, self.source(self.WIFI.format("", "send(); delay(10 * 60 * 1000UL);", "runs on a battery")))
        self.assertEqual({("LOW", "awake-while-waiting")}, self.source(self.WIFI.format("", "send(); delay(60000);", "")))
        for quiet in ("send(); delay(500);", "send(); esp_sleep_enable_timer_wakeup(60000000ULL); esp_deep_sleep_start(); delay(60000);", "motor.delay(60000);"):
            self.assertFalse(self.source(self.WIFI.format("", quiet, "")))
        self.assertEqual({("MEDIUM", "radio-always-on")}, self.source(self.WIFI.format("WiFi.setSleep(false);", "", "battery")))
        self.assertFalse(self.source(self.WIFI.format("WiFi.setSleep(false);", "", "")))
        self.assertFalse(self.source(self.WIFI.format("WiFi.setSleep(true);", "", "battery")))
        self.assertEqual({("MEDIUM", "sleep-without-wakeup")}, self.source(self.WIFI.format("esp_deep_sleep_start();", "", "")))
        self.assertFalse(self.source(self.WIFI.format("esp_sleep_enable_ext0_wakeup(33, 1); esp_deep_sleep_start();", "", "")))

    def test_a_device_that_is_switched_off(self):
        """Nothing has to wake a device that somebody, or an empty battery, switched off."""
        code = "#include <WiFi.h>\n#include \"esp_sleep.h\"\n{}\nvoid setup() {{ {} }}\nvoid loop() {{ }}\n"
        for quiet in (("void powerOff() { esp_deep_sleep_start(); }", ""), ("void device_shutdown(void) { esp_deep_sleep_start(); }", ""), ("void enterHibernate() { esp_deep_sleep_start(); }", ""),
                      ("", "if (batteryLow()) { WiFi.disconnect(); esp_deep_sleep_start(); }"), ("", "if (mv < LOW_BATTERY_MV) esp_deep_sleep_start();"),
                      ("", "\n// Battery is critically low: stay off until it is charged\nesp_deep_sleep_start();"), ("", "esp_deep_sleep_start(); // power off the device"),
                      ("/* Turn the device off. */\nvoid stop() { esp_deep_sleep_start(); }", "")):
            with self.subTest(quiet=quiet):
                self.assertFalse(self.source(code.format(*quiet)))
        for wrong in (("void sleepNow() { esp_deep_sleep_start(); }", ""), ("", "\n// turn off the display before we sleep\nesp_deep_sleep_start();"), ("", "\n// power down wifi\nesp_deep_sleep_start();"),
                      ("void lowPowerSleep() { esp_deep_sleep_start(); }", ""), ("", "if (digitalRead(4) == LOW) esp_deep_sleep_start();"),
                      ("void powerOff() { esp_deep_sleep_start(); }\nvoid sleepNow() { esp_deep_sleep_start(); }", "")):
            with self.subTest(wrong=wrong):
                self.assertEqual({("MEDIUM", "sleep-without-wakeup")}, self.source(code.format(*wrong)))

    def test_waiting_for_wifi(self):
        for body, bad in (("delay(500);", True), ("delay(500); if (millis() - t > 9000) break;", False), ("delay(500); if (++tries > 20) ESP.restart();", False)):
            self.assertEqual({("LOW", "wifi-wait-forever")} if bad else set(), self.source(self.WIFI.format("while (WiFi.status() != WL_CONNECTED) { %s }" % body, "", "")))

    def test_time_that_does_not_fit(self):
        """The usual reason why a device wakes up at once and drains its battery."""
        code = "#include <WiFi.h>\n#define US 1000000{}\nvoid setup() {{ esp_sleep_enable_timer_wakeup({}); esp_deep_sleep_start(); }}\n"
        for unit, value, bad in (("", "60 * 60 * US", True), ("ULL", "60 * 60 * US", False), ("", "(uint64_t)60 * 60 * US", False), ("", "60ULL * 60 * US", False), ("", "600 * US", False), ("", "minutes * 60 * US", False)):
            with self.subTest(unit + value):
                self.assertEqual({("HIGH", "constant-overflow")} if bad else set(), self.source(code.format(unit, value)))
        self.assertEqual({("HIGH", "constant-overflow")}, self.source("#define DAY 30 * 24 * 60 * 60 * 1000\nint x;\n"))
        avr = {"platformio.ini": "[env:uno]\nplatform = atmelavr\n"}
        self.assertEqual({("HIGH", "constant-overflow")}, self.source("void loop() { delay(60 * 1000); }", **avr))
        self.assertFalse(self.source("void loop() { delay(60 * 1000UL); delay(60000); }", **avr))

    def test_unprotected_updates(self):
        self.assertEqual({("MEDIUM", "ota-no-password")}, self.source(self.WIFI.format("// ArduinoOTA.setPassword(x);\nArduinoOTA.begin();", "", "")))
        self.assertFalse(self.source(self.WIFI.format("ArduinoOTA.setPassword(OTA_PASS); ArduinoOTA.begin();", "", "")))
        self.assertEqual({("MEDIUM", "ota-no-password")}, self.source(self.WIFI.format("ElegantOTA.begin(&server);", "", "")))
        self.assertFalse(self.source(self.WIFI.format("ElegantOTA.begin(&server, user, pass);", "", "")))
        self.assertEqual({("HIGH", "ota-over-http")}, self.source('#define URL "http://fw.example.org/a.bin"\n' + self.WIFI.format("httpUpdate.update(client, URL);", "", "")))
        self.assertFalse(self.source('#define URL "https://fw.example.org/a.bin"\n' + self.WIFI.format("httpUpdate.update(client, URL);", "", "")))

    def test_rollback(self):
        code = "#include <esp_https_ota.h>\nvoid app_main(void) { esp_https_ota(&config); %s }\n"
        self.assertEqual({("MEDIUM", "ota-no-rollback")}, self.source(code % "", **{"sdkconfig.defaults": "CONFIG_PARTITION_TABLE_TWO_OTA=y\n"}))
        on = {"sdkconfig.defaults": "CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y\n"}
        self.assertEqual({("HIGH", "ota-never-confirmed")}, self.source(code % "", **on))
        self.assertFalse(self.source(code % "esp_ota_mark_app_valid_cancel_rollback();", **on))
        # From 6.2 on rollback is on by default and confirms itself, unless the project wants to do that.
        self.assertFalse(self.source(code % "", **{"sdkconfig.defaults": "CONFIG_BOOTLOADER_APP_ROLLBACK=y\n"}))
        self.assertEqual({("HIGH", "ota-never-confirmed")}, self.source(code % "", **{"sdkconfig.defaults": "CONFIG_BOOTLOADER_APP_ROLLBACK_CONFIRM_BY_APP=y\n"}))
        lock = "dependencies:\n  idf:\n    source:\n      type: idf\n    version: %s\ntarget: esp32\n"
        for version, bad in (("5.5.1", True), ("6.2.0", False)):
            self.assertEqual({("MEDIUM", "ota-no-rollback")} if bad else set(), self.source(code % "", **{"sdkconfig.defaults": "CONFIG_PARTITION_TABLE_TWO_OTA=y\n", "dependencies.lock": lock % version}))

    def test_room_for_a_second_image(self):
        code = "#include <Arduino.h>\nvoid setup() { ArduinoOTA.setPassword(P); ArduinoOTA.begin(); }\n"
        ini = "[env:a]\nplatform = espressif32\nboard_build.partitions = %s\n"
        table = "nvs, data, nvs, 0x9000, 0x5000\n%s\n"
        for name, rows, bad in (("huge_app.csv", "", True), ("min_spiffs.csv", "", False), ("mine.csv", "app0, app, factory, 0x10000, 1M", True), ("mine.csv", "app0, app, ota_0, 0x10000, 1M\napp1, app, ota_1, , 1M", False)):
            with self.subTest(name + rows):
                more = {"mine.csv": table % rows} if rows else {}
                self.assertEqual({("HIGH", "ota-one-slot")} if bad else set(), self.source(code, **{"platformio.ini": ini % name, **more}))

    def test_sample_signing_key(self):
        self.source("int x;", **{"sysbuild.conf": 'SB_CONFIG_BOOT_SIGNATURE_KEY_FILE="bootloader/mcuboot/root-ec-p256.pem"\n', "prj.conf": "CONFIG_GPIO=y\n"})
        self.assertEqual({("HIGH", "public-signing-key")}, self.found)
        self.source("int x;", **{"sysbuild.conf": 'SB_CONFIG_BOOT_SIGNATURE_KEY_FILE="$ENV{KEYS}/fleet.pem"\n'})
        self.assertFalse(self.found)


class Sizes(FirmwareCase):
    def test_past_the_end(self):
        code = "#define N 10\nint a[N];\nvoid f() {{ {} }}\n"
        for body in ("a[N] = 1;", "for (int i = 0; i <= N; i++) a[i] = 0;", "for (int i = 0; i < 12; i++) { a[i] = 0; }", "char s[8]; snprintf(s, 16, \"x\");", "memset(a, 0, 44);", "char s[8], t[4]; t[4] = 0;"):
            with self.subTest(body):
                self.assertEqual({("HIGH", "buffer-overrun")}, self.source(code.format(body)))
        for body in ("a[9] = 1;", "for (int i = 0; i < N; i++) a[i] = 0;", "int* end = &a[N];", "char a[20]; a[12] = 1;", "x.a[12] = 1;", "char s[8]; snprintf(s, sizeof(s), \"x\");", "for (int i = 0; i <= N; i++) { if (i < N) a[i] = 0; }", "uint8_t *a = p; a[12] = 1;",
                     "char s[8], t[16]; t[8] = 0;", "x = 0;\n  # ifdef B\n  char s[8]{}; s[1] = 0;\n  # endif", "// a[N] = 1;"):
            with self.subTest(body):
                self.assertFalse(self.source(code.format(body)))
        self.assertFalse(self.source(code.format("") + "void g(int *a) { a[20] = 1; }\n#ifdef BIG\nint b[8];\n#else\nint b[4];\n#endif\nvoid h() { b[6] = 1; }\n"))

    def test_size_of_a_pointer(self):
        self.assertEqual({("HIGH", "sizeof-pointer")}, self.source("void f(char *buf) { snprintf(buf, sizeof(buf), \"x\"); }"))
        self.assertFalse(self.source("void f(char *in) { char buf[9]; snprintf(buf, sizeof(buf), \"x\"); }"))
        self.assertFalse(self.source("void f(struct s *p) { memset(p, 0, sizeof(*p)); }"))
        inner = "void f(char *line) { if (line[0]) { char q[8], line[16]; snprintf(line, sizeof(line), \"x\"); } %s }"  # a new array hides the parameter, until its block ends
        self.assertFalse(self.source(inner % ""))
        self.assertEqual({("HIGH", "sizeof-pointer")}, self.source(inner % "snprintf(line, sizeof(line), \"x\");"))

    def test_clock_that_starts_again(self):
        self.assertEqual({("LOW", "millis-overflow")}, self.source("void loop() { if (millis() > last + 1000) f(); }"))
        self.assertFalse(self.source("void loop() { if (millis() - last > 1000 + jitter) f(); }"))

    def test_long_tables(self):
        self.assertFalse(self.source("const uint8_t font[] = {\n" + "0x00, 0x01, // a\n" * 50000 + "};\nvoid setup() {}\n"))


class Tasks(FirmwareCase):
    CODE = "#define STACK 2048\n{}void work(void *arg) {{ {} }}\nvoid app_main() {{ xTaskCreate(work, \"w\", STACK, NULL, 5, NULL); }}\n"

    def test_stack(self):
        body = "uint8_t buffer[%s]; while (1) { fill(buffer); vTaskDelay(1); }"
        self.assertEqual({("HIGH", "stack-too-small")}, self.source(self.CODE.format(ESP, body % "4096")))
        self.assertEqual({("MEDIUM", "stack-too-small")}, self.source(self.CODE.format(ESP, body % "1500")))
        for quiet in (self.CODE.format(ESP, body % "256"), self.CODE.format(ESP, "static " + body % "4096"), self.CODE.format("", body % "1500")):  # plain FreeRTOS counts words
            with self.subTest(quiet):
                self.assertFalse(self.source(quiet))

    def test_loops_and_returns(self):
        self.assertEqual({("LOW", "task-never-waits")}, self.source(self.CODE.format(ESP, "for (;;) { count++; toggle(); }")))
        self.assertEqual({("MEDIUM", "task-returns")}, self.source(self.CODE.format(ESP, "blink();")))
        self.assertFalse(self.source(self.CODE.format(ESP, "blink(); vTaskDelete(NULL);")))
        self.assertFalse(self.source(self.CODE.format(ESP, "while (true) { xQueueReceive(q, &x, portMAX_DELAY); }")))


MAP = """
Memory Configuration

Name             Origin             Length             Attributes
FLASH            0x08000000         0x00004000         xr
RAM              0x20000000         0x00001000         xrw
*default*        0x00000000         0xffffffff

Linker script and memory map


.text           0x08000000     0x{text:x}
 *(.text*)
 .text.main     0x08000000       0x56 build/main.o
                0x08000000                main
 .text.a_function_with_a_very_long_name
                0x08000056      0x{rest:x} lib/libdrv.a(uart.o)

.data           0x20000000      0x100 load address 0x08002000
 .data          0x20000000      0x100 build/main.o

.bss            0x20000100      0x{bss:x} load address 0x08002100
 .bss           0x20000100      0x{bss:x} build/main.o

.debug_info     0x00000000   0x812345
 .debug_info    0x00000000   0x812345 build/main.o
"""


def map_file(text=0x1000, bss=0x200):
    return MAP.format(text=text, rest=text - 0x56, bss=bss)


class Memory(FirmwareCase):
    def test_totals_and_budget(self):
        self.assertEqual(self.check({"app.map": map_file()}, "--map", "app.map"), 0)
        self.assertIn("4,352", self.output)  # code and the copy of .data; .bss and debug sections take no flash
        self.assertIn("768", self.output)
        self.assertEqual(self.check({}, "--map", "app.map", "--flash", "4K"), 1)
        self.assertEqual({("HIGH", "over-budget")}, self.found)
        self.assertEqual(self.check({"app.map": map_file(bss=0xE80)}, "--map", "app.map"), 0)
        self.assertEqual({("MEDIUM", "near-budget")}, self.found)

    def test_growth(self):
        write(self.root, {"old.map": map_file(), "new.map": map_file(text=0x1800)})
        self.assertEqual(self.check({}, "--map", "new.map", "--baseline", "old.map"), 0)
        self.assertRegex(self.output, r"\+2,048\s+flash\s+libdrv\.a\(uart\.o\)")
        self.assertEqual(self.check({}, "--map", "new.map", "--baseline", "old.map", "--max-growth", "1K"), 1)
        self.assertEqual(self.check({}, "--map", "old.map", "--baseline", "new.map", "--max-growth", "1K"), 0)

    def test_output_of_size(self):
        text = "   text\t   data\t    bss\t    dec\t    hex\tfilename\n   3160\t   1232\t   2416\t   6808\t   1a98\tapp.elf\n"
        with mock.patch.object(sys, "stdin", io.StringIO(text)):
            self.assertEqual(self.check({}, "--map", "-", "--flash", "4K", "--ram", "8K"), 1)
        self.assertIn("4,392", self.output)

    def test_not_a_map(self):
        self.assertEqual(self.check({"x.map": '{"version":3,"sources":[]}'}, "--map", "x.map"), 2)
        self.assertEqual(self.check({"x.map": "Memory Configuration\n\nName Origin Length\n*default* 0x0 0xffffffff\n\nLinker script and memory map\n"}, "--map", "x.map"), 2)
        with self.inside(), self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            call_main(tool, "--flash", "4K")
        self.assertEqual(stop.exception.code, 2)


class Runs(FirmwareCase):
    BAD = "ISR(INT0_vect) { delay(5); }\n"

    def test_base(self):
        write(self.root, {"a.ino": self.BAD})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(self.check({"b.ino": "int x;\n"}, "--base", "main", "."), 0)
        self.assertEqual(self.check({"b.ino": self.BAD}, "--base", "main", "."), 1)
        self.assertEqual({f["path"] for f in self.data["findings"]}, {"b.ino"})

    def test_paths(self):
        self.assertEqual(self.check({"readme.md": "x"}), 2)
        self.assertEqual(self.check({}, "missing"), 2)
        self.assertEqual(self.check({"mein Gerät/a b.ino": self.BAD}, "mein Gerät/a b.ino"), 1)
        (self.root / "bin.c").write_bytes(b"\0\1\2")
        self.assertEqual(self.check({}, "bin.c"), 2)

    def test_reason_and_vendor_code(self):
        self.assertEqual(self.check({"a.ino": "// apei-allow: the board has no other clock\n" + self.BAD, ".pio/libdeps/x/b.cpp": self.BAD}), 0)
        self.assertEqual(len(self.data["allowed"]), 1)


if __name__ == "__main__":
    unittest.main()
