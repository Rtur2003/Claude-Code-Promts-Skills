"""Finds interrupt handlers and FreeRTOS tasks in C and C++ sources and checks what they do. Works on tokens, not types."""

import bisect
import re
from collections import defaultdict

import apei_code
from device_rules import DeviceRules

# registration call: position of the handler among the arguments
REGISTER = {
    "attachInterrupt": 1, "attachInterruptArg": 1, "attachPinChangeInterrupt": 1, "attachPCINT": 1, "timerAttachInterrupt": 1, "timerAttachInterruptArg": 1,
    "esp_intr_alloc": 2, "esp_intr_alloc_intrstatus": 4, "gpio_isr_handler_add": 1, "gpio_isr_register": 0, "IRQ_CONNECT": 2, "irq_connect_dynamic": 2,
    "gpio_init_callback": 1, "irq_set_exclusive_handler": 1, "irq_add_shared_handler": 1, "gpio_set_irq_enabled_with_callback": 3, "NVIC_SetVector": 1,
}
TASK_CREATE = {"xTaskCreate": 2, "xTaskCreatePinnedToCore": 2, "xTaskCreateStatic": 2, "xTaskCreateStaticPinnedToCore": 2, "xTaskCreateAffinitySet": 2}
HAL = re.compile(r"^\w+_IRQHandler$|^HAL_\w+Callback$")
SLEEP = {"delay", "vTaskDelay", "vTaskDelayUntil", "xTaskDelayUntil", "HAL_Delay", "k_sleep", "k_msleep", "k_usleep", "sleep_ms", "sleep_us", "usleep", "osDelay"}
HEAP = {"malloc", "calloc", "realloc", "free", "pvPortMalloc", "vPortFree", "heap_caps_malloc", "heap_caps_free", "strdup", "asprintf"}
PRINT = {"printf", "puts", "fprintf", "vprintf"}
FROM_ISR = {
    "xQueueSend": "xQueueSendFromISR", "xQueueSendToBack": "xQueueSendToBackFromISR", "xQueueSendToFront": "xQueueSendToFrontFromISR", "xQueueOverwrite": "xQueueOverwriteFromISR",
    "xQueueReceive": "xQueueReceiveFromISR", "xSemaphoreGive": "xSemaphoreGiveFromISR", "xSemaphoreTake": "xSemaphoreTakeFromISR", "xTaskNotify": "xTaskNotifyFromISR",
    "xTaskNotifyGive": "vTaskNotifyGiveFromISR", "xEventGroupSetBits": "xEventGroupSetBitsFromISR", "xEventGroupClearBits": "xEventGroupClearBitsFromISR", "vTaskResume": "xTaskResumeFromISR",
    "xTimerStart": "xTimerStartFromISR", "xTimerStop": "xTimerStopFromISR", "xTimerReset": "xTimerResetFromISR", "xTimerChangePeriod": "xTimerChangePeriodFromISR",
    "xStreamBufferSend": "xStreamBufferSendFromISR", "xStreamBufferReceive": "xStreamBufferReceiveFromISR", "xMessageBufferSend": "xMessageBufferSendFromISR",
    "xTaskGetTickCount": None, "ulTaskNotifyTake": "", "xTaskNotifyWait": "", "xEventGroupWaitBits": "", "xSemaphoreTakeRecursive": "", "xSemaphoreGiveRecursive": "", "k_mutex_lock": "",
}
FROM_ISR = {k: v for k, v in FROM_ISR.items() if v is not None}
IN_ISR_CHECK = {"xPortInIsrContext", "k_is_in_isr", "__get_IPSR", "xPortIsInsideInterrupt", "in_interrupt", "xPortInterruptedFromISRContext", "IS_IRQ", "inInterrupt"}
SCALAR = {"bool": 1, "boolean": 1, "char": 1, "byte": 1, "int8_t": 1, "uint8_t": 1, "u8": 1, "int16_t": 2, "uint16_t": 2, "word": 2, "short": 2, "u16": 2, "int": 4, "unsigned": 4, "signed": 4,
          "long": 4, "int32_t": 4, "uint32_t": 4, "u32": 4, "float": 4, "size_t": 4, "TickType_t": 4, "double": 8, "int64_t": 8, "uint64_t": 8}
QUALIFIERS = {"static", "volatile", "const", "extern", "register", "IRAM_ATTR", "DRAM_ATTR", "ICACHE_RAM_ATTR", "constexpr", "inline", "thread_local", "std", "::", "RTC_DATA_ATTR", "__IO", "_Atomic"}
IRAM = {"IRAM_ATTR", "ICACHE_RAM_ATTR", "ARDUINO_ISR_ATTR", "IRAM_ISR_ATTR", "TIMER_ISR_IRAM_ATTR"}
GUARDS = re.compile(r"^(noInterrupts|cli|ATOMIC_BLOCK|\w*ENTER_CRITICAL\w*|__disable_irq|irq_lock|portDISABLE_INTERRUPTS|save_and_disable_interrupts|\w*spin_?lock\w*|critical_section_enter\w*|HAL_NVIC_DisableIRQ|detachInterrupt|\w*InterruptLock\w*)$")
BLOCKING = re.compile(r"(?i)delay|wait|take|receive|recv|read|sleep|yield|suspend|delete|poll|select|accept|get|process|handle|loop|run|wdt|watchdog|block|lock|write|send|flush|idle|update|pop|fetch|feed|sync|join|exit|abort|restart|reset")


class Function:
    __slots__ = ("name", "file", "start", "stop", "line", "prefix", "args")

    def __init__(self, name, file, start, stop, line, prefix, args):
        self.name, self.file, self.start, self.stop, self.line, self.prefix, self.args = name, file, start, stop, line, prefix, args


DATA_LINE = re.compile(r"(?m)^[ \t]*(?:0[xXbB][\da-fA-F]+|\d+)[ \t]*,[ \t\r\d,xXbBa-fA-F]*(?://[^\n]*)?$")  # a row of a font or an image; there are files with nothing else
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b(.*)")
_NOT_CODE = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|//.*|/\*.*?\*/")


def one_branch(text):
    """Blanks `#else` branches that open or close brackets on their own, and `#if 0` blocks.

    Both branches of `#ifdef A / void f() { / #else / void g() { / #endif` in one token stream would leave an open bracket."""
    lines, drop, stack = text.split("\n"), set(), []
    for number, line in enumerate(lines):
        match = _DIRECTIVE.match(line)
        if match:
            word, rest = match.groups()
            if word in ("if", "ifdef", "ifndef"):
                stack.append([[number + 1, 0, word == "if" and rest.split("//")[0].split("/*")[0].strip() in ("0", "false")]])
            elif stack and word in ("elif", "else"):
                stack[-1][-1].append(number)
                stack[-1].append([number + 1, 0, False])
            elif stack:
                branches = stack.pop()
                branches[-1].append(number)
                keep = next((b for b in branches if not b[2]), None)
                uneven = any(b[1] for b in branches if not b[2])
                for branch in branches:
                    if branch[2] or uneven and branch is not keep:
                        drop.update(range(branch[0], branch[3]))
                if stack and uneven and keep:
                    stack[-1][-1][1] += keep[1]
        elif stack and ("{" in line or "}" in line):
            plain = _NOT_CODE.sub("", line)
            stack[-1][-1][1] += plain.count("{") - plain.count("}")
    return "\n".join("" if n in drop else line for n, line in enumerate(lines)) if drop else text


class Source:
    def __init__(self, name, text):
        self.name, self.lines, self.chips = name, text.splitlines(), set()
        self.tokens = apei_code.tokenize(one_branch(DATA_LINE.sub("", text)), "cpp")
        self.close = {}
        stack = []
        for i, t in enumerate(self.tokens):
            if t.kind == "op":
                if t.text in ("(", "{", "["):
                    stack.append(i)
                elif t.text in (")", "}", "]"):
                    while stack and {"(": ")", "{": "}", "[": "]"}[self.tokens[stack[-1]].text] != t.text:
                        self.close[stack.pop()] = i  # unbalanced after dropped #if branches: close what is open
                    if stack:
                        self.close[stack.pop()] = i
        for i in stack:
            self.close[i] = len(self.tokens) - 1
        self.open = {v: k for k, v in self.close.items()}
        self.functions, self.globals, self._starts = [], {}, None
        self.only_esp32 = bool(re.search(r"(?m)^[ \t]*#\s*(ifdef|if defined\s*\(?)\s*ESP32", text)) and "ESP8266" not in text
        self.outline(0, len(self.tokens))

    def text(self, i):
        return self.tokens[i].text if 0 <= i < len(self.tokens) else ""

    def function_at(self, i):
        if self._starts is None:
            self.functions.sort(key=lambda f: f.start)
            self._starts = [f.start for f in self.functions]
        found = bisect.bisect_right(self._starts, i) - 1
        return self.functions[found] if found >= 0 and i < self.functions[found].stop else None

    def outline(self, start, stop):
        """Functions and scalar globals between two positions; goes into namespaces, classes, and extern "C"."""
        at = begin = start
        while at < stop:
            word = self.text(at)
            if word in (";", ":") and (word == ";" or self.text(at - 1) in ("public", "private", "protected")):
                if word == ";":
                    self.declare(begin, at)
                at += 1
                begin = at
            elif word == "{":
                end = self.close.get(at, stop)
                function = self.function_before(begin, at)
                if function:
                    name, line, paren = function
                    self.functions.append(Function(name, self, at + 1, end, line, {t.text for t in self.tokens[begin:at]}, (paren + 1, self.close.get(paren, paren))))
                    at = begin = end + 1
                elif any(t.text in ("namespace", "class", "struct", "extern") for t in self.tokens[begin:at]) and "=" not in {t.text for t in self.tokens[begin:at]}:
                    self.outline(at + 1, end)
                    at = begin = end + 1
                else:
                    at = end + 1
            elif word in ("(", "["):
                at = self.close.get(at, at) + 1
            else:
                at += 1

    def function_before(self, begin, brace):
        at = begin
        while at < brace:
            if self.text(at) == "=":
                return None
            if self.text(at) == "(":
                name = self.tokens[at - 1] if at > begin else None
                if name is not None and name.kind == "name" and name.text not in ("__attribute__", "if", "for", "while", "switch", "alignas", "section", "declspec", "__declspec"):
                    return name.text, name.line, at
                at = self.close.get(at, at)
            at += 1
        return None

    def declare(self, begin, end):
        """`static volatile uint8_t count = 0, other;` at file level."""
        tokens = self.tokens[begin:end]
        names = [t.text for t in tokens]
        if not tokens or "(" in names and "=" not in names[:names.index("(")] or names[0] in ("typedef", "using", "extern", "return", "#", "friend", "template"):
            return
        stop = next((i for i, n in enumerate(names) if n in ("=", "[", ",", "{")), len(names))
        head = names[:stop]
        if len(head) < 2 or tokens[stop - 1].kind != "name" or any(n in ("const", "constexpr", "struct", "enum") for n in head) and "*" not in head:
            return
        kinds = [n for n in head[:-1] if n not in QUALIFIERS and n != "*"]
        atomic = any("atomic" in n.lower() for n in head)
        if names[stop:stop + 1] == ["["]:  # a buffer; the flag next to it is what matters
            return
        if not atomic and (not kinds or any(k not in SCALAR for k in kinds)) or "*" in head:
            return
        width = 1 if atomic else 4 if "*" in head else max(SCALAR[k] for k in kinds)
        if kinds == ["int"] or kinds in (["unsigned"], ["unsigned", "int"]):
            width = 2  # on the 8-bit boards this matters for
        variable = {"volatile": bool({"volatile", "__IO"} & set(head)) or atomic, "line": tokens[stop - 1].line, "width": width}
        self.globals[head[-1]] = variable
        depth = 0
        for i in range(stop, len(names)):
            depth += (names[i] in ("(", "{", "[")) - (names[i] in (")", "}", "]"))
            if names[i] == "," and depth == 0 and i + 1 < len(names) and tokens[i + 1].kind == "name":
                self.globals[names[i + 1]] = {**variable, "line": tokens[i + 1].line}

    def words(self, start, stop):
        return [t.text for t in self.tokens[start:stop]]

    def end_of(self, at):
        """The position of the semicolon that ends the statement at `at`."""
        while at < len(self.tokens) and self.text(at) != ";":
            at = self.close.get(at, at) + 1
        return at

    def arguments(self, paren):
        end, start, at, parts = self.close.get(paren, paren), paren + 1, paren + 1, []
        while at < end:
            if self.text(at) in ("(", "{", "["):
                at = self.close.get(at, at)
            elif self.text(at) == ",":
                parts.append((start, at))
                start = at + 1
            at += 1
        return [*parts, (start, end)] if end > start else parts

    def calls(self, start, stop):
        """(position, name, receiver) of every call between two positions."""
        for i in range(start, stop):
            if self.tokens[i].kind == "name" and self.text(i + 1) == "(":
                yield i, self.text(i), self.text(i - 2) if self.text(i - 1) in (".", "->", "::") else ""


class Project(DeviceRules):
    def __init__(self, report, boards):
        self.report, self.boards, self.sources, self.defines = report, boards, [], {}
        self._guarded = {}

    def add_file(self, name, text):
        self.report.checked += 1
        source, unit = Source(name, text), self.boards.unit(name)
        unit.includes += "\n".join(re.findall(r"(?m)^[ \t]*#[ \t]*include[^\n]*", text)) + "\n"
        unit.sources.append(source)
        source.unit, source.raw = unit, text
        source.defines = {}
        for match in re.finditer(r"(?m)^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+([^\n]+)$", text):
            body = re.split(r"//(?![^\"]*\"[^\"]*$)|/\*", match.group(2))[0].strip()
            for table in (source.defines, self.defines):  # two values in two branches of an #if: not known
                table[match.group(1)] = body if table.get(match.group(1), body) == body else None
        self.sources.append(source)

    def check(self):
        self.boards.guess()
        for source in self.sources:
            source.chips = source.unit.chips
        named = defaultdict(list)
        for source in self.sources:
            for function in source.functions:
                named[function.name].append(function)
        self.named, self._iram, self.in_iram = named, set(), set()
        for source in self.sources:  # the attribute may stand at the prototype: void isr(void) IRAM_ATTR;
            for i, token in enumerate(source.tokens):
                if token.kind == "name" and token.text in IRAM:
                    if source.text(i - 1) == ")":
                        self.in_iram.add(source.text(source.open.get(i - 1, 0) - 1))
                    else:
                        self.in_iram.update(source.text(k) for k in range(i + 1, i + 5) if source.text(k + 1) == "(")
        handlers = self.handlers()
        for function, reason in handlers.values():
            self.inside_handler(function, function, reason, 0, set())
        self.shared(handlers)
        self.tasks()
        self.device()
        if chips := self.boards.describe():
            self.report.note(chips)
        if not handlers and self.sources:
            self.report.note("No interrupt handler was recognized. Handlers that are registered through your own wrapper are not seen.")

    def find(self, name, source):
        """The function that a name means: in the same file first, else the only one in the project."""
        found = [f for f in self.named.get(name, ()) if f.file is source]
        return found[0] if len(found) == 1 else self.named[name][0] if len(self.named.get(name, ())) == 1 else None

    def handlers(self):
        """{(file, position): (function, how it is known)}"""
        result = {}

        def note(function, reason):
            if function:
                result.setdefault((function.file.name, function.start), (function, reason))
        for source in self.sources:
            for function in source.functions:
                if function.name in ("ISR", "SIGNAL"):
                    note(function, f"ISR({' '.join(t.text for t in source.tokens[function.args[0]:function.args[1]])})")
                elif HAL.match(function.name) or "interrupt" in function.prefix and "__attribute__" in function.prefix or function.prefix & {"__interrupt", "__irq"}:
                    note(function, function.name)
            for i, name, _ in source.calls(0, len(source.tokens)):
                if name not in REGISTER:
                    continue
                arguments = source.arguments(i + 1)
                if len(arguments) <= REGISTER[name]:
                    if name == "attachInterrupt" and len(arguments) == 1 and source.text(i - 1) == ".":
                        start, stop = arguments[0]  # Timer1.attachInterrupt(handler)
                    else:
                        continue
                else:
                    start, stop = arguments[REGISTER[name]]
                if source.text(start) == "[" and "{" in (words := [t.text for t in source.tokens[start:stop]]):
                    brace = start + words.index("{")
                    note(Function("the lambda", source, brace + 1, source.close.get(brace, brace), source.tokens[start].line, set(words[:words.index("{")]), (start, start)), name)
                    continue
                target = [t.text for t in source.tokens[start:stop] if t.kind == "name"]
                function = self.find(target[-1], source) if target and "(" not in [t.text for t in source.tokens[start:stop]][-1:] else None
                note(function, name)
                if function:
                    self.iram(source, i, name, arguments, function)
        return result

    def iram(self, source, i, name, arguments, function):
        flagged = any(t.text == "ESP_INTR_FLAG_IRAM" for start, stop in arguments for t in source.tokens[start:stop])
        if name == "gpio_isr_handler_add":
            installs = ["ESP_INTR_FLAG_IRAM" in [t.text for t in source.tokens[p:source.close.get(p + 1, p)]] for p, n, _ in source.calls(0, len(source.tokens)) if n == "gpio_install_isr_service"]
            flagged = bool(installs) and all(installs)
        if function.prefix & IRAM or function.name in self.in_iram or (function.file.name, function.start) in self._iram:
            return
        self._iram.add((function.file.name, function.start))
        if flagged:
            self.add("HIGH", "handler-not-in-iram", function.file, function.line, f"`{function.name}` is registered with ESP_INTR_FLAG_IRAM but has no IRAM_ATTR. When it fires during a flash write, the chip stops with a cache error. "
                     "Add IRAM_ATTR, also to what it calls, and DRAM_ATTR to its constants, or drop the flag.")
        elif "esp8266" in function.file.chips and name.startswith("attachInterrupt") and not function.file.only_esp32:
            self.add("HIGH" if len(function.file.chips) == 1 else "MEDIUM", "handler-not-in-iram", function.file, function.line, f"`{function.name}` has no IRAM_ATTR. The ESP8266 core stops with \"ISR not in IRAM!\" when it is attached.")

    def add(self, severity, rule, source, line, message):
        self.report.add(severity, rule, source.name, line, message, allow_in=source.lines)

    def inside_handler(self, function, root, reason, depth, seen):
        source = function.file
        if (source.name, function.start) in seen or any(t.text in IN_ISR_CHECK for t in source.tokens[function.start:function.stop]):
            return
        seen.add((source.name, function.start))
        where = f"the interrupt handler `{root.name}`" if root.name not in ("ISR", "SIGNAL") else f"`{reason}`"
        via = f"`{function.name}` can be reached from {where}. " if depth else f"In {where}: "
        certain = "MEDIUM" if depth else "HIGH"  # between the handler and a helper there may be a condition
        for i, name, receiver in list(source.calls(function.start, function.stop)):
            line = source.tokens[i].line
            if source.text(i + 2) == ")" and source.text(i - 1) in ("*", "&") or source.tokens[i - 1].kind == "name" and source.text(i - 1) not in ("return", "else", "do", "case"):
                continue  # a declaration
            if name == "HAL_Delay" and not receiver:
                self.add("MEDIUM", "blocking-in-isr", source, line, f"{via}`HAL_Delay` ends only if SysTick has a higher priority than this interrupt; with the default priorities the program hangs. Set a flag and wait in the main loop.")
            elif name in SLEEP and not receiver:
                self.add(certain, "blocking-in-isr", source, line, f"{via}`{name}` needs the tick interrupt or the scheduler, which do not run here, so the device hangs or crashes. Set a flag or notify a task, and wait there.")
            elif name in FROM_ISR and not receiver:
                other = FROM_ISR[name]
                self.add(certain, "not-from-isr", source, line, f"{via}`{name}` may only be called from a task; here it can corrupt the scheduler or stop with an assert. "
                         + (f"Use `{other}`, and `portYIELD_FROM_ISR` at the end." if other else "It waits, so there is no version for handlers: move this work into a task."))
            elif name in HEAP and not receiver:
                self.heap(source, line, via, name, certain)
            elif name.startswith("ESP_LOG") and len(name) == 8:
                self.add(certain if name[-1] in "EWI" else "LOW", "print-in-isr", source, line, f"{via}`{name}` takes a lock and stops the chip here. Use `ESP_DRAM_LOG{name[-1]}`, or log from a task.")
            elif name in PRINT and not receiver or receiver.startswith("Serial") and name in ("print", "println", "printf", "write", "flush"):
                self.add(certain if "esp32" in source.chips and name in PRINT else "MEDIUM", "print-in-isr", source, line, f"{via}`{receiver + '.' if receiver else ''}{name}` is slow and waits when its buffer is full, which cannot empty while interrupts are off. Set a flag and print in the main loop.")
            elif receiver == "Wire" and name in ("requestFrom", "endTransmission"):
                self.add("MEDIUM", "blocking-in-isr", source, line, f"{via}`Wire.{name}` waits for other interrupts, which do not run here. Read the sensor in the main loop.")
            elif not receiver and depth < 3 and name not in REGISTER:
                target = self.find(name, source)
                if target:
                    self.inside_handler(target, root, reason, depth + 1, seen)
        for i in range(function.start, function.stop):
            token = source.tokens[i]
            if token.text == "new" and token.kind == "name" and source.tokens[i + 1].kind == "name" and source.text(i - 1) in ("=", "(", ",", "return"):
                self.heap(source, token.line, via, "new", certain)
            elif token.text == "while" and source.text(i + 1) == "(":
                condition = {t.text for t in source.tokens[i + 1:source.close.get(i + 1, i + 1)]}
                if "millis" in condition and "esp32" not in source.chips:
                    self.add("HIGH", "blocking-in-isr", source, token.line, f"{via}this loop waits for `millis()`, which does not advance inside a handler, so it never ends.")

    def heap(self, source, line, via, name, certain):
        if "esp32" in source.chips:
            self.add("LOW", "heap-in-isr", source, line, f"{via}ESP-IDF allows `{name}` here but advises against it, because it holds up other interrupts. Allocate before.")
        else:
            self.add(certain, "heap-in-isr", source, line, f"{via}`{name}` can interrupt another allocation half way, which corrupts the heap or waits for its lock forever. Allocate before, and only fill the buffer here.")

    # --- variables shared with a handler ---------------------------------------------------------------------------

    def shared(self, handlers):
        inside = defaultdict(list)
        for function, _ in handlers.values():
            inside[function.file.name].append((function.start, function.stop))
        for source in self.sources:
            areas = inside.get(source.name)
            if not areas:
                continue
            for function, _ in handlers.values():
                if function.file is not source:
                    continue
                for i, name, receiver in source.calls(function.start, function.stop):
                    target = self.find(name, source) if not receiver else None
                    if target and target.file is source:
                        areas.append((target.start, target.stop))
            hits = defaultdict(lambda: [False, False, 0, 0, 0])  # written inside, written outside, read inside, first use outside, waiting loop
            local = self.locals_of(source)
            for i, token in enumerate(source.tokens):
                if token.kind != "name" or token.text not in source.globals or source.text(i - 1) in (".", "->"):
                    continue
                function = source.function_at(i)
                in_handler = any(a <= i < b for a, b in areas)
                if not function and not in_handler or function and token.text in local.get(function.start, ()):
                    continue
                hit = hits[token.text]
                written = source.text(i + 1) in ("=", "+=", "-=", "|=", "&=", "^=", "++", "--", "<<=", ">>=") or source.text(i - 1) in ("++", "--")
                if in_handler:
                    hit[0], hit[2] = hit[0] or written, hit[2] or token.line
                elif not self.guarded(source, function):
                    hit[1] = hit[1] or written and function.name not in ("setup", "main", "app_main")
                    hit[3] = hit[3] or i
                    if self.waits_on(source, i):
                        hit[4] = hit[4] or i
            for name, (written, changed, read, outside, loop) in sorted(hits.items()):
                variable = source.globals[name]
                if not variable["volatile"] and written and outside:
                    if loop:
                        self.add("HIGH", "shared-not-volatile", source, source.tokens[loop].line, f"This loop waits for `{name}`, which only an interrupt handler changes. `{name}` is not volatile, so the compiler may read it once and loop forever. Declare it volatile (line {variable['line']}).")
                    else:
                        self.add("MEDIUM", "shared-not-volatile", source, variable["line"], f"`{name}` is written in an interrupt handler and used outside of it, but it is not volatile, so the main code may keep an old value in a register. Declare it volatile, or use an atomic.")
                elif "avr" in source.chips and variable["width"] > 1 and written and outside:
                    function = source.function_at(outside)
                    if not self.guarded(source, function):
                        self.add("MEDIUM", "torn-read", source, source.tokens[outside].line, f"`{name}` has more than one byte, and an 8-bit AVR reads it in several steps. The handler can change it in between. Copy it inside `noInterrupts()` ... `interrupts()` or `ATOMIC_BLOCK`.")

    def guarded(self, source, function):
        """The function switches interrupts off or takes a spin lock, which also makes the compiler read the variable again."""
        key = source.name, function.start
        if key not in self._guarded:
            self._guarded[key] = any(t.kind == "name" and GUARDS.match(t.text) for t in source.tokens[function.start:function.stop])
        return self._guarded[key]

    def locals_of(self, source):
        """{function start: names declared inside it with a scalar type}, so that a local variable hides a global."""
        result = {}
        for f in source.functions:
            names = set()
            for i in (*range(f.args[0], f.args[1]), *range(f.start, f.stop)):
                if source.tokens[i].kind == "name" and source.text(i - 1) in SCALAR and source.text(i + 1) in ("=", ";", ",", "[", ")"):
                    names.add(source.text(i))
            result[f.start] = names
        return result

    @staticmethod
    def waits_on(source, i):
        """`while (!flag);` or `while (!flag) {}`: nothing in the loop could make the compiler read it again."""
        at = i
        while at > 0 and source.text(at) != "(" and source.text(at) not in (";", "{", "}"):
            at -= 1
        if source.text(at) != "(" or source.text(at - 1) != "while":
            return False
        end = source.close.get(at, at)
        if any(source.text(k + 1) == "(" and source.tokens[k].kind == "name" for k in range(at + 1, end)):
            return False
        return source.text(end + 1) == ";" and source.text(source.open.get(at - 2, 0) - 1) != "do" or source.text(end + 1) == "{" and source.text(end + 2) == "}"

    # --- tasks -----------------------------------------------------------------------------------------------------

    def define_text(self, name, source):
        """What a #define stands for, or None when it has several values."""
        return source.defines[name] if name in source.defines else self.defines.get(name)

    def value(self, tokens, source, zero=False):
        """A constant: 4096, 4 * 1024, STACK_SIZE, or None. Zero is None too, unless asked for."""
        product, seen = 1, False
        for token in tokens:
            if token.kind == "number":
                factor = number(token.text) if "." not in token.text else None
            elif token.kind == "name":
                text = self.define_text(token.text, source)
                factor = number(text.strip("() \t")) if text and re.fullmatch(r"\(?[ \t]*(0x[\da-fA-F]+|\d+)[uUlL]*([ \t]*\*[ \t]*\d+[uUlL]*)*[ \t]*\)?", text) else None
            elif token.text in ("*", "(", ")"):
                continue
            else:
                return None
            if factor is None or seen and tokens[0].text != "(" and "*" not in {t.text for t in tokens}:
                return None
            product, seen = product * factor, True
        return product if seen and (product or zero) else None

    def tasks(self):
        done = set()
        for source in self.sources:
            for i, name, _ in source.calls(0, len(source.tokens)):
                if name not in TASK_CREATE or len(arguments := source.arguments(i + 1)) < 4:
                    continue
                target = [t.text for t in source.tokens[slice(*arguments[0])] if t.kind == "name"]
                function = self.find(target[-1], source) if target and "{" not in source.words(*arguments[0]) else None
                if not function or (function.file.name, function.start) in done:
                    continue
                done.add((function.file.name, function.start))
                stack = self.value(source.tokens[slice(*arguments[2])], source)
                self.stack(function, stack)
                self.loop(function)

    def stack(self, function, stack):
        source, total, largest = function.file, 0, (0, 0, "")
        at = function.start
        while at < function.stop:
            token = source.tokens[at]
            if token.kind == "name" and token.text in SCALAR and source.tokens[at + 1].kind == "name" and source.text(at + 2) == "[":
                before = [source.text(k) for k in range(max(function.start, at - 3), at)]
                count = self.value(source.tokens[at + 3:source.close.get(at + 2, at + 2)], source)
                if count and "static" not in before:
                    used = count * SCALAR[token.text]
                    total += used
                    largest = max(largest, (used, token.line, source.text(at + 1)))
            at += 1
        if not stack or not total:
            return
        in_bytes = bool(source.chips & {"esp32", "esp8266"})
        room = stack if in_bytes else stack * 4
        unit = "" if in_bytes else f" ({stack:,} words of 4 bytes)"
        if total * 2 > room:
            self.add("HIGH" if total >= room else "MEDIUM", "stack-too-small", source, largest[1], f"The task `{function.name}` has a stack of {room:,} bytes{unit}, and its own arrays take {total:,} (`{largest[2]}` alone {largest[0]:,}). "
                     + ("It overflows into other memory. " if total >= room else "Function calls, printf, and interrupts need the rest. ") + "Make the buffer static, or raise the stack and check it with `uxTaskGetStackHighWaterMark`.")

    def loop(self, function):
        source, endless = function.file, []
        names = {t.text for t in source.tokens[function.start:function.stop] if t.kind == "name"}
        for i in range(function.start, function.stop):
            if source.text(i) == "while" and source.text(i + 2) in ("1", "true", "TRUE", "pdTRUE") and source.text(i + 3) == ")":
                endless.append((i, i + 4))
            elif source.text(i) == "for" and source.text(i + 2) == ";" and source.text(i + 3) == ";" and source.text(i + 4) == ")":
                endless.append((i, i + 5))
        for i, body in endless:
            if source.text(body) != "{":
                continue
            end = source.close.get(body, body)
            words = [t.text for t in source.tokens[body:end] if t.kind == "name"]
            if not any(BLOCKING.search(w) for w in words) and "break" not in words and "return" not in words:
                self.add("LOW", "task-never-waits", source, source.tokens[i].line, f"The loop of the task `{function.name}` never waits, so tasks with a lower priority and the idle task do not run"
                         + (", and the task watchdog reports it." if "esp32" in source.chips else ".") + " Block on a queue or a notification, or call `vTaskDelay`.")
        leaves = names & {"vTaskDelete", "vTaskSuspend", "esp_restart", "abort", "esp_deep_sleep_start", "do", "goto", "while", "for"}
        if not endless and not leaves and not any(re.search(r"(?i)run|loop|main|start|exec|serve|task|process|handle|dispatch|begin", n) for n in names):
            self.add("MEDIUM", "task-returns", source, function.line, f"The task `{function.name}` reaches its end. A FreeRTOS task must not return: end it with `vTaskDelete(NULL)`.")


def number(text):
    result = 1
    for part in re.split(r"\s*\*\s*", text):
        match = re.match(r"(0x[\da-fA-F]+|\d+)", part.strip())
        if not match:
            return None
        result *= int(match.group(1), 0) if match.group(1).startswith("0x") else int(match.group(1))
    return result
