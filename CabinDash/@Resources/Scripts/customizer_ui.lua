-- CabinDash Customizer UI state styling helper
function Initialize()
  local mode = tonumber(SKIN:GetVariable("CardMode", "1")) or 1
  local op = tonumber(SKIN:GetVariable("CardOpacity", "165")) or 165
  local scale = tonumber(SKIN:GetVariable("Scale", "1.0")) or 1.0
  local fontPreset = SKIN:GetVariable("FontPreset", "Jakarta")
  local ar = tonumber(SKIN:GetVariable("AccentR", "250")) or 250
  local ag = tonumber(SKIN:GetVariable("AccentG", "126")) or 126
  local ab = tonumber(SKIN:GetVariable("AccentB", "0")) or 0
  local accentRgb = ar .. "," .. ag .. "," .. ab
  local accentSolid = accentRgb .. ",255"
  local darkText = "15,22,28,255"
  local lightText = "240,245,250,255"
  local mutedText = "195,210,220,220"

  -- Surface toggle buttons
  local gFill = (mode == 1) and (accentRgb .. ",220") or "255,255,255,22"
  local mFill = (mode == 0) and (accentRgb .. ",220") or "255,255,255,22"
  SKIN:Bang("!SetOption", "MeterBtnGlassBg", "Shape",
    string.format("Rectangle %.2f,%.2f,%.2f,%.2f,%.2f | Fill Color %s | StrokeWidth 0", 82*scale, 34*scale, 68*scale, 22*scale, 6*scale, gFill))
  SKIN:Bang("!SetOption", "MeterBtnGlassTxt", "FontColor", (mode == 1) and darkText or lightText)
  SKIN:Bang("!SetOption", "MeterBtnMinBg", "Shape",
    string.format("Rectangle %.2f,%.2f,%.2f,%.2f,%.2f | Fill Color %s | StrokeWidth 0", 156*scale, 34*scale, 76*scale, 22*scale, 6*scale, mFill))
  SKIN:Bang("!SetOption", "MeterBtnMinTxt", "FontColor", (mode == 0) and darkText or lightText)

  -- Opacity highlights
  local ops = { { "MeterOp30", 77 }, { "MeterOp50", 128 }, { "MeterOp65", 165 }, { "MeterOp80", 204 }, { "MeterOp92", 235 } }
  for _, p in ipairs(ops) do
    local isAct = (mode == 1 and math.abs(op - p[2]) <= 4)
    SKIN:Bang("!SetOption", p[1], "FontColor", isAct and accentSolid or mutedText)
  end

  -- Accent swatches
  local swatches = {
    { key = "Shape",  x = 94,  r = 250, g = 126, b = 0,   ring = "255,255,255,235" },
    { key = "Shape2", x = 126, r = 78,  g = 205, b = 196, ring = "255,255,255,235" },
    { key = "Shape3", x = 158, r = 255, g = 107, b = 107, ring = "255,255,255,235" },
    { key = "Shape4", x = 190, r = 167, g = 139, b = 250, ring = "255,255,255,235" },
    { key = "Shape5", x = 222, r = 255, g = 255, b = 255, ring = "250,126,0,235"   },
  }
  for _, s in ipairs(swatches) do
    local selected = (ar == s.r and ag == s.g and ab == s.b)
    local sw = selected and 2 or 0
    local def = string.format("Ellipse %.2f,%.2f,%.2f | Fill Color %d,%d,%d,255 | StrokeWidth %d | Stroke Color %s",
      s.x*scale, 117*scale, 10*scale, s.r, s.g, s.b, sw, s.ring)
    SKIN:Bang("!SetOption", "MeterSwatches", s.key, def)
  end

  -- Scale highlights
  local scales = { { "MeterSc085", 0.85 }, { "MeterSc095", 0.95 }, { "MeterSc100", 1.0 }, { "MeterSc110", 1.1 }, { "MeterSc120", 1.2 } }
  for _, sc in ipairs(scales) do
    local isAct = (math.abs(scale - sc[2]) < 0.02)
    SKIN:Bang("!SetOption", sc[1], "FontColor", isAct and accentSolid or mutedText)
  end

  -- Font preset highlights
  local fonts = {
    { "MeterFtJakarta", "Jakarta" },
    { "MeterFtOutfit",  "Outfit"  },
    { "MeterFtSpace",   "Space"   },
    { "MeterFtSegoe",   "Segoe"   },
  }
  for _, ft in ipairs(fonts) do
    SKIN:Bang("!SetOption", ft[1], "FontColor", (fontPreset == ft[2]) and accentSolid or mutedText)
  end

  SKIN:Bang("!UpdateMeter", "*")
  SKIN:Bang("!Redraw")
end

function Update()
  return 1
end
