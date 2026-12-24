---
name: firmware-check
description: Checks C and C++ firmware for interrupt handler mistakes, small task stacks, buffer overruns, battery drain (radio always on, no deep sleep), unsafe OTA updates (no signature, no rollback), and the flash and RAM budget from a linker map. Use with Arduino, ESP32, STM32, Pico, or FreeRTOS code, or when a board hangs or resets.
argument-hint: "[src folder | --map build/app.map --baseline old.map]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" *)
---

# Firmware check

A mistake in an interrupt handler compiles, runs on the desk, and hangs the device after three days. The rules are simple, but the handler, its registration, and the variable are in different places. This script connects them. It also looks at what drains a battery or bricks a device during an update, and it reads the linker map, which tells where flash and RAM went.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" src/                    # sources
python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" --base main src/        # only lines this branch added; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" --map build/app.map     # use of each memory region, exit 1 when one is over
python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" --map new.map --baseline old.map --max-growth 2K
arm-none-eabi-size app.elf | python3 "${CLAUDE_SKILL_DIR}/scripts/check_firmware.py" --map - --flash 256K --ram 64K
```

Make a map with `-Wl,-Map=app.map`. PlatformIO: `build_flags = -Wl,-Map,firmware.map`. ESP-IDF writes `build/<name>.map` by itself. On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

Exit code 0 = no HIGH finding and inside the budget, 1 = HIGH finding or over the budget (`--strict`: MEDIUM too), 2 = something was not checked, or there was nothing to check. A comment `// apei-allow: reason` accepts a finding.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `blocking-in-isr` | HIGH | `delay`, `vTaskDelay`, or a wait for `millis()` in a handler. MEDIUM for `HAL_Delay` and `Wire` |
| `not-from-isr` | HIGH | A FreeRTOS call that needs its `FromISR` version |
| `heap-in-isr`, `print-in-isr` | HIGH | Memory or output that takes a lock. LOW for the heap on ESP-IDF, which allows it |
| `handler-not-in-iram` | HIGH | Registered with `ESP_INTR_FLAG_IRAM`, or on an ESP8266, but the code is in flash |
| `shared-not-volatile` | HIGH, MEDIUM | HIGH when a loop waits for the variable |
| `torn-read` | MEDIUM | An 8-bit AVR reads a wide variable while the handler can change it |
| `stack-too-small` | HIGH, MEDIUM | The arrays of a task fill its stack, or more than half of it |
| `task-returns`, `task-never-waits` | MEDIUM, LOW | A task that ends, or that starves the others |
| `constant-overflow` | HIGH | `60 * 60 * 1000000` does not fit an `int`, so the sleep is far too short |
| `buffer-overrun`, `sizeof-pointer` | HIGH | A constant index, loop, or size past the end of an array |
| `ota-over-http`, `public-signing-key` | HIGH | Anybody can install firmware. MEDIUM for an address in the local network |
| `ota-one-slot`, `ota-never-confirmed` | HIGH | No room for a second image, or every update is undone at the next restart |
| `ota-no-rollback`, `ota-no-password` | MEDIUM | A broken update stays, or the local network may upload one |
| `radio-always-on`, `sleep-without-wakeup` | MEDIUM | Modem sleep is off on a battery device, or nothing ends the deep sleep. Quiet where a name or comment says that the device is switched off |
| `awake-while-waiting`, `wifi-wait-forever` | MEDIUM, LOW | A long `delay` with the radio on, a loop that ends only when WiFi connects. LOW when nothing says that it runs on a battery |
| `millis-overflow` | LOW | A comparison that fails after 49 days |
| `over-budget`, `growth`, `near-budget` | HIGH, MEDIUM | From the map |

A finding in a function that a handler calls is MEDIUM at most, because a condition may stand in between.

The last line of the output names the chip and the file it came from: `platformio.ini`, `sdkconfig`, `sketch.yaml`, `arduino.json`, an `.ioc`, `prj.conf`, or `CMakeLists.txt`, here or in a folder above. **Read that line.** When it says that no board was found, the rules that depend on the chip did not run.

## Act on the findings

1. Take the work out of the handler: set a flag, or give a semaphore or a notification, and do the rest in the loop or a task.
2. `volatile` makes the compiler read again. It does not make a read-modify-write safe. For a counter that both sides change, use a critical section or an atomic.
3. Raise a stack only after measuring it on the device with `uxTaskGetStackHighWaterMark`, in the worst case.
4. For a budget, start with the object file that grew. A float in one `printf`, exceptions, or a second copy of a table are the usual reasons.

## Battery and updates over the air

- Espressif measures for an ESP32 that stays connected [about 30 mA with modem sleep, 2 to 3 mA with automatic light sleep, and 5 µA in deep sleep](https://github.com/espressif/esp-idf/blob/master/docs/en/api-guides/sleep-current/esp32_summary.inc). A shorter loop changes little, another sleep mode changes everything. Deep sleep loses the connection and the RAM, except `RTC_DATA_ATTR`.
- The board counts too: a power LED, a USB chip, or a regulator can draw more than the sleeping chip. Only a measurement of the whole device shows that.
- A safe update needs four things: https with a checked certificate or a signed image, two app slots, a rollback, and a version check against old images. ESP-IDF writes into the slot that is not running, so [a power loss during the download leaves the old version in place](https://github.com/espressif/esp-idf/blob/master/docs/en/api-reference/system/ota.rst).
- **Rollback is off by default up to ESP-IDF 6.1** and [on by default in the 6.2 branch](https://github.com/espressif/esp-idf/blob/release/v6.2/components/bootloader/Kconfig.app_rollback), of which a beta was out on 24 December 2026. There the image counts as good as soon as `app_main` starts. To decide yourself, set `CONFIG_BOOTLOADER_APP_ROLLBACK_CONFIRM_BY_APP`, and confirm after the device has reached your server.

## Versions and changes (read on 24 December 2026)

- **ESP-IDF 6.1.1** and 5.5.7 are the newest tags. A release line gets [12 months of service and 18 of maintenance](https://github.com/espressif/esp-idf/blob/master/SUPPORT_POLICY.md).
- **ESP-IDF 6.0** [moved to GCC 15.1](https://github.com/espressif/esp-idf/blob/v6.0/docs/en/migration-guides/release-6.x/6.0/toolchain.rst), [Mbed TLS 4, where most `mbedtls_*` crypto functions are gone](https://github.com/espressif/esp-idf/blob/v6.0/docs/en/migration-guides/release-6.x/6.0/security.rst) (use PSA), and [picolibc instead of newlib](https://github.com/espressif/esp-idf/blob/master/docs/en/migration-guides/release-6.x/6.0/system.rst). [Driver headers no longer include FreeRTOS](https://github.com/espressif/esp-idf/blob/v6.0/docs/en/migration-guides/release-6.x/6.0/peripherals.rst), and [the linker stops at orphan sections](https://github.com/espressif/esp-idf/blob/v6.0/docs/en/migration-guides/release-6.x/6.0/build-system.rst).
- **Arduino-ESP32 4.0.0** is based on ESP-IDF 6.1. [BLE and BluetoothSerial were rewritten](https://github.com/espressif/arduino-esp32/blob/master/docs/en/migration_guides/3.x_to_4.0.rst): `BLEDevice::init()` is `BLE.begin()`, and objects are values, not pointers. Most BLE examples on the web are for 2.x or 3.x.
- **FreeRTOS kernel 11.3.3**, **Zephyr 4.5.1** are the newest tags.

## Traps

- **Stack sizes have two units.** [ESP-IDF counts bytes, plain FreeRTOS counts words](https://github.com/espressif/esp-idf/blob/master/docs/en/api-reference/system/freertos_idf.rst). `xTaskCreate(..., 4096, ...)` copied from an ESP32 to an STM32 takes four times the RAM.
- **On Cortex-M a lower number is a higher priority.** A handler above `configMAX_SYSCALL_INTERRUPT_PRIORITY` [must not call FreeRTOS at all](https://github.com/FreeRTOS/FreeRTOS-Kernel/blob/main/examples/template_configuration/FreeRTOSConfig.h), not even `FromISR` functions. STM32 projects start with priority 0, which is above it. The script cannot see this.
- `IRAM_ATTR` moves the function, [not its strings, constants, or what it calls](https://github.com/espressif/esp-idf/blob/master/docs/en/api-guides/memory-types.rst). Those need `DRAM_ATTR`.
- In an Arduino handler [`millis()` stands still and `delay()` never ends](https://github.com/arduino/reference-en/blob/master/Language/Functions/External%20Interrupts/attachInterrupt.adoc). `delayMicroseconds()` works.
- ESP-IDF [allows `malloc` in a handler but advises against it](https://github.com/espressif/esp-idf/blob/master/docs/en/api-reference/system/mem_alloc.rst), and may drop it.
- `.bss` shows a load address in the map but takes no flash. `.data` takes both. The script counts it that way.
- RAM in the map is static data only. The heap and the main stack live in what is left.

## Measured

24 December 2026, first run of the present rules on 18 public projects found by a topic search on GitHub (4,043 files): one HIGH, false, because a new array had the name of a parameter (`sizeof-pointer`). It is fixed, and none is left. So this run shows that the check is quiet, not that it finds everything.

Older rules, same day: in the 17 projects used for tuning (18,194 files) 3 HIGH remain, all true, and all in examples: an overflow in a two hour timer of Espressif's fan example, `xQueueSend` in an interrupt handler, and MCUboot's sample key in its own sample.

Three runs on projects it had not seen: 11 (4,205 files) gave 6 HIGH, all false, and the causes were fixed; 9 (9,036 files) gave one, true, a loop to 15 over an array of 8 in an Inkplate example; 7 small ones (125 files) gave none. `wifi-wait-forever` is the most frequent finding and LOW on purpose. Map reading was checked on a self-made build against `size`, and on three public maps (ARM, RISC-V, XC16).

## Limits

- It knows names, not types. A handler that is registered through your own wrapper, or a method of a class, is not found; the report says when it recognized none.
- When both branches of an `#if` open a bracket, only the first branch is read.
- Clang and IAR map files are not read; use `size` output. Timing, DMA buffers, register settings, and wear of the flash are not checked.
- The battery and update rules know ESP32 and ESP8266, for signing also MCUboot. On other chips silence says nothing about them.
- For other undefined behavior and MISRA rules use cppcheck or clang-tidy, for the real stack depth `-fstack-usage` and the device.

## Remember

> A handler notes that something happened. Everything else belongs in a task.
