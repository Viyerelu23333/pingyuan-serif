# 检查、测试和开发

## 发布检查

全部通过再发布；任何一项失败时退出码为 1。

```
pingyuan qa-release  out/OTF  --src SourceHanSerif.ttc  --src-vf SourceHanSerif-VF.otf.ttc  --region all  --prev 上一版目录
```

- 每个字体：OpenType Sanitizer（需 `opentype-sanitizer`）；所有字形能正常绘制；字形数、码位、异体字序列和思源一致；
- 命名：nameID 1/2/4/6/16/17 和本地语言名；字体名（这几项和 CFF 字体名）不含保留字体名 “Source”（版本串和版权声明里注明出自思源宋体，保留 Adobe 的版权声明 nameID 0；nameID 7 的商标声明去掉，因为 “Source” 不再出现在名字里）；版本号、厂商代码、字重值和样式位、可变字体的命名实例和 STAT；
- 度量：左侧边距、包围盒、平均字宽、行高（OS/2、hhea、下划线，含 CFF 里的一份）、竖排字高 ×0.85、vhea 的 ascent / descent；
- 和思源比：非拉丁字形字宽不变（无轮廓字形也算在内），有墨的字形不变空；拉丁侧边距逐字、逐边按 `latin_width` × `latin_spacing` 收紧，字偶距同样收紧（需 `uharfbuzz`，没装判失败）；数学符号、货币符号和西文等宽数字（locl）保持共同字宽，GSUB 里成组同宽的替换形式也一样；西文、点状标点和样字的上下边缘跟着压扁走；各字重的字形分类一致；句号、冒号、间隔号、省略号和 ∴ ∵ 的点是正圆；`chws` / `vchw` 有规则，按各地区语言排版时挤压正确；
- `--prev`：逐码位和上一版比，列出改动最大的字，Regular 的改动叠图存成 `changes.png`（红色新增、蓝色去掉）；只提示，不判失败；
- 可变字体在 7 个字重处和静态字体比墨量、轮廓偏差和每个字的字宽（全角字形必须完全相同），并用 HarfBuzz 比排版（kern、西文数字、palt / vpal、chws / vchw、注音标调、韩文空格）和 BASE，扣掉思源自身可变和静态字体的差别。

`release` 另外核对 WOFF2 和合集（`QA/packages.md`）：文件齐全、每个字体与对应的 OTF 逐表相同、合集里字体个数对、五地区合集每字重只有一份轮廓。

结果写到 `report.md` 和 `report.json`；`--region` 给多个地区时每个地区一个 `qa-<地区>` 文件夹。

## 其他检查和对比图

```
pingyuan reference  源字体  plain.otf                       # 参照字体：压扁，不加粗横画、不放大中宫、不倒圆角（曲线补偿、西文缩窄、保圆标点照常），给 qa-counters 比中宫
pingyuan qa-counters  plain.otf  新字体.otf  --weights 300,400,900  --out counters.json   # 哪些小空白被填上了
pingyuan qa-outline  源字体  --out outline.json             # 边变斜、台阶、折角、线段反向、曲线变形（倒圆角前）
pingyuan sheet  outline.json  plain.otf  新字体.otf  sheet.png  --select common            # 把有问题的字排成图

pingyuan grid   cmp.png  "永國書"  "原版=源.otf"  "新版=新.otf"  --wght 400
pingyuan stack  stack.png "永國書"  "V1=a.otf" "V2=b.otf"  --mode line   # 多个版本叠在一格
pingyuan crop   crop.png 智 60,520,300,700  "原版=a.otf" "新版=b.otf"     # 局部放大
pingyuan specimen  新.otf  源.otf  specimen.html  --wght 400               # HTML 样张
```

## 样张（LuaLaTeX）

`specimen/gen.py` 生成三页 A4 样张的 TeX 源文件（含竖排和纵中横），用 LuaLaTeX + luatexja 排版：

```
python specimen/gen.py specimen.tex      # 同时写出竖排用的 jfm-pyv.lua（按 vertical_advance 缩放）
lualatex -interaction=nonstopmode -halt-on-error "\def\fontdir{字体目录/}\def\shsdir{思源宋体目录/}\input{specimen}"
```

需要 TeX Live 的 luatexja、luatexja-fontspec 和 lltjext。

## README 标题图

`docs/banner-light.svg` 和 `docs/banner-dark.svg`（亮、暗主题）由 `python docs/banner.py 字体目录` 生成（需要 uharfbuzz）；字体改了以后重新生成。

## 测试

```
python -m pytest -q tests
```

- `test_golden.py`：36 个代表字共 83 个用例（静态 Regular / Heavy 和可变字体两个母版）的结果必须和 `tests/golden/glyphs.json` 完全一致；不需要字体文件，一秒内跑完。
- `test_encoders.py`：直接编码器和 fontTools 的 pen 逐字节一致。升级 fontTools 后先跑这个；不一致时生成会自动退回 pen（日志里有 note），只是慢一点。
- `test_units.py`：重叠判断、参数文件、字重插值、分类、标点挤压等。
- `test_build.py`：用 `tests/fixtures` 的小字体（思源宋体 SC 各约 470 个字形，由 `make_fixtures.py` 生成）跑完整流程（含 `release` 全流程），检查 qa-release 逐字体通过、可变和静态一致、结果可重复（除 head 修改时间外逐字节相同）、多进程（fork 和 spawn）与单进程相同，以及 `--set`、制表符、标点挤压、打包、压缩和 WOFF2。缺少相应依赖时跳过。
- `test_hint.py`：装了 psautohint 或 otfautohint 时跑 hint；源字体没有对齐区时给出明确的错误。
- `test_render.py`：对比图能画出来，原字顶部不被裁掉。
- `test_fontbakery.py`：对小字体跑 Font Bakery 的 universal 配置，不允许 FAIL / ERROR，例外是从思源宋体继承的三项、全量字体的文件大小上限和需要联网的两项（同一份排除表也用于 `release --fontbakery`）。没装 fontbakery 时跳过。
- GitHub Actions（`.github/workflows/test.yml`）每次推送时在 Linux 和 Windows 上跑这些测试（只用小字体）和 `ruff check .`。
- 有意改变输出时，用 `python tests/make_golden.py 静态字体 SourceHanSerif-VF.otf.ttc` 重新生成基准，并在提交里说明。`make_fixtures.py` 用法相同，只在换测试字时运行。

## 可复现

同一份源字体在不同机器上生成的轮廓应逐点相同（取整到整数单位后；测试在 Linux 和 Windows 上比对）：

- 轮廓坐标的计算尽量只用固定顺序的四则运算、开方和 CPython 自己实现的 `math.hypot` / `math.dist`，平方写成乘法而不用 `**`；宽度补偿里取切线角度、光滑接点转角还用到 `math.atan2` / `cos` / `sin` 和 numpy 的矩阵乘法，平台差异在 1e-12 量级，取整后不影响结果；
- 重叠判断的射线放在查询点上方 1/64 单位（`outline.RAY_DY`），不会正好穿过线段端点，结果不受求根误差影响；
- GSUB / GPOS 的字节排列可能随 fontTools 版本不同，内容相同。

## 多个地区一起生成

思源宋体超级 OTC 里同一字重的五个地区共用一张 CFF 表。从超级 OTC 生成时（`build-static`、`build-vf`、`build-batch` 都一样），约 15 个在各地区归类不同的字形（如 ！ 在映射它的地区是标点，在只能经 GSUB 到达的地区算全角拉丁）统一取多数地区的分类，所以 `build-batch --region all` 每个字重只处理一遍，用时约等于一个地区；`pack-otc --super` 把 CFF 里的名字改成不带地区的（`PingyuanSerif-Regular`），五个地区共用这份 CFF。

## 代码结构

```
src/pingyuan/
  cli.py         命令行
  config.py      参数和字重插值
  build.py       可变字体、静态字体、多字重多地区的生成，多进程
  glyph.py       单字处理（可变、静态共用）
  outline.py     轮廓、点编号、重叠判断
  stems.py       笔画识别
  mapping.py     压扁、中宫、横画加粗
  widths.py      斜笔画、曲线的粗细补偿
  corners.py     倒圆角
  rings.py       半浊音圈等小圆圈
  categories.py  字形分类；制表符、点状标点、省略号、圆圈的字形集合
  spacing.py     拉丁字母间距
  charstrings.py 轮廓编码成 CFF / CFF2（结果与 fontTools 的 pen 逐字节相同）
  fontmeta.py    竖排、定位、基线、行高、命名
  chws.py        由 halt / vhal 生成 chws / vchw
  regions.py     地区版本和命名
  qa.py / release.py / render.py   检查、发布检查、对比图
  bakery.py                        Font Bakery（发布检查可选的一步，测试也用它）
  hint.py / compress.py            后处理、OTC 和超级 OTC 打包
  dist.py        一键发布（release 命令）
  share.py       同字重各地区共用轮廓的分组、表的移植（hint、压缩每字重只做一次）
  procs.py       进程池（Ctrl+C、出错时清理）和几个共用的小函数
  files.py       安全写文件
  __init__.py    Error：输入或运行的问题，命令行只打印信息，不打印 traceback
config/default.toml   参数
specimen/             LuaLaTeX 样张
tests/                pytest
```
