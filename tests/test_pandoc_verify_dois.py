"""Tests for pandoc-verify-dois Lua filter structure and Python helper."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import verify_pandoc_dois as vpd  # noqa: E402


def test_lua_filter_exists_and_contains_required_hooks():
    lua_path = ROOT / "verify-dois.lua"
    assert lua_path.is_file()
    src = lua_path.read_text(encoding="utf-8")
    assert "function Pandoc(doc)" in src
    assert "pandoc.mediabag.fetch" in src
    assert "api.crossref.org/works/" in src
    assert "api.openalex.org/works/https://doi.org/" in src
    assert "is_retracted" in src
    assert "\u2014" not in src
    assert "\u2013" not in src


def test_sample_paper_and_bibtex_extraction():
    md_claims = vpd.extract_claims_from_markdown(
        (ROOT / "examples" / "sample-paper.md").read_text(encoding="utf-8"),
        source="examples/sample-paper.md",
    )
    assert [c.doi for c in md_claims] == ["10.1038/nature12373"]

    bib_claims = vpd.extract_claims_from_bibtex(
        (ROOT / "examples" / "references.bib").read_text(encoding="utf-8"),
        source="examples/references.bib",
    )
    assert [(c.citation_key, c.doi, c.claimed_year) for c in bib_claims] == [
        ("nature2013sample", "10.1038/nature12373", 2013),
        ("leCun2015deep", "10.1038/nature14539", 2015),
    ]


def test_offline_mock_verification_modes():
    mock_file = ROOT / "examples" / "mock-responses.json"
    mock_map = {k.lower(): v for k, v in json.loads(mock_file.read_text(encoding="utf-8")).items()}

    # Clean claims pass
    ok_claims = [
        vpd.DoiClaim(doi="10.1038/nature12373", source="bib", citation_key="a", claimed_year=2013),
        vpd.DoiClaim(doi="10.1038/nature14539", source="bib", citation_key="b", claimed_year=2015),
    ]
    recs, code = vpd.verify_all(ok_claims, mode="error", mock_map=mock_map)
    assert code == 0
    assert all(r["status"] == "VERIFIED" for r in recs)

    # Retracted, fabricated, and year-mismatched claims fail in error mode and pass in warn mode
    bad_claims = [
        vpd.DoiClaim(doi="10.1000/retracted.demo", source="bib", citation_key="r", claimed_year=2020),
        vpd.DoiClaim(doi="10.9999/fabricated.demo", source="bib", citation_key="f", claimed_year=2024),
        vpd.DoiClaim(doi="10.1038/nature14539", source="bib", citation_key="m", claimed_year=2010),
    ]
    recs_err, code_err = vpd.verify_all(bad_claims, mode="error", mock_map=mock_map)
    assert code_err == 1
    assert [r["status"] for r in recs_err] == ["RETRACTED", "NOT_FOUND", "MISMATCH"]

    _, code_warn = vpd.verify_all(bad_claims, mode="warn", mock_map=mock_map)
    assert code_warn == 0


def test_pandoc_json_ast_filter_mode(monkeypatch):
    mock_file = ROOT / "examples" / "mock-responses.json"
    sample_ast = {
        "pandoc-api-version": [1, 23, 1],
        "meta": {},
        "blocks": [
            {
                "t": "Para",
                "c": [
                    {"t": "Str", "c": "See"},
                    {"t": "Space"},
                    {
                        "t": "Link",
                        "c": [
                            ["", [], []],
                            [{"t": "Str", "c": "LeCun 2015"}],
                            ["https://doi.org/10.1038/nature14539", ""],
                        ],
                    },
                ],
            }
        ],
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(sample_ast)))
    out_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out_buf)

    code = vpd.main(["--pandoc-filter", "--mock-file", str(mock_file)])
    assert code == 0
    assert json.loads(out_buf.getvalue()) == sample_ast


def test_live_crossref_openalex_lookup():
    real = vpd.lookup_doi("10.1038/nature14539", timeout=20.0)
    assert real["verified"] is True
    assert real["year"] == 2015
    assert real["is_retracted"] is False

    fake = vpd.lookup_doi("10.9999/nonexistent-pandoc-doi-2026", timeout=20.0)
    assert fake["verified"] is False
