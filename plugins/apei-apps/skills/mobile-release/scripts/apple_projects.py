"""iOS projects whose .xcodeproj is not in the repository: XcodeGen, Tuist, or only an Info.plist."""

import plistlib
import re

import apei_code
import apei_yaml
from app_files import Target

KEY = re.compile(r"^(NS\w+UsageDescription|ITSAppUsesNonExemptEncryption|UILaunch\w+|UIBackgroundModes|GADApplicationIdentifier)$")
NOT_AN_APP = re.compile(r"(?i)(^|/)[\w .-]*(tests?|testhelpers|mocks?|extension|widget|action|share|watch\w*|macos|osx|mac|tvos|intents?|pods|carthage)[\w .-]*/|(^|/)(sourcepackages|deriveddata|\.build)/")


def spec_projects(files, names, report, make):
    """Projects read from the files that a generator turns into an .xcodeproj. `make` is the class Project of apple_rules."""
    found = {}
    for path in names:
        folder, _, name = path.rpartition("/")
        if re.fullmatch(r"project[\w.-]*\.ya?ml", name) and not apei_code.TEST_PATH.search(path) and re.search(r"(?m)^(targets|include):", files.text(path) or ""):
            if any(n.startswith(f"{folder}/" if folder else "") and re.fullmatch(r"[^/]+\.xcodeproj/project\.pbxproj", n[len(folder) + 1 if folder else 0:]) for n in names):
                continue  # the generated project is here and was read
            try:
                xcodegen(files, path, folder, found, make)
            except apei_yaml.YamlError as error:
                report.skip(path, f"the XcodeGen file cannot be read ({error})")
    tuist = [n for n in names if n.rsplit("/", 1)[-1] == "Project.swift" and "ProjectDescription" in (files.text(n) or "")]
    if tuist:
        one_tuist(files, names, tuist, found, make)
    return list(found.values())


def xcodegen(files, path, folder, found, make):
    data = apei_yaml.load(files.text(path) or "")
    if not isinstance(data, dict):
        return
    parts = [data]
    for item in data.get("include") or [] if isinstance(data.get("include"), (list, str)) else []:
        name = item.get("path") if isinstance(item, dict) else item
        text = files.text(files.join(folder, str(name)))
        if text:
            try:
                more = apei_yaml.load(text)
            except apei_yaml.YamlError:
                continue
            parts.append(more if isinstance(more, dict) else {})
    options = [as_dict(p.get("options")) for p in parts]
    shared = {}
    for part in reversed(parts):
        shared.update(plain(part.get("settings")))
    lowest = next((v for v in (for_ios(o.get("deploymentTarget"), False) for o in options) if v), None)
    for name, item in {k: v for p in parts for k, v in as_dict(p.get("targets")).items()}.items():
        if not isinstance(item, dict) or item.get("type") != "application":
            continue
        platforms = item.get("platform") or item.get("supportedDestinations") or ""
        if "iOS" not in (platforms if isinstance(platforms, list) else [str(platforms)]) and str(platforms) != "auto":
            continue
        project = found.get(folder) or make(folder, path)
        found[folder] = project
        project.from_spec, project.text = True, project.text or files.text(path) or ""
        settings = {**shared, **plain(item.get("settings"))}
        target = for_ios(item.get("deploymentTarget"), True) or settings.get("IPHONEOS_DEPLOYMENT_TARGET") or lowest
        merged = {**settings, "SDKROOT": "iphoneos", "SUPPORTED_PLATFORMS": "iphoneos"}
        if target:
            merged["IPHONEOS_DEPLOYMENT_TARGET"] = str(target)
        project.targets.append(Target(str(name), "app", [("Release", merged, False)]))
        project.keys.update({k[14:]: v for k, v in merged.items() if k.startswith("INFOPLIST_KEY_")})
        properties = as_dict(as_dict(item.get("info")).get("properties"))
        project.keys.update(properties)
        project.complete = project.complete or bool(properties) or str(settings.get("GENERATE_INFOPLIST_FILE", "")).upper() in ("YES", "TRUE")


def one_tuist(files, names, manifests, found, make):
    """All Project.swift files as one project: Tuist splits an app into many of them."""
    folders = [n.rpartition("/")[0].split("/") for n in manifests]
    common = []
    for parts in zip(*folders):
        if len(set(parts)) > 1:
            break
        common.append(parts[0])
    folder = "/".join(common)
    manifest = next((n for n in manifests if re.search(r"product:\s*\.app\b", files.text(n) or "")), None)
    if folder in found or manifest is None:
        return
    project = make(folder, manifest)
    project.from_spec, project.text = True, files.text(manifest) or ""
    lowest = None
    for name in names:
        if name not in manifests and "ProjectDescriptionHelpers/" not in name or not name.endswith(".swift"):
            continue
        tokens = apei_code.tokenize(files.text(name) or "", "swift")
        for i, token in enumerate(tokens):
            if token.kind == "string" and KEY.match(token.text.strip('"')) and i + 2 < len(tokens) and tokens[i + 1].text == ":":
                value = next((t.text.strip('"') for t in tokens[i + 2:i + 9] if t.kind == "string"), "set")
                project.keys[token.text.strip('"')] = value
                project.complete = True
            elif token.text == "iOS" and i + 2 < len(tokens) and tokens[i + 1].text == "(":
                version = next((t.text.strip('"') for t in tokens[i + 2:i + 5] if t.kind == "string"), "")
                if re.match(r"\d+(\.\d+)*$", version):
                    lowest = lowest or version
    settings = {"SDKROOT": "iphoneos", "SUPPORTED_PLATFORMS": "iphoneos"}
    if lowest:
        settings["IPHONEOS_DEPLOYMENT_TARGET"] = lowest
    project.targets.append(Target("the app", "app", [("Release", settings, False)]))
    found[folder] = project


def loose_projects(files, names, report, projects, make):
    """The Info.plist of an app that belongs to no project: what stands in the files is checked, and the rest is named."""
    owned = [p.folder for p in projects]

    def free(path):
        return not any(not f or path.startswith(f + "/") for f in owned) and not NOT_AN_APP.search(path) and not apei_code.TEST_PATH.search(path)
    lists = []
    for path in names:
        if path.endswith("Info.plist") and free(path):
            try:
                value = plistlib.loads((files.root / path).read_bytes())
            except Exception:  # apple_rules reads it again and says so
                continue
            if isinstance(value, dict) and {"LSRequiresIPhoneOS", "UILaunchStoryboardName", "UIApplicationSceneManifest", "UILaunchScreen", "UISupportedInterfaceOrientations"} & set(value) and "NSExtension" not in value:
                lists.append(path)
    result = []
    for path in lists:
        folder = "" if len(lists) == 1 and not projects else re.sub(r"(^|/)(Resources?|Support(ing Files)?|Info|Config\w*)$", "", path.rpartition("/")[0], flags=re.I)
        project = make(folder, path)
        project.from_spec, project.text = True, files.text(path) or ""
        project.targets.append(Target("the app", "app", [("Release", {"SDKROOT": "iphoneos", "SUPPORTED_PLATFORMS": "iphoneos"}, False)]))
        result.append(project)
        report.skip(path, "there is no Xcode project for this Info.plist, so the deployment target and the build settings were not checked. Generate the project first, then run this again")
    if not lists and "expo" not in files.package_names:
        package = [n.rpartition("/")[0] for n in names if n.endswith("Package.swift")]
        for path in names:
            if path.endswith(".swift") and free(path) and not any(not f or path.startswith(f + "/") for f in package):
                text = files.text(path) or ""
                if re.search(r"(?m)^\s*(@main|@UIApplicationMain)\b", text) and re.search(r"\bimport UIKit\b|UIApplicationDelegate", text):
                    report.skip(path, "this is an iOS app, but no Xcode project, project.yml, or Info.plist is here, so nothing about it was checked. Generate the project first")
                    break
    return result


def plain(settings):
    """XcodeGen writes settings directly, or under `base`."""
    settings = as_dict(settings)
    settings = as_dict(settings.get("base")) or {k: v for k, v in settings.items() if k not in ("configs", "groups")}
    return {str(k): "YES" if v is True else "NO" if v is False else str(v) for k, v in settings.items() if not isinstance(v, (dict, list))}


def for_ios(value, bare):
    return as_dict(value).get("iOS") if isinstance(value, dict) else value if bare else None


def as_dict(value):
    return value if isinstance(value, dict) else {}
