-- CabinDash Kaggle Profile, Heatmap & Competition Rankings Lua Bridge
local tsvPath = ""
local lastVersion = ""
local lastScale = ""

local function splitTab(line)
  local parts = {}
  local start = 1
  while true do
    local pos = string.find(line, "\t", start, true)
    if not pos then
      table.insert(parts, string.sub(line, start))
      break
    end
    table.insert(parts, string.sub(line, start, pos - 1))
    start = pos + 1
  end
  return parts
end

local function trim(s)
  if not s then return "" end
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function formatAction(url)
  if url and url ~= "" and url:match("^https?://") then
    return '["' .. url .. '"]'
  end
  return ""
end

function Initialize()
  tsvPath = SKIN:ReplaceVariables("#@#Data\\kaggle_state.tsv")
  lastVersion = ""
  lastScale = ""
end

function Update()
  local f = io.open(tsvPath, "r")
  if not f then
    return "Waiting for service..."
  end
  local content = f:read("*a")
  f:close()
  if not content or content == "" then
    return "Empty state"
  end

  local data = {}
  local comps = {}
  for line in content:gmatch("[^\r\n]+") do
    local cols = splitTab(line)
    local key = cols[1] or ""
    if key:match("^comp_[1-4]$") then
      local idx = tonumber(key:sub(6))
      comps[idx] = {
        rank = cols[2] or "",
        title = cols[3] or "",
        subtitle = cols[4] or "",
        delta = cols[5] or "",
        dir = cols[6] or "flat",
        url = cols[7] or "",
        medal = cols[8] or "none"
      }
    else
      data[key] = cols[2] or ""
    end
  end

  local scaleStr = SKIN:GetVariable("Scale", "1.0")
  local scale = tonumber(scaleStr) or 1.0
  local ver = data["version"] or ""
  if ver == lastVersion and scaleStr == lastScale then
    return ver
  end
  lastVersion = ver
  lastScale = scaleStr

  local user = data["user"] or "username"
  local tier = data["tier"] or ""
  local activeComps = data["active_comps"] or "0"
  local totalYear = data["total_year"] or "0"
  local streak = data["streak"] or "0"
  local bestPct = data["best_rank_pct"] or "--"
  local summary = data["summary"] or ""
  local updated = data["updated"] or "--:--"
  local status = data["status"] or "ok"

  local metaParts = "@" .. user
  if tier ~= "" then
    metaParts = metaParts .. " | " .. tier
  end
  metaParts = metaParts .. " | " .. activeComps .. " active"

  SKIN:Bang("!SetOption", "MeterUserMeta", "Text", metaParts)
  SKIN:Bang("!SetOption", "MeterUserMeta", "LeftMouseUpAction", formatAction("https://www.kaggle.com/" .. user))
  SKIN:Bang("!SetOption", "MeterKpiYearVal", "Text", totalYear)
  SKIN:Bang("!SetOption", "MeterKpiStreakVal", "Text", streak .. "d")
  SKIN:Bang("!SetOption", "MeterKpiBestVal", "Text", bestPct)

  -- Update 126 heatmap shapes (18 weeks x 7 days)
  local hmRaw = data["heatmap"] or ""
  local cells = {}
  for lvl in hmRaw:gmatch("(%d)") do
    table.insert(cells, tonumber(lvl) or 0)
  end
  for k = 0, 125 do
    local col = math.floor(k / 7)
    local row = k % 7
    local shapeKey = (k == 0) and "Shape" or ("Shape" .. tostring(k + 1))
    local lvl = cells[k + 1] or 0
    if lvl < 0 then lvl = 0 elseif lvl > 4 then lvl = 4 end
    local x = col * 14 * scale
    local y = row * 14 * scale
    local sz = 11 * scale
    local rad = 2.5 * scale
    local shapeDef = string.format("Rectangle %.2f,%.2f,%.2f,%.2f,%.2f | Extend L%d", x, y, sz, sz, rad, lvl)
    SKIN:Bang("!SetOption", "MeterHeatmap", shapeKey, shapeDef)
  end

  local colUp = SKIN:GetVariable("StatusDone", "74,222,128,255")
  local colDown = SKIN:GetVariable("StatusError", "248,113,113,255")
  local colFlat = SKIN:GetVariable("TextMuted", "148,166,180,175")
  local colAccent = SKIN:GetVariable("AccentR", "250") .. "," .. SKIN:GetVariable("AccentG", "126") .. "," .. SKIN:GetVariable("AccentB", "0") .. ",255"

  local medalStyles = {
    gold   = { fill = "250,204,21,255",  stroke = "254,240,138,255", text = "250,204,21,255"  },
    silver = { fill = "203,213,225,255", stroke = "248,250,252,255", text = "226,232,240,255" },
    bronze = { fill = "217,138,76,255",  stroke = "245,189,140,255", text = "232,158,98,255"  }
  }

  -- Update 4 competition ranking rows
  local hasAny = false
  for i = 1, 4 do
    local c = comps[i] or { rank = "", title = "", subtitle = "", delta = "", dir = "flat", url = "", medal = "none" }
    if trim(c.title) ~= "" then
      hasAny = true
      local dCol = colFlat
      if c.dir == "up" then
        dCol = colUp
      elseif c.dir == "down" then
        dCol = colDown
      end
      local ms = medalStyles[c.medal]
      SKIN:Bang("!SetOption", "MeterCompRank" .. i, "Text", c.rank)
      SKIN:Bang("!SetOption", "MeterCompRank" .. i, "FontColor", ms and ms.text or colAccent)
      SKIN:Bang("!SetOption", "MeterCompTitle" .. i, "Text", c.title)
      SKIN:Bang("!SetOption", "MeterCompSub" .. i, "Text", c.subtitle)
      SKIN:Bang("!SetOption", "MeterCompDelta" .. i, "Text", c.delta)
      SKIN:Bang("!SetOption", "MeterCompDelta" .. i, "FontColor", dCol)
      SKIN:Bang("!SetOption", "MeterCompHit" .. i, "LeftMouseUpAction", formatAction(c.url))
      SKIN:Bang("!ShowMeterGroup", "CompRow" .. i)

      if ms then
        local my = (246 + (i - 1) * 30 + 14) * scale
        local s1 = string.format("Ellipse %.2f,%.2f,%.2f | Fill Color %s | StrokeWidth %.2f | Stroke Color %s",
          23 * scale, my, 5.2 * scale, ms.fill, math.max(0.8, 1.0 * scale), ms.stroke)
        local s2 = string.format("Ellipse %.2f,%.2f,%.2f | Fill Color 0,0,0,0 | StrokeWidth %.2f | Stroke Color %s",
          23 * scale, my, 2.2 * scale, math.max(0.6, 0.8 * scale), ms.stroke)
        SKIN:Bang("!SetOption", "MeterCompMedal" .. i, "Shape", s1)
        SKIN:Bang("!SetOption", "MeterCompMedal" .. i, "Shape2", s2)
        SKIN:Bang("!ShowMeter", "MeterCompMedal" .. i)
      else
        SKIN:Bang("!HideMeter", "MeterCompMedal" .. i)
      end
    else
      SKIN:Bang("!HideMeterGroup", "CompRow" .. i)
      SKIN:Bang("!HideMeter", "MeterCompMedal" .. i)
    end
  end

  if not hasAny then
    SKIN:Bang("!SetOption", "MeterCompEmpty", "Text", (status ~= "ok") and status or "No ranked competitions yet")
    SKIN:Bang("!ShowMeter", "MeterCompEmpty")
  else
    SKIN:Bang("!HideMeter", "MeterCompEmpty")
  end

  local footLeft = (status == "ok") and ("kaggle.com" .. (summary ~= "" and (" | " .. summary) or "")) or ("Status: " .. status)
  SKIN:Bang("!SetOption", "MeterFooterLeft", "Text", footLeft)
  SKIN:Bang("!SetOption", "MeterFooterRight", "Text", "Synced " .. updated)

  SKIN:Bang("!UpdateMeter", "*")
  SKIN:Bang("!Redraw")
  return ver
end
