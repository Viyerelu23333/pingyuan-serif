-- jfm-pyv.lua: vertical JFM for Pingyuan Serif.
-- The fonts' vertical advance is 0.85 em, so this is LuaTeX-ja's standard
-- vertical JFM (ujisv) with every length along the column scaled by 0.85:
-- ideographs, punctuation and the spaces between them shrink together.
local S = 0.85
local define = luatexja.jfont.define_jfm
local t
luatexja.jfont.define_jfm = function(tbl) t = tbl end
dofile(kpse.find_file('jfm-ujisv.lua'))
luatexja.jfont.define_jfm = define

local function glue(g)
   if type(g) == 'table' then
      for i = 1, 3 do if type(g[i]) == 'number' then g[i] = g[i] * S end end
   end
end
t.zw = t.zw * S
glue(t.kanjiskip); glue(t.xkanjiskip)
for i, c in pairs(t) do
   if type(i) == 'number' and type(c) == 'table' then
      if type(c.width) == 'number' then c.width = c.width * S end
      if type(c.left) == 'number' then c.left = c.left * S end
      if c.glue then for _, g in pairs(c.glue) do glue(g) end end
      if c.kern then
         for k, v in pairs(c.kern) do
            if type(v) == 'number' then c.kern[k] = v * S
            elseif type(v) == 'table' and type(v[1]) == 'number' then v[1] = v[1] * S end
         end
      end
   end
end
define(t)
