# pandoc-verify-dois

MIT-licensed Pandoc Lua filter (`verify-dois.lua`) and zero-dependency Python helper that automatically verify DOIs and detect retracted papers during `pandoc` or `quarto` manuscript compilation.

Uses Pandoc's built-in `pandoc.mediabag.fetch` and `pandoc.json.decode` against [Crossref](https://www.crossref.org/) and [OpenAlex](https://openalex.org/) with zero external LuaRocks and zero API keys.

Want to verify citations in your browser with zero uploads? Try the free [THE EYE Citation Verifier](https://app.anagumai.com/free-tools/citation-verifier) or explore [THE EYE by Anagum AI](https://app.anagumai.com).

## Features

- **Zero external dependencies**: Works out of the box with Pandoc 2.17+ / 3.x Lua runtime.
- **Full bibliography + inline coverage**: Scans YAML `references`, linked `.bib` files declared in `bibliography`, and inline `doi.org` links or raw DOIs in the Pandoc AST.
- **Retraction detection**: Flags papers marked retracted by Crossref (`update-to`, `updated-by`, `relation.is-retracted-by`) or OpenAlex (`is_retracted`).
- **Publication-year mismatch checks**: Catches stale or hallucinated years in `.bib` and YAML `references` entries.
- **Deterministic offline testing**: Supports `verify-dois.mock-file` for reproducible CI builds without network calls.
- **Python fallback filter**: Includes `scripts/verify_pandoc_dois.py` for standalone pre-checks or `--filter` JSON AST pipelines.

## Quick Start (Pandoc)

```bash
pandoc examples/sample-paper.md \
  --lua-filter=verify-dois.lua \
  --citeproc \
  -o sample-paper.pdf
```

### Quick Start (Quarto)

Add `verify-dois.lua` to `_quarto.yml` or a `.qmd` frontmatter block:

```yaml
filters:
  - verify-dois.lua
verify-dois:
  mode: error
  check-retractions: true
  check-mismatches: true
  year-tolerance: 1
```

## YAML Configuration Options

| Option | Default | Description |
| --- | --- | --- |
| `verify-dois.mode` | `error` | `error` aborts compilation on any failing DOI; `warn` prints stderr warnings and continues |
| `verify-dois.check-retractions` | `true` | Fail or warn when Crossref or OpenAlex flags a DOI as retracted |
| `verify-dois.check-mismatches` | `true` | Compare claimed `.bib` / YAML year against authoritative publication years |
| `verify-dois.year-tolerance` | `0` | Allowed `+/- N` year tolerance for online-first vs print publication dates |
| `verify-dois.skip-inline` | `false` | Only verify `bibliography` and YAML `references` (skip body text links) |
| `verify-dois.mock-file` | `nil` | Path to a local JSON response map for deterministic offline CI tests |

## Standalone Python Helper & JSON Filter

Verify a Pandoc manuscript and bibliography directly with Python 3.9+ (stdlib only):

```bash
python scripts/verify_pandoc_dois.py examples/sample-paper.md examples/references.bib
```

Or run as a standard Pandoc JSON AST filter:

```bash
pandoc examples/sample-paper.md --filter scripts/verify_pandoc_dois.py -o sample-paper.html
```

## Running Tests

```bash
pytest -v
```

## Related Open-Source Tools from Anagum AI

- [THE EYE Citation Verifier (Free Web Tool)](https://app.anagumai.com/free-tools/citation-verifier)
- [THE EYE Research Workspace](https://app.anagumai.com)
- [pre-commit-verify-citations](https://github.com/lewis-hue/pre-commit-verify-citations): Pre-commit hook to block fabricated DOIs on `git commit`
- [the-eye-citation-mcp](https://github.com/lewis-hue/the-eye-citation-mcp): Zero-key MCP server for Claude Desktop, Cursor, Windsurf, and Antigravity
- [eye-verify-citations](https://github.com/lewis-hue/eye-verify-citations): Standalone Python CLI and library for DOI audits
- [verify-citations-action](https://github.com/lewis-hue/verify-citations-action): GitHub Action for pull-request citation checks

## License

[MIT](./LICENSE)
