#!/usr/bin/env python3
"""Zero-dependency Python helper and Pandoc JSON filter for DOI verification.

Usage as a standalone pre-check:
    python scripts/verify_pandoc_dois.py examples/sample-paper.md examples/references.bib

Usage as a Pandoc JSON AST filter (for Pandoc versions without Lua HTTP support):
    pandoc examples/sample-paper.md --filter scripts/verify_pandoc_dois.py -o paper.html
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

CROSSREF_BASE = "https://api.crossref.org/works/"
OPENALEX_BASE = "https://api.openalex.org/works/https://doi.org/"

DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
INLINE_DOI_RE = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s\"'<>`\]\}]+)",
    re.IGNORECASE,
)
BIB_ENTRY_RE = re.compile(r"@([a-zA-Z]+)\s*\{\s*([^,\s]+)\s*,")
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")

JsonFetcher = Callable[[str, str, float], tuple[Optional[dict], Optional[str]]]


@dataclass
class DoiClaim:
    doi: str
    source: str = ""
    citation_key: str = ""
    claimed_year: Optional[int] = None


def normalize_doi(raw: str) -> str:
    cleaned = DOI_PREFIX_RE.sub("", raw.strip()).strip().rstrip(".,;:")
    while cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
        cleaned = cleaned[:-1]
    return cleaned.rstrip(".,;:").strip()


def fetch_json(
    url: str,
    user_agent: str = "pandoc-verify-dois/0.1.0",
    timeout: float = 15.0,
) -> tuple[Optional[dict], Optional[str]]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None, f"HTTP {resp.status}"
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, None
        return None, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return None, str(exc)


def lookup_doi(
    doi: str,
    *,
    user_agent: str = "pandoc-verify-dois/0.1.0",
    timeout: float = 15.0,
    mock_map: Optional[dict[str, dict]] = None,
    fetcher: JsonFetcher = fetch_json,
) -> dict[str, Any]:
    if mock_map and doi.lower() in mock_map:
        return dict(mock_map[doi.lower()])

    encoded = urllib.parse.quote(doi, safe="")
    cr_data, _ = fetcher(f"{CROSSREF_BASE}{encoded}", user_agent, timeout)
    oa_data, _ = fetcher(f"{OPENALEX_BASE}{encoded}", user_agent, timeout)

    cr_msg = (cr_data or {}).get("message") if isinstance(cr_data, dict) else None
    cr_found = bool(cr_msg)
    oa_found = bool(isinstance(oa_data, dict) and oa_data.get("id"))

    title = ""
    years: list[int] = []
    is_retracted = False
    retraction_sources: list[str] = []

    if cr_msg:
        titles = cr_msg.get("title") or []
        if titles:
            title = str(titles[0]).strip()
        for key in ("published-print", "published-online", "issued", "created"):
            parts = (cr_msg.get(key) or {}).get("date-parts")
            if parts and parts[0] and isinstance(parts[0][0], int):
                if parts[0][0] not in years:
                    years.append(parts[0][0])
        for field_name in ("update-to", "updated-by"):
            for entry in cr_msg.get(field_name) or []:
                if isinstance(entry, dict):
                    combined = f"{entry.get('type', '')} {entry.get('label', '')}".lower()
                    if "retract" in combined:
                        is_retracted = True
                        if "Crossref" not in retraction_sources:
                            retraction_sources.append("Crossref")
        rel = cr_msg.get("relation") or {}
        if isinstance(rel, dict) and rel.get("is-retracted-by"):
            is_retracted = True
            if "Crossref" not in retraction_sources:
                retraction_sources.append("Crossref")

    if oa_found and isinstance(oa_data, dict):
        if not title and oa_data.get("title"):
            title = str(oa_data["title"]).strip()
        if isinstance(oa_data.get("publication_year"), int):
            if oa_data["publication_year"] not in years:
                years.append(oa_data["publication_year"])
        if oa_data.get("is_retracted") is True:
            is_retracted = True
            if "OpenAlex" not in retraction_sources:
                retraction_sources.append("OpenAlex")

    return {
        "verified": cr_found or oa_found,
        "crossref_found": cr_found,
        "openalex_found": oa_found,
        "title": title,
        "year": years[0] if years else None,
        "official_years": years,
        "is_retracted": is_retracted,
        "retraction_source": "+".join(retraction_sources),
    }


def extract_claims_from_bibtex(text: str, source: str = "") -> list[DoiClaim]:
    claims: list[DoiClaim] = []
    pos = 0
    length = len(text)
    while pos < length:
        match = BIB_ENTRY_RE.search(text, pos)
        if not match:
            break
        entry_type = match.group(1).lower()
        key = match.group(2).strip()
        open_brace = text.find("{", match.start())
        depth = 1
        cursor = open_brace + 1
        while cursor < length and depth > 0:
            if text[cursor] == "{":
                depth += 1
            elif text[cursor] == "}":
                depth -= 1
            cursor += 1
        body = text[match.end() : cursor - 1]
        pos = cursor
        if entry_type in {"comment", "preamble", "string"}:
            continue

        doi_match = re.search(r"\bdoi\s*=\s*[\{\"]([^\}\"]+)[\}\"]", body, flags=re.IGNORECASE)
        raw_doi = doi_match.group(1) if doi_match else ""
        if not raw_doi:
            url_match = re.search(r"\burl\s*=\s*[\{\"]([^\}\"]+)[\}\"]", body, flags=re.IGNORECASE)
            if url_match:
                m = INLINE_DOI_RE.search(url_match.group(1))
                if m:
                    raw_doi = m.group(1)
        doi = normalize_doi(raw_doi)
        if not doi:
            continue

        yr_match = re.search(r"\b(?:year|date)\s*=\s*[\{\"]?([^\},\"\n]+)", body, flags=re.IGNORECASE)
        claimed_year = None
        if yr_match:
            ym = YEAR_RE.search(yr_match.group(1))
            if ym:
                claimed_year = int(ym.group(1))

        claims.append(
            DoiClaim(doi=doi, source=source, citation_key=key, claimed_year=claimed_year)
        )
    return claims


def extract_claims_from_markdown(text: str, source: str = "") -> list[DoiClaim]:
    claims: list[DoiClaim] = []
    seen: set[str] = set()
    for match in INLINE_DOI_RE.finditer(text):
        doi = normalize_doi(match.group(1))
        if doi and doi.lower() not in seen:
            seen.add(doi.lower())
            claims.append(DoiClaim(doi=doi, source=source))
    return claims


def extract_claims_from_pandoc_ast(ast: dict[str, Any]) -> list[DoiClaim]:
    """Walk a Pandoc JSON AST dictionary and extract inline/metadata DOIs."""
    claims: list[DoiClaim] = []
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            node_type = node.get("t")
            content = node.get("c")
            if node_type == "Str" and isinstance(content, str):
                for match in INLINE_DOI_RE.finditer(content):
                    doi = normalize_doi(match.group(1))
                    if doi and doi.lower() not in seen:
                        seen.add(doi.lower())
                        claims.append(DoiClaim(doi=doi, source="pandoc-ast:Str"))
            elif node_type == "Link" and isinstance(content, list) and len(content) >= 3:
                target = content[2]
                if isinstance(target, list) and target and isinstance(target[0], str):
                    m = INLINE_DOI_RE.search(target[0])
                    if m:
                        doi = normalize_doi(m.group(1))
                        if doi and doi.lower() not in seen:
                            seen.add(doi.lower())
                            claims.append(DoiClaim(doi=doi, source="pandoc-ast:Link"))
            for val in node.values():
                walk(val)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(ast)
    return claims


def verify_all(
    claims: list[DoiClaim],
    *,
    mode: str = "error",
    year_tolerance: int = 0,
    mock_map: Optional[dict[str, dict]] = None,
    fetcher: JsonFetcher = fetch_json,
) -> tuple[list[dict[str, Any]], int]:
    cache: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    failures = 0

    for claim in claims:
        key = claim.doi.lower()
        if key not in cache:
            cache[key] = lookup_doi(claim.doi, mock_map=mock_map, fetcher=fetcher)
        meta = cache[key]

        status = "VERIFIED"
        detail = ""
        if not meta.get("verified"):
            status = "NOT_FOUND"
            failures += 1
        elif meta.get("is_retracted"):
            status = "RETRACTED"
            detail = f"retracted ({meta.get('retraction_source') or 'registry'})"
            failures += 1
        elif claim.claimed_year and meta.get("official_years"):
            official = meta["official_years"]
            if not any(abs(claim.claimed_year - yr) <= year_tolerance for yr in official):
                status = "MISMATCH"
                detail = f"claimed year {claim.claimed_year} != authoritative {official[0]}"
                failures += 1

        records.append(
            {
                "doi": claim.doi,
                "status": status,
                "source": claim.source,
                "citation_key": claim.citation_key,
                "title": meta.get("title", ""),
                "year": meta.get("year"),
                "detail": detail,
            }
        )

    exit_code = 1 if (failures > 0 and mode != "warn") else 0
    return records, exit_code


def main(
    argv: Optional[list[str]] = None,
    *,
    fetcher: JsonFetcher = fetch_json,
) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_pandoc_dois",
        description="Verify DOIs in Pandoc Markdown, BibTeX files, or Pandoc JSON AST stdin.",
    )
    parser.add_argument("files", nargs="*", help="Markdown, Quarto, or BibTeX files to check.")
    parser.add_argument("--pandoc-filter", action="store_true", help="Read Pandoc JSON AST from stdin and echo to stdout.")
    parser.add_argument("--mode", choices=["error", "warn"], default="error")
    parser.add_argument("--year-tolerance", type=int, default=0)
    parser.add_argument("--mock-file", type=Path, default=None)
    args = parser.parse_args(argv)

    mock_map = None
    if args.mock_file and args.mock_file.is_file():
        raw = json.loads(args.mock_file.read_text(encoding="utf-8"))
        mock_map = {k.lower(): v for k, v in raw.items()}

    if args.pandoc_filter or (not args.files and not sys.stdin.isatty()):
        raw_ast = sys.stdin.read()
        ast = json.loads(raw_ast)
        claims = extract_claims_from_pandoc_ast(ast)
        records, code = verify_all(
            claims,
            mode=args.mode,
            year_tolerance=args.year_tolerance,
            mock_map=mock_map,
            fetcher=fetcher,
        )
        for rec in records:
            sys.stderr.write(
                f"[pandoc-verify-dois] [{rec['status']}] {rec['doi']} | {rec['source']} | {rec['title']}\n"
            )
        sys.stdout.write(json.dumps(ast))
        return code

    claims: list[DoiClaim] = []
    for f in args.files:
        p = Path(f)
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix.lower() == ".bib":
            claims.extend(extract_claims_from_bibtex(text, source=str(p)))
        else:
            claims.extend(extract_claims_from_markdown(text, source=str(p)))

    records, code = verify_all(
        claims,
        mode=args.mode,
        year_tolerance=args.year_tolerance,
        mock_map=mock_map,
        fetcher=fetcher,
    )
    for rec in records:
        key_part = f" [{rec['citation_key']}]" if rec["citation_key"] else ""
        detail_part = f" ({rec['detail']})" if rec["detail"] else ""
        sys.stderr.write(
            f"[pandoc-verify-dois] [{rec['status']}] {rec['doi']}{key_part} | {rec['title']}{detail_part}\n"
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
