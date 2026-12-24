# Registries: what each one is asked, and what it can tell

Read this when a finding surprises you, when a project uses a private registry, or before you extend the script.
Each registry was queried on 23 December 2026, and the answers compared with the documentation listed at the end. `api.osv.dev` could not be
reached from the machine where this was written, so `--osv` was built from its documentation and tested with stubbed answers.

| Prefix | Files read | Asked | What the registry cannot tell |
|---|---|---|---|
| `npm:` | `package.json` with `overrides` and `resolutions`, `pnpm-workspace.yaml`, `.yarnrc.yml` catalogs, `npm:` imports in `deno.json` | `registry.npmjs.org` | |
| `pypi:` | `requirements*.txt`, `constraints*.txt`, `requirements/*.txt` and what they include, `pyproject.toml` (PEP 621, dependency groups, uv, Poetry, PDM), `Pipfile`, `setup.cfg`, literal lists in `setup.py` | `pypi.org` (Simple API) | whether a missing version was deleted |
| `crates:` | `Cargo.toml` | `index.crates.io` | whether a missing version was deleted |
| `go:` | `go.mod`, direct requirements only | `proxy.golang.org` | whether a missing module is private |
| `gem:` | `Gemfile`, `*.gemspec` | `rubygems.org` | whether a missing version was yanked |
| `composer:` | `composer.json` | `repo.packagist.org` | whether a missing version was deleted |
| `nuget:` | `*.csproj`, `*.fsproj`, `*.vbproj`, `Directory.Packages.props`, `Directory.Build.props`, `packages.config` | `api.nuget.org` | |
| `pub:` | `pubspec.yaml` | `pub.dev` | whether a missing version was deleted |
| `hex:` | `mix.exs` | `hex.pm` | whether a missing version was deleted |
| `maven:` | `pom.xml`, `build.gradle`, `build.gradle.kts`, `*.versions.toml` | `repo1.maven.org` | when a package with more than five releases was first published |

For PyPI and RubyGems, a package with at most two releases costs one more request, for its summary and project page (`pypi.org/pypi/<name>/json`, `rubygems.org/api/v1/gems/<name>.json`). `--licenses` makes that request for every PyPI package, and asks pub.dev for its license tags. All hosts stay the same.

TOML files need Python 3.11 or newer. Lockfiles are not read.

## Only npm keeps a public history of removed versions

npm's `time` map still lists a version after it was taken down, so the script can say "published on this date, then removed". That is how
`chalk@5.6.1`, `debug@4.4.2`, and `event-stream@3.3.6` look today. The other registries answer the same for a version that never existed and for
one that was deleted because it was malicious. The message says so. Search the web for the name and the version before you call it a typo.

## Private registries

No name is sent when one of these replaces or extends the default registry with an address that is not a known public one:

| Ecosystem | Where it looks |
|---|---|
| npm | `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `bunfig.toml` in the project and the home folder, `npm_config_registry` |
| PyPI | `--index-url` and `--extra-index-url`, `[[tool.uv.index]]`, `uv.toml`, `[[tool.poetry.source]]`, PDM and Pipfile sources, `pip.conf`, `PIP_INDEX_URL`, `UV_INDEX_URL`, and related variables |
| Cargo | `[source.crates-io] replace-with`, `registry =` on a dependency |
| Go | `GOPRIVATE`, `GONOPROXY`, `GOPROXY`, also from `go env -w` |
| RubyGems | `source` in the `Gemfile`, for the whole file, a block, or one gem; Bundler mirrors |
| Composer | `repositories` of type `composer`, also in the user's configuration |
| NuGet | `nuget.config` with its source mapping, `RestoreSources` |
| Dart, Elixir | `hosted:`, `PUB_HOSTED_URL`; `organization:`, `repo:`, `HEX_MIRROR` |
| Maven, Gradle | `<repositories>`, `maven { url }`, mirrors in `~/.m2/settings.xml` |

When the setting assigns single names (an npm scope, a uv or Poetry source, a NuGet mapping), the other names are still checked. When it holds
for every name, nothing is sent, and the run ends with exit code 2 because it proved nothing. Two ways on:

- `--public 'django*'` sends the names you know to be public.
- `--private '*'` accepts the gap, for example in CI.

Some registries are public but have packages of their own: Google's Maven repository, the Gradle plugin portal, JitPack, the PyTorch index, WordPress
Packagist, and Drupal's. The script knows them but does not ask them. A name that the default registry lacks is then "not checked", not "not found".
Android projects therefore end with exit code 2 for `androidx.*` unless you pass `--private 'androidx.*'` and similar.

## Sources

Read on 23 December 2026:

- npm: [package metadata](https://github.com/npm/registry/blob/main/docs/responses/package-metadata.md)
- PyPI: [Index API](https://github.com/pypi/warehouse/blob/main/docs/user/api/index-api.md), and project status markers in [PEP 792](https://github.com/python/peps/blob/main/peps/pep-0792.rst). The `releases` key of the older JSON API is [deprecated](https://github.com/pypi/warehouse/blob/main/docs/user/api/json.md)
- Go: [module proxy protocol](https://github.com/golang/website/blob/master/_content/ref/mod.md)
- RubyGems: [API guide](https://github.com/rubygems/guides/blob/main/rubygems-org-api.md)
- Packagist: [API documentation](https://packagist.org/apidoc)
- NuGet: [registration resource](https://github.com/NuGet/docs.microsoft.com-nuget/blob/main/docs/api/registration-base-url-resource.md)
- pub.dev: [repository specification](https://github.com/dart-lang/pub/blob/master/doc/repository-spec-v2.md)
- OSV: [batch queries](https://github.com/google/osv.dev/blob/master/docs/api/post-v1-querybatch.md)

For crates.io, Hex, and Maven Central, only the live answers were compared, not a specification.
