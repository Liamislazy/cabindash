-- CabinDash GitHub Lua Bridge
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
  tsvPath = SKIN:ReplaceVariables("#@#Data\\github_state.tsv")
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
  local acts = {}
  for line in content:gmatch("[^\r\n]+") do
    local cols = splitTab(line)
    local key = cols[1] or ""
    if key:match("^act_[1-4]$") then
      local idx = tonumber(key:sub(5))
      acts[idx] = {
        badge = cols[2] or "",
        title = cols[3] or "",
        subtitle = cols[4] or "",
        rel = cols[5] or "",
        url = cols[6] or ""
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
  local repos = data["repos"] or "0"
  local totalYear = data["total_year"] or "0"
  local streak = data["streak"] or "0"
  local todayVal = data["today"] or "0"
  local updated = data["updated"] or "--:--"
  local status = data["status"] or "ok"

  SKIN:Bang("!SetOption", "MeterUserMeta", "Text", "@" .. user .. " | " .. repos .. " repos")
  SKIN:Bang("!SetOption", "MeterUserMeta", "LeftMouseUpAction", formatAction("https://github.com/" .. user))
  SKIN:Bang("!SetOption", "MeterKpiYearVal", "Text", totalYear)
  SKIN:Bang("!SetOption", "MeterKpiStreakVal", "Text", streak .. "d")
  SKIN:Bang("!SetOption", "MeterKpiTodayVal", "Text", todayVal)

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

  -- Update 4 activity rows
  local hasAnyAct = false
  for i = 1, 4 do
    local a = acts[i] or { badge = "", title = "", subtitle = "", rel = "", url = "" }
    if trim(a.title) ~= "" then
      hasAnyAct = true
      SKIN:Bang("!SetOption", "MeterActBadge" .. i, "Text", a.badge)
      SKIN:Bang("!SetOption", "MeterActTitle" .. i, "Text", a.title)
      SKIN:Bang("!SetOption", "MeterActSub" .. i, "Text", a.subtitle)
      SKIN:Bang("!SetOption", "MeterActTime" .. i, "Text", a.rel)
      SKIN:Bang("!SetOption", "MeterActHit" .. i, "LeftMouseUpAction", formatAction(a.url))
      SKIN:Bang("!ShowMeterGroup", "ActRow" .. i)
    else
      SKIN:Bang("!HideMeterGroup", "ActRow" .. i)
    end
  end

  if not hasAnyAct then
    SKIN:Bang("!SetOption", "MeterActEmpty", "Text", (status ~= "ok") and status or "No recent public activity")
    SKIN:Bang("!ShowMeter", "MeterActEmpty")
  else
    SKIN:Bang("!HideMeter", "MeterActEmpty")
  end

  SKIN:Bang("!SetOption", "MeterFooterLeft", "Text", (status == "ok") and "github.com | live" or ("Status: " .. status))
  SKIN:Bang("!SetOption", "MeterFooterRight", "Text", "Synced " .. updated)

  SKIN:Bang("!UpdateMeter", "*")
  SKIN:Bang("!Redraw")
  return ver
end
