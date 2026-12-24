"""Asks each public registry about one package. Used by check_deps.py. Standard library only.

A lookup returns None when the registry says that the name does not exist, or a dictionary with
`created` (ISO date or None), `releases` (count), and, when they apply, `missing_version`, `removed_on`,
`unpublished`, `placeholder`, `quarantined`, `deprecated`, and `install_scripts`. Where the registry says so,
also `latest` (a version), `text` (the package's own summary), `address` (True when it names a project page,
None when the registry does not tell), and `licenses` (a list of names; None when the registry does not tell).
Any other answer raises, because "could not ask" must never read as "fine".

Some registries need one more request for the last three. It is made for packages with at most two releases,
where the answer decides something, and for every package when `dep.licenses_wanted` is set.
"""

import email.utils
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree

AGENT = "dependency-check-script"
LIMIT = 60_000_000
HOSTS = {"npm": "registry.npmjs.org", "pypi": "pypi.org", "crates": "index.crates.io", "go": "proxy.golang.org", "gem": "rubygems.org",
         "composer": "repo.packagist.org", "nuget": "api.nuget.org", "pub": "pub.dev", "hex": "hex.pm", "maven": "repo1.maven.org"}
TITLES = {"npm": "npm", "pypi": "PyPI", "crates": "crates.io", "go": "the Go module proxy", "gem": "RubyGems", "composer": "Packagist",
          "nuget": "NuGet", "pub": "pub.dev", "hex": "Hex", "maven": "Maven Central"}


def request(url, accept="application/json", data=None, method=None, timeout=20):
    """(body, headers), or None for a definite 404 or 410. Waits once or twice when the registry asks for it."""
    for attempt in range(3):
        call = urllib.request.Request(url, data=data, method=method, headers={
            "User-Agent": AGENT, "Accept": accept, "Accept-Encoding": "gzip", **({"Content-Type": "application/json"} if data else {})})
        try:
            with urllib.request.urlopen(call, timeout=timeout) as response:
                body = response.read(LIMIT + 1)
                if len(body) > LIMIT:
                    raise ValueError("the answer is too large")
                if response.headers.get("Content-Encoding") == "gzip" and body:
                    body = gzip.decompress(body)
                return body, response.headers
        except urllib.error.HTTPError as error:
            if error.code in (404, 410):
                return None
            wait = error.headers.get("Retry-After") or str(2 ** attempt)
            if error.code not in (429, 502, 503, 504) or attempt == 2 or not wait.isdigit() or int(wait) > 10:
                raise
            time.sleep(int(wait))


def fetch(url, accept="application/json", **options):
    answer = request(url, accept, **options)
    return None if answer is None else json.loads(answer[0])


def quoted(name, safe=""):
    return urllib.parse.quote(name, safe=safe)


# --- Versions --------------------------------------------------------------------

EXACT = {
    "npm": r"^=?\s*v?(\d+\.\d+\.\d+[\w.+-]*)$", "pypi": r"^={2,3}\s*([\w.!+-]+)$", "crates": r"^=\s*(\d+\.\d+\.\d+[\w.+-]*)$",
    "go": r"^(v\d+\.\d+\.\d+[\w.+-]*)$", "gem": r"^=?\s*(\d+(?:\.\w+)*)$", "composer": r"^=?\s*v?(\d+(?:\.\d+){1,3}(?:-?(?:alpha|beta|RC|a|b|p|patch)[.\d]*)?)$",
    "nuget": r"^\[?\s*(\d+(?:\.\d+){1,3}(?:-[\w.-]+)?(?:\+[\w.-]+)?)\s*\]?$", "pub": r"^(\d+\.\d+\.\d+[\w.+-]*)$",
    "hex": r"^(?:==\s*)?(\d+\.\d+\.\d+[\w.+-]*)$", "maven": r"^\[?\s*(\d[\w.-]*|[A-Za-z][\w-]*\.[\w.-]*\d[\w.-]*)\s*\]?$",
}


def exact_version(ecosystem, spec):
    match = re.match(EXACT[ecosystem], spec.strip(), re.I if ecosystem == "composer" else 0)
    return match.group(1) if match else None


def canonical(ecosystem, version):
    """Two spellings of one version give the same text."""
    version = version.strip()
    if ecosystem == "pypi":
        version = re.sub(r"[-_.]?(a|b|rc|post|dev)(?:lpha|eta)?[-_.]?(?=\d)", r"\1", version.lower().lstrip("v"))
        return re.sub(r"(\.0+)+(?=$|[a-z+])", "", version)
    if ecosystem in ("nuget", "composer"):
        version = version.lower().lstrip("v").split("+")[0]
        numbers, dash, rest = version.partition("-")
        return re.sub(r"(\.0+)+$", "", re.sub(r"\.0+(?=\d)", ".", numbers)) + dash + rest.replace(".", "")
    if ecosystem in ("npm", "crates"):  # "1.2.3+spec-1.1.0": the part after the plus is no part of the version
        return version.split("+")[0]
    return re.sub(r"(\.0+)+$", "", version) if ecosystem == "gem" else version


def find(ecosystem, wanted, versions):
    return next((v for v in versions if canonical(ecosystem, v) == canonical(ecosystem, wanted)), None) if wanted else None


def wants_details(dep, releases):
    return releases <= 2 or getattr(dep, "licenses_wanted", False)


def named_licenses(value):
    """npm and Composer write a text, an object, or a list of either."""
    found = [item.get("type") or item.get("name") if isinstance(item, dict) else item for item in (value if isinstance(value, list) else [value])]
    return [" ".join(str(item).split()) for item in found if item]


def summary(ecosystem, dep, versions, created=None, **more):
    wanted = exact_version(ecosystem, dep.spec)
    return {"created": created, "releases": len(versions), "missing_version": wanted if wanted and not find(ecosystem, wanted, versions) else None, **more}


# --- Registries ------------------------------------------------------------------

def lookup_npm(dep):
    data = fetch("https://registry.npmjs.org/" + quoted(dep.name, safe="@"))
    if data is None:
        return None
    versions, times = data.get("versions") or {}, data.get("time") or {}
    if not versions:
        gone = times.get("unpublished")
        return {"unpublished": True, "removed_on": gone.get("time") if isinstance(gone, dict) else None}
    wanted = exact_version("npm", dep.spec)
    latest = (data.get("dist-tags") or {}).get("latest") or ""
    chosen = versions.get(wanted or latest, {})
    scripts = chosen.get("scripts") or {}
    info = summary("npm", dep, versions, times.get("created"), deprecated=chosen.get("deprecated") if isinstance(chosen.get("deprecated"), str) else None,
                   install_scripts=[name for name in ("preinstall", "install", "postinstall") if name in scripts], keeps_history=True)
    info.update(latest=latest, text=str(data.get("description") or chosen.get("description") or ""),
                address=any(source.get(key) for source in (data, chosen) for key in ("repository", "homepage", "bugs")),
                licenses=named_licenses(chosen.get("license") or chosen.get("licenses") or data.get("license")))
    if wanted and wanted not in versions and wanted in times:
        info["published_then_removed"] = times[wanted]
    if latest.endswith("-security"):
        text = str(data.get("description") or "")
        info["placeholder"] = "name" if re.search(r"not currently in use|hanging on to the package name", text) else "malware"
    return info


def lookup_pypi(dep):
    """The Simple API (PEP 691, PEP 700, PEP 792). The `releases` key of the older JSON API is deprecated."""
    name = re.sub(r"[-_.]+", "-", dep.name).lower()
    data = fetch(f"https://pypi.org/simple/{quoted(name)}/", "application/vnd.pypi.simple.v1+json")
    if data is None:
        return None
    files = data.get("files") or []
    by_version = {}
    for item in files:
        base = re.sub(r"\.(tar\.\w+|zip|whl|egg|exe|tgz|msi|rpm|dmg)$", "", item.get("filename", ""))
        parts = base.split("-")
        version = parts[1] if item.get("filename", "").endswith((".whl", ".egg")) and len(parts) > 1 else parts[-1]
        by_version.setdefault(canonical("pypi", version), []).append(item)
    versions = data.get("versions") or list(by_version)
    wanted = exact_version("pypi", dep.spec) if "*" not in dep.spec else None
    uploads = [item["upload-time"] for item in files if item.get("upload-time")]
    info = summary("pypi", dep, versions, min(uploads) if uploads else None)
    status = data.get("project-status") or {}
    if status.get("status") == "quarantined":
        info["quarantined"] = True
    elif status.get("status") in ("archived", "deprecated"):
        info["deprecated"] = f"the project is marked {status['status']}" + (f": {status['reason']}" if status.get("reason") else "")
    chosen = by_version.get(canonical("pypi", wanted), []) if wanted else []
    if chosen and all(item.get("yanked") for item in chosen):
        reason = next((item["yanked"] for item in chosen if isinstance(item["yanked"], str)), "")
        info["deprecated"] = "this release was yanked" + (f": {reason}" if reason else "")
    if not versions and not files:
        info["unpublished"] = not info.get("quarantined")
    elif wants_details(dep, len(versions)):
        version = f"/{quoted(wanted)}" if wanted and not info["missing_version"] else ""
        about = (fetch(f"https://pypi.org/pypi/{quoted(name)}{version}/json") or {}).get("info")
        if isinstance(about, dict):
            urls = [about.get(key) for key in ("project_urls", "home_page", "download_url")]
            info.update(text=str(about.get("summary") or ""), address=any(urls), licenses=pypi_licenses(about))
    info["latest"] = versions[-1] if versions else None
    return info


def pypi_licenses(about):
    """The SPDX expression of PEP 639, else the classifiers, else the free text, which can be a whole license."""
    if about.get("license_expression"):
        return [str(about["license_expression"])]
    named = [str(c).rsplit(" :: ", 1)[-1] for c in about.get("classifiers") or [] if str(c).startswith("License :: ") and not str(c).endswith(":: OSI Approved")]
    text = str(about.get("license") or "").strip()
    if not named and not text and about.get("license_files"):
        return [f"see {about['license_files'][0]}"]
    return named or ([" ".join(text.split("\n")[0].split())[:80]] if text and text.upper() not in ("UNKNOWN", "NONE") else [])


def lookup_crates(dep):
    """The sparse index. The web API behind crates.io limits automated clients to one request a second."""
    lower = dep.name.lower()
    for name in dict.fromkeys((lower, lower.replace("_", "-"), lower.replace("-", "_"))):
        folder = {1: "1", 2: "2", 3: f"3/{name[0]}"}.get(len(name), f"{name[:2]}/{name[2:4]}")
        answer = request(f"https://index.crates.io/{folder}/{quoted(name)}", "text/plain")
        if answer:
            break
    else:
        return None
    rows = [json.loads(line) for line in answer[0].decode("utf-8").splitlines() if line.strip()]
    times = [row["pubtime"] for row in rows if row.get("pubtime")]
    wanted = exact_version("crates", dep.spec)
    yanked = {row["vers"].split("+")[0] for row in rows if row.get("yanked")}
    return summary("crates", dep, [row["vers"].split("+")[0] for row in rows], min(times) if times else None,
                   deprecated="this release was yanked" if wanted and wanted.split("+")[0] in yanked else "every release was yanked" if len(yanked) == len(rows) else None)


def go_path(text):
    return quoted(re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), text), safe="/!")


def lookup_go(dep):
    base = f"https://proxy.golang.org/{go_path(dep.name)}/"
    answer = request(base + "@v/list", "text/plain")
    versions = answer[0].decode("utf-8").split() if answer else []
    wanted = exact_version("go", dep.spec)
    info = {"created": None, "releases": len(versions), "missing_version": None}
    if wanted and wanted not in versions:  # pseudo-versions are never listed
        if request(f"{base}@v/{go_path(wanted)}.info") is None:
            if not versions and request(base + "@latest") is None:
                return None
            info["missing_version"] = wanted
    elif not versions and request(base + "@latest") is None:
        return None
    if versions and len(versions) <= 10:
        times = [fetch(f"{base}@v/{go_path(v)}.info") for v in versions[:10]]
        stamp = re.search(r"[.-](\d{4})(\d\d)(\d\d)\d{6}-[0-9a-f]{12}$", wanted or "")
        older = ["{}-{}-{}T00:00:00Z".format(*stamp.groups())] if stamp else []  # a commit can be older than the first tag
        info["created"] = min([t["Time"] for t in times if t and t.get("Time")] + older, default=None)
    return info


def lookup_gem(dep):
    data = fetch(f"https://rubygems.org/api/v1/versions/{quoted(dep.name)}.json")
    if not data:
        return None
    versions = {row["number"] for row in data}
    info = summary("gem", dep, sorted(versions), min((row["created_at"] for row in data if row.get("created_at")), default=None))
    wanted = find("gem", exact_version("gem", dep.spec), versions)
    chosen = next((row for row in data if row["number"] == wanted), data[0])
    info.update(latest=next((row["number"] for row in data if not row.get("prerelease")), data[0]["number"]),
                text=str(chosen.get("summary") or ""), licenses=named_licenses(chosen.get("licenses") or []))
    if len(versions) <= 2:  # the list of versions leaves out the home page
        about = fetch(f"https://rubygems.org/api/v1/gems/{quoted(dep.name)}.json")
        info["address"] = None if about is None else any(about.get(key) for key in ("homepage_uri", "source_code_uri", "bug_tracker_uri", "documentation_uri"))
    return info


def lookup_composer(dep):
    name = dep.name.lower()
    data = fetch(f"https://repo.packagist.org/p2/{quoted(name, safe='/')}.json")
    if data is None:
        return None
    rows = table_rows = (data.get("packages") or {}).get(name) or []
    development = []
    if not rows:  # only branches, no tagged release
        development = ((fetch(f"https://repo.packagist.org/p2/{quoted(name, safe='/')}~dev.json") or {}).get("packages") or {}).get(name) or []
        table_rows = development
    abandoned = table_rows[0].get("abandoned") if table_rows else None
    times = [row.get("published-time") or row.get("time") for row in table_rows]
    info = summary("composer", dep, [row["version"] for row in rows], min(filter(None, times), default=None))
    if table_rows:  # the first row is complete, the later ones hold only what differs
        first = table_rows[0]
        info.update(latest=first.get("version"), text=str(first.get("description") or ""), licenses=named_licenses(first.get("license") or []),
                    address=True)  # Packagist takes a package only from a source repository
    if abandoned:
        info["deprecated"] = "the package is abandoned" + (f"; its author suggests {abandoned}" if isinstance(abandoned, str) else "")
    return info


def lookup_nuget(dep):
    name = quoted(dep.name.lower())
    data = fetch(f"https://api.nuget.org/v3-flatcontainer/{name}/index.json")
    if data is None:
        return None
    versions = data.get("versions") or []
    info = summary("nuget", dep, versions)
    index = fetch(f"https://api.nuget.org/v3/registration5-gz-semver2/{name}/index.json") or {}
    pages = index.get("items") or []
    if pages and "items" not in pages[-1]:  # more than 127 versions: the pages are separate documents
        pages = [fetch(pages[-1]["@id"]) or {}]
    else:
        # An unlisted version has the year 1900 as its date.
        dates = [entry.get("published", "") for page in pages for leaf in page.get("items", []) for entry in [leaf.get("catalogEntry") or {}]]
        info["created"] = min((date for date in dates if date and not date.startswith("1900")), default=None)
    entries = [leaf["catalogEntry"] for page in pages for leaf in page.get("items", []) if isinstance(leaf.get("catalogEntry"), dict)]
    wanted = exact_version("nuget", dep.spec)
    match = find("nuget", wanted, [entry["version"] for entry in entries]) if wanted else None
    chosen = next((entry for entry in reversed(entries) if (entry["version"] == match if wanted else entry.get("listed", True))), {})
    if chosen:
        link = str(chosen.get("licenseUrl") or "")
        info.update(latest=versions[-1] if versions else None, text=str(chosen.get("description") or ""), address=bool(chosen.get("projectUrl")),
                    licenses=named_licenses(chosen.get("licenseExpression") or (f"see {link}" if link else [])))
    if chosen.get("deprecation"):
        note = chosen["deprecation"]
        other = (note.get("alternatePackage") or {}).get("id")
        info["deprecated"] = note.get("message") or f"deprecated ({', '.join(note.get('reasons', []))})" + (f"; use {other}" if other else "")
    return info


def lookup_pub(dep):
    data = fetch(f"https://pub.dev/api/packages/{quoted(dep.name)}", "application/vnd.pub.v2+json")
    if data is None:
        return None
    rows = data.get("versions") or []
    wanted = exact_version("pub", dep.spec)
    info = summary("pub", dep, [row["version"] for row in rows], min((row["published"] for row in rows if row.get("published")), default=None))
    about = (data.get("latest") or {}).get("pubspec") or {}
    info.update(latest=(data.get("latest") or {}).get("version"), text=str(about.get("description") or ""),
                address=any(about.get(key) for key in ("homepage", "repository", "issue_tracker", "documentation")) if about else None)
    if getattr(dep, "licenses_wanted", False):  # pub.dev reads the license file itself and answers with tags
        tags = (fetch(f"https://pub.dev/api/packages/{quoted(dep.name)}/score") or {}).get("tags") or []
        info["licenses"] = [tag[8:] for tag in tags if tag.startswith("license:") and tag not in ("license:osi-approved", "license:fsf-libre", "license:unknown")]
    if any(row["version"] == wanted and row.get("retracted") for row in rows):
        info["deprecated"] = "this release was retracted"
    elif data.get("isDiscontinued"):
        info["deprecated"] = "the package is discontinued" + (f"; replaced by {data['replacedBy']}" if data.get("replacedBy") else "")
    return info


def lookup_hex(dep):
    data = fetch(f"https://hex.pm/api/packages/{quoted(dep.name)}")
    if data is None:
        return None
    rows = data.get("releases") or []
    info = summary("hex", dep, [row["version"] for row in rows], data.get("inserted_at"))
    about = data.get("meta")
    if isinstance(about, dict):
        info.update(text=str(about.get("description") or ""), address=bool(about.get("links")), licenses=named_licenses(about.get("licenses") or []))
    info["latest"] = data.get("latest_stable_version")
    retired = (data.get("retirements") or {}).get(exact_version("hex", dep.spec) or data.get("latest_stable_version"))
    if retired:
        info["deprecated"] = f"this release is retired ({retired.get('reason')}): {retired.get('message') or 'no message'}"
    return info


def lookup_maven(dep):
    group, _, artifact = dep.name.partition(":")
    base = f"https://repo1.maven.org/maven2/{quoted(group.replace('.', '/'), safe='/')}/{quoted(artifact)}/"
    answer = request(base + "maven-metadata.xml", "application/xml")
    wanted = exact_version("maven", dep.spec)
    pom = lambda version: request(f"{base}{quoted(version)}/{quoted(artifact)}-{quoted(version)}.pom", "application/xml", method="HEAD")
    versions = []
    if answer:
        text = answer[0].decode("utf-8", "replace")
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ValueError("unexpected DTD in the answer")
        versions = [node.text for node in ElementTree.fromstring(text).iter("version") if node.text]
    info = {"created": None, "releases": len(versions), "missing_version": None}
    if wanted and wanted not in versions and not pom(wanted):  # the list can lack old releases
        if not answer:
            return None
        info["missing_version"] = wanted
    elif not answer and not wanted:
        return None
    if 0 < len(versions) <= 5:
        first = pom(versions[0])
        stamp = first and first[1].get("Last-Modified")
        if stamp:
            info["created"] = email.utils.parsedate_to_datetime(stamp).isoformat()
    return info


LOOKUP = {"npm": lookup_npm, "pypi": lookup_pypi, "crates": lookup_crates, "go": lookup_go, "gem": lookup_gem, "composer": lookup_composer,
          "nuget": lookup_nuget, "pub": lookup_pub, "hex": lookup_hex, "maven": lookup_maven}


# --- Known vulnerabilities (OSV) ---------------------------------------------------

OSV_NAMES = {"npm": "npm", "pypi": "PyPI", "crates": "crates.io", "go": "Go", "gem": "RubyGems", "composer": "Packagist", "nuget": "NuGet",
             "pub": "Pub", "hex": "Hex", "maven": "Maven"}
LEVELS = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}


def osv_query(deps):
    """{index of dep: [ids]} from the batch endpoint, following its page tokens.
    A query without a version is allowed; it answers with every record of the package."""
    found, queue = {}, [(i, None) for i in range(len(deps))]
    while queue:
        part, queue = queue[:500], queue[500:]
        queries = []
        for i, token in part:
            version = exact_version(deps[i].ecosystem, deps[i].spec)
            query = {"package": {"name": osv_name(deps[i]), "ecosystem": OSV_NAMES[deps[i].ecosystem]}}
            if version:
                query["version"] = version.lstrip("v") if deps[i].ecosystem == "go" else version
            queries.append({**query, "page_token": token} if token else query)
        answer = fetch("https://api.osv.dev/v1/querybatch", data=json.dumps({"queries": queries}).encode(), timeout=60)
        results = (answer or {}).get("results")
        if not isinstance(results, list) or len(results) != len(part):
            raise ValueError("unexpected answer from api.osv.dev")
        for (i, _), result in zip(part, results):
            found.setdefault(i, []).extend(v["id"] for v in (result or {}).get("vulns") or [])
            if (result or {}).get("next_page_token"):
                queue.append((i, result["next_page_token"]))
    return {i: ids for i, ids in found.items() if ids}


def osv_name(dep):
    return re.sub(r"[-_.]+", "-", dep.name).lower() if dep.ecosystem == "pypi" else dep.name


def osv_record(identifier):
    record = fetch(f"https://api.osv.dev/v1/vulns/{quoted(identifier)}")
    if record is None:
        raise ValueError(f"{identifier} is not on api.osv.dev")
    return record


def malicious_versions(record, dep):
    """The versions of the package that a malware record names, or None when it means all of them."""
    named = set()
    for affected in record.get("affected") or []:
        if str((affected.get("package") or {}).get("name", "")).lower() != osv_name(dep).lower():
            continue
        for span in affected.get("ranges") or []:
            events = span.get("events") or []
            if span.get("type") != "GIT" and any(event.get("introduced") == "0" for event in events) and not any("fixed" in event or "last_affected" in event for event in events):
                return None
        named.update(affected.get("versions") or [])
    return named


def version_key(version):
    """Orders versions of one package. Good enough to pick the nearest fix, not a full comparison for each ecosystem."""
    main, _, tail = version.lstrip("vV").split("+")[0].partition("-")
    match = re.match(r"([\d.]*)(.*)$", main)
    numbers = tuple(int(n) for n in match.group(1).split(".") if n)
    while numbers and numbers[-1] == 0:
        numbers = numbers[:-1]
    suffix = (match.group(2) or tail).lower()
    before = re.match(r"\.?-?(a|b|rc|alpha|beta|dev|pre|next|canary|m\d|snapshot|\d)", suffix)
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"\d+|[a-z]+", suffix))
    return (numbers, 0 if before else 1, parts)


def nearest_fix(record, dep):
    """The lowest fixed version above the used one, in the range that contains it, or None."""
    used, fixes = version_key(exact_version(dep.ecosystem, dep.spec)), []
    for affected in record.get("affected") or []:
        package = affected.get("package") or {}
        if str(package.get("name", "")).lower() != osv_name(dep).lower():
            continue
        for span in affected.get("ranges") or []:
            if span.get("type") == "GIT":
                continue
            start = None
            for event in span.get("events") or []:
                if "introduced" in event:
                    start = event["introduced"]
                elif "fixed" in event and start is not None and version_key(start) <= used < version_key(event["fixed"]):
                    fixes.append(event["fixed"])
    return min(fixes, key=version_key) if fixes else None


def severity_level(record):
    """0 when the record states no severity."""
    text = str((record.get("database_specific") or {}).get("severity") or "").upper()
    if text in LEVELS:
        return LEVELS[text]
    scores = [LEVELS.get(str((a.get("database_specific") or {}).get("severity") or (a.get("ecosystem_specific") or {}).get("severity") or "").upper(), 0)
              for a in record.get("affected") or []]
    return max(scores, default=0)
