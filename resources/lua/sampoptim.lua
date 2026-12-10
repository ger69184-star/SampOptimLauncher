--[[
  sampoptim.lua — оптимизация и «красота» для SampOptimLauncher
  Работает под MoonLoader (GTA San Andreas 1.0 US) и читает конфиг
  moonloader/sampoptim_config.json, который записывает лаунчер.
  Настройки применяются «на лету»: меняете ползунок в лаунчере —
  скрипт подхватывает конфиг в игре (без перезапуска).

  Что регулируется:
    far_clip / fog_start  — дальность прорисовки и тумана (множитель);
    clouds                — плотность облаков (0..1);
    particles             — частицы (выкл = максимум FPS);
    shadows               — тени (выкл = максимум FPS);
    postfx                — пост-обработка (выкл = без тёмного экрана);
    water_saturation      — насыщенность воды (красота);
    night_glow            — яркость ночных огней (красота);
    color_filter          — тёплый/нейтральный/холодный тон неба (красота).

  Адреса — GTA San Andreas 1.0 US (источник: plugin-sdk, DK22Pac/plugin-sdk;
  адреса пост-обработки — из проверенного скрипта noPostFX). Перед любым
  патчем выполняются проверки версии игры; при несовпадении — ничего не
  пишется, об этом пишется в лог.
]]

script_name('sampoptim')
script_author('SampOptimLauncher')
script_description('Оптимизация и красота от SampOptimLauncher')
script_version('1.0.0')

local memory = require 'memory'

-- ---------------------------------------------------------------------------
-- Адреса (GTA SA 1.0 US)
-- ---------------------------------------------------------------------------
local ADDR = {
  far_clip      = 0xB7B1D0,  -- signed short[184]  (CTimeCycle::m_fFarClip)
  fog_start     = 0xB7B060,  -- signed short[184]  (CTimeCycle::m_fFogStart)
  cloud_alpha   = 0xB7A200,  -- uint8[184]         (CTimeCycle::m_fCloudAlpha)
  postfx1_alpha = 0xB7A598,  -- uint8[184]
  postfx2_alpha = 0xB7A2B8,  -- uint8[184]
  water_red     = 0xB7AAA0,  -- uint8[184]
  water_green   = 0xB7A9E8,  -- uint8[184]
  water_blue    = 0xB7A930,  -- uint8[184]
  night_glow    = 0xB7AFA8,  -- uint8[184] (яркость огней на земле)
  sky_top_r     = 0xB7BF78,  -- uint8[45]
  sky_top_g     = 0xB7BEC0,
  sky_top_b     = 0xB7BE08,
  sky_bot_r     = 0xB7BD50,  -- uint8[184]
  sky_bot_g     = 0xB7BC98,
  sky_bot_b     = 0xB7BBE0,
}

local N_TIMECYC = 184
local N_SKY_TOP = 45

-- Код-патчи: тени и частицы (GTA SA 1.0 US).
-- Все функции CShadows — cdecl (статические), поэтому достаточно `ret`.
-- FxManager_c/CParticle — thiscall: callee снимает аргументы → `ret 8`.
local SHADOW_PATCHES = {
  { addr = 0x707FA0, bytes = { 0xC3 } },              -- RenderExtraPlayerShadows
  { addr = 0x708300, bytes = { 0xC3 } },              -- RenderStaticShadows
  { addr = 0x70A960, bytes = { 0xC3 } },              -- RenderStoredShadows
  { addr = 0x707CA0, bytes = { 0xC3 } },              -- StoreRealTimeShadow
  { addr = 0x707390, bytes = { 0xC3 } },              -- StoreShadowToBeRendered (16 арг.)
  { addr = 0x707930, bytes = { 0xC3 } },              -- StoreShadowToBeRendered (10 арг.)
  { addr = 0x707B40, bytes = { 0xC3 } },              -- StoreShadowForPedObject
  { addr = 0x706F60, bytes = { 0xC3 } },              -- AddPermanentShadow
  { addr = 0x70BDA0, bytes = { 0xC3 } },              -- StoreShadowForVehicle
  { addr = 0x70C500, bytes = { 0xC3 } },              -- StoreCarLightShadow
  { addr = 0x70C750, bytes = { 0xC3 } },              -- StoreShadowForPole
  { addr = 0x70BA00, bytes = { 0x31, 0xC0, 0xC3 } },  -- StoreStaticShadow → false
}

local PARTICLE_PATCHES = {
  { addr = 0x4A92A0, bytes = { 0xC2, 0x08, 0x00 } },             -- FxManager_c::Render (thiscall, 2 арг.)
  { addr = 0x4A9A80, bytes = { 0xC2, 0x08, 0x00 } },             -- FxManager_c::Update (thiscall, 2 арг.)
  { addr = 0x4AAF70, bytes = { 0x31, 0xC0, 0xC2, 0x08, 0x00 } }, -- CParticle::Update → false (thiscall)
}

-- Патчи пост-обработки и «тёмного timecyc» — из проверенного noPostFX.
local POSTFX_PATCHES = {
  { addr = 7358314, size = 4, value = -988281383 },
  { addr = 7358318, size = 4, value = 1448280247 },
}
local DARKFIX_PATCHES = {}
for i = 6359759, 6359764 do
  table.insert(DARKFIX_PATCHES, { addr = i, size = 1, value = 144 }) -- NOP
end
for i = 6359778, 6359787 do
  table.insert(DARKFIX_PATCHES, { addr = i, size = 1, value = 144 }) -- NOP
end
table.insert(DARKFIX_PATCHES, { addr = 5637016, size = 4, value = 12044024 })
table.insert(DARKFIX_PATCHES, { addr = 5637032, size = 4, value = 12044024 })
table.insert(DARKFIX_PATCHES, { addr = 5637048, size = 4, value = 12044024 })
table.insert(DARKFIX_PATCHES, { addr = 5636920, size = 4, value = 12044048 })
table.insert(DARKFIX_PATCHES, { addr = 5636936, size = 4, value = 12044072 })
table.insert(DARKFIX_PATCHES, { addr = 5636952, size = 4, value = 12044096 })

-- «Все» ambient-яркости, пока пост-обработка выключена (из noPostFX).
local AMBIENT_FIX = {
  { addr = 9228384,  value = 1.0 },
  { addr = 12044024, value = 0.4 },
  { addr = 12044048, value = 0.4 },
  { addr = 12044072, value = 0.4 },
  { addr = 12044096, value = 0.4 },
}

-- Кап FPS и стабильный отклик (GTA SA 1.0 US; адреса сверены с кодом exe
-- и инструментом ExternalFrameLimiter, lotsofs/ExternalFrameLimiter):
--   0xC1704C  RsGlobal.frameLimit (dword) — сколько кадров/с допускает
--             главный цикл (игра пишет туда 30 при старте);
--   0xBA6794  FrontEndMenuManager.m_bFrameLimiter (byte) — включает ли
--             цикл проверку frameLimit (без неё лимит игнорируется);
--   0x53E94A  Idle: 83 F8 0E 72 E1 (cmp eax,14h; jb) — «14-мс задержка»,
--             из-за которой кадры идут пачками (33/47 мс при капе 30) и
--             отклик мыши/клавиш «прыгает». Замена байта 0E→00 убирает
--             ожидание → ровные интервалы → стабильный отклик.
local FRAME_LIMIT_ADDR = 0xC1704C
local LIMITER_ON_ADDR = 0xBA6794
local FRAME_DELAY_ADDR = 0x53E94A

-- NoLimiterVsync (ExternalFrameLimiter): на 0x745240 лежит
--   A0 94 67 BA 00 84 C0 75 0D   (mov al,[BA6794]; test al,al; jnz +0D)
-- При включённом капе кадр ждёт вертикальную синхронизацию → буфер
-- кадров → задержка «рука → экран». Замена операнда 0D→00 по адресу
-- 0x745248 убирает это ожидание (только пока лимитер включён).
local VSYNC_PATCH_ADDR = 0x745240
local VSYNC_SIG = { 0xA0, 0x94, 0x67, 0xBA, 0x00, 0x84, 0xC0, 0x75, 0x0D }

-- CTimer::m_FrameCounter — для расчёта FPS оверлея.
local FRAME_COUNTER_ADDR = 0xB7CB4C

-- Допустимые первые байты функций («пролог») для проверки версии игры.
local PROLOGUES = {
  [0x55] = true, [0x53] = true, [0x56] = true, [0x57] = true,
  [0x51] = true, [0x52] = true, [0x83] = true, [0x8B] = true,
  [0x6A] = true, [0x68] = true, [0x81] = true, [0x40] = true,
  [0x41] = true, [0x42] = true, [0x43] = true, [0x44] = true,
  [0x45] = true, [0x46] = true, [0x47] = true, [0x8B] = true,
}

-- ---------------------------------------------------------------------------
-- Конфиг
-- ---------------------------------------------------------------------------
local DEFAULT_CONFIG = {
  far_clip = 0.75,
  fog_start = 0.75,
  particles = true,
  shadows = true,
  postfx = true,
  clouds = 0.6,
  water_saturation = 1.0,
  night_glow = 1.0,
  color_filter = 'neutral',
  fps_limit = 60,       -- кап: 0 = без лимита, иначе 30/60/100/120
  stable_input = true,  -- ровный отклик: убрать 14-мс двойной кадр
  fps_overlay = false,  -- оверлей FPS поверх игры
  low_latency = true,   -- vsync-off при капе: меньше очередь кадров
}

local cfg = {}
for k, v in pairs(DEFAULT_CONFIG) do cfg[k] = v end

local function config_path()
  return getGameDirectory() .. '\\moonloader\\sampoptim_config.json'
end

local function read_field(str, key, kind)
  if kind == 'bool' then
    local v = str:match('"' .. key .. '"%s*:%s*(%a+)')
    if v == 'true' then return true end
    if v == 'false' then return false end
    return nil
  elseif kind == 'num' then
    local v = str:match('"' .. key .. '"%s*:%s*([%-%d%.]+)')
    return tonumber(v)
  else
    return str:match('"' .. key .. '"%s*:%s*"([^"]*)"')
  end
end

local function load_config()
  local f = io.open(config_path(), 'r')
  if not f then return nil end
  local content = f:read('*a')
  f:close()
  if not content then return nil end
  local new = {}
  for k, v in pairs(DEFAULT_CONFIG) do new[k] = v end
  local n
  n = read_field(content, 'far_clip', 'num');           if n then new.far_clip = n end
  n = read_field(content, 'fog_start', 'num');          if n then new.fog_start = n end
  n = read_field(content, 'particles', 'bool');         if n ~= nil then new.particles = n end
  n = read_field(content, 'shadows', 'bool');           if n ~= nil then new.shadows = n end
  n = read_field(content, 'postfx', 'bool');            if n ~= nil then new.postfx = n end
  n = read_field(content, 'clouds', 'num');             if n then new.clouds = n end
  n = read_field(content, 'water_saturation', 'num');   if n then new.water_saturation = n end
  n = read_field(content, 'night_glow', 'num');         if n then new.night_glow = n end
  n = read_field(content, 'fps_limit', 'num');          if n then new.fps_limit = n end
  n = read_field(content, 'stable_input', 'bool');      if n ~= nil then new.stable_input = n end
  n = read_field(content, 'fps_overlay', 'bool');       if n ~= nil then new.fps_overlay = n end
  local s = read_field(content, 'color_filter', 'str')
  if s then new.color_filter = s end
  return new
end

local function config_changed(a, b)
  for k, v in pairs(DEFAULT_CONFIG) do
    if a[k] ~= b[k] then return true end
  end
  return false
end

-- ---------------------------------------------------------------------------
-- Сохранённые оригинальные данные (для отката)
-- ---------------------------------------------------------------------------
local orig = {
  far = nil, fog = nil, clouds = nil, water = nil, glow = nil,
  sky_top = nil, sky_bot = nil,
  ambient = nil,   -- оригинальный float яркости (noPostFX)
  limiter_byte = nil,   -- оригинальный байт Frame Limiter (0xBA6794)
  frame_limit = nil,    -- оригинальный RsGlobal.frameLimit
  delay_byte = nil,     -- оригинальный байт 14-мс задержки (0x53E94C)
  vsync_byte = nil,     -- оригинальный операнд vsync-ожидания (0x745248)
  frame_state_captured = false,
  code = {},       -- [addr] = {size, bytes}
  arrays_captured = false,
}
-- Состояние = «как сейчас в игре». Игра стартует с оригиналом:
-- пост-обработка вкл, тени вкл, частицы вкл.
local applied = {
  shadows = true,
  particles = true,
  postfx = true,
}
local memory_ok = false

local function log(msg)
  print('[sampoptim] ' .. tostring(msg))
end

-- ---------------------------------------------------------------------------
-- Чтение/запись памяти
-- ---------------------------------------------------------------------------
-- Чтение без знака (независимо от того, как memory.read трактует размеры).
local function read_u8(addr)
  return bit.band(memory.read(addr, 1, false), 0xFF)
end

local function read_u16(addr)
  return bit.band(memory.read(addr, 2, false), 0xFFFF)
end

local function write_bytes(addr, value, size)
  memory.write(addr, value, size, false)
end

local function write_code(addr, bytes)
  -- Запись в код: по байту, сняв защиту (virtualProtect = true).
  -- ВАЖНО: memory.write принимает число, а не таблицу — много байт
  -- записываем строго по одному, иначе много-байтовые патчи (C2 08 00
  -- и т.п.) исказились бы и игра вылетела.
  for i = 1, #bytes do
    memory.write(addr + i - 1, bytes[i], 1, true)
  end
end

local function save_code(addr, size)
  if orig.code[addr] then return end
  local bytes = {}
  for i = 0, size - 1 do
    bytes[i + 1] = read_u8(addr + i)
  end
  orig.code[addr] = { size = size, bytes = bytes }
end

local function restore_code(addr)
  local saved = orig.code[addr]
  if not saved then return end
  for i = 1, saved.size do
    memory.write(addr + i - 1, saved.bytes[i], 1, true)
  end
end

-- ---------------------------------------------------------------------------
-- Проверка версии игры перед патчами
-- ---------------------------------------------------------------------------
local function verify_timecyc()
  -- Большинство значений FarClip в оригинале лежат в разумном диапазоне.
  local ok = 0
  for i = 0, N_TIMECYC - 1 do
    local v = read_u16(ADDR.far_clip + i * 2)
    if v >= 30 and v <= 8000 then ok = ok + 1 end
  end
  return ok >= 150
end

local function verify_prologue(list)
  for _, p in ipairs(list) do
    local b = read_u8(p.addr)
    if not PROLOGUES[b] then
      log('неожиданный байт функции 0x' .. string.format('%X', p.addr) ..
          ' (' .. b .. ') — версия игры не 1.0 US? патч пропущен')
      return false
    end
  end
  return true
end

-- ---------------------------------------------------------------------------
-- Захват оригинальных массивов timecyc
-- ---------------------------------------------------------------------------
local function capture_arrays()
  if orig.arrays_captured then return true end
  if not verify_timecyc() then
    log('проверка timecyc не пройдена — оптимизация отключена (нужна GTA SA 1.0 US)')
    return false
  end
  orig.far = {}
  orig.fog = {}
  for i = 0, N_TIMECYC - 1 do
    orig.far[i] = read_u16(ADDR.far_clip + i * 2)
    orig.fog[i] = read_u16(ADDR.fog_start + i * 2)
  end
  orig.clouds = {}
  orig.glow = {}
  orig.water = { r = {}, g = {}, b = {} }
  for i = 0, N_TIMECYC - 1 do
    orig.clouds[i] = read_u8(ADDR.cloud_alpha + i)
    orig.glow[i] = read_u8(ADDR.night_glow + i)
    orig.water.r[i] = read_u8(ADDR.water_red + i)
    orig.water.g[i] = read_u8(ADDR.water_green + i)
    orig.water.b[i] = read_u8(ADDR.water_blue + i)
  end
  orig.sky_top = { r = {}, g = {}, b = {} }
  for i = 0, N_SKY_TOP - 1 do
    orig.sky_top.r[i] = read_u8(ADDR.sky_top_r + i)
    orig.sky_top.g[i] = read_u8(ADDR.sky_top_g + i)
    orig.sky_top.b[i] = read_u8(ADDR.sky_top_b + i)
  end
  orig.sky_bot = { r = {}, g = {}, b = {} }
  for i = 0, N_TIMECYC - 1 do
    orig.sky_bot.r[i] = read_u8(ADDR.sky_bot_r + i)
    orig.sky_bot.g[i] = read_u8(ADDR.sky_bot_g + i)
    orig.sky_bot.b[i] = read_u8(ADDR.sky_bot_b + i)
  end
  orig.arrays_captured = true
  -- Оригинал «фоновой» яркости из noPostFX — вернём при откате.
  orig.ambient = memory.getfloat(9228384, false)
  return true
end

local function clamp(v, lo, hi)
  if v < lo then return lo end
  if v > hi then return hi end
  return v
end

local function scale_u8(v, factor)
  return math.floor(clamp(v * factor, 0, 255) + 0.5)
end

-- ---------------------------------------------------------------------------
-- Применение настроек
-- ---------------------------------------------------------------------------
local function apply_distance()
  local f = clamp(cfg.far_clip, 0.2, 2.0)
  local g = clamp(cfg.fog_start, 0.2, 2.0)
  for i = 0, N_TIMECYC - 1 do
    write_bytes(ADDR.far_clip + i * 2,
      math.floor(clamp(orig.far[i] * f, 30, 30000) + 0.5), 2)
    write_bytes(ADDR.fog_start + i * 2,
      math.floor(clamp(orig.fog[i] * g, 30, 30000) + 0.5), 2)
  end
end

local function apply_clouds()
  local factor = clamp(cfg.clouds, 0.0, 1.0)
  for i = 0, N_TIMECYC - 1 do
    write_bytes(ADDR.cloud_alpha + i, scale_u8(orig.clouds[i], factor), 1)
  end
end

local function apply_water()
  local sat = clamp(cfg.water_saturation, 0.5, 1.8)
  for i = 0, N_TIMECYC - 1 do
    local r = orig.water.r[i]
    local g = orig.water.g[i]
    local b = orig.water.b[i]
    local lum = 0.299 * r + 0.587 * g + 0.114 * b
    write_bytes(ADDR.water_red + i, scale_u8(lum + (r - lum) * sat, 1), 1)
    write_bytes(ADDR.water_green + i, scale_u8(lum + (g - lum) * sat, 1), 1)
    write_bytes(ADDR.water_blue + i, scale_u8(lum + (b - lum) * sat, 1), 1)
  end
end

local function apply_night_glow()
  local factor = clamp(cfg.night_glow, 0.5, 2.0)
  for i = 0, N_TIMECYC - 1 do
    write_bytes(ADDR.night_glow + i, scale_u8(orig.glow[i], factor), 1)
  end
end

local function tint(rgb, filter)
  if filter == 'warm' then
    return rgb.r * 1.10, rgb.g * 1.00, rgb.b * 0.88
  elseif filter == 'cold' then
    return rgb.r * 0.90, rgb.g * 1.00, rgb.b * 1.12
  end
  return rgb.r, rgb.g, rgb.b
end

local function apply_sky_tint()
  local filter = cfg.color_filter
  for i = 0, N_SKY_TOP - 1 do
    local r, g, b = tint({ r = orig.sky_top.r[i], g = orig.sky_top.g[i], b = orig.sky_top.b[i] }, filter)
    write_bytes(ADDR.sky_top_r + i, scale_u8(r, 1), 1)
    write_bytes(ADDR.sky_top_g + i, scale_u8(g, 1), 1)
    write_bytes(ADDR.sky_top_b + i, scale_u8(b, 1), 1)
  end
  for i = 0, N_TIMECYC - 1 do
    local r, g, b = tint({ r = orig.sky_bot.r[i], g = orig.sky_bot.g[i], b = orig.sky_bot.b[i] }, filter)
    write_bytes(ADDR.sky_bot_r + i, scale_u8(r, 1), 1)
    write_bytes(ADDR.sky_bot_g + i, scale_u8(g, 1), 1)
    write_bytes(ADDR.sky_bot_b + i, scale_u8(b, 1), 1)
  end
end

local function apply_patch_list(list, enable)
  for _, p in ipairs(list) do
    local size = p.size or #p.bytes
    if enable then
      save_code(p.addr, size)
      if p.bytes then
        write_code(p.addr, p.bytes)
      else
        memory.write(p.addr, p.value, size, true)
      end
    else
      restore_code(p.addr)
    end
  end
end

local function apply_postfx(enable)
  if enable == applied.postfx then return end
  if enable then
    -- Включаем обратно: восстанавливаем оригинальные байты.
    apply_patch_list(POSTFX_PATCHES, false)
    apply_patch_list(DARKFIX_PATCHES, false)
    applied.postfx = true
    log('пост-обработка: вкл')
  else
    apply_patch_list(POSTFX_PATCHES, true)
    apply_patch_list(DARKFIX_PATCHES, true)
    applied.postfx = false
    log('пост-обработка: выкл (без тёмного экрана)')
  end
end

local function apply_shadows(enable)
  if enable == applied.shadows then return end
  if not enable then
    if not verify_prologue(SHADOW_PATCHES) then return end
    apply_patch_list(SHADOW_PATCHES, true)
    log('тени: выкл')
  else
    apply_patch_list(SHADOW_PATCHES, false)
    log('тени: вкл')
  end
  applied.shadows = enable
end

local function apply_particles(enable)
  if enable == applied.particles then return end
  if not enable then
    if not verify_prologue(PARTICLE_PATCHES) then return end
    apply_patch_list(PARTICLE_PATCHES, true)
    log('частицы: выкл')
  else
    apply_patch_list(PARTICLE_PATCHES, false)
    log('частицы: вкл')
  end
  applied.particles = enable
end

-- ------------------------------------------------------- кап FPS и отклик

local function vsync_patch_supported()
  for i = 0, 8 do
    if read_u8(VSYNC_PATCH_ADDR + i) ~= VSYNC_SIG[i + 1] then
      return false
    end
  end
  return true
end

local function capture_frame_state()
  if orig.frame_state_captured then return end
  orig.limiter_byte = read_u8(LIMITER_ON_ADDR)
  orig.frame_limit = memory.read(FRAME_LIMIT_ADDR, 4, false)
  orig.delay_byte = read_u8(FRAME_DELAY_ADDR + 2)
  if vsync_patch_supported() then
    orig.vsync_byte = read_u8(VSYNC_PATCH_ADDR + 8)
  end
  orig.frame_state_captured = true
end

local function delay_patch_supported()
  -- Сверяем код Idle (0x53E94A): 83 F8 ?? 72 E1 — как ExternalFrameLimiter.
  -- Если байты другие (не 1.0 US / чужой патч) — не трогаем.
  local b2 = read_u8(FRAME_DELAY_ADDR + 2)
  return read_u8(FRAME_DELAY_ADDR) == 0x83
     and read_u8(FRAME_DELAY_ADDR + 1) == 0xF8
     and read_u8(FRAME_DELAY_ADDR + 3) == 0x72
     and read_u8(FRAME_DELAY_ADDR + 4) == 0xE1
     and (b2 == 0x0E or b2 == 0x00)
end

local function apply_frame_cap()
  capture_frame_state()
  local cap = math.floor(tonumber(cfg.fps_limit) or 60)
  if cap < 0 then cap = 0 end
  if cap > 0 and cap < 20 then cap = 20 end
  if cap > 1000 then cap = 1000 end

  -- Кап работает только при включённом байте Frame Limiter.
  local want_limiter = cap > 0 and 1 or 0
  if read_u8(LIMITER_ON_ADDR) ~= want_limiter then
    memory.write(LIMITER_ON_ADDR, want_limiter, 1, false)
  end
  if cap > 0 then
    local current = memory.read(FRAME_LIMIT_ADDR, 4, false)
    if current ~= cap then
      memory.write(FRAME_LIMIT_ADDR, cap, 4, false)
    end
  end

  -- Ровный отклик: убираем 14-мс «двойной кадр» (только с включённым капом).
  local want_delay_off = (cap > 0) and cfg.stable_input
  if delay_patch_supported() then
    local target = want_delay_off and 0x00 or (orig.delay_byte or 0x0E)
    if read_u8(FRAME_DELAY_ADDR + 2) ~= target then
      memory.write(FRAME_DELAY_ADDR + 2, target, 1, true)
    end
  end

  -- Низкая задержка: при капе кадр не ждёт vsync → меньше очередь
  -- кадров → отклик «рука → экран» короче (только с включённым капом).
  if vsync_patch_supported() then
    local want_vsync_off = (cap > 0) and cfg.low_latency
    local vtarget = want_vsync_off and 0x00 or (orig.vsync_byte or 0x0D)
    if read_u8(VSYNC_PATCH_ADDR + 8) ~= vtarget then
      memory.write(VSYNC_PATCH_ADDR + 8, vtarget, 1, true)
    end
  end
end

-- ------------------------------------------------------------- оверлей FPS

local overlay_font = nil
local fps_shown, ms_shown = 0.0, 0.0
local fps_frames0, fps_time0 = nil, nil

local function draw_fps_overlay()
  if not overlay_font then
    local created = nil
    for _, flag in ipairs({ 4, 0, 1 }) do
      local ok, font = pcall(renderFontCreate, 'Arial', 14, flag)
      if ok and font then
        created = font
        break
      end
    end
    if not created then
      log('оверлей FPS: шрифт недоступен — отключаю')
      cfg.fps_overlay = false
      return
    end
    overlay_font = created
  end
  local frames = memory.read(FRAME_COUNTER_ADDR, 4, false) or 0
  local now = os.clock()
  if fps_time0 == nil then
    fps_frames0, fps_time0 = frames, now
  elseif now - fps_time0 >= 0.5 then
    local delta_frames = frames - fps_frames0
    local dt = now - fps_time0
    if delta_frames > 0 and dt > 0 then
      fps_shown = delta_frames / dt
      ms_shown = dt * 1000.0 / delta_frames
    end
    fps_frames0, fps_time0 = frames, now
  end
  local text = string.format('FPS %.0f  |  %.1f мс', fps_shown, ms_shown)
  pcall(renderFontDrawText, overlay_font, text, 14, 120, 0xE07CD464)
end

local function apply_all()
  if not memory_ok then return end
  if not capture_arrays() then
    memory_ok = false
    return
  end
  apply_frame_cap()
  apply_distance()
  apply_clouds()
  apply_water()
  apply_night_glow()
  apply_sky_tint()
  apply_postfx(cfg.postfx)
  apply_shadows(cfg.shadows)
  apply_particles(cfg.particles)
end

-- ---------------------------------------------------------------------------
-- Полный откат (выход из игры / выгрузка скрипта)
-- ---------------------------------------------------------------------------
local function restore_all()
  if not memory_ok then return end
  apply_patch_list(POSTFX_PATCHES, false)
  apply_patch_list(DARKFIX_PATCHES, false)
  apply_patch_list(SHADOW_PATCHES, false)
  apply_patch_list(PARTICLE_PATCHES, false)
  -- Игра вернулась к оригиналу: все функции снова включены.
  applied.postfx = true
  applied.shadows = true
  applied.particles = true
  -- Кап FPS и 14-мс задержка — как было до скрипта.
  if orig.frame_state_captured then
    if orig.limiter_byte then
      memory.write(LIMITER_ON_ADDR, orig.limiter_byte, 1, false)
    end
    if orig.frame_limit then
      memory.write(FRAME_LIMIT_ADDR, orig.frame_limit, 4, false)
    end
    if orig.delay_byte then
      memory.write(FRAME_DELAY_ADDR + 2, orig.delay_byte, 1, true)
    end
    if orig.vsync_byte then
      memory.write(VSYNC_PATCH_ADDR + 8, orig.vsync_byte, 1, true)
    end
  end
  if orig.arrays_captured then
    -- Возвращаем оригинальные массивы timecyc.
    cfg.far_clip, cfg.fog_start = 1.0, 1.0
    cfg.clouds, cfg.water_saturation, cfg.night_glow = 1.0, 1.0, 1.0
    cfg.color_filter = 'neutral'
    apply_distance()
    apply_clouds()
    apply_water()
    apply_night_glow()
    apply_sky_tint()
  end
  if orig.ambient then
    memory.setfloat(9228384, orig.ambient, false)
  end
  log('оригинальные настройки восстановлены')
end

function onScriptTerminate(script, quitGame)
  if script == thisScript() then
    restore_all()
  end
end

-- ---------------------------------------------------------------------------
-- Главный цикл
-- ---------------------------------------------------------------------------
function main()
  -- Даём игре загрузить timecyc.
  wait(1500)

  memory_ok = true
  local loaded = load_config()
  if loaded then
    for k, v in pairs(loaded) do cfg[k] = v end
  end
  apply_all()
  if not memory_ok then
    log('работа остановлена: игра не распознана (нужна GTA SA 1.0 US)')
    return
  end
  log('запущен; конфиг: ' .. config_path())

  local frames = 0
  local last_content = nil
  while true do
    wait(0)
    frames = frames + 1

    -- Раз в ~2.5 секунды (при 60 FPS) проверяем конфиг лаунчера.
    if frames % 150 == 0 then
      -- Кап держим сами: SA-MP/меню могут переключить Frame Limiter.
      apply_frame_cap()
      local f = io.open(config_path(), 'r')
      local content = nil
      if f then
        content = f:read('*a')
        f:close()
      end
      if content and content ~= last_content then
        last_content = content
        local new = load_config()
        if new and config_changed(new, cfg) then
          for k, v in pairs(new) do cfg[k] = v end
          apply_all()
          log('конфиг обновлён')
        end
      end
    end

    -- Пока пост-обработка выключена — держим яркость времени суток.
    if not cfg.postfx and memory_ok then
      for _, a in ipairs(AMBIENT_FIX) do
        memory.setfloat(a.addr, a.value, false)
      end
    end

    -- Оверлей FPS (по желанию, из настроек лаунчера).
    if cfg.fps_overlay and memory_ok then
      draw_fps_overlay()
    end
  end
end
