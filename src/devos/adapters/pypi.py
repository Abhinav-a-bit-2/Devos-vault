"""PyPI project metadata, its declared source repository, and the packages it needs.

The source repository is taken only from what the project itself declares in ``project_urls`` (or the
legacy ``home_page``) under a source-like label. When the declared links point at more than one
GitHub repository, or at none, no ``source_repository`` edge is made: Devos does not guess. GitHub
links in the project description become ``mentions``, the same as a README, so a wrapper package
(opencv-python, whose source is opencv/opencv-python) still lands next to the project it wraps
(opencv/opencv) when its description links there.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

from devos.adapters.dependencies import PYTHON_NAME, _reference
from devos.adapters.references import text_references
from devos.core import Batch, Descriptor, DevosError, Fact, Reference, Scope, Target, github_slug, safe_url
from devos.ports import Document, Fetcher

NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,212}[A-Za-z0-9])?")
# project_urls labels that name the code itself. Trackers, docs, funding, and changelogs do not.
SOURCE_LABELS = {"source", "sourcecode", "code", "repository", "repo", "github", "git", "homepage", "home"}
NOT_REPOSITORIES = {"orgs", "settings", "topics", "marketplace", "sponsors", "apps", "features", "about"}
MAX_DEPENDENCIES = 75


def normalize_name(name: str) -> str:
    """PEP 503 normalized project name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pypi_name(value: str) -> str:
    """The normalized project name from ``pypi:<name>`` or a pypi.org project URL."""
    value = value.strip()
    if value.lower().startswith("pypi:"):
        value = value[5:]
    elif "://" in value:
        parsed = urlsplit(safe_url(value))
        if parsed.hostname not in {"pypi.org", "www.pypi.org"}:
            raise DevosError("unsupported_input", "Use a pypi.org project URL or pypi:<name>.")
        parts = [part for part in parsed.path.split("/") if part]
        # /project/<name>/ and /project/<name>/<version>/ are project pages; /simple, /search, /user are not.
        if len(parts) < 2 or len(parts) > 3 or parts[0] != "project":
            raise DevosError("unsupported_input", "Use a pypi.org project page URL.")
        value = parts[1]
    if not NAME.fullmatch(value):
        raise DevosError("unsupported_input", "Invalid PyPI project name.")
    return normalize_name(value)


def package_url(name: str) -> str:
    return f"https://pypi.org/project/{quote(name)}/"


def _label(key: str) -> str:
    return re.sub(r"[^a-z]", "", key.lower())


def _github_repository(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(safe_url(url.strip()))
        if parsed.hostname not in {"github.com", "www.github.com"}:
            return None
        parts = parsed.path.strip("/").split("/")
        if len(parts) < 2 or parts[0].lower() in NOT_REPOSITORIES:
            return None
        return github_slug("/".join(parts[:2]))
    except DevosError:
        return None


def declared_repository(info: dict[str, Any]) -> tuple[str | None, str | None]:
    """(slug, label) of the one GitHub repository the project declares as its source, else (None, None)."""
    links: list[tuple[str, Any]] = []
    urls = info.get("project_urls")
    if isinstance(urls, dict):
        links.extend((str(key), value) for key, value in urls.items())
    links.append(("home_page", info.get("home_page")))
    found: dict[str, tuple[str, str]] = {}
    for key, value in links:
        if _label(key) not in SOURCE_LABELS and key != "home_page":
            continue
        slug = _github_repository(value)
        if slug:
            found.setdefault(slug.lower(), (slug, key))
    if len(found) != 1:
        return None, None  # None declared, or several: not ours to pick.
    return next(iter(found.values()))


def _requirement(line: str) -> tuple[str, str] | None:
    """(name, specifier) of a runtime requirement; None for extras-only, URL, or unreadable lines."""
    requirement, _, marker = line.partition(";")
    if re.search(r"\bextra\s*==", marker):
        return None
    match = PYTHON_NAME.match(requirement.strip())
    if not match or len(match.group()) > 214:
        return None
    rest = requirement.strip()[match.end():].strip()
    if rest.startswith("["):
        end = rest.find("]")
        if end < 0:
            return None
        rest = rest[end + 1:].strip()
    if rest.startswith("@"):
        return None  # A direct URL reference needs separate identity rules.
    return match.group(), rest.strip("() ")


class PyPIAdapter:
    descriptor = Descriptor("pypi", "1.0.0", input_kinds=("pypi_url", "pypi_name"), output_types=("package",),
                            allowed_hosts=("pypi.org",))

    def match(self, value: str) -> int:
        if not value.lower().startswith(("pypi:", "https://pypi.org/", "http://pypi.org/", "https://www.pypi.org/")):
            return 0
        try:
            pypi_name(value)
            return 120
        except DevosError:
            return 0

    def discover(self, value: str) -> Target:
        name = pypi_name(value)
        return Target(name, package_url(name))

    @staticmethod
    def parse(document: Document) -> dict[str, Any]:
        try:
            raw = json.loads(document.body)
            if not isinstance(raw, dict) or not isinstance(raw.get("info"), dict) \
                    or not isinstance(raw["info"].get("name"), str):
                raise ValueError
            return raw["info"]
        except (ValueError, UnicodeError):
            raise DevosError("invalid_payload", "PyPI returned malformed project metadata.") from None

    def normalize(self, target: Target, document: Document, info: dict[str, Any]) -> Batch:
        name = normalize_name(info["name"])
        url = package_url(name)
        scope, readme_scope = "package.metadata", "package.description"
        metadata = {key: info.get(key) for key in ("summary", "license", "requires_python", "author",
                                                   "keywords", "project_urls", "home_page")}
        metadata["ecosystem"] = "pypi"
        facts = [Fact("name", info["name"], scope, {"json_pointer": "/info/name"}),
                 Fact("canonical_url", url, scope, {"json_pointer": "/info/name"}),
                 Fact("metadata", metadata, scope, {"json_pointer": "/info"})]
        if isinstance(info.get("summary"), str) and info["summary"].strip():
            facts.append(Fact("description", info["summary"].strip(), scope, {"json_pointer": "/info/summary"}))
        if isinstance(info.get("version"), str) and info["version"]:
            facts.append(Fact("revision", {"kind": "pypi_version", "id": info["version"], "ref": None, "date": None},
                              scope, {"json_pointer": "/info/version"}))
        scopes = [Scope(scope, document.snapshot_id, True, document.freshness)]
        refs: list[Reference] = []
        slug, label = declared_repository(info)
        source_url = None
        if slug:
            source_url = f"https://github.com/{slug}"
            pointer = "/info/home_page" if label == "home_page" else f"/info/project_urls/{label}"
            refs.append(Reference("repository", (("url", source_url, "alias"),), slug, source_url,
                                  "source_repository", scope, {"json_pointer": pointer}))
        requires = info.get("requires_dist")
        seen: set[str] = {name}
        for index, line in enumerate(requires if isinstance(requires, list) else []):
            parsed = _requirement(line) if isinstance(line, str) else None
            if not parsed or normalize_name(parsed[0]) in seen:
                continue
            seen.add(normalize_name(parsed[0]))
            refs.append(_reference(parsed[0], "pypi", scope, {"json_pointer": f"/info/requires_dist/{index}"},
                                   {"ecosystem": "pypi", "scope": "runtime", "specifier": parsed[1]}))
            if len(seen) > MAX_DEPENDENCIES:
                break
        description = info.get("description")
        if isinstance(description, str) and description.strip():
            facts.append(Fact("readme", description, readme_scope, {"json_pointer": "/info/description"}))
            scopes.append(Scope(readme_scope, document.snapshot_id, True, document.freshness))
            refs.extend(ref for ref in text_references(description, readme_scope,
                                                       locator={"json_pointer": "/info/description"})
                        if ref.url.lower() != (source_url or "").lower()
                        and not (ref.entity_type == "repository"
                                 and ref.name.split("/")[0].lower() in NOT_REPOSITORIES))
        # The pypi name is the identity. The page URL is left out on purpose: a page saved as a plain web
        # page before PyPI was a source holds it, and a web page cannot merge with a package, so sharing
        # it would only open a review that has no good answer.
        identifiers = (("pypi", name, "alias"),)
        return Batch("package", identifiers, tuple(facts), tuple(scopes), (), tuple(refs[:200]))

    def extract(self, target: Target, fetcher: Fetcher) -> Batch:
        document = fetcher.fetch(f"{target.resource_key}/metadata",
                                 f"https://pypi.org/pypi/{quote(target.resource_key)}/json")
        return self.normalize(target, document, self.parse(document))
