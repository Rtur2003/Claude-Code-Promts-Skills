"""Rules about protection that is taken away: deletion guards, access rules, pod security, probes, and workflow permissions."""

import re
from collections import Counter

from diff_model import CI_PATH, HIGH, MEDIUM, indent, is_prose, is_test_file

# (setting, value that protects, files, what is lost). The value may be quoted and may follow ":" or "=".
CONFIG = r"\.(tf|hcl|ya?ml|json|tpl|bicep|jsonnet)$"
CODE = r"\.(tf|hcl|ya?ml|json|tpl|bicep|jsonnet|tsx?|m?js|py|go|cs|java)$"
SETTINGS = [(key, re.compile(value, re.I), re.compile(files), why) for key, value, files, why in [
    ("prevent_destroy", r"true", CONFIG, "Terraform may now destroy this resource"),
    (r"(enable_)?deletion_protection(_enabled)?|[dD]eletionProtection(Enabled)?", r"true|enabled|active", CODE, "this resource can now be deleted"),
    (r"(enable)?_?[tT]ermination_?[pP]rotection|EnableTerminationProtection|disable_api_termination", r"true", CODE, "this resource can now be deleted"),
    (r"DeletionPolicy|UpdateReplacePolicy", r"Retain\w*|Snapshot", CONFIG, "the data is no longer kept when this resource goes"),
    (r"[rR]emoval_?[pP]olicy", r"(\w+\.)*RemovalPolicy\.(RETAIN\w*|SNAPSHOT)", CODE, "the data is no longer kept when this resource goes"),
    (r"skip_final_snapshot|force_destroy", r"false", CONFIG, "the data is no longer kept when this resource goes"),
    (r"purge_protection_enabled|soft_delete_enabled|point_in_time_recovery_enabled", r"true", CONFIG, "deleted data can no longer be brought back"),
    (r"storage_encrypted|encrypted|at_rest_encryption_enabled|transit_encryption_enabled|enable_key_rotation", r"true", CONFIG, "encryption is weaker than before"),
    (r"publicly_accessible|PubliclyAccessible", r"false", CONFIG, "this resource can now be reached from the internet"),
    (r"block_public_(acls|policy)|ignore_public_acls|restrict_public_buckets|[bB]lockPublic(Acls|Policy)|IgnorePublicAcls|RestrictPublicBuckets", r"true", CONFIG, "objects in this bucket can now be made public"),
    (r"runAsNonRoot|readOnlyRootFilesystem", r"true", CONFIG, "the container has more rights than before"),
    (r"allowPrivilegeEscalation|privileged|hostNetwork|hostPID|hostIPC", r"false", CONFIG, "the container has more rights than before"),
    (r"automountServiceAccountToken", r"false", CONFIG, "the pod now carries a credential for the cluster"),
    (r"persist-credentials", r"false", r"\.github/", "the checkout now leaves a token in the workspace"),
]]
SETTING = [(re.compile(rf"(?<![\w.-])[\"']?(?P<key>{key})[\"']?\s*(?:[:=]|=>)\s*(?P<value>[^\s,#}}][^,#}}]*)"), value, files, why) for key, value, files, why in SETTINGS]
DELETION = re.compile(r"destroy|deletion|termination|DeletionPolicy|removal|purge", re.I)
POD_KEYS = {"runAsNonRoot", "readOnlyRootFilesystem", "allowPrivilegeEscalation", "privileged"}
BLOCKS = re.compile(r"^\s*(-\s*)?(?P<key>livenessProbe|readinessProbe|startupProbe|securityContext)\s*:")
LESS_CRITICAL = re.compile(r"(^|/)(examples?|samples?|dev|test|tests|sandbox|playground|demo|docs?)/", re.I)

RLS_OFF = re.compile(r"\balter\s+table\s+(if\s+exists\s+)?(only\s+)?(?P<table>[\w.\"]+)\s+(disable|no\s+force)\s+row\s+level\s+security\b", re.I)
RLS_ON = re.compile(r"\balter\s+table\s+(if\s+exists\s+)?(only\s+)?(?P<table>[\w.\"]+)\s+(enable|force)\s+row\s+level\s+security\b", re.I)
DROP_POLICY = re.compile(r"\bdrop\s+policy\s+(if\s+exists\s+)?(?P<name>\"[^\"]+\"|\w+)", re.I)
CREATE_POLICY = re.compile(r"\b(create|alter)\s+policy\s+(?P<name>\"[^\"]+\"|\w+)", re.I)
MIGRATION = re.compile(r"\.sql$|(^|/)(migrations?|migrate|alembic|versions)/.*\.(py|rb|ts|js|php|ex|exs|go|kt|java|cs)$")
ROLLBACK = re.compile(r"(^|[/._-])(down|rollback|undo|revert)([/._-]|$)", re.I)
ROLLBACK_BELOW = re.compile(r"^\s*(--\s*(\+goose|\+migrate)?\s*(down|rollback|undo)\b|def\s+(downgrade|down)\b|(async\s+)?(public\s+)?(function\s+)?down\s*\(|(exports|module\.exports)\.down\b)", re.I)
OPEN_RULE = re.compile(r"\ballow\s+[\w\s,]+:\s*if\s+true\b|[\"']\.(read|write)[\"']\s*:\s*([\"']true[\"']|true)")
RULE = re.compile(r"\ballow\s+[\w\s,]+:|[\"']\.(read|write)[\"']\s*:")

SCOPE = re.compile(r"^\s*(?P<scope>actions|artifact-metadata|attestations|checks|contents|deployments|discussions|id-token|issues|models|packages|pages|pull-requests|security-events|statuses)\s*:\s*(?P<level>read|write|none)\b")
PERMISSIONS = re.compile(r"^\s*[\"']?permissions[\"']?\s*:\s*(?P<value>[^#]*)")


def protections(added, everywhere, add):
    file = added.file
    if is_test_file(file):
        return
    if CI_PATH.search(file.path):
        permissions(added, add)
    if not file.created:
        settings(file, everywhere, add)
        blocks(file, add)
    if MIGRATION.search(file.path):
        row_level_security(added, everywhere, add)
    if re.search(r"\.rules(\.json)?$", file.path):
        for number, text in added.lines:
            if OPEN_RULE.search(text) and not is_prose(text) and any(RULE.search(old) and not OPEN_RULE.search(old) for _, old in file.removed):
                add(HIGH, "weakened-protection", file, number, "this rule had a condition and now lets everyone in", text)


def protecting(files):
    """How often the whole diff adds each protecting setting or statement, so that a move is not a loss."""
    found = Counter()
    for file in files:
        for _, text in file.added:
            for match, strong, _, _ in found_settings(file, text):
                found[match.group("key")] += strong
            for pattern, group in ((CREATE_POLICY, "name"), (RLS_ON, "table")):
                match = pattern.search(text)
                if match:
                    found[plain(match.group(group))] += 1
    return found


def plain(name):
    return name.replace('"', "").lower().removeprefix("public.")


def found_settings(file, text):
    if not is_prose(text):
        for pattern, strong, files, why in SETTING:
            if files.search(file.path):
                for match in pattern.finditer(text):
                    value = match.group("value").strip(" \"';")
                    yield match, bool(strong.fullmatch(value)), why, value


def settings(file, everywhere, add):
    lost, kept = {}, Counter()
    for number, text in file.removed:
        for match, strong, why, _ in found_settings(file, text):
            if strong:
                lost.setdefault(match.group("key"), []).append((number, text, why))
    weak = {}
    for number, text in file.added if lost else ():
        for match, strong, _, value in found_settings(file, text):
            if strong:
                kept[match.group("key")] += 1
            else:
                weak.setdefault(match.group("key"), []).append((number, text, value))
    minor, gone = LESS_CRITICAL.search(file.path), {number for number, _ in file.removed}
    for key, items in lost.items():
        items = items[kept[key]:]
        for number, text, why in items:
            if weak.get(key):
                new_number, new_text, value = weak[key].pop(0)
                fixed = re.fullmatch(r"true|false|\w+|[\w.]+\.\w+", value, re.I) and not re.match(r"(var|local|each|module|data|params?|props|this|self|config)\.|\$", value)
                add(HIGH if fixed and not minor else MEDIUM, "weakened-protection", file, new_number, f"{key} was switched to {value[:40]}: {why}", new_text)
                continue
            if key in POD_KEYS and any(n in gone and re.match(r"\s*(-\s*)?securityContext:", file.old[n]) for n in range(number - 12, number)):
                continue  # the removed block is reported as a whole
            stays = file.survives(number)
            if stays is False:
                if DELETION.search(key) and not everywhere[key] and not file.deleted:
                    add(MEDIUM, "weakened-protection", file, number, f"a resource with {key} was removed; confirm that its data may go", text)
            elif not everywhere[key]:
                serious = stays and DELETION.search(key) and not minor
                add(HIGH if serious else MEDIUM, "weakened-protection", file, number, f"{key} was removed: {why}", text)


def blocks(file, add):
    """Probes and securityContext that disappear while the container stays."""
    if not re.search(r"\.(ya?ml|tpl)$", file.path) or CI_PATH.search(file.path) or file.deleted:
        return
    back = Counter(match.group("key") for _, text in file.added if (match := BLOCKS.match(text)))
    for number, text in file.removed:
        match = BLOCKS.match(text)
        if not match or is_prose(text):
            continue
        if back[match.group("key")] > 0:
            back[match.group("key")] -= 1
        elif file.survives(number):
            what = "Kubernetes no longer notices when this container is not working" if "Probe" in match.group("key") else "the container runs with default rights again"
            add(MEDIUM, "weakened-protection", file, number, f"{match.group('key')} was removed: {what}", text)


def row_level_security(added, everywhere, add):
    file = added.file
    if ROLLBACK.search(file.path):
        return
    for number, text in added.lines:
        off, dropped = RLS_OFF.search(text), DROP_POLICY.search(text)
        if is_prose(text) or not (off or dropped):
            continue
        if any(ROLLBACK_BELOW.match(line) for _, line in added.near(number, -1)):
            continue
        if off and not everywhere[plain(off.group("table"))]:
            add(HIGH, "weakened-protection", file, number, "row level security is switched off, so every role with access to the table sees all rows", text)
        elif dropped and not everywhere[plain(dropped.group("name"))]:
            add(MEDIUM, "weakened-protection", file, number, "an access policy is dropped and this diff creates no other with its name; confirm who can read the table now", text)
    if not file.created and not file.deleted:
        for number, text in file.removed:
            match = RLS_ON.search(text)
            if match and not everywhere[plain(match.group("table"))]:
                name = re.escape(plain(match.group("table")))
                stays = any(re.search(rf"\bcreate\s+table\b.*\b{name}\b", line, re.I) for line in file.new.values())
                add(HIGH if stays else MEDIUM, "weakened-protection", file, number, "the statement that switches on row level security was removed", text)


def permissions(added, add):
    """Workflow permissions that grew. A new workflow is not a change of an existing one."""
    file = added.file
    if file.created or file.deleted:
        return
    level, reported = {}, set()
    for _, text in file.removed:
        match = SCOPE.match(text)
        if match:
            level.setdefault(match.group("scope"), match.group("level"))
    for number, text in added.lines:
        block, scope = PERMISSIONS.match(text), SCOPE.match(text)
        if block and "write-all" in block.group("value"):
            add(HIGH, "weakened-protection", file, number, "the workflow token can now write to everything in the repository; list only the scopes that the job needs", text)
        elif scope and scope.group("level") == "write" and level.get(scope.group("scope")) != "write":
            above = next((n for n, line in added.near(number, -1) if line.strip() and indent(line) < indent(text)), None)
            grown = scope.group("scope") in level
            if above is not None and not PERMISSIONS.match(file.new[above]) or not grown and (above is None or above in added.fresh):
                continue  # not a permissions block, or a new block that replaces the default
            if scope.group("scope") in reported:
                continue
            reported.add(scope.group("scope"))
            add(MEDIUM, "weakened-protection", file, number, f"the workflow token can now write to {scope.group('scope')}; confirm that the job needs it", text)
    gone = [(number, text) for number, text in file.removed if PERMISSIONS.match(text)]
    if gone and not any(PERMISSIONS.match(line) for line in file.new.values()) and file.survives(gone[0][0]) is not False:
        add(MEDIUM, "weakened-protection", file, gone[0][0], "the permissions block was removed, so the token gets the repository default, which may include write access", gone[0][1])
