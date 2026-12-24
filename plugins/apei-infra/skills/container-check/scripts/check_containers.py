#!/usr/bin/env python3
"""Checks Dockerfiles, compose files, and Kubernetes manifests, and whether they fit together.

    check_containers.py                   everything in the project
    check_containers.py k8s/ Dockerfile   folders or files
    helm template . | check_containers.py -      rendered manifests from standard input
    check_containers.py --base main       what this branch adds, and HIGH findings it causes on older lines

Offline and read-only; it builds and starts nothing, and never prints a value that looks like a secret.
Exit code: 0 = no HIGH finding, 1 = HIGH finding, 2 = something could not be checked, for example Helm
templates, or nothing was found. Standard library only.
"""

import argparse
import json
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
import apei_report
import apei_yaml
import base_tree

FIXTURES = re.compile(r"(^|/)(testdata|test-data|__fixtures__|fixtures?)/")
SECRET_NAME = re.compile(r"(?:^|[_\-.])(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|private[_-]?key|access[_-]?key|credentials?|auth[_-]?key|encryption[_-]?key|signing[_-]?key)(?:$|[_\-.])|(?:password|passwd|secret|token|apikey)$", re.I)
NOT_A_SECRET = re.compile(r"(?:_|-|\.)(?:url|uri|file|path|dir|endpoint|host|name|id|type|ttl|expiry|expires?|expiration|expires?[_-]?in|lifetime|duration|header|prefix|length|size|enabled|required|version|issuer|audience|algorithm|policy|key[_-]?ref|ref|store|manager|provider|class|count|limit|budget|max|min|bucket|region|rotation|namespace|username|user|mount|interval|timeout|public)$|^(?:allow|enable|disable|require|use|max|min|no|skip|num)[_-]|public|tokenizer|tokens?_(?:per|limit|max)|max_?tokens|csrf|xsrf|automount", re.I)
LIVE = re.compile(r"sk-ant-[\w-]{24,}|sk-(?:proj|svcacct|admin)-[\w-]{24,}|A(?:KIA|SIA)[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_\w{60,}|glpat-[\w-]{20,}|xox[abps]-[\w-]{20,}|[sr]k_live_[A-Za-z0-9]{20,}|AIza[\w-]{35}|npm_[A-Za-z0-9]{36}|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")
PLACEHOLDER = re.compile(r"example|placeholder|fake|change[-_ ]?(?:me|this|it)|replace|your[-_ ]|dummy|sample|insert|to-?do|fill|redacted|x{4,}|\*{3,}|^<.*>$|^\.\.\.$|^(?:none|null|true|false|yes|no|\d{1,4}|-|unset|empty|n/a|not[-_ ]?(?:set|used|needed).*|unused|mock|test(?:ing)?|build(?:time)?)$|\$\{?\w|\{\{|\$\(|^/(?:run|var|etc|mnt|vault)/|^(?:file|vault|ssm|secretsmanager|op|gcp|arn):", re.I)
WEAK = re.compile(r"^(?:admin|root|postgres|password|passw0rd|secret|mysql|redis|guest|user|dev|devel|development|local|docker|12345\d*|qwerty|pass|rabbitmq|minio(?:admin)?|mongo|elastic|keycloak|sa|app|test)\d*$", re.I)


def is_secret_name(name):
    return bool(SECRET_NAME.search(str(name)) and not NOT_A_SECRET.search(str(name)))


def looks_real(value, least=8):
    """Whether a fixed value could be a secret in use, and not a placeholder or a default for a demo."""
    return len(value) >= least and "\n" not in value and not PLACEHOLDER.search(value) and not WEAK.match(value) and not re.fullmatch(r"[A-Z][A-Z_]{4,}", value)


ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://([^\s/:@]*):([^\s/@]+)@([^\s/:?]+)", re.I)


def password_in_address(value):
    """The password of scheme://user:password@host when it could be one in use, otherwise an empty string."""
    match = ADDRESS.search(str(value))
    if not match:
        return ""
    user, password, host = match.groups()
    if password == user or not looks_real(password) or re.search(r"[$<>{}]", match.group(0)) or re.search(r"(?:^|\.)example\.(?:com|org|net)$", host):
        return ""
    return password


def strong(value):
    """Digits and letters mixed, and long enough: no word that a person made up for a demo."""
    return len(value) >= 12 and bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value)) and not re.search(r"dev|local|test|demo", value, re.I)


def items(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def mapping(value):
    return value if isinstance(value, dict) else {}


# ---- Dockerfile

INSTRUCTIONS = set("ADD ARG CMD COPY ENTRYPOINT ENV EXPOSE FROM HEALTHCHECK LABEL MAINTAINER ONBUILD RUN SHELL STOPSIGNAL USER VOLUME WORKDIR".split())
HEREDOC = re.compile(r"<<-?\s*([\"']?)([A-Za-z_][\w.-]*)\1")


class Step:
    def __init__(self, name, flags, text, line, body=""):
        self.name, self.flags, self.text, self.line, self.body = name, flags, text, line, body


def parse_dockerfile(text):
    """Instructions with continuations joined and here-documents attached. Raises ValueError with a line number."""
    lines = text.replace("\r\n", "\n").split("\n")
    escape = "\\"
    for line in lines:
        directive = re.match(r"\s*#\s*(\w+)\s*=\s*(\S+)\s*$", line)
        if not directive:
            break
        if directive.group(1).lower() == "escape":
            escape = directive.group(2)
    steps, at = [], 0
    while at < len(lines):
        line = lines[at]
        if not line.strip() or line.lstrip().startswith("#"):
            at += 1
            continue
        start, parts = at + 1, []
        while True:
            row = lines[at].rstrip()
            at += 1
            if parts and (not row.strip() or row.lstrip().startswith("#")):  # Docker skips comments and empty lines inside an instruction
                if at >= len(lines):
                    break
                continue
            if row.endswith(escape):
                parts.append(row[:-1])
                if at < len(lines):
                    continue
            else:
                parts.append(row)
            break
        joined = " ".join(p.strip() if n else p.lstrip() for n, p in enumerate(parts))
        match = re.match(r"([A-Za-z]+)(?:\s+|$)(.*)$", joined, re.S)
        if not match or match.group(1).upper() not in INSTRUCTIONS:
            raise ValueError(f"line {start}: not an instruction")
        name, rest, flags = match.group(1).upper(), match.group(2).strip(), {}
        while flag := re.match(r"--([\w-]+)(?:=(\"[^\"]*\"|'[^']*'|\S*))?\s*", rest):
            flags.setdefault(flag.group(1), []).append((flag.group(2) or "").strip("\"'"))
            rest = rest[flag.end():]
        body = []
        if name in ("RUN", "COPY", "ADD") and not rest.startswith("["):
            for _, word in HEREDOC.findall(re.sub(r"<<<", "", rest)):
                while at < len(lines) and lines[at].strip("\t\r") != word and lines[at].rstrip("\r") != word:
                    body.append(lines[at])
                    at += 1
                if at >= len(lines):
                    raise ValueError(f"line {start}: the here-document {word} never ends")
                at += 1
        steps.append(Step(name, flags, rest, start, "\n".join(body)))
    if not any(s.name == "FROM" for s in steps):
        raise ValueError("line 1: no FROM instruction")
    return steps


def words(step):
    """The arguments of COPY, ADD, CMD, ENTRYPOINT, or SHELL: from the JSON form or split on spaces."""
    if step.text.startswith("["):
        try:
            data = json.loads(step.text)
            if isinstance(data, list) and all(isinstance(x, str) for x in data):
                return data
        except (ValueError, RecursionError):
            pass
    try:
        return shlex.split(step.text)
    except ValueError:
        return step.text.split()


def pairs(step):
    """(name, value) of an ENV or ARG instruction. A value of None means that there is no default."""
    text = step.text
    if step.name == "ENV" and not re.match(r"[\w.-]+=", text):
        name, _, value = text.partition(" ")
        return [(name, value.strip())]
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    return [(p.partition("=")[0], p.partition("=")[2] if "=" in p else None) for p in parts if re.match(r"[\w.-]+(?:=|$)", p)]


def expand(text, values):
    """Replaces $NAME, ${NAME}, and ${NAME:-default}. A name without a value stays as it is."""
    def value(match):
        name, op, other = match.group(1) or match.group(4), match.group(2), match.group(3)
        known = values.get(name)
        if op == ":-" and not known:
            return other
        if op == ":+":
            return other if known else ""
        return known if known is not None else match.group(0)
    return re.sub(r"\$(?:\{(\w+)(?:(:[-+])([^}]*))?\}|(\w+))", value, text)


def image_parts(image):
    """(repository, tag, digest)"""
    name, _, digest = image.partition("@")
    head, slash, last = name.rpartition("/")
    base, _, tag = last.partition(":")
    return head + slash + base, tag, digest


# Images that already start as an ordinary user.
ROOTLESS = re.compile(r"nonroot|rootless|unprivileged|^cgr\.dev/chainguard|(?:^|/)bitnami\w*/|^dhi\.io/|(?:^|/)jenkins/(?!inbound|ssh)|(?:^|/)(?:grafana/grafana|prom/|elasticsearch|kibana|sonarqube|selenium/)")
SHELL_PIPE = re.compile(r"\b(?:curl|wget)\b[^|;&\n]*\|\s*(?:sudo\s+(?:-\S+\s+)*|env\s+(?:\w+=\S+\s+)*|\w+=\S+\s+)*(?:/bin/|/usr/bin/)?(bash|sh|zsh|ash|dash|python3?|perl|node)\b")
DROPS = re.compile(r"\b(?:gosu|su-exec|setpriv|chpst|runuser|s6-setuidgid|tini-setuid)\b")
KEY_FILE = re.compile(r"(?:^|/)(?:\.env(?!\.(?:example|sample|template|dist|defaults?|tmpl|test|ci|schema))(?:\.[\w-]+)?|id_(?:rsa|dsa|ecdsa|ed25519)|(?![\w.-]*(?:sample|example|test|dummy|demo))[\w.-]*(?:private|secret)[\w.-]*\.(?:pem|key)|\.netrc|\.pgpass|\.git-credentials|\.aws|\.ssh|kubeconfig|service[-_]?account[\w-]*\.json|credentials\.json|[\w.-]*\.tfstate)/?$", re.I)


class Dockerfile:
    def __init__(self, name, text):
        self.name, self.lines, self.steps = name, text.splitlines(), parse_dockerfile(text)
        self.stages, self.globals = [], {}  # a stage is (image, alias, [steps], from step)
        for step in self.steps:
            if step.name == "FROM":
                parts = step.text.split()
                alias = parts[2].lower() if len(parts) > 2 and parts[1].upper() == "AS" else ""
                self.stages.append((expand(parts[0] if parts else "", self.globals), alias, [], step))
            elif not self.stages:
                if step.name == "ARG":
                    self.globals.update({k: v for k, v in pairs(step) if v is not None})
            else:
                self.stages[-1][2].append(step)

    def parent(self, index):
        """The stage this one starts from, or None when it starts from an image."""
        image = self.stages[index][0].lower()
        return next((i for i in range(index - 1, -1, -1) if self.stages[i][1] == image), None)

    def chain(self, index):
        """The stage and the stages it is built on, first to last."""
        found = []
        while index is not None:
            found.insert(0, index)
            index = self.parent(index)
        return found


class Audit:
    def __init__(self, report, root, added):
        self.report, self.root, self.added = report, Path(root), added
        self.objects, self.contexts, self.targets, self.patches, self.pinned = [], {}, {}, set(), {}
        self.reported, self.dropped = set(), []
        self.kustomized = set()  # folders whose manifests kustomize may still change
        self.generated = set()  # ConfigMaps and Secrets that kustomize makes
        self.unread = set()  # folders with a file that could not be read, which may hold the matching pod

    def add(self, severity, rule, name, lines, number, message, evidence=""):
        if self.added is not None and number not in self.added.get(name, {}):
            self.dropped.append((severity, rule, name, number, message, evidence, lines))
            return
        self.report.add(severity, rule, name, number, message, evidence, lines)

    # ---- Dockerfile

    def dockerfile(self, name, text):
        try:
            file = Dockerfile(name, text)
        except ValueError as error:
            self.report.skip(name, f"Dockerfile: {error}")
            return
        self.report.checked += 1
        targets = {t for t in self.targets.get(name, ()) if t}
        final = next((i for i, s in enumerate(file.stages) if s[1] in targets), len(file.stages) - 1) if targets else len(file.stages) - 1
        shipped = set(file.chain(final))
        for index, (image, _, steps, step) in enumerate(file.stages):
            if file.parent(index) is None:
                self.base_image(file, image, step)
            pipefail = any(s.name == "SHELL" and "pipefail" in s.text for i in file.chain(index) for s in file.stages[i][2])
            for item in steps:
                if item.name == "RUN":
                    self.run(file, item, pipefail, index in shipped)
                elif item.name in ("ENV", "ARG"):
                    self.variables(file, item, index in shipped, index)
                elif item.name in ("COPY", "ADD") and "from" not in item.flags:
                    self.copied(file, item, index in shipped)
        for item in file.steps[:next(i for i, s in enumerate(file.steps) if s.name == "FROM")]:
            if item.name == "ARG":
                self.variables(file, item, False, None)
        self.user(file, final)
        self.entrypoint(file, final)

    def base_image(self, file, image, step):
        if not image or image == "scratch" or "$" in image:
            return
        name, tag, digest = image_parts(image)
        if not digest and tag in ("", "latest"):
            what = "has no tag, which means `latest`" if not tag else "uses `latest`"
            only_latest = name.startswith("cgr.dev/chainguard/")
            self.add("LOW" if only_latest else "MEDIUM", "floating-base", file.name, file.lines, step.line, f"The base image `{name}` {what}: the next build can bring another major version. Name the version, and the digest too if builds must be repeatable.")

    def user(self, file, final):
        chain = file.chain(final)
        steps = [s for i in chain for s in file.stages[i][2]]
        last = next((s for s in reversed(steps) if s.name == "USER"), None)
        image = file.stages[chain[0]][0]
        text = "\n".join(s.text + "\n" + s.body for s in steps)
        starts = any(s.name in ("CMD", "ENTRYPOINT") for s in steps)
        if DROPS.search(text) or self.script_drops(file, steps):
            return
        if last:
            who = last.text.split(":")[0].strip().strip("\"'")
            if who in ("root", "0"):
                self.add("MEDIUM", "runs-as-root", file.name, file.lines, last.line, "The final stage ends as root, so a flaw in the program is root inside the container and on every mounted volume. Switch back to an ordinary user after the last step that needs root.")
            return
        name, tag, _ = image_parts(image)
        if not starts or ROOTLESS.search(image):
            return
        known = "/" not in name or name.startswith(("docker.io/library/", "public.ecr.aws/docker/library/", "gcr.io/distroless/", "mcr.microsoft.com/dotnet/")) and "$" not in image
        start = next(s for s in reversed(steps) if s.name in ("CMD", "ENTRYPOINT"))
        line = start.line
        shell = start.name == "CMD" and re.fullmatch(r"(?:/bin/|/usr/bin/)?(?:ba|z|a)?sh|sleep|tail", (words(start) or [""])[0]) and len(words(start)) < 4 and "-c" not in words(start)
        self.add("MEDIUM" if known and not shell else "LOW", "runs-as-root", file.name, file.lines, line,
                 "The final stage never sets USER, so the program runs as root" + (" unless the platform sets a user" if known else " unless the base image or the platform sets a user") + ". Add an unprivileged user" + (" (dotnet images have one: `USER $APP_UID`)" if "/dotnet/" in name else " (node images have one: `USER node`)" if name.endswith("node") else "") + ", and give it the folders it writes to.")

    def script_drops(self, file, steps):
        """An entrypoint script of the project that starts as root on purpose and then drops the rights."""
        for step in steps:
            if step.name in ("ENTRYPOINT", "CMD", "COPY", "ADD"):
                for word in words(step):
                    base = PurePosixPath(word).name
                    if re.search(r"entrypoint|docker-start|start|run|init", base) and self.by_name(base) and DROPS.search(self.by_name(base)):
                        return True
        return False

    def by_name(self, base):
        for name in self.names.get(base, ())[:3]:
            text = apei_report.read_text(self.root / name)
            if text:
                return text
        return ""

    def variables(self, file, step, shipped, stage):
        for name, value in pairs(step):
            if value is not None and LIVE.search(value):
                self.add("HIGH", "secret-in-image", file.name, file.lines, step.line, f"`{name}` holds a live-looking credential. Everyone who can pull the image or read this file has it. Revoke it, then pass it at run time or with `RUN --mount=type=secret`.")
            elif value and password_in_address(value):
                self.add("HIGH" if shipped and strong(password_in_address(value)) else "MEDIUM", "secret-in-image", file.name, file.lines, step.line, f"The address in `{name}` contains a password, so everyone who can pull the image or read this file has it. Change the password, and pass the address when the container starts.")
            elif not is_secret_name(name):
                continue
            elif value is None or value == "":
                if step.name == "ARG" and self.arg_used(file, name, stage):
                    self.add("MEDIUM", "secret-in-build-arg", file.name, file.lines, step.line, f"Build arguments are stored in the image history and in the build provenance, so `{name}` can be read from the image. Use `RUN --mount=type=secret,id=...`.")
            elif step.name == "ENV" and re.fullmatch(r"\$\{?\w+\}?", value):
                source = re.sub(r"\W", "", value)
                if any(s.name == "ARG" and source in dict(pairs(s)) for s in file.steps):
                    self.add("HIGH" if shipped else "MEDIUM", "secret-in-image", file.name, file.lines, step.line, f"`{name}` is copied from a build argument into the image environment" + (", where `docker inspect` shows it. Pass it when the container starts." if shipped else " of a build stage; its layers stay in the build cache. Use `RUN --mount=type=secret`."))
            elif looks_real(value):
                mixed = len(value) >= 14 and re.search(r"\d", value) and re.search(r"[A-Za-z]", value)
                self.add("HIGH" if shipped and mixed else "MEDIUM", "secret-in-image", file.name, file.lines, step.line, f"`{name}` has a fixed value in the Dockerfile, so it is in the repository and in the image. Change it, and pass it at run time.")

    @staticmethod
    def arg_used(file, name, stage):
        if stage is None:
            return False
        steps = file.stages[stage][2]
        return any(re.search(r"\$\{?" + re.escape(name) + r"\b", s.text + s.body) for s in steps if s.name in ("RUN", "ENV")) or any(s.name == "RUN" for s in steps)

    def run(self, file, step, pipefail, shipped):
        code = step.text + "\n" + step.body
        if match := SHELL_PIPE.search(code):
            if not pipefail and not re.search(r"set\s+-\w*o\s+pipefail|-o\s+pipefail", code):
                self.add("MEDIUM", "download-pipe", file.name, file.lines, step.line, f"If the download fails, `{match.group(1)}` runs an empty script and the build goes on. Download to a file, check its checksum, then run it; or set `SHELL [\"/bin/bash\", \"-o\", \"pipefail\", \"-c\"]`.")
        cached = any("type=cache" in m and "/apt" in m for m in step.flags.get("mount", []))
        if shipped and not cached and re.search(r"\bapt(?:-get)?\s+(?:-\S+\s+)*install\b", code) and not re.search(r"rm\s+-\w*r\w*\s[^;&|]*/var/lib/apt", code):
            self.add("LOW", "apt-lists", file.name, file.lines, step.line, "The package lists stay in the layer and make the image larger. End this RUN with `rm -rf /var/lib/apt/lists/*`.")
        if re.search(r"\bapt(?:-get)?\s+(?:-\S+\s+)*update\b", code) and not re.search(r"\b(?:apt(?:-get)?|aptitude)\s+(?:-\S+\s+)*(?:install|upgrade|dist-upgrade|full-upgrade|build-dep|source|satisfy)\b", code) and not step.body:
            later = any(re.search(r"\bapt(?:-get)?\s+(?:-\S+\s+)*install\b", s.text) and "update" not in s.text for s in file.steps if s.name == "RUN" and s.line > step.line)
            if later:
                self.add("LOW", "apt-update-alone", file.name, file.lines, step.line, "`apt-get update` is cached in its own layer. When only the install line changes, it installs from old lists, and fails once those versions are gone. Put both in one RUN.")

    def entrypoint(self, file, final):
        steps = [s for i in file.chain(final) for s in file.stages[i][2]]
        entry = next((s for s in reversed(steps) if s.name == "ENTRYPOINT"), None)
        command = next((s for s in reversed(steps) if s.name == "CMD"), None)
        if entry and entry.text and not entry.text.startswith("[") and command and command.line > entry.line:
            self.add("MEDIUM", "ignored-cmd", file.name, file.lines, command.line, f"CMD has no effect: ENTRYPOINT on line {entry.line} is in the shell form, which ignores it. Write ENTRYPOINT as a JSON list.")

    # ---- what the build context puts into the image

    def context_of(self, file):
        """The folder that is most likely the build context: from a compose file, or where the COPY sources exist."""
        if file.name in self.contexts:
            return self.contexts[file.name], True
        folder = PurePosixPath(file.name).parent.as_posix()
        candidates = ["" if folder == "." else folder]
        while candidates[-1]:
            candidates.append("" if "/" not in candidates[-1] else candidates[-1].rpartition("/")[0])
        named = [w.strip("./") for s in file.steps if s.name in ("COPY", "ADD") and "from" not in s.flags and not s.text.startswith("<<") for w in words(s)[:-1] if not re.search(r"[*?$\[]|^https?:|^git@", w) and w.strip("./")]
        best = max(candidates, key=lambda c: sum((self.root / c / n).exists() for n in named)) if named else candidates[0]
        return best, bool(named) and any((self.root / best / n).exists() for n in named)

    def ignore_rules(self, file, context):
        for name in (file.name + ".dockerignore", f"{context}/.dockerignore".lstrip("/")):
            text = apei_report.read_text(self.root / name)
            if text is not None:
                return name, [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        return None, []

    def copied(self, file, step, shipped):
        sources = words(step)[:-1] if not step.body else []
        for source in sources:
            clean = source.strip()
            if KEY_FILE.search(clean) and "$" not in clean:
                self.add("HIGH" if shipped else "MEDIUM", "secret-copied", file.name, file.lines, step.line, f"`{PurePosixPath(clean).name}` is copied into " + ("the image; deleting it in a later step does not remove it from the layer." if shipped else "a build stage, whose layers stay in the build cache and in any registry cache.") + " Use `RUN --mount=type=secret`, or mount it when the container starts.")
        if not any(s in (".", "./", "*", "./*") for s in sources):
            return
        context, sure = self.context_of(file)
        name, rules = self.ignore_rules(file, context)
        here = self.root / context
        ignored_by_git = apei_report.read_text(here / ".gitignore") or apei_report.read_text(self.root / ".gitignore") or ""
        local = [(p, w) for p, w in ((".env", "local secrets"), (".env.local", "local secrets"), (".claude/settings.local.json", "local agent settings"), (".git", "the whole history, with every secret that was ever committed"))
                 if ((here / p).exists() or (p != ".git" and re.search(r"^/?" + re.escape(p.split("/")[-1] if "settings" in p else p) + r"\*?/?$|^\.env\*$" if p.startswith(".env") else r"^/?" + re.escape(p) + r"/?$", ignored_by_git, re.M))) and not docker_ignored(p, rules)]
        keys = [n for n in self.tracked if n.startswith(context + "/" if context else "") and KEY_FILE.search(n) and not FIXTURES.search(n) and not docker_ignored(n[len(context) + 1 if context else 0:], rules)]
        where = f" (build context: {context or 'the project folder'}{'' if sure else ', assumed'})"
        if keys:
            self.add("HIGH" if shipped else "MEDIUM", "secret-copied", file.name, file.lines, step.line, f"`COPY {sources[0]}` takes {', '.join(f'`{k}`' for k in keys[:3])} into " + ("the image" if shipped else "a build stage") + where + ". List it in .dockerignore.")
        elif local and shipped:
            what = "; ".join(f"`{p.split('/')[0] if 'settings' in p else p}` ({w})" for p, w in local[:3])
            present = any((here / p).exists() for p, _ in local)
            self.add("MEDIUM" if present else "LOW", "context-leak", file.name, file.lines, step.line,
                     f"{'.dockerignore does not exclude' if name else 'There is no .dockerignore to exclude'} {what}{where}, so `COPY {sources[0]}` puts it into the image" + ("." if present else " when it lies on the machine that builds."))
        elif name is None and shipped:
            self.add("LOW", "context-leak", file.name, file.lines, step.line, f"There is no .dockerignore{where}. A build on a developer's machine copies everything that lies there, such as `.env`, `node_modules`, and `.git`.")
        elif local and any(p.startswith(".env") for p, _ in local):
            self.add("LOW", "context-leak", file.name, file.lines, step.line, f"A build stage takes in `.env`{where}, so its content stays in the build cache. List it in .dockerignore.")

    # ---- compose

    def compose(self, name, text, document):
        services = mapping(mapping(document).get("services"))
        if not services:
            return
        self.report.checked += 1
        lines, folder = text.splitlines(), PurePosixPath(name).parent
        for service, spec in services.items():
            if not isinstance(spec, dict):
                continue
            here = services.lines.get(service, 0)
            build, image = spec.get("build"), str(spec.get("image") or "")
            if build:
                context = str(build.get("context", ".")) if isinstance(build, dict) else str(build)
                if not re.search(r"\$|://|^git@", context):
                    base = posix(folder / context)
                    target = str(mapping(build).get("dockerfile") or "Dockerfile")
                    if base is not None and "$" not in target and not mapping(build).get("dockerfile_inline"):
                        full = posix(PurePosixPath(base) / target)
                        if full:
                            self.contexts.setdefault(full, "" if base == "." else base)
                            self.targets.setdefault(full, []).append(str(mapping(build).get("target") or "").lower())
                        if full and (self.root / base).is_dir() and not (self.root / full).is_file() and (target != "Dockerfile" or not (self.root / base / "dockerfile").is_file()):
                            self.add("MEDIUM", "missing-dockerfile", name, lines, spec.lines.get("build", here), f"Service `{service}` builds from `{full}`, which does not exist.")
            elif image and "$" not in image:
                repo, tag, digest = image_parts(image)
                if not digest and tag in ("", "latest"):
                    self.add("LOW", "floating-image", name, lines, spec.lines.get("image", here), f"`{repo}` {'has no tag' if not tag else 'uses `latest`'}, so everyone gets the version of the day they pulled. For a database, a new major version cannot read the old files.")
            if spec.get("privileged") is True:
                self.add("MEDIUM", "privileged", name, lines, spec.lines.get("privileged", here), f"`{service}` is privileged: root in it is root on the host. Name the one capability or device it needs.")
            wide = capabilities(spec.get("cap_add")) & ESCAPES
            if wide:
                self.add("MEDIUM", "privileged", name, lines, spec.lines.get("cap_add", here), f"`{service}` adds {', '.join(sorted(wide))}, which is enough to leave the container. Name only what the program really needs.")
            for volume in items(spec.get("volumes")):
                source = str(mapping(volume).get("source") or "") if isinstance(volume, dict) else str(volume).split(":")[0]
                if source.endswith("docker.sock"):
                    self.add("MEDIUM", "docker-socket", name, lines, find_line(lines, "docker.sock", here), f"`{service}` gets the Docker socket, which is root on the host. `:ro` does not help: it only protects the file, not the API. Put a socket proxy with an allow list in between.")
            environment = spec.get("environment")
            pairs_ = environment.items() if isinstance(environment, dict) else [str(e).partition("=")[::2] for e in items(environment)]
            fixed = []
            for key, value in pairs_:
                value = str(value if value is not None else "")
                if LIVE.search(value):
                    self.add("HIGH", "secret-in-file", name, lines, find_line(lines, str(key), here), f"`{key}` of `{service}` holds a live-looking credential. Revoke it, and read it from an untracked `.env` file or a secret.")
                elif strong(password_in_address(value)):
                    self.add("MEDIUM", "secret-in-file", name, lines, find_line(lines, str(key), here), f"The address in `{key}` of `{service}` contains a password. If it is used anywhere real, change it; read the address from `${{{key}}}`.")
                elif is_secret_name(key) and value and "$" not in value:
                    fixed.append((key, value))
                    if looks_real(value, 12) and re.search(r"\d", value) and not re.search(r"dev|local|test|demo", value, re.I):
                        self.add("MEDIUM", "secret-in-file", name, lines, find_line(lines, str(key), here), f"`{key}` of `{service}` has a fixed value in the repository. If it is used anywhere real, change it; read it from `${{{key}}}`.")
            for port in items(spec.get("ports")):
                published = database_port(port)
                if published:
                    kind = "with a password that is in this file" if fixed else ""
                    self.add("MEDIUM" if fixed else "LOW", "published-database", name, lines, find_line(lines, str(published[0]) + ":", spec.lines.get("ports", here)),
                             f"`{service}` publishes port {published[1]} on every network interface {kind}".rstrip() + f". Docker's rules are applied before ufw, so the host firewall does not stop it. Bind it to this machine: `127.0.0.1:{published[0]}:{published[1]}`.")

    # ---- Kubernetes

    def kustomization(self, name, document):
        folder = PurePosixPath(name).parent
        self.kustomized.add(folder)
        for key in ("patches", "patchesStrategicMerge", "patchesJson6902", "transformers", "generators"):
            for patch in items(document.get(key)):
                path = patch.get("path") if isinstance(patch, dict) else patch
                if isinstance(path, str) and "\n" not in path:
                    self.patches.add(posix(folder / path))
        for key in ("configMapGenerator", "secretGenerator"):
            self.generated |= {str(mapping(g).get("name")) for g in items(document.get(key))}
        for image in items(document.get("images")):
            if isinstance(image, dict) and (image.get("newTag") or image.get("digest") or image.get("newName")):
                self.pinned.setdefault(str(image.get("name")), True)

    def manifests(self, name, text, documents):
        lines = text.splitlines()
        found = 0
        for document in documents:
            for item in items(mapping(document).get("items")) if str(mapping(document).get("kind", "")).endswith("List") else [document]:
                if isinstance(item, dict) and item.get("kind") and item.get("apiVersion"):
                    self.objects.append(Object(name, lines, item))
                    found += 1
        self.report.checked += bool(found)

    def cluster(self):
        """Rules over all manifests together."""
        objects = [o for o in self.objects if o.name not in self.patches and not re.search(r"[<{$]", o.title)]  # `<app-name>` is a form to fill in
        workloads = [o for o in objects if o.kind in WORKLOADS and o.containers()]
        for item in objects:
            self.removed_api(item)
            if item.kind in ("ConfigMap", "Secret"):
                self.stored_secret(item)
        scalers = {mapping(mapping(o.body.get("spec")).get("scaleTargetRef")).get("name"): o for o in objects if o.kind == "HorizontalPodAutoscaler"}
        limits = {o.namespace for o in objects if o.kind == "LimitRange"}
        services = [o for o in objects if o.kind == "Service"]
        templates = workloads + [o for o in objects if o.kind not in WORKLOADS and o.labels()]  # Argo Rollout and other custom kinds with a pod template
        by_label, by_folder, behind = {}, {}, {}
        for item in templates:
            by_folder.setdefault(PurePosixPath(item.name).parent, []).append(item)
            for pair in item.labels().items():
                by_label.setdefault((pair[0], str(pair[1])), []).append(item)
        for service in services:
            selector = mapping(mapping(service.body.get("spec")).get("selector"))
            likely = min((by_label.get((k, str(v)), []) for k, v in selector.items() if k not in RUNTIME_LABELS), key=len, default=[])
            matched = [w for w in likely if selects(service, w)]
            # The same labels in another folder are another environment, so the nearest match counts.
            matched = nearest(matched, service)
            for item in matched:
                behind.setdefault(id(item), []).append(service)
            self.service(service, matched, [w for w in by_folder.get(PurePosixPath(service.name).parent, []) if same_namespace(service, w)])
        for item in workloads:
            self.pod(item, item.namespace in limits, behind.get(id(item), []))
        stores = {}
        for item in objects:
            if item.kind in ("ConfigMap", "Secret") and item.title not in self.generated:
                stores.setdefault((item.kind, item.title), []).append(item)
        for item in workloads:
            self.missing_keys(item, stores)
        for item in objects:
            if item.kind in ("ClusterRoleBinding", "RoleBinding"):
                self.binding(item)
            elif item.kind in ("ClusterRole", "Role"):
                self.role(item)
            elif item.kind == "HorizontalPodAutoscaler":
                self.scaler(item, objects, by_folder.get(PurePosixPath(item.name).parent, []), limits)
        for budget in objects:
            if budget.kind == "PodDisruptionBudget":
                self.budget(budget, by_folder.get(PurePosixPath(budget.name).parent, []), scalers)

    def flag(self, severity, rule, item, node, key, message):
        line = node.lines.get(key, node.line) if hasattr(node, "lines") else item.line
        self.add(severity, rule, item.name, item.lines, line, message)

    def removed_api(self, item):
        gone = REMOVED.get((item.api, item.kind)) or (REMOVED.get((item.api, "*")))
        if gone and (item.name, item.api, item.kind) not in self.reported:
            self.reported.add((item.name, item.api, item.kind))
            self.flag("HIGH", "removed-api", item, item.body, "apiVersion", f"`{item.api}` {item.kind} was removed in Kubernetes {gone[0]}, so the cluster rejects it. " + (f"Use {gone[1]} instead." if " " in gone[1] else f"Use `{gone[1]}`; some fields were renamed."))

    def binding(self, item):
        """Who gets a role that is far too wide, or a role that strangers should not have."""
        role = str(mapping(item.body.get("roleRef")).get("name") or "")
        admin = role == "cluster-admin" and mapping(item.body.get("roleRef")).get("kind") == "ClusterRole"
        where = "the whole cluster" if item.kind == "ClusterRoleBinding" else "everything in the namespace"
        for subject in items(item.body.get("subjects")):
            kind, name = str(mapping(subject).get("kind")), str(mapping(subject).get("name"))
            everyone = {"system:anonymous": "anyone who reaches the API server, without an account", "system:unauthenticated": "anyone who reaches the API server, without an account",
                        "system:authenticated": "every account and every pod", "system:serviceaccounts": "every pod in the cluster"}.get(name if kind in ("User", "Group") else "")
            if everyone and (admin or "without" in everyone and not role.startswith("system:")):
                self.flag("HIGH", "cluster-admin" if admin else "open-to-everyone", item, subject, "name", f"{item.label} gives the role `{role}` to `{name}`: {everyone} controls {where}." if admin else
                          f"{item.label} gives the role `{role}` to `{name}`, which is {everyone}. Name the accounts that need it.")
            elif admin and kind == "ServiceAccount" and name == "default":
                self.flag("HIGH", "cluster-admin", item, subject, "name", f"{item.label} makes the `default` service account cluster-admin. Every pod that names no other account uses it, so a flaw in any of them gives {where}. Make an account for the one program that needs rights, with a role that lists them.")
            elif admin and kind == "ServiceAccount" and item.kind == "ClusterRoleBinding":
                self.flag("MEDIUM", "cluster-admin", item, subject, "name", f"The service account `{name}` is cluster-admin, so whoever gets into its pod controls the whole cluster. List the resources and verbs it needs in a role of its own.")

    def role(self, item):
        for rule in items(item.body.get("rules")):
            rule = mapping(rule)
            groups = {"*", ""} & set(map(str, items(rule.get("apiGroups"))))  # everything in a group of its own is what an operator needs
            if groups and "*" in items(rule.get("verbs")) and "*" in items(rule.get("resources")):
                every = item.kind == "ClusterRole" and "*" in groups
                self.flag("MEDIUM", "wildcard-role", item, rule, "resources", f"{item.label} allows every verb on every resource" + (", which is the same as cluster-admin." if every else ", secrets included.")
                          + " Resources that are added later are covered too. List what the program needs.")
                return

    def scaler(self, scaler, objects, here, limits):
        spec = mapping(scaler.body.get("spec"))
        target = mapping(spec.get("scaleTargetRef"))
        name, kind = str(target.get("name") or ""), str(target.get("kind") or "")
        if not name or re.search(r"[<{$]", name):
            return
        found = nearest([o for o in objects if o.title == name and o.kind == kind and same_namespace(o, scaler)], scaler)
        if not found:
            near = [w for w in here if w.kind == kind and (w.name == scaler.name or w.title in name or name in w.title)]
            if near and kind in WORKLOADS:
                self.flag("HIGH" if any(w.name == scaler.name for w in near) and not self.unsure(scaler) else "MEDIUM", "dead-scaler", scaler, target, "name",
                          f"The autoscaler `{scaler.title}` points to {kind} `{name}`, which is not in these files; there is {near[0].label} ({near[0].name}:{near[0].line}). Without its target it never scales.")
            return
        metrics = [str(mapping(mapping(m).get("resource")).get("name")) for m in items(spec.get("metrics")) if mapping(m).get("type") == "Resource" and mapping(mapping(mapping(m).get("resource")).get("target")).get("type", "Utilization") == "Utilization"]
        metrics += ["cpu"] if spec.get("targetCPUUtilizationPercentage") or not spec.get("metrics") else []
        item = found[0]
        if item.namespace in limits or self.unsure(item) or mapping(item.pod_spec().get("resources")):
            return
        for metric in dict.fromkeys(metrics):
            without = [c.get("name", "?") for c in items(item.pod_spec().get("containers")) if isinstance(c, dict) and not any(mapping(mapping(c.get("resources")).get(k)).get(metric) for k in ("requests", "limits"))]
            if without and item.containers():
                self.flag("MEDIUM", "scaler-without-request", scaler, target, "name", f"The autoscaler `{scaler.title}` compares the {metric} use of {item.label} with its request, and {', '.join(map(str, without[:3]))} requests no {metric}. It then reports `missing request for {metric}` and never scales. Set the request on every container of the pod.")

    def missing_keys(self, item, stores):
        """A variable that is read from a key which the ConfigMap or Secret in these files does not have."""
        if self.unsure(item):
            return
        for container in item.containers():
            for entry in items(container.get("env")):
                source = mapping(mapping(entry).get("valueFrom"))
                for ref, kind in (("configMapKeyRef", "ConfigMap"), ("secretKeyRef", "Secret")):
                    wanted = mapping(source.get(ref))
                    found = [s for s in stores.get((kind, str(wanted.get("name"))), []) if same_namespace(s, item)]
                    store = next((s for s in nearest(found, item) if PurePosixPath(s.name).parent == PurePosixPath(item.name).parent), None)
                    if not store or wanted.get("optional") is True or re.search(r"[<{$]", str(wanted.get("key"))):
                        continue
                    keys = {str(k) for part in ("data", "stringData", "binaryData") for k in mapping(store.body.get(part))}
                    if keys and str(wanted.get("key")) not in keys:
                        self.flag("HIGH", "missing-key", item, wanted, "key", f"`{mapping(entry).get('name')}` of `{container.get('name')}` reads the key `{wanted.get('key')}` of {store.label} ({store.name}:{store.line}), which has no such key. The pod stays in CreateContainerConfigError.")

    def heap(self, item, container):
        """A heap that may grow past the memory limit: the kernel kills the program before it collects garbage."""
        limit = in_bytes(mapping(mapping(container.get("resources")).get("limits")).get("memory"))
        texts = [str(w) for key in ("command", "args") for w in items(container.get(key))] + [str(mapping(e).get("value") or "") for e in items(container.get("env"))]
        for text in texts if limit else ():
            for match in re.finditer(r"-Xmx(\d+)([kmgKMG]?)\b|--max[-_]old[-_]space[-_]size[= ](\d+)", text):
                heap = int(match.group(3)) * 2 ** 20 if match.group(3) else int(match.group(1)) * {"": 1, "k": 2 ** 10, "m": 2 ** 20, "g": 2 ** 30}[match.group(2).lower()]
                if heap >= limit:
                    self.flag("MEDIUM", "heap-above-limit", item, mapping(mapping(container.get("resources")).get("limits")), "memory", f"`{container.get('name')}` of {item.label} may use a heap of {heap // 2 ** 20} MiB ({match.group(0)}) and has a memory limit of {limit // 2 ** 20} MiB. The kernel stops it with OOMKilled before the heap is full. "
                              "Keep the heap at about three quarters of the limit; Java can take it from the limit itself with -XX:MaxRAMPercentage=75.")
                    return

    def stored_secret(self, item):
        for key in ("data", "stringData"):
            data = item.body.get(key)
            for name, value in mapping(data).items():
                value = str(value if value is not None else "")
                if item.kind == "Secret" and key == "data":
                    value = decode(value)
                if LIVE.search(value):
                    self.flag("HIGH", "secret-in-file", item, data, name, f"`{name}` in {item.label} holds a live-looking credential. Revoke it, and create the Secret outside the repository.")
                elif item.kind == "ConfigMap" and strong(password_in_address(value)):
                    self.flag("MEDIUM", "secret-in-file", item, data, name, f"The address in `{name}` contains a password, and anyone who may read the namespace can see a ConfigMap. Move it to a Secret that is not in the repository.")
                elif item.kind == "ConfigMap" and is_secret_name(name) and looks_real(value, 6):
                    self.flag("MEDIUM", "secret-in-file", item, data, name, f"`{name}` is in a ConfigMap, which anyone who may read the namespace can see. Move it to a Secret that is not in the repository.")
                elif item.kind == "Secret" and looks_real(value) and is_secret_name(name) and "sealed" not in item.api:
                    self.flag("MEDIUM", "secret-in-file", item, data, name, f"`{name}` of {item.label} is in the repository. Base64 is not encryption. Use sealed-secrets, SOPS, or an external secret store, and change the value if it was real.")

    def pod(self, item, has_limits, services):
        spec, node_agent = item.pod_spec(), item.kind == "DaemonSet"
        system = node_agent or item.namespace in ("kube-system", "kube-node-lease")
        for key in ("hostNetwork", "hostPID", "hostIPC"):
            if spec.get(key) is True:
                self.flag("LOW" if system else "MEDIUM", "host-access", item, spec, key, f"{item.label} shares the node's {'network, so NetworkPolicy does not apply to it and it reaches services that listen on localhost' if key == 'hostNetwork' else 'processes' if key == 'hostPID' else 'IPC'}.")
        for volume in items(spec.get("volumes")):
            path = str(mapping(mapping(volume).get("hostPath")).get("path") or "")
            if re.search(r"(?:docker|containerd|crio|cri-dockerd|podman)\.sock$", path):
                self.flag("MEDIUM" if system else "HIGH", "docker-socket", item, volume["hostPath"], "path", f"{item.label} mounts the container runtime socket, which is root on the node. Read-only does not help.")
            elif path.rstrip("/") in ("", "/etc", "/root", "/home", "/var/run", "/run", "/var/lib/kubelet", "/var/lib/docker") and path and not system:
                self.flag("MEDIUM", "host-access", item, volume["hostPath"], "path", f"{item.label} mounts `{path}` of the node.")
        start = items(spec.get("initContainers"))
        for container in item.containers():
            name = container.get("name", "?")
            context = mapping(container.get("securityContext"))
            self.heap(item, container)
            whole = {**mapping(spec.get("securityContext")), **context}
            if whole.get("runAsUser") == 0 and isinstance(whole.get("runAsUser"), int):
                place = context if "runAsUser" in context else spec["securityContext"]
                if whole.get("runAsNonRoot") is True:
                    self.flag("HIGH", "root-refused", item, place, "runAsUser", f"Container `{name}` of {item.label} has runAsUser: 0 and runAsNonRoot: true. Kubernetes refuses to start it (CreateContainerConfigError).")
                elif container not in start and context.get("privileged") is not True:
                    self.flag("LOW" if system else "MEDIUM", "runs-as-root", item, place, "runAsUser", f"Container `{name}` of {item.label} is told to run as root. A flaw in the program is then root in the container and on every volume. Use an ordinary user, and fsGroup if it cannot write to a volume.")
            if context.get("privileged") is True:
                self.flag("LOW" if system else "HIGH", "privileged", item, context, "privileged", f"Container `{name}` of {item.label} is privileged: root in it is root on the node. Name the capability it needs.")
            added = capabilities(mapping(context.get("capabilities")).get("add"))
            wide = added & ESCAPES
            if "NET_ADMIN" in added and not wide and not system:
                shared = spec.get("hostNetwork") is True
                self.flag("MEDIUM" if shared else "LOW", "privileged", item, context["capabilities"], "add", f"Container `{name}` of {item.label} adds NET_ADMIN" + (" on the network of the node, so it can redirect the traffic of every pod there." if shared else ", so it can change routes and firewall rules of its pod, also those that a service mesh relies on."))
            if wide and not system:
                self.flag("MEDIUM", "privileged", item, context["capabilities"], "add", f"Container `{name}` of {item.label} adds {', '.join(sorted(wide))}, which is enough to leave the container.")
            image = str(container.get("image") or "")
            repo, tag, digest = image_parts(image)
            if image and not re.search(r"[$<{]", image) and not digest and tag in ("", "latest") and repo not in self.pinned and image not in self.pinned:
                self.flag("MEDIUM", "floating-image", item, container, "image", f"`{image}` {'has no tag' if not tag else 'uses `latest`'}: two pods of the same rollout can run different code, and a rollback brings back nothing. Name the version.")
            for entry in items(container.get("env")):
                value = str(mapping(entry).get("value") or "")
                if strong(password_in_address(value)):
                    self.flag("MEDIUM", "secret-in-file", item, entry, "value", f"The address in `{entry.get('name')}` of `{name}` contains a password. Put the whole address into a Secret and use `valueFrom.secretKeyRef`.")
                elif LIVE.search(value) or (is_secret_name(mapping(entry).get("name", "")) and looks_real(value, 6)):
                    self.flag("HIGH" if LIVE.search(value) else "MEDIUM", "secret-in-file", item, entry, "value", f"`{entry.get('name')}` of `{name}` has its value in the manifest. Use `valueFrom.secretKeyRef`.")
        main = [c for c in item.containers() if c not in items(spec.get("initContainers"))]
        bare = [c.get("name", "?") for c in main if not mapping(mapping(c.get("resources")).get("requests")) and not mapping(mapping(c.get("resources")).get("limits"))]
        if bare and not has_limits and not mapping(spec.get("resources")) and item.kind != "Job":
            self.flag("MEDIUM" if services else "LOW", "no-resources", item, item.body, "kind", f"{item.label} sets no requests or limits for {', '.join(map(str, bare[:3]))}. The scheduler counts it as zero, and it is evicted first when the node runs out of memory. Set a memory request and limit and a CPU request; a CPU limit is optional.")
        if services and item.kind not in ("Job", "CronJob"):
            ports = {str(p.get("targetPort", p.get("port"))) for s in services for p in items(mapping(s.body.get("spec")).get("ports")) if isinstance(p, dict)}
            serving = [c for c in main if any(str(mapping(p).get("containerPort")) in ports or str(mapping(p).get("name")) in ports for p in items(c.get("ports")))] or main[:1]
            unready = [c.get("name", "?") for c in serving if not c.get("readinessProbe")]
            if unready:
                self.flag("MEDIUM", "no-readiness", item, item.body, "kind", f"Service `{services[0].title}` sends requests to {item.label} as soon as the process starts, because {', '.join(map(str, unready[:3]))} has no readinessProbe. Every rollout then drops requests.")
        for container in main:
            alive, ready = container.get("livenessProbe"), container.get("readinessProbe")
            if isinstance(alive, dict) and isinstance(ready, dict) and handler(alive) == handler(ready) and probe_time(alive) <= probe_time(ready):
                self.flag("LOW", "same-probes", item, container, "livenessProbe", f"`{container.get('name')}` of {item.label} is restarted by the same check, after the same time, that takes it out of the Service. When a dependency is slow, every pod restarts at once. Check only the process itself for liveness, or give it a higher failureThreshold.")

    def service(self, service, matched, here):
        spec = mapping(service.body.get("spec"))
        selector = mapping(spec.get("selector"))
        if not selector or spec.get("type") == "ExternalName" or any("$" in str(v) or "{{" in str(v) for v in selector.values()):
            return
        if not matched:
            close = [w for w in here if w.title == service.title or any(str(w.labels().get(k)) == str(v) for k, v in selector.items() if not re.search(r"part-of|managed-by|version|component|tier|^env", str(k)))]
            if close:
                other = close[0]
                differ = [k for k, v in selector.items() if str(other.labels().get(k)) != str(v)]
                # A missing label may be added at run time or by kustomize, and another version may lie in another file.
                wrong = any(k in other.labels() and not re.search(r"version|track|colou?r|slot|release", str(k)) for k in differ) and not self.unsure(service)
                self.flag("HIGH" if wrong else "MEDIUM", "dead-selector", service, spec, "selector", f"Service `{service.title}` selects no pod: {', '.join(f'`{k}`' for k in differ[:3])} does not match the pod labels of {other.label} ({other.name}:{other.line}). Requests get no endpoint.")
            elif here:
                self.flag("MEDIUM", "dead-selector", service, spec, "selector", f"Service `{service.title}` selects no workload in these files. If an operator or another repository creates the pods, this is fine.")
            return
        named = {str(p.get("name")) for w in matched for c in w.containers() for p in items(c.get("ports")) if isinstance(p, dict) and p.get("name")}
        for port in items(spec.get("ports")):
            target = mapping(port).get("targetPort")
            if isinstance(target, str) and not target.isdigit() and "$" not in target and target not in named and all(w.containers() for w in matched):
                self.flag("HIGH" if matched[0] in here and not self.unsure(service) else "MEDIUM", "dead-port", service, port, "targetPort", f"Service `{service.title}` sends to the port named `{target}`, but no container of {matched[0].label} has a port with that name. Requests get no endpoint.")

    def unsure(self, item):
        """Whether labels or ports may come from a kustomize patch, or from a file in the folder that could not be read."""
        folder = PurePosixPath(item.name).parent
        return folder in self.unread or bool(self.patches) and folder in self.kustomized

    def budget(self, budget, workloads, scalers):
        spec = mapping(budget.body.get("spec"))
        labels = mapping(mapping(spec.get("selector")).get("matchLabels"))
        if not labels or mapping(spec.get("selector")).get("matchExpressions"):
            return
        chosen = [w for w in workloads if same_namespace(budget, w) and all(str(w.labels().get(k)) == str(v) for k, v in labels.items()) and w.kind in ("Deployment", "StatefulSet", "ReplicaSet")]
        for item in nearest(chosen, budget):
            scaler = scalers.get(item.title)
            count = mapping(scaler.body.get("spec")).get("minReplicas", 1) if scaler else mapping(item.body.get("spec")).get("replicas", 1)
            least, most = spec.get("minAvailable"), spec.get("maxUnavailable")
            stuck = most in (0, "0%") or least == "100%" or (isinstance(least, int) and isinstance(count, int) and least >= count > 0)
            if stuck:
                key = "maxUnavailable" if most is not None else "minAvailable"
                self.flag("MEDIUM", "blocked-drain", budget, spec, key, f"No pod of {item.label} ({count} replica{'s' if count != 1 else ''}) may ever be evicted, so `kubectl drain` and node upgrades hang. Run one more replica than the budget asks for, or allow one to be down.")


RUNTIME_LABELS = {"statefulset.kubernetes.io/pod-name", "apps.kubernetes.io/pod-index", "batch.kubernetes.io/job-name", "job-name", "pod-template-hash", "controller-revision-hash"}  # set by Kubernetes, not in the template
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "ReplicationController", "Job", "CronJob", "Pod"}
# https://kubernetes.io/docs/reference/using-api/deprecation-guide/
REMOVED = {("extensions/v1beta1", "Ingress"): ("1.22", "networking.k8s.io/v1"), ("networking.k8s.io/v1beta1", "Ingress"): ("1.22", "networking.k8s.io/v1"), ("networking.k8s.io/v1beta1", "IngressClass"): ("1.22", "networking.k8s.io/v1"),
           ("extensions/v1beta1", "NetworkPolicy"): ("1.16", "networking.k8s.io/v1"), ("extensions/v1beta1", "PodSecurityPolicy"): ("1.16", "Pod Security Admission labels"), ("extensions/v1beta1", "*"): ("1.16", "apps/v1"), ("apps/v1beta1", "*"): ("1.16", "apps/v1"), ("apps/v1beta2", "*"): ("1.16", "apps/v1"),
           ("batch/v1beta1", "CronJob"): ("1.25", "batch/v1"), ("policy/v1beta1", "PodDisruptionBudget"): ("1.25", "policy/v1"), ("policy/v1beta1", "PodSecurityPolicy"): ("1.25", "Pod Security Admission labels"),
           ("autoscaling/v2beta1", "HorizontalPodAutoscaler"): ("1.25", "autoscaling/v2"), ("autoscaling/v2beta2", "HorizontalPodAutoscaler"): ("1.26", "autoscaling/v2"),
           ("rbac.authorization.k8s.io/v1beta1", "*"): ("1.22", "rbac.authorization.k8s.io/v1"),
           ("admissionregistration.k8s.io/v1beta1", "MutatingWebhookConfiguration"): ("1.22", "admissionregistration.k8s.io/v1"), ("admissionregistration.k8s.io/v1beta1", "ValidatingWebhookConfiguration"): ("1.22", "admissionregistration.k8s.io/v1")}


class Object:
    def __init__(self, name, lines, body):
        self.name, self.lines, self.body = name, lines, body
        self.kind, self.api, self.line = str(body["kind"]), str(body["apiVersion"]), getattr(body, "line", 0)
        meta = mapping(body.get("metadata"))
        self.title, self.namespace = str(meta.get("name") or meta.get("generateName") or "?"), str(meta.get("namespace") or "")
        self.label = f"{self.kind} `{self.title}`"
        self._labels = None

    def template(self):
        spec = mapping(self.body.get("spec"))
        if self.kind == "Pod":
            return self.body
        if self.kind == "CronJob":
            spec = mapping(mapping(spec.get("jobTemplate")).get("spec"))
        return mapping(spec.get("template"))

    def pod_spec(self):
        return mapping(self.template().get("spec"))

    def labels(self):
        if self._labels is None:
            self._labels = mapping(mapping(self.template().get("metadata")).get("labels"))
        return self._labels

    def containers(self):
        """Containers with an image. A patch for kustomize names them without one."""
        spec = self.pod_spec()
        return [c for c in items(spec.get("containers")) + items(spec.get("initContainers")) if isinstance(c, dict) and c.get("image")]


ESCAPES = {"ALL", "SYS_ADMIN", "SYS_PTRACE", "SYS_MODULE", "SYS_RAWIO", "SYS_BOOT", "BPF", "DAC_READ_SEARCH"}


def capabilities(value):
    return {str(c).upper().removeprefix("CAP_") for c in items(value)}


def in_bytes(quantity):
    """The bytes of a Kubernetes quantity such as 256Mi, or 0."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]i?|k|)", str(quantity if quantity is not None else ""))
    if not match:
        return 0
    unit = match.group(2)
    return int(float(match.group(1)) * (1024 if unit.endswith("i") else 1000) ** ("KMGT".index(unit[0].upper()) + 1 if unit else 0))


def nearest(found, item):
    """The matches in the same file, else in the same folder, else all of them."""
    return [w for w in found if w.name == item.name] or [w for w in found if PurePosixPath(w.name).parent == PurePosixPath(item.name).parent] or found


def same_namespace(a, b):
    return a.namespace == b.namespace or not a.namespace or not b.namespace


def selects(service, item):
    selector = mapping(mapping(service.body.get("spec")).get("selector"))
    return bool(selector) and same_namespace(service, item) and all(str(item.labels().get(k)) == str(v) for k, v in selector.items() if k not in RUNTIME_LABELS)


def handler(probe):
    return {k: probe[k] for k in ("httpGet", "tcpSocket", "exec", "grpc") if k in probe}


def probe_time(probe):
    return (probe.get("failureThreshold") or 3) * (probe.get("periodSeconds") or 10) if all(isinstance(probe.get(k) or 1, int) for k in ("failureThreshold", "periodSeconds")) else 0


def decode(value):
    import base64
    try:
        return base64.b64decode(value, validate=True).decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError):
        return ""


def database_port(port):
    """(host port, container port) of a database that is published on every interface."""
    if isinstance(port, dict):
        host, target, address = str(port.get("published") or ""), str(port.get("target") or ""), str(port.get("host_ip") or "")
    else:
        parts = str(port).split("/")[0].split(":")
        host, target, address = (parts[-2], parts[-1], ":".join(parts[:-2])) if len(parts) > 1 else ("", "", "")
    if not host.isdigit() or address not in ("", "0.0.0.0", "[::]", "::"):
        return None
    return (host, target) if target in ("5432", "3306", "6379", "27017", "9200", "1433", "11211", "5984", "8086", "7687", "9042") else None


def find_line(lines, needle, start):
    for number in range(max(start, 1), len(lines) + 1):
        if needle in lines[number - 1]:
            return number
    return start


def posix(path):
    """A relative path with `..` resolved, or None when it leaves the project."""
    out = []
    for part in PurePosixPath(path).parts:
        if part == "..":
            if not out:
                return None
            out.pop()
        elif part not in (".", "/"):
            out.append(part)
    return "/".join(out) or "."


def docker_ignored(path, rules):
    """https://docs.docker.com/build/building/context/#dockerignore-files : the last matching line decides."""
    ignored, parts = False, path.split("/")
    prefixes = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    for rule in rules:
        keep = rule.startswith("!")
        pattern = rule.lstrip("!").strip().strip("/")
        pattern = re.sub(r"^\./", "", pattern) or "*"
        out, at = "", 0
        while at < len(pattern):
            char = pattern[at]
            if pattern.startswith("**/", at):
                out, at = out + "(?:.*/)?", at + 3
                continue
            if pattern.startswith("**", at):
                out, at = out + ".*", at + 2
                continue
            out += "[^/]*" if char == "*" else "[^/]" if char == "?" else char if char in "[]" else re.escape(char)
            at += 1
        try:
            if any(re.fullmatch(out, p) for p in prefixes):
                ignored = not keep
        except re.error:
            continue
    return ignored


# ---- finding the files

def is_dockerfile(name):
    base = name.rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"(?:Docker|Container)file(?:[.-][\w.-]+)?|[\w.-]+\.(?:[Dd]ocker|[Cc]ontainer)file", base)) and not base.endswith((".dockerignore", ".md", ".j2", ".tmpl", ".template", ".tpl", ".erb", ".in", ".sh", ".py", ".txt"))


def is_compose(name):
    return bool(re.fullmatch(r"(?:docker-)?compose(?:[.-][\w.-]+)?\.ya?ml|[\w.-]*docker-compose[\w.-]*\.ya?ml", name.rsplit("/", 1)[-1]))


def without_crds(text):
    """The text with CustomResourceDefinition documents blanked. They hold no rule of ours and can be 100,000 lines long."""
    if not re.search(r"^kind:\s*[\"']?CustomResourceDefinition", text, re.M):
        return text
    parts = re.split(r"(^---.*$)", text, flags=re.M)
    return "".join("\n" * p.count("\n") if re.search(r"^kind:\s*[\"']?CustomResourceDefinition\b", p, re.M) else p for p in parts)


def looks_like_manifest(text):
    return bool(re.search(r"^(?:- )?\s*[\"']?apiVersion[\"']?:", text, re.M) and re.search(r"^(?:- )?\s*[\"']?kind[\"']?:", text, re.M))


def read_project(audit, report, root, only, exclude):
    """Reads the files of a project folder and applies all rules."""
    everything = apei_report.walk(root)
    audit.tracked, audit.names = everything, {}
    for name in everything:
        audit.names.setdefault(name.rsplit("/", 1)[-1], []).append(name)
    inside = [n for n in everything if only is None or any(o in (".", n) or n.startswith(o + "/") for o in only)]
    inside = [n for n in inside if not (exclude and re.search(exclude, n))]
    names = [n for n in inside if only is not None or not FIXTURES.search(n)]
    charts = {n.rsplit("/", 1)[0] if "/" in n else "" for n in everything if n.rsplit("/", 1)[-1] == "Chart.yaml"}
    templates, dockerfiles = {}, []
    for name in names:
        chart = next((c for c in charts if name.startswith((c + "/" if c else "") + "templates/")), None)
        if chart is not None:
            templates[chart] = templates.get(chart, 0) + name.endswith((".yaml", ".yml"))
        elif is_dockerfile(name):
            dockerfiles.append(name)
        elif name.endswith((".yaml", ".yml")) and not name.startswith(".github/"):
            text = apei_report.read_text(root / name)
            if text is None or not (is_compose(name) or looks_like_manifest(text) or name.endswith(("kustomization.yaml", "kustomization.yml"))):
                continue
            try:
                documents = apei_yaml.load_all(without_crds(text))
            except apei_yaml.YamlError as error:
                template = re.search(r"\{\{|\{%|<%|\$\{\w+\}", text)
                report.skip(name, f"{'a template; render it first' if template else 'YAML'} ({error})")
                audit.unread.add(PurePosixPath(name).parent)
                continue
            if is_compose(name):
                for document in documents:
                    audit.compose(name, text, document)
            elif name.endswith(("kustomization.yaml", "kustomization.yml")):
                for document in documents:
                    audit.kustomization(name, mapping(document))
            else:
                audit.manifests(name, text, documents)
    for name in dockerfiles:
        text = apei_report.read_text(root / name)
        if text is None:
            report.skip(name, "unreadable")
        else:
            audit.dockerfile(name, text)
    audit.cluster()
    for chart, count in sorted(templates.items()):
        if count:
            report.skip(f"{chart + '/' if chart else ''}templates", f"{count} Helm template(s); run `helm template {chart or '.'} | python3 check_containers.py -`")
    chosen_names = set(names)
    left_out = sum(is_dockerfile(n) or is_compose(n) for n in inside if n not in chosen_names)
    if left_out:
        report.note(f"{left_out} file(s) in test fixture folders were left out; name the folder to check them.")


def main():
    parser = argparse.ArgumentParser(description="Checks Dockerfiles, compose files, and Kubernetes manifests: root users, secrets in images, floating tags, missing probes and resources, and Services that select nothing.")
    parser.add_argument("path", nargs="*", default=["."], help="project folder, or folders and files in it; - reads manifests from standard input (default: .)")
    parser.add_argument("--base", help="report findings on lines added since this branch or commit, and HIGH ones that the change causes on older lines")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("container-check")
    root, only = Path("."), None
    if args.path != ["-"]:
        missing = [p for p in args.path if not Path(p).exists()]
        for path in missing:
            report.skip(path, "no such file or folder")
        chosen = [Path(p) for p in args.path if p not in missing]
        if not chosen:
            return report.finish(args)
        if len(chosen) == 1 and chosen[0].is_dir():
            root = chosen[0]
        else:
            top = apei_report.git(chosen[0] if chosen[0].is_dir() else chosen[0].parent, "rev-parse", "--show-toplevel")
            root = Path(top.strip()) if top else (chosen[0] if chosen[0].is_dir() else chosen[0].parent)
            try:
                only = [p.resolve().relative_to(root.resolve()).as_posix() for p in chosen]
            except ValueError:
                report.skip(args.path[0], "the paths are not in one project")
                return report.finish(args)
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
    audit = Audit(report, root, added)
    if args.path == ["-"]:
        audit.tracked, audit.names = [], {}
        text = sys.stdin.read()
        try:
            audit.manifests("standard input", text, apei_yaml.load_all(without_crds(text)))
        except apei_yaml.YamlError as error:
            report.skip("standard input", f"YAML: {error}")
        audit.cluster()
        return report.finish(args)

    read_project(audit, report, root, only, args.exclude)
    if args.base:
        def judge(folder):
            scratch = apei_report.Report("before")
            before = Audit(scratch, folder, {})
            read_project(before, scratch, folder, only, args.exclude)
            return before.dropped
        base_tree.add_caused(report, root, args.base, audit.dropped, re.compile(r"\.ya?ml$|(?i:dockerfile|containerfile)|\.dockerignore$"), judge)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
