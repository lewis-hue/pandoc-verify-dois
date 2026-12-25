--[[
verify-dois.lua - Pandoc Lua filter for live DOI and retraction verification.

Copyright (c) 2026 Lewis Muguna / Anagum AI
License: MIT (see LICENSE)

Checks DOIs in YAML `references`, linked `.bib` bibliography files, and inline
document links/text against Crossref and OpenAlex using Pandoc's built-in
`pandoc.mediabag.fetch` and `pandoc.json.decode` (zero external LuaRocks).
]]

local stringify = pandoc.utils.stringify

local CROSSREF_BASE = "https://api.crossref.org/works/"
local OPENALEX_BASE = "https://api.openalex.org/works/https://doi.org/"

local function trim(s)
  if not s then
    return ""
  end
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function trim_unbalanced_parens(s)
  while s:sub(-1) == ")" do
    local _, open_count = s:gsub("%(", "")
    local _, close_count = s:gsub("%)", "")
    if close_count > open_count then
      s = s:sub(1, -2)
    else
      break
    end
  end
  return s
end

local function normalize_doi(raw)
  if not raw or raw == "" then
    return ""
  end
  local s = trim(raw)
  s = s:gsub("^[Hh][Tt][Tt][Pp][Ss]?://[Dd][Xx]%.[Dd][Oo][Ii]%.[Oo][Rr][Gg]/", "")
  s = s:gsub("^[Hh][Tt][Tt][Pp][Ss]?://[Dd][Oo][Ii]%.[Oo][Rr][Gg]/", "")
  s = s:gsub("^[Dd][Oo][Ii]:%s*", "")
  s = trim(s):gsub("[.,;:]+$", "")
  s = trim_unbalanced_parens(s)
  s = s:gsub("[.,;:]+$", "")
  return trim(s)
end

local function url_encode(str)
  return (str:gsub("([^%w%-_%.~])", function(c)
    return string.format("%%%02X", string.byte(c))
  end))
end

local function decode_json(body)
  if not body or body == "" then
    return nil
  end
  if pandoc.json and pandoc.json.decode then
    local ok, decoded = pcall(pandoc.json.decode, body)
    if ok then
      return decoded
    end
  end
  return nil
end

local function read_file(path)
  local fh = io.open(path, "r")
  if not fh then
    return nil
  end
  local content = fh:read("*a")
  fh:close()
  return content
end

local function fetch_json(url)
  local ok, _, body = pcall(pandoc.mediabag.fetch, url)
  if not ok or not body or body == "" then
    return nil
  end
  return decode_json(body)
end

local function extract_crossref_years(msg)
  local years = {}
  local seen = {}
  local keys = { "published-print", "published-online", "issued", "created" }
  for _, key in ipairs(keys) do
    local field = msg[key]
    if type(field) == "table" and type(field["date-parts"]) == "table" then
      local first = field["date-parts"][1]
      if type(first) == "table" and type(first[1]) == "number" then
        local yr = first[1]
        if not seen[yr] then
          seen[yr] = true
          table.insert(years, yr)
        end
      end
    end
  end
  return years
end

local function detect_crossref_retraction(msg)
  local fields = { "update-to", "updated-by" }
  for _, fname in ipairs(fields) do
    local list = msg[fname]
    if type(list) == "table" then
      for _, item in ipairs(list) do
        if type(item) == "table" then
          local combined = (tostring(item.type or "") .. " " .. tostring(item.label or "")):lower()
          if combined:find("retract", 1, true) then
            return true
          end
        end
      end
    end
  end
  local rel = msg["relation"]
  if type(rel) == "table" and type(rel["is-retracted-by"]) == "table" and #rel["is-retracted-by"] > 0 then
    return true
  end
  return false
end

local function lookup_doi(doi, mock_table)
  local key = doi:lower()
  if mock_table and mock_table[key] then
    return mock_table[key]
  end

  local encoded = url_encode(doi)
  local cr = fetch_json(CROSSREF_BASE .. encoded)
  local oa = fetch_json(OPENALEX_BASE .. encoded)

  local cr_msg = (type(cr) == "table" and type(cr.message) == "table") and cr.message or nil
  local cr_found = cr_msg ~= nil
  local oa_found = type(oa) == "table" and oa.id ~= nil

  local title = ""
  local years = {}
  local is_retracted = false
  local retraction_sources = {}

  if cr_msg then
    if type(cr_msg.title) == "table" and cr_msg.title[1] then
      title = tostring(cr_msg.title[1])
    end
    years = extract_crossref_years(cr_msg)
    if detect_crossref_retraction(cr_msg) then
      is_retracted = true
      table.insert(retraction_sources, "Crossref")
    end
  end

  if oa_found then
    if title == "" and oa.title then
      title = tostring(oa.title)
    end
    if type(oa.publication_year) == "number" then
      local exists = false
      for _, y in ipairs(years) do
        if y == oa.publication_year then
          exists = true
          break
        end
      end
      if not exists then
        table.insert(years, oa.publication_year)
      end
    end
    if oa.is_retracted == true then
      is_retracted = true
      table.insert(retraction_sources, "OpenAlex")
    end
  end

  return {
    verified = cr_found or oa_found,
    crossref_found = cr_found,
    openalex_found = oa_found,
    title = title,
    year = years[1],
    official_years = years,
    is_retracted = is_retracted,
    retraction_source = table.concat(retraction_sources, "+"),
  }
end

local function parse_bib_file(path, claims)
  local content = read_file(path)
  if not content then
    io.stderr:write(string.format("[pandoc-verify-dois] Warning: bibliography file not found: %s\n", path))
    return
  end

  for entry_type, entry_key, body in content:gmatch("@(%a+)%s*{%s*([^,%s]+)%s*,([^@]*)}") do
    local et = entry_type:lower()
    if et ~= "comment" and et ~= "preamble" and et ~= "string" then
      local raw_doi = body:match("[Dd][Oo][Ii]%s*=%s*{([^}]+)}")
        or body:match('[Dd][Oo][Ii]%s*=%s*"([^"]+)"')
      if not raw_doi then
        local raw_url = body:match("[Uu][Rr][Ll]%s*=%s*{([^}]+)}")
          or body:match('[Uu][Rr][Ll]%s*=%s*"([^"]+)"')
        if raw_url then
          raw_doi = raw_url:match("(10%.%d%d%d%d+/[^%s\"'<>`%]%}]+)")
        end
      end
      local doi = normalize_doi(raw_doi)
      if doi ~= "" then
        local year_str = body:match("[Yy][Ee][Aa][Rr]%s*=%s*{?\"?(%d%d%d%d)")
        table.insert(claims, {
          doi = doi,
          source = path,
          citation_key = entry_key,
          claimed_year = year_str and tonumber(year_str) or nil,
        })
      end
    end
  end
end

local function collect_meta_claims(meta, claims)
  -- 1. YAML `references:` entries
  if meta.references and type(meta.references) == "table" then
    for _, ref in ipairs(meta.references) do
      if type(ref) == "table" then
        local raw_doi = ref.DOI or ref.doi
        if raw_doi then
          local doi = normalize_doi(stringify(raw_doi))
          if doi ~= "" then
            local claimed_year = nil
            if ref.issued then
              local yr = stringify(ref.issued):match("(%d%d%d%d)")
              if yr then
                claimed_year = tonumber(yr)
              end
            end
            table.insert(claims, {
              doi = doi,
              source = "yaml:references",
              citation_key = ref.id and stringify(ref.id) or "",
              claimed_year = claimed_year,
            })
          end
        end
      end
    end
  end

  -- 2. External `bibliography:` .bib paths
  if meta.bibliography then
    local bib_paths = {}
    if pandoc.utils.type(meta.bibliography) == "List" then
      for _, item in ipairs(meta.bibliography) do
        table.insert(bib_paths, stringify(item))
      end
    else
      table.insert(bib_paths, stringify(meta.bibliography))
    end
    for _, p in ipairs(bib_paths) do
      if p:lower():match("%.bib$") then
        parse_bib_file(p, claims)
      end
    end
  end
end

local function bool_meta(val, default)
  if val == nil then
    return default
  end
  if type(val) == "boolean" then
    return val
  end
  local s = stringify(val):lower()
  if s == "false" or s == "no" or s == "0" then
    return false
  end
  if s == "true" or s == "yes" or s == "1" then
    return true
  end
  return default
end

function Pandoc(doc)
  local cfg = doc.meta["verify-dois"] or {}
  local mode = cfg.mode and stringify(cfg.mode):lower() or "error"
  local check_retractions = bool_meta(cfg["check-retractions"], true)
  local check_mismatches = bool_meta(cfg["check-mismatches"], true)
  local skip_inline = bool_meta(cfg["skip-inline"], false)
  local year_tolerance = cfg["year-tolerance"] and tonumber(stringify(cfg["year-tolerance"])) or 0

  local mock_table = nil
  if cfg["mock-file"] then
    local raw = read_file(stringify(cfg["mock-file"]))
    local decoded = decode_json(raw)
    if type(decoded) == "table" then
      mock_table = {}
      for k, v in pairs(decoded) do
        mock_table[k:lower()] = v
      end
    end
  end

  local claims = {}
  collect_meta_claims(doc.meta, claims)

  if not skip_inline then
    doc:walk({
      Link = function(el)
        if el.target and el.target:lower():find("doi.org/10.", 1, true) then
          local doi = normalize_doi(el.target)
          if doi ~= "" then
            table.insert(claims, {
              doi = doi,
              source = "inline:link",
              citation_key = "",
              claimed_year = nil,
            })
          end
        end
      end,
      Str = function(el)
        for match in el.text:gmatch("(10%.%d%d%d%d+/[^%s\"'<>`%]%}]+)") do
          local doi = normalize_doi(match)
          if doi ~= "" then
            table.insert(claims, {
              doi = doi,
              source = "inline:text",
              citation_key = "",
              claimed_year = nil,
            })
          end
        end
      end,
    })
  end

  if #claims == 0 then
    return doc
  end

  local cache = {}
  local seen_claim = {}
  local failures = 0
  local checked = 0

  for _, claim in ipairs(claims) do
    local dedup = claim.doi:lower() .. "|" .. (claim.citation_key or "")
    if not seen_claim[dedup] then
      seen_claim[dedup] = true
      checked = checked + 1

      local key = claim.doi:lower()
      if not cache[key] then
        cache[key] = lookup_doi(claim.doi, mock_table)
      end
      local res = cache[key]

      local status = "VERIFIED"
      local detail = ""

      if not res.verified then
        status = "NOT_FOUND"
        failures = failures + 1
      elseif check_retractions and res.is_retracted then
        status = "RETRACTED"
        detail = " (retracted: " .. (res.retraction_source or "registry") .. ")"
        failures = failures + 1
      elseif check_mismatches and claim.claimed_year and res.official_years and #res.official_years > 0 then
        local matched = false
        for _, yr in ipairs(res.official_years) do
          if math.abs(claim.claimed_year - yr) <= year_tolerance then
            matched = true
            break
          end
        end
        if not matched then
          status = "MISMATCH"
          detail = string.format(
            " (claimed year %d != authoritative %d)",
            claim.claimed_year,
            res.official_years[1]
          )
          failures = failures + 1
        end
      end

      local key_label = (claim.citation_key ~= "") and (" [" .. claim.citation_key .. "]") or ""
      local title = (res.title and res.title ~= "") and res.title or "(no title)"
      io.stderr:write(
        string.format(
          "[pandoc-verify-dois] [%s] %s%s | %s | %s%s\n",
          status,
          claim.doi,
          key_label,
          claim.source,
          title,
          detail
        )
      )
    end
  end

  io.stderr:write(
    string.format(
      "[pandoc-verify-dois] Summary: %d checked, %d failing\n",
      checked,
      failures
    )
  )

  if failures > 0 and mode ~= "warn" then
    error(string.format("pandoc-verify-dois: %d citation verification failure(s)", failures))
  end

  return doc
end
