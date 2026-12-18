"""List documentation references that do not resolve in this checkout.

Run it from the repository root:

    python3 <skill folder>/scripts/docs_inventory.py [--max N]

It reads Markdown, MDX and reStructuredText files once and prints candidates:
relative links and anchors that point nowhere, inline-code paths and Python
module names with no matching file, environment variables that appear only in
the docs, and make targets or npm scripts that are not defined. Every line is a
candidate to verify, not a finding. Standard library only; no network.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "vendor",
    "dist", "build", "target", "site-packages", "__pycache__", ".tox", ".nox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next", ".astro", ".cache",
    "coverage", "htmlcov",
}  # fmt: skip
DOC_SUFFIXES = {".md", ".mdx", ".markdown", ".rst"}
HISTORY_DIRS = {"releases", "changelog", "proposals", "adr"}
HISTORY_FILES = {"changelog", "changes", "history"}
TEXT_LIMIT = 1_000_000  # bytes; larger files are not searched for names
FILE_EXTENSIONS = {"py", "js", "ts", "json", "yaml", "yml", "toml", "md"}
# Last segments that make a dotted name a host or a file, not a module.
NOT_MODULE = {
    "com", "org", "net", "io", "dev", "app", "eu", "us", "uk", "ai", "cloud",
    "env", "tgz", "gz", "tar", "zip", "sqlite3", "db", "log", "pem", "key", "txt",
    "lock", "conf", "cfg", "ini", "csv", "html", "css", "sh", "mjs",
}  # fmt: skip

FENCE = re.compile(r"^\s*(```|~~~)")
MD_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?")
REF_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(\s|$)")
RST_LINK = re.compile(r"`[^`<]*<([^`>]+)>`_")
CODE_SPAN = re.compile(r"`([^`\n]+)`")
HEADING_MD = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
EXPLICIT_ANCHOR = re.compile(r"""(?:id|name)=["']([^"']+)["']|\{#([\w-]+)\}""")
URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
MODULE = re.compile(r"^[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+$")
PATHLIKE = re.compile(
    r"^[\w.@~-]*/[\w./@-]*$"
    r"|^[\w-]+\.(?:py|js|ts|tsx|vue|mjs|json|ya?ml|toml|sh|md|mdx|cfg|ini|txt|html|css)$"
)
MAKE_CMD = re.compile(r"\bmake\s+([a-zA-Z][\w-]*)")
NPM_CMD = re.compile(r"\b(?:npm|pnpm|yarn)\s+run\s+([\w:.-]+)")
MAKE_RULE = re.compile(r"^([a-zA-Z][\w.-]*(?:\s+[a-zA-Z][\w.-]*)*)\s*:(?!=)", re.M)


def walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")
        )
        for name in sorted(filenames):
            yield Path(dirpath, name).relative_to(root)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def github_slug(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.strip().lower().replace("`", "")
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def prose_lines(text: str):
    """Yield (line number, line, inside a code fence) for each line."""
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        yield lineno, line, in_fence


def is_history(doc: Path) -> bool:
    return doc.stem.lower() in HISTORY_FILES or any(
        part.lower() in HISTORY_DIRS for part in doc.parts
    )


class Inventory:
    def __init__(self, root: Path):
        self.root = root
        self.files = list(walk(root))
        self.file_set = {f.as_posix() for f in self.files}
        self.dir_set = {
            p.as_posix() for f in self.files for p in f.parents if p.as_posix() != "."
        }
        self.docs = [f for f in self.files if f.suffix.lower() in DOC_SUFFIXES]
        self.packages = {f.parent.name for f in self.files if f.name == "__init__.py"}
        self.corpus = "\n".join(
            read(root / f)
            for f in self.files
            if f.suffix.lower() not in DOC_SUFFIXES
            and (root / f).is_file()
            and (root / f).stat().st_size <= TEXT_LIMIT
        )
        self.lower_corpus = self.corpus.lower()
        self.make_targets = self._make_targets()
        self.npm_scripts = self._npm_scripts()
        self.anchor_cache: dict[Path, set[str]] = {}
        self.env_seen: set[str] = set()
        self.candidates: list[str] = []
        self.unchecked = 0

    def _make_targets(self) -> set[str]:
        targets: set[str] = set()
        for rel in self.files:
            if (
                rel.name in {"Makefile", "makefile", "GNUmakefile"}
                or rel.suffix == ".mk"
            ):
                for match in MAKE_RULE.finditer(read(self.root / rel)):
                    targets.update(match.group(1).split())
        return targets

    def _npm_scripts(self) -> set[str]:
        scripts: set[str] = set()
        for rel in self.files:
            if rel.name == "package.json":
                try:
                    data = json.loads(read(self.root / rel) or "{}")
                except ValueError:
                    continue
                scripts.update((data.get("scripts") or {}).keys())
        return scripts

    def add(self, doc: Path, lineno: int, kind: str, detail: str) -> None:
        note = "  (history)" if is_history(doc) else ""
        self.candidates.append(f"{doc.as_posix()}:{lineno}  {kind}  {detail}{note}")

    def exists_somewhere(self, token: str) -> bool:
        token = token.removeprefix("./").rstrip("/")
        if not token or token in self.file_set or token in self.dir_set:
            return True
        suffix = "/" + token
        return any(p.endswith(suffix) for p in self.file_set) or any(
            d.endswith(suffix) for d in self.dir_set
        )

    def anchors(self, path: Path) -> set[str]:
        if path not in self.anchor_cache:
            found: set[str] = set()
            seen: dict[str, int] = {}
            for _, line, in_fence in prose_lines(read(path)):
                if in_fence:
                    continue
                for match in EXPLICIT_ANCHOR.finditer(line):
                    found.add(match.group(1) or match.group(2))
                if heading := HEADING_MD.match(line):
                    slug = github_slug(heading.group(2))
                    count = seen.get(slug, 0)
                    seen[slug] = count + 1
                    found.add(slug if count == 0 else f"{slug}-{count}")
            self.anchor_cache[path] = found
        return self.anchor_cache[path]

    def name_in_code(self, name: str) -> bool:
        # Settings classes often add a prefix, so also look for the name
        # without its first segment, in either case.
        rest = name.split("_", 1)[1]
        return (
            name in self.corpus
            or name.lower() in self.lower_corpus
            or ("_" in rest and rest.lower() in self.lower_corpus)
        )

    def module_exists(self, parts: list[str]) -> bool:
        module = "/".join(parts)
        if any(self.exists_somewhere(module + ext) for ext in (".py", "/__init__.py")):
            return True
        # module.attribute: the module exists and defines the attribute.
        parent, attribute = "/".join(parts[:-1]), re.escape(parts[-1])
        definition = re.compile(
            rf"^\s*(?:async\s+)?(?:def|class)\s+{attribute}\b|^{attribute}\s*[:=]", re.M
        )
        for rel in self.files:
            posix = "/" + rel.as_posix()
            if posix.endswith((f"/{parent}.py", f"/{parent}/__init__.py")) and (
                definition.search(read(self.root / rel))
            ):
                return True
        return False

    def check_link(self, doc: Path, lineno: int, target: str) -> None:
        if URL_SCHEME.match(target) or target.startswith("//"):
            return
        if target.startswith("/") or "{" in target:
            self.unchecked += 1
            return
        path_part, _, anchor = target.partition("#")
        path_part = path_part.split("?")[0]
        resolved = (
            (self.root / doc.parent / path_part).resolve()
            if path_part
            else self.root / doc
        )
        if not resolved.is_relative_to(self.root.resolve()):
            self.add(doc, lineno, "link", f"{target} leaves the repository")
        elif not resolved.exists():
            self.add(doc, lineno, "link", f"{target} does not exist")
        elif (
            anchor
            and resolved.is_file()
            and resolved.suffix.lower() in DOC_SUFFIXES
            and anchor.lower() not in self.anchors(resolved)
        ):
            self.add(doc, lineno, "anchor", f"#{anchor} has no matching heading")

    def check_code(self, doc: Path, lineno: int, token: str) -> None:
        if " " in token or any(c in token for c in "<>*{}$%|=?"):
            return
        if ENV_NAME.match(token):
            if token not in self.env_seen and not self.name_in_code(token):
                self.add(doc, lineno, "name", f"{token} appears only in the docs")
            self.env_seen.add(token)
        elif MODULE.match(token):
            parts = token.split(".")
            if parts[-1] in FILE_EXTENSIONS:
                if not self.exists_somewhere(token):
                    self.add(doc, lineno, "path", f"{token} matches no file")
            elif (
                parts[0] in self.packages
                and parts[-1] not in NOT_MODULE
                and not self.module_exists(parts)
            ):
                self.add(doc, lineno, "module", f"{token} matches no module")
        elif (
            PATHLIKE.match(token)
            and len(token) >= 4
            and not token.startswith(("~", "/", "http"))
            and not self.exists_somewhere(token)
        ):
            self.add(doc, lineno, "path", f"{token} matches no file")

    def check_commands(self, doc: Path, lineno: int, code: str) -> None:
        for regex, pool, kind in (
            (MAKE_CMD, self.make_targets, "make-target"),
            (NPM_CMD, self.npm_scripts, "npm-script"),
        ):
            for match in regex.finditer(code):
                if pool and match.group(1) not in pool:
                    self.add(doc, lineno, kind, f"{match.group(1)} is not defined")

    def check_doc(self, doc: Path) -> None:
        for lineno, line, in_fence in prose_lines(read(self.root / doc)):
            spans = [m.group(1).strip() for m in CODE_SPAN.finditer(line)]
            self.check_commands(doc, lineno, line if in_fence else " ; ".join(spans))
            if in_fence:
                continue
            links = [
                m.group(1)
                for regex in (MD_LINK, MD_IMAGE, RST_LINK)
                for m in regex.finditer(line)
            ]
            if ref := REF_DEF.match(line):
                links.append(ref.group(1))
            for target in links:
                self.check_link(doc, lineno, target)
            for token in spans:
                self.check_code(doc, lineno, token)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max", type=int, default=150, help="most candidates to print")
    args = parser.parse_args()

    inventory = Inventory(Path.cwd())
    for doc in inventory.docs:
        inventory.check_doc(doc)

    print(f"Checked {len(inventory.docs)} documents and {len(inventory.files)} files.")
    if inventory.unchecked:
        print(f"{inventory.unchecked} site-root or templated links were not checked.")
    candidates = inventory.candidates
    if not candidates:
        print("No candidates.")
        return 0
    print(f"{len(candidates)} candidates to verify:")
    print("\n".join(candidates[: args.max]))
    if len(candidates) > args.max:
        print(
            f"... {len(candidates) - args.max} more; rerun with --max {len(candidates)}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
