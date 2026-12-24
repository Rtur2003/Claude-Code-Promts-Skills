# Embedded systems and IoT

> **Updates that cannot brick** | **Tests on the host, proof on the board** | **Measured current, stack, and time**

**Use this when:** writing firmware or a connected device: ESP32, STM32, nRF, RP2040 or RP2350, Zephyr, FreeRTOS, PlatformIO, Embassy, OTA, low power, Matter, MQTT.

Versions checked against Git tags and PyPI on 24 December 2026. The commands come from the official documentation; they were not run here, because no toolchain or board was available.

## Role

Write firmware that survives power loss, bad input, and ten years in the field, inside the flash, RAM, and energy the device has. Say what was tested on the host, what on real hardware, and what not at all. Never burn eFuses, lock debug ports, or flash a device in the field without the owner's word: these steps cannot be undone.

## Protocol: DEVICE

```text
D  DEFINE     Board revision, power source, connectivity, lifetime, and the rules of the market.
E  ENGINEER   Memory map, tasks and interrupts, update path, and what the watchdog does.
V  VERIFY     Logic on the host in CI, drivers on the board, power loss with a relay.
I  INTEGRATE  One peripheral at a time, each with its error path.
C  CONSTRAIN  Measure stack, heap, current, and the worst-case time of each interrupt.
E  EMIT       Signed image, provisioning, staged rollout, and a rollback that was tried.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| ESP32 family | ESP-IDF 6 | A prototype: Arduino core |
| Other microcontrollers with networking | Zephyr (3.7 LTS until July 2029, or the latest release) | Vendor SDK is the only one with a certified radio stack |
| Small single-purpose device | FreeRTOS or a bare loop | |
| Rust | Embassy on nRF, STM32, RP2040; `esp-hal` 1.x on ESP32 | The team has no Rust experience and a deadline |
| Bootloader | The platform's: ESP-IDF or MCUboot. Do not write one | |
| Memory | Static allocation; heap only at start-up | Protocol stacks that need it, with a measured margin |
| Update safety | Two slots, new image on trial, confirmed by the application after a self-test | Too little flash: compressed or delta update through MCUboot |
| Messaging | MQTT over TLS with a persistent session | Sleepy device on a narrow link: CoAP or LwM2M |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| ESP-IDF | 6.1.1 | Each minor release gets 30 months, the first 12 with regular fixes ([policy](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/versions.html)). 6.0 changed the C library to picolibc and turns compiler warnings into errors; in 6.1 MQTT is the component `espressif/mqtt` |
| Zephyr | 4.5.1, 4.4.3, 3.7 LTS | 4.4 ends in April 2027; the next LTS (4.6) is planned for April 2027 ([releases](https://docs.zephyrproject.org/latest/releases/index.html)) |
| FreeRTOS kernel | 11.3.3 | |
| MCUboot | 2.5.0 | |
| PlatformIO Core | 6.2.0 | Check which ESP-IDF its `espressif32` platform (9.0.0) brings before you rely on a 6.x feature |
| Arduino-ESP32 | 4.0.0 | |
| nRF Connect SDK / Pico SDK | 3.4.3 / 2.3.1 | |
| esp-hal / embassy-executor | 1.3.0 / 0.10.0 | |
| Matter SDK | 1.6.1 | |
| cppcheck / Unity (C tests) | 2.23.1 / 2.7.0 | |

## Phases

### Phase 1: define

- [ ] Board revision, chip revision, flash size, and errata sheet at hand. On ESP32-P4, ESP-IDF 6.1 builds for revision 3 by default.
- [ ] Power budget as a table: state, current, seconds per day. The sum decides the battery life, not the best sleep mode.
- [ ] Partition table with room for two application slots from the first release. It cannot be changed safely over the air.

### Phase 2: engineer

- [ ] Interrupts copy data and wake a task. No logging, allocation, or waiting inside.
- [ ] Shared data is protected by a queue, a mutex, or an atomic. `volatile` protects nothing between tasks or cores.
- [ ] The watchdog is fed by the task that proves progress, not by a timer.
- [ ] Every wait has a timeout, and every timeout has a planned reaction.

### Phase 3: test without hardware

```bash
# ESP-IDF: chip emulation for logic, networking, eFuse, and flash encryption experiments
python "$IDF_PATH/tools/idf_tools.py" install qemu-xtensa qemu-riscv32
idf.py set-target esp32c3 && idf.py build && idf.py qemu monitor

# Zephyr: build and run tests as a Linux program
west twister -T tests -p native_sim --inline-logs

# PlatformIO: tests of plain C or C++ on the host, with a report for CI
pio test -e native --junit-output-path report.xml
pio run && pio check --fail-on-defect high

# Size, on every pull request
idf.py size
```

`[env:native]` with `platform = native` must exist in `platformio.ini`. An emulator proves logic. It proves nothing about timing, analog behaviour, radio, or current.

### Phase 4: test on the board

- [ ] Stack high-water mark per task under the worst load, with a written margin.
- [ ] Current with a meter that catches microamps and peaks. Debug probes and pull-ups falsify it.
- [ ] Cut the power at random moments during an update, a hundred times, by script.
- [ ] Update from every version in the field, not only from the last one.

### Phase 5: updates and keys

The two established designs differ in one default that matters. MCUboot in swap mode reverts an image that was not confirmed. ESP-IDF does this only with `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`, which is [off by default](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/system/ota.html#app-rollback).

```c
/* ESP-IDF, first boot after an update; not run here */
const esp_partition_t *running = esp_ota_get_running_partition();
esp_ota_img_states_t state;
if (esp_ota_get_state_partition(running, &state) == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY) {
    if (self_test_passes()) {                       /* network, sensors, storage: quick */
        esp_ota_mark_app_valid_cancel_rollback();
    } else {
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}
```

- [ ] The self-test includes reaching the update server. Otherwise a build without working network confirms itself and can never be replaced.
- [ ] The signature covers version and size, not only the code. MCUboot does this; a home-made header often does not, and allows a downgrade.
- [ ] Anti-rollback counters live in one-way hardware. ESP-IDF anti-rollback does not support a factory partition.
- [ ] Production keys are not in the repository. MCUboot's sample keys are [public](https://docs.mcuboot.com/readme-zephyr.html): replace `CONFIG_MCUBOOT_SIGNATURE_KEY_FILE`.
- [ ] Each device has its own identity. One shared key means one opened device opens all.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Application placed right behind a small header | A Cortex-M vector table must start at a multiple of its size rounded up to a power of two, at least 128 bytes. The code starts, the first interrupt jumps into nowhere | Pad the header. Zephyr reserves 0x200 and more with many interrupts (`CONFIG_ROM_START_OFFSET`) |
| Changing `sdkconfig.defaults` after the option was set in `sdkconfig` | The value in `sdkconfig` wins | Keep only the defaults in Git and let CI build without an `sdkconfig` |
| Misspelled option, or one renamed without a compatibility entry, in `sdkconfig.defaults` | [Silently ignored](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/kconfig/component-configuration-guide.html) | `grep` the resulting `sdkconfig` for each option you care about |
| MCUboot swap mode, software downgrade check | `MCUBOOT_DOWNGRADE_PREVENTION` works only with overwrite-only updates | Use the security counter |
| `SLEEPDEEP` left set after waking | The next light sleep becomes a deep one | Clear the bit |
| Time taken from uptime | Wraps after 49.7 days in 32-bit milliseconds | Compare differences: `now - then >= interval` |
| Writing a counter to the same flash page | The page wears out in months | Wear levelling (NVS, LittleFS, ZMS) |
| `printf` of a 64-bit or `float` value with a small C library | Prints nothing useful, no warning | Enable the option or print integers |
| MQTT with a clean session and QoS 1 | Commands sent while the device slept are lost | Persistent session, with an expiry the broker allows |
| Assert disabled in the release build | A check with a side effect disappears | No side effects inside `assert` |

## Dates that bind

- EU Cyber Resilience Act: since 11 September 2026 manufacturers must report exploited vulnerabilities and severe incidents, with an early warning within 24 hours ([reporting](https://digital-strategy.ec.europa.eu/en/policies/cra-reporting)). This also covers [products already on the market](https://www.enisa.europa.eu/node/19439). The remaining duties apply from 11 December 2027 ([summary](https://digital-strategy.ec.europa.eu/en/policies/cra-summary)). It means: a way to update, a stated support period, and a list of components (`idf-sbom`, `west spdx`).
- Functional safety (IEC 61508, ISO 26262, IEC 62304) decides language subset, tools, and evidence. Ask before the first line of code. A checker for MISRA rules needs a license for the rule texts.

## Check skills

| When | Skill |
|---|---|
| Partition table, `sdkconfig`, `prj.conf`, or `platformio.ini` changed | `apei-apps:firmware-check` |
| Keys near the repository | `apei:deterministic-checks` |
| A test that fails now and then | `apei-quality:flaky-check` |
| Before saying "done" | `apei:prove-done` |

## Remember

> A device in the field gets no second visit. Two slots, a confirmed boot, a signed image, and a power cut in the middle of the update on your own desk first.
