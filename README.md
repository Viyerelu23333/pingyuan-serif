<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/banner-dark.svg">
    <img alt="平远宋（Pingyuan Serif）" src="docs/banner-light.svg">
  </picture>
</h1>

把思源宋体（Source Han Serif）纵向压到 80%，生成扁宋字体的工具。

- 横画保持原来的粗细，只压缩笔画间的空白；汉字可以放大中宫；
- 撇捺、曲线笔画补回一部分压扁损失的粗细，衬线尖角轻微倒圆；
- 句号、半浊音圈等圆形不变形，符号等比缩放；拉丁字母间距相应收紧；
- 竖排字高、行高、基线、标点挤压（含自动生成的 `chws` / `vchw`）等字体信息一起调整；
- 支持思源宋体的五个地区版本（SC / TC / HK / JP / KR），可以生成可变字体和静态字体。

> 这是个 Vibe Coding 项目：所有内容由大语言模型生成。

## 授权

- 代码：MIT License（`LICENSE`）。
- 生成的字体：和思源宋体一样使用 SIL Open Font License 1.1（`OFL.txt`）。“Source” 是思源宋体的保留字体名，修改版不能使用，所以字体按 `config/default.toml` 里的名称重新命名，原有版权声明保留。分发字体时请附上 `OFL.txt` 和 `FONTLOG.txt`。
- `tests/golden/glyphs.json`（思源宋体的轮廓数据）和 `tests/fixtures/*.otf`（思源宋体的子集，改名为 Fixture Serif）也按 OFL 授权。

## 安装

需要 Python 3.10 或更高版本。在本仓库目录下：

```
pip install -e .              # 之后可以用 pingyuan 命令（或 python -m pingyuan）
pip install -e ".[qa,post]"   # 检查工具（uharfbuzz、OTS、pytest）和后处理（hinting、压缩）；release 需要这两组
```

用 `pip install -e .` 安装时在哪个目录都能运行。非 editable 安装（`pip install .`）时要在仓库目录里运行：许可文件 `OFL.txt`、`FONTLOG.txt` 和参数文件 `config/default.toml` 不在安装包里，从当前目录找；缺许可文件 `release` 会在开工前报错，缺参数文件则用 `config.py` 里相同的内置默认值。

## 源字体

从 [adobe-fonts/source-han-serif](https://github.com/adobe-fonts/source-han-serif) 下载（字形相同的 Noto Serif CJK 也可以）：

| 要生成 | 需要 |
|---|---|
| 可变字体 | `SourceHanSerif-VF.otf.ttc`（或单个地区的 `SourceHanSerifSC-VF.otf`） |
| 静态字体 | 超级 OTC `SourceHanSerif.ttc`，或单个 `SourceHanSerifSC-Regular.otf` 等 |

静态字体请用静态源生成：可变字体里很多笔画是重叠的轮廓，部分渲染器会在重叠处颜色变深，静态源已合并了重叠。

## 生成

一键发布（全部地区、全部字重，再 hint、压缩、转 WOFF2、打包合集、跑发布检查）：

```
pingyuan release  SourceHanSerif.ttc  SourceHanSerif-VF.otf.ttc  dist
```

- 输出：`dist/OTF`、`dist/WOFF2`、`dist/OTC`（每个地区一个合集，另有收全部地区、共用轮廓的 `PingyuanSerif.ttc` / `PingyuanSerif-VF.ttc`）、`dist/QA/<地区>`（检查报告）、`dist/QA/packages.md`（WOFF2 和合集逐个与 OTF 核对，五地区合集每字重一份轮廓），以及 `OFL.txt`、`FONTLOG.txt`、`SHA256SUMS`。
- 每一步记录用时和内存峰值，可据此调整 `--workers`；中断或检查失败后加 `--resume` 从下一步继续（检查会重跑，参数、源字体、地区和字重须与上次相同；hint、压缩先写到暂存目录，整步完成才替换 OTF，中途中断不会留下半处理的文件）。目录里已有成品时须加 `--clean` 清空重来。检查有失败时退出码为 1。
- 同一字重的五个地区轮廓相同，hint 和压缩每个字重只做一次，其余地区直接沿用；压缩的并发数按内存自动限制，Windows、macOS 上生成字形的进程数也按空闲内存限制（Linux 的进程共用内存，不限）。
- 常用选项：`--region SC,JP`、`--workers 12`、`--qa-workers 4`（同时检查的字体数，每个要装下成品和源字体）、`--no-hint`、`--no-compress-vf`（不压缩可变字体；压缩它约需 6 GB 内存）、`--fontbakery`（加跑 Font Bakery，很慢）、`--prev 上一版目录`。

也可以分步：

```
pingyuan build-vf  SourceHanSerif-VF.otf.ttc  out/PingyuanSerifSCVF.otf  --face SC    # 可变字体
pingyuan build-batch  SourceHanSerif.ttc  out  --region SC  --workers 8     # 静态字体，7 个字重
pingyuan build-batch  SourceHanSerif.ttc  out  --region all  --workers 8    # 多个地区：共用的字形只处理一次
pingyuan build-static  SourceHanSerif.ttc  out/PingyuanSerifSC-Bold.otf  --face "SC Bold"            # 单个字重
pingyuan build-static  SourceHanSerifSC-Regular.otf  out/PingyuanSerifSC-Regular.otf
pingyuan build-static  SourceHanSerifSC-Regular.otf  test.otf  --sample "永國書智及あ한ABC"   # 试参数，几秒出结果
pingyuan pack-otc  out  --region SC    # 打包成 OTC 合集
pingyuan pack-otc  out  --super        # 全部地区一个合集，共用轮廓（可变字体另打一个；--out 指定输出目录）
```

- `--workers` 设进程数，每个进程约需 0.8 GB 内存（可变字体约 1.6 GB）。
- 字形数和字形编号与思源宋体相同；`--sample` 试样会子集化。
- 生成的字体不含 hinting，文件较大。需要时依次运行：

  ```
  pingyuan hint  out  --src SourceHanSerif.ttc  --region SC   # 恢复思源的对齐区后重新 hint（psautohint 或 afdko）
  pingyuan compress  out                                       # cffsubr 重建子程序，轮廓不变（hint 后的静态字体约 43 MB → 28 MB）
  pingyuan woff2  out                                          # 网页用的 WOFF2（需要 brotli）
  ```

  压缩静态字体每个约需 3–4 GB 内存，可变字体约 6 GB；单独运行 `compress` 时可变字体默认不压，加 `--include-vf` 才处理（`release` 默认压，`--no-compress-vf` 跳过）。`--workers` 设得再大也会按内存限制。

## 地区版本

| `--face` | 也可以写 | 生成的字体 | 本地语言名 |
|---|---|---|---|
| `SC` | `CN` | Pingyuan Serif SC | 平远宋 SC |
| `TC` | `TW` | Pingyuan Serif TC | 平遠宋 TC |
| `HK` | `HC` | Pingyuan Serif HK | 平遠宋 HK |
| `JP` | `J`、`JA` | Pingyuan Serif JP | 平遠明朝 JP |
| `KR` | `K`、`KO` | Pingyuan Serif KR | 평원명조 KR |

- `.ttc` / `.otc` 用 `--face` 选地区，可以加字重，如 `--face "KR Bold"`；单个 `.otf` 从字体名读出地区，读不出时用 `--region` 指定。所有地区用同一套参数。
- 从超级 OTC 生成时，十几个只能经 GSUB 到达的字形（如某些地区的全角 ！ ？ ：）在五个地区统一按多数分类处理，五个地区轮廓相同；从单个地区的 `.otf` 生成时，这几个字的横画粗细可能略有不同。发布请用超级 OTC。

## 参数

常用参数在 `config/default.toml`，其余内部参数的默认值在 `src/pingyuan/config.py`，同样可以写进参数文件。`--config 文件` 换一份参数文件；`--set 参数=值` 临时改单个参数（可重复，值按 TOML 写），如 `--set curve_compensation=[0.15,0.05]`、`--set zhonggong.kana=0.5`（即 `zhonggong_kana`：参数文件小节里的键省略了小节名前缀）。写成两个数的参数（如 `hstem_thickness = [1.05, 0.95]`）分别是 ExtraLight 端和 Heavy 端的取值，中间字重按思源宋体的字重曲线插值，所以静态 Regular 和可变字体的 Regular 结果一致。

改了字体名不用重新生成：`pingyuan rename 旧.otf 新.otf`。

## 更多

- [处理方法和已知问题](docs/how-it-works.md)
- [检查、测试和开发](docs/development.md)
