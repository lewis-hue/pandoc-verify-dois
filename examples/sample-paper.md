---
title: "Reproducible Manuscript with Verified Citations"
author: "Sample Author"
date: "2026-12-25"
bibliography: examples/references.bib
verify-dois:
  mode: error
  check-retractions: true
  check-mismatches: true
  year-tolerance: 0
---

# Introduction

Modern scholarly manuscripts combine BibTeX bibliographies with inline DOI links such as [Nature 2013](https://doi.org/10.1038/nature12373).

Running Pandoc with `--lua-filter=verify-dois.lua` verifies every DOI in `bibliography`, YAML `references`, and inline document links against Crossref and OpenAlex before producing the final PDF, DOCX, or HTML build [@leCun2015deep; @nature2013sample].
