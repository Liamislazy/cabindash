-- CabinDash Kaggle + Colab Notebooks Lua Bridge
local tsvPath = ""
local lastVersion = ""
local lastFilter = ""
local currentFilter = "ALL"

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

local function formatAction(url)
  if url and url ~= "" and url:match("^https?://") then
    return '["' .. url .. '"]'
  end
  return ""
end

function Initialize()
  tsvPath = SKIN:ReplaceVariables("#@#Data\\notebooks_state.tsv")
  currentFilter = SKIN:GetVariable("Filter", "ALL")
  lastVersion = ""
  lastFilter = ""
end

function SetFilter(mode)
  if mode ~= "ALL" and mode ~= "KAGGLE" and mode ~= "COLAB" then
    mode = "ALL"
  end
  currentFilter = mode
  SKIN:Bang("!SetVariable", "Filter", mode)
  lastVersion = ""
  Update()
end

local function updateTabs(scale)
  local activeCol = SKIN:GetVariable("AccentR", "250") .. "," .. SKIN:GetVariable("AccentG", "126") .. "," .. SKIN:GetVariable("AccentB", "0") .. ",255"
  local mutedCol = SKIN:GetVariable("TextMuted", "148,166,180,175")

  SKIN:Bang("!SetOption", "MeterTabAll", "FontColor", (currentFilter == "ALL") and activeCol or mutedCol)
  SKIN:Bang("!SetOption", "MeterTabKaggle", "FontColor", (currentFilter == "KAGGLE") and activeCol or mutedCol)
  SKIN:Bang("!SetOption", "MeterTabColab", "FontColor", (currentFilter == "COLAB") and activeCol or mutedCol)

  local x = 18 * scale
  local w = 28 * scale
  if currentFilter == "KAGGLE" then
    x = 56 * scale
    w = 54 * scale
  elseif currentFilter == "COLAB" then
    x = 120 * scale
    w = 46 * scale
  end
  local y = 66 * scale
  local h = 2 * scale
  SKIN:Bang("!SetOption", "MeterTabIndicator", "Shape", string.format("Rectangle %.2f,%.2f,%.2f,%.2f,1 | Fill Color %s | StrokeWidth 0", x, y, w, h, activeCol))
end

function Update()
  local f = io.open(tsvPath, "r")
  if not f then
    return "Waiting for service..."
  end
  local content = f:read("*a")
  f:close()
  if not content or content == "" then
    return "Empty"
  end

  local meta = {}
  local items = {}
  for line in content:gmatch("[^\r\n]+") do
    local cols = splitTab(line)
    local key = cols[1] or ""
    if key == "item" then
      table.insert(items, {
        platform = cols[2] or "",
        status = cols[3] or "idle",
        title = cols[4] or "",
        subtitle = cols[5] or "",
        badge = cols[6] or "",
        url = cols[7] or ""
      })
    else
      meta[key] = cols[2] or ""
    end
  end

  local ver = meta["version"] or ""
  local scaleStr = SKIN:GetVariable("Scale", "1.0")
  local scale = tonumber(scaleStr) or 1.0
  if ver == lastVersion and currentFilter == lastFilter then
    return ver
  end
  lastVersion = ver
  lastFilter = currentFilter

  updateTabs(scale)

  local runningCount = tonumber(meta["running_count"] or "0") or 0
  local kgConfigured = (meta["kaggle_configured"] == "1")
  local kgSummary = meta["kaggle_summary"] or "Not connected"
  local coConnected = (meta["colab_connected"] == "1")
  local coTabs = tonumber(meta["colab_tab_count"] or "0") or 0
  local updated = meta["updated"] or "--:--"

  local colRunning = SKIN:GetVariable("StatusRunning", "250,165,45,255")
  local colDone = SKIN:GetVariable("StatusDone", "74,222,128,255")
  local colErr = SKIN:GetVariable("StatusError", "248,113,113,255")
  local colIdle = SKIN:GetVariable("StatusIdle", "148,166,180,185")
  local colAccent = SKIN:GetVariable("AccentR", "250") .. "," .. SKIN:GetVariable("AccentG", "126") .. "," .. SKIN:GetVariable("AccentB", "0") .. ",255"

  if runningCount > 0 then
    SKIN:Bang("!SetOption", "MeterRunBadge", "Text", "LIVE (" .. runningCount .. ")")
    SKIN:Bang("!SetOption", "MeterRunBadge", "FontColor", colRunning)
  else
    SKIN:Bang("!SetOption", "MeterRunBadge", "Text", "IDLE")
    SKIN:Bang("!SetOption", "MeterRunBadge", "FontColor", colIdle)
  end

  -- Filter items
  local filtered = {}
  for _, it in ipairs(items) do
    if currentFilter == "ALL" or it.platform == currentFilter then
      table.insert(filtered, it)
    end
  end

  local visible = math.min(6, #filtered)
  for i = 1, 6 do
    if i <= visible then
      local it = filtered[i]
      local isKaggle = (it.platform == "KAGGLE")
      local tag = isKaggle and "KG" or "CO"
      local tagColor = isKaggle and "88,196,246,255" or colAccent

      local stColor = colIdle
      if it.status == "running" or it.status == "queued" then
        stColor = colRunning
      elseif it.status == "finished" then
        stColor = colDone
      elseif it.status == "error" then
        stColor = colErr
      end

      local dotY = (76 + (i - 1) * 38 + 13) * scale
      local dotDef = string.format("Ellipse %.2f,%.2f,%.2f | Fill Color %s | StrokeWidth 0", 21 * scale, dotY, 3 * scale, stColor)
      SKIN:Bang("!SetOption", "MeterNbDot" .. i, "Shape", dotDef)
      SKIN:Bang("!SetOption", "MeterNbTag" .. i, "Text", tag)
      SKIN:Bang("!SetOption", "MeterNbTag" .. i, "FontColor", tagColor)
      SKIN:Bang("!SetOption", "MeterNbTitle" .. i, "Text", it.title)
      SKIN:Bang("!SetOption", "MeterNbStatus" .. i, "Text", it.badge)
      SKIN:Bang("!SetOption", "MeterNbStatus" .. i, "FontColor", stColor)
      SKIN:Bang("!SetOption", "MeterNbSub" .. i, "Text", it.subtitle)
      SKIN:Bang("!SetOption", "MeterNbHit" .. i, "LeftMouseUpAction", formatAction(it.url))
      SKIN:Bang("!ShowMeterGroup", "NbRow" .. i)
    else
      SKIN:Bang("!HideMeterGroup", "NbRow" .. i)
    end
  end

  if visible == 0 then
    local emptyTitle = "No notebooks tracked yet"
    local emptySub = "Click the gear icon above to link Kaggle & Colab"
    if currentFilter == "KAGGLE" and not kgConfigured then
      emptyTitle = "Connect Kaggle in Setup"
      emptySub = "Import kaggle.json or paste API key"
    elseif currentFilter == "KAGGLE" and kgConfigured then
      emptyTitle = "No Kaggle notebooks found"
      emptySub = kgSummary
    elseif currentFilter == "COLAB" and not coConnected then
      emptyTitle = "Install Colab Extension"
      emptySub = "Click here to open Setup instructions"
    elseif currentFilter == "COLAB" and coConnected then
      emptyTitle = "Colab bridge connected"
      emptySub = "Open a Colab tab to track live runs"
    elseif not kgConfigured and not coConnected then
      emptyTitle = "Connect Kaggle & Colab"
      emptySub = "Click here to open CabinDash Setup"
    end
    SKIN:Bang("!SetOption", "MeterNbEmptyTitle", "Text", emptyTitle)
    SKIN:Bang("!SetOption", "MeterNbEmptySub", "Text", emptySub)
    SKIN:Bang("!ShowMeterGroup", "NbEmpty")
  else
    SKIN:Bang("!HideMeterGroup", "NbEmpty")
  end

  local kgLine = kgConfigured and ("Kaggle: " .. kgSummary) or "Kaggle: Not connected"
  local coLine = coConnected and ("Colab: Ready | " .. coTabs .. " tab" .. (coTabs == 1 and "" or "s")) or "Colab: Extension offline"
  SKIN:Bang("!SetOption", "MeterFooterKg", "Text", kgLine)
  SKIN:Bang("!SetOption", "MeterFooterCo", "Text", coLine)
  SKIN:Bang("!SetOption", "MeterFooterCo", "FontColor", coConnected and colDone or SKIN:GetVariable("TextMuted", "148,166,180,175"))
  SKIN:Bang("!SetOption", "MeterFooterTime", "Text", updated)

  SKIN:Bang("!UpdateMeter", "*")
  SKIN:Bang("!Redraw")
  return ver
end
