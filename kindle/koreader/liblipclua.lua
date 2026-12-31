--[[
liblipclua.lua: a stand-in for Amazon's LIPC, for KOReader running under Inkwell.

KOReader's Kindle driver talks to Amazon's daemons (powerd, wifid, blanket)
through `require("liblipclua")`. None of them run under Inkwell, and without a
handle KOReader cannot set the frontlight, treats the Kindle as ad-supported
(so it never draws its own sleep screen), and its Sleep menu entry does
nothing. The launcher puts this file's directory on LUA_PATH, and Lua modules
are searched before C ones, so this is loaded in place of the real binding.

It answers the handful of properties KOReader uses from sysfs, the way Inkwell
itself reads and writes them, and passes sleep requests to powerwatch.py.
Everything else is accepted and ignored.
--]]

local ffi = require("ffi")

local RUN = "/var/tmp/koreader-inkwell"
local LIGHT = "/sys/class/backlight/bl/"
local BATTERY = "/sys/class/power_supply/bd71827_bat/"
-- Inkwell's home screen saves the brightness here; own-init restores it at boot.
local LIGHT_SAVED = "/mnt/us/linux/light"
-- KOReader's Kindle frontlight scale.
local FL_STEPS = 24

local function read_line(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local line = f:read("*l")
    f:close()
    return line
end

local function read_number(path)
    return tonumber(read_line(path) or "")
end

local function write_number(path, n)
    local f = io.open(path, "w")
    if not f then return false end
    f:write(string.format("%d\n", n))
    f:close()
    return true
end

-- Inkwell's slider sets brightness = fraction^2 * max, so equal steps look
-- equal. The same curve maps KOReader's 0..24 onto the panel's raw range.
local function light_max()
    local m = read_number(LIGHT .. "max_brightness")
    return (m and m > 0) and m or 2047
end

local function get_light_level()
    local raw = read_number(LIGHT .. "brightness") or 0
    if raw <= 0 then return 0 end
    local level = math.floor(FL_STEPS * math.sqrt(raw / light_max()) + 0.5)
    return math.max(1, math.min(FL_STEPS, level))
end

local function set_light_level(level)
    level = math.max(0, math.min(FL_STEPS, tonumber(level) or 0))
    local raw = math.floor((level / FL_STEPS) ^ 2 * light_max() + 0.5)
    if level > 0 and raw < 1 then raw = 1 end
    write_number(LIGHT .. "brightness", raw)
    write_number(LIGHT_SAVED, raw)
end

-- A word for powerwatch.py, which keeps the FIFO open for reading. Opened
-- non-blocking so a missing watcher costs nothing instead of hanging KOReader.
-- Declared under private names: KOReader declares open/write/close itself,
-- and LuaJIT refuses a second declaration that differs in any detail.
ffi.cdef[[
int inkwell_open(const char *path, int flags) __asm__("open");
int inkwell_write(int fd, const char *buf, unsigned int count) __asm__("write");
int inkwell_close(int fd) __asm__("close");
]]
local O_WRONLY_NONBLOCK = 1 + 2048

local function tell_watcher(word)
    local fd = ffi.C.inkwell_open(RUN .. "/requests", O_WRONLY_NONBLOCK)
    if fd < 0 then return end
    local line = word .. "\n"
    ffi.C.inkwell_write(fd, line, #line)
    ffi.C.inkwell_close(fd)
end

local Handle = {}
Handle.__index = Handle

function Handle:get_int_property(publisher, property)
    if publisher == "com.lab126.powerd" then
        if property == "flIntensity" then
            return get_light_level()
        elseif property == "battLevel" then
            return read_number(BATTERY .. "capacity") or 0
        elseif property == "isCharging" then
            return read_line(BATTERY .. "status") == "Charging" and 1 or 0
        elseif property == "currentAmberLevel" or property == "alsLux" then
            return 0
        end
    elseif publisher == "com.lab126.wifid" and property == "enable" then
        return 1
    end
    return nil
end

function Handle:set_int_property(publisher, property, value)
    if publisher == "com.lab126.powerd" then
        if property == "flIntensity" then
            set_light_level(value)
        elseif property == "powerButton" then
            -- KOReader's Sleep menu entry and its Suspend event.
            tell_watcher("sleep")
        elseif property == "touchScreenSaverTimeout" then
            -- KOReader asking powerd to restart its idle timer.
            tell_watcher("activity")
        end
    end
    -- Wi-Fi on/off (wifid, cmd) is left to Inkwell's own Wi-Fi app.
end

function Handle:get_string_property(publisher, property)
    if publisher == "com.lab126.powerd" and property == "state" then
        return "active"
    elseif publisher == "com.lab126.blanket" and property == "load" then
        -- The loaded screensaver modules. No "ad_screensaver" in the list
        -- means this is not a Special Offers Kindle.
        return "screensaver"
    elseif publisher == "com.lab126.wifid" and property == "cmState" then
        return read_line("/sys/class/net/wlan0/operstate") == "up" and "CONNECTED" or "NA"
    end
    return nil
end

function Handle:set_string_property() end

function Handle:register_int_property()
    return { value = 0 }
end

function Handle:close() end

return {
    init = function(name)
        return setmetatable({ name = name }, Handle)
    end,
}
