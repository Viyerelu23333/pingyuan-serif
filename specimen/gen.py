"""Writes specimen.tex, the 3-page A4 specimen typeset natively with LuaLaTeX +
luatexja-fontspec + lltjext (including native vertical layout and tatechuyoko / 纵中横).

    python gen.py [OUT.tex [SHS_DIR/SourceHanSerif.ttc]]   (also writes jfm-pyv.lua next to OUT.tex, with vertical_advance)
    lualatex -interaction=nonstopmode -halt-on-error "\\def\\fontdir{FONT_DIR/}\\def\\shsdir{SHS_DIR/}\\input{specimen}"

The original is the SC Regular face of SourceHanSerif.ttc: index 12 in Adobe's
super OTC; given the .ttc, gen.py looks the index up. \\def\\shsindex{N} on the
lualatex command line overrides it.
"""
import re
import sys
from pathlib import Path

OUT = sys.argv[1] if len(sys.argv) > 1 else 'specimen.tex'
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))
from pingyuan import config                                    # noqa: E402
_P = config.load(Path(__file__).resolve().parent.parent / 'config' / 'default.toml')
VERSION, VADV = _P.version, _P.vertical_advance

# the vertical JFM scales lengths along the column by the fonts' vertical advance
_jfm = Path(__file__).resolve().parent / 'jfm-pyv.lua'
_jfm_out = Path(OUT).resolve().parent / 'jfm-pyv.lua'
_text = re.sub(r'^local S = [0-9.]+', f'local S = {VADV:g}', _jfm.read_text(encoding='utf-8'), flags=re.M)
if not _jfm_out.exists() or _jfm_out.read_text(encoding='utf-8') != _text:
    _jfm_out.write_text(_text, encoding='utf-8')



def _shs_index(path, ps='SourceHanSerifSC-Regular'):
    from fontTools.ttLib import TTCollection
    coll = TTCollection(path, lazy=True)
    try:
        for i, f in enumerate(coll.fonts):
            if f['name'].getDebugName(6) == ps:
                return i
    finally:
        coll.close()
    raise SystemExit(f'no {ps} in {path}')


SHS_INDEX = _shs_index(sys.argv[2]) if len(sys.argv) > 2 else 12
W = ['ExtraLight', 'Light', 'Regular', 'Medium', 'SemiBold', 'Bold', 'Heavy']

body_cn = (
    '文字是人类保存记忆、交流思想的工具。从甲骨刻辞、简牍墨书，到雕版印刷、铅字排印，再到照相排版与今天的数字字体，'
    '字形一直随着技术与媒介而演变。宋体源于明代刻书的字样，横细竖粗、起落分明，至今仍是中文正文最常用的字体。'
    '这份样张用开源的思源宋体（Source Han Serif）做实验：把字面纵向压到 80\\%，横画保持原有粗细，衬线略作圆角，看看扁宋在正文中是否耐读。'
)
mixed = (
    '第 3 章介绍 OpenType 的 GSUB 与 GPOS 表：vert 特性负责竖排标点替换，chws/vchw 自动收紧{\\chwsCJK「『《连续标点》』」}，'
    'palt 则按比例收紧假名与标点字宽。在 27 英寸 1440p 显示器上，正文建议不小于 16 px；印刷时 10.5 pt 配 18 pt 行距较为舒适。'
    '价格 ¥1,298（约 \\$179 / €165），容量 512 GB，误差 ±0.5\\%。'
)
english = (
    'Typefaces evolve with their tools --- from movable type to phototypesetting to variable fonts. '
    'This flattened serif keeps the full 1,000-unit width, so CJK text still sits on a square grid, while Latin letters, '
    'figures (0123456789) and punctuation are flattened by the same 80\\% to stay in harmony.'
)
ja = (
    '活字から写植、そしてデジタルフォントへ。書体は道具の変化とともに姿を変えてきました。新聞の本文には、'
    '限られた紙面に多くの情報を収めるため、字面を低く抑えても読みやすい明朝体が使われています。'
)
ko = (
    '활자에서 사진식자, 그리고 디지털 폰트까지 글꼴은 도구와 함께 변해 왔습니다. 신문 본문에는 좁은 지면에 많은 정보를 '
    '담기 위해 납작하게 짜도 읽기 쉬운 명조체가 쓰입니다.'
)

v_cn_py = (
    '春江潮水连海平，海上明月共潮生。滟滟随波千万里，何处春江无月明！江流宛转绕芳甸，月照花林皆似霰。'
    '空里流霜不觉飞，汀上白沙看不见。江天一色无纤尘，皎皎空中孤月轮。《春江花月夜》全诗\\tcy{36}句，'
    '写于公元\\tcy{7}世纪，流传\\tcy{13}百年\\tcy{!?}作者张若虚与贺知章、张旭、包融并称「吴中四士」。'
)
v_cn_orig = (
    '春江潮水连海平，海上明月共潮生。滟滟随波千万里，何处春江无月明！江流宛转绕芳甸，月照花林皆似霰。'
    '空里流霜不觉飞，汀上白沙看不见。江天一色无纤尘，皎皎空中孤月轮。《春江花月夜》全诗\\tcy{36}句，'
    '写于公元\\tcy{7}世纪，流传\\tcy{13}百年\\tcy{!?}作者张若虚与贺知章、张旭、包融并称「吴中四士」。'
)
v_ja_py = (
    '文字を使うことで、人は知識や考えを遠くへ、そして未来へ伝えてきました。'
    '\\tcy{20}世紀の写植を経て、\\tcy{21}世紀のいまでは数多くのデジタルフォントが組版現場で使われています。'
    'これは平遠明朝の組版見本です。'
)

cap = lambda s: f'{{\\capfont {s}}}\\par\\vspace{{1.2mm}}'

tex = r'''\documentclass{article}
\usepackage[a4paper,top=15mm,bottom=14mm,left=17mm,right=17mm]{geometry}
\usepackage{luatexja-fontspec}
\usepackage{lltjext}
\usepackage{xcolor}
\providecommand\fontdir{./}
\providecommand\shsdir{./}
\providecommand\shsindex{@SHS_INDEX@}

\setmainfont{PingyuanSerifSC-Regular.otf}[
  Path=\fontdir,
  BoldFont=PingyuanSerifSC-Bold.otf
]
\setmainjfont{PingyuanSerifSC-Regular.otf}[
  Path=\fontdir,
  BoldFont=PingyuanSerifSC-Bold.otf,
  YokoFeatures={JFM=zh_CN/quanjiao},
  TateFeatures={JFM=pyv,RawFeature={+vert,+vrt2}}
]

\newcommand\W[1]{%
  \fontspec{PingyuanSerifSC-#1.otf}[Path=\fontdir]%
  \jfontspec{PingyuanSerifSC-#1.otf}[Path=\fontdir,YokoFeatures={JFM=zh_CN/quanjiao},TateFeatures={JFM=pyv,RawFeature={+vert,+vrt2}}]%
}
\newjfontfamily\origCJK{SourceHanSerif.ttc}[
  Path=\shsdir,
  FontIndex=\shsindex,
  YokoFeatures={JFM=zh_CN/quanjiao},
  TateFeatures={JFM=ujisv,RawFeature={+vert,+vrt2}}
]
\newfontfamily\origLat{SourceHanSerif.ttc}[Path=\shsdir, FontIndex=\shsindex]
\newjfontfamily\paltCJK{PingyuanSerifSC-Regular.otf}[
  Path=\fontdir,
  Script=CJK, Language=Japanese,
  YokoFeatures={JFM=prop,RawFeature={+palt}}
]
\newjfontfamily\jaCJK{PingyuanSerifSC-Regular.otf}[
  Path=\fontdir,
  Script=CJK, Language=Japanese,
  YokoFeatures={JFM=zh_CN/quanjiao},
  TateFeatures={JFM=pyv,RawFeature={+vert,+vrt2}}
]
\newjfontfamily\chwsCJK{PingyuanSerifSC-Regular.otf}[
  Path=\fontdir,
  YokoFeatures={JFM=prop,RawFeature={+chws}}
]
\newfontfamily\hangul{PingyuanSerifSC-Regular.otf}[Path=\fontdir, Script=CJK, Language=Korean]

\newcommand\tcy[1]{\rensuji{#1}}

\newcommand\capfont{\W{Regular}\fontsize{6.5}{8}\selectfont\color{black!55}}
\setlength\parindent{0pt}\setlength\parskip{0pt}
\ltjsetparameter{xkanjiskip=0.22\zw plus 0.06\zw minus 0.04\zw}
\pagestyle{empty}
\definecolor{ink}{gray}{0.1}
\newcommand\head[1]{\noindent\hfill{\W{Medium}\fontsize{8}{10}\selectfont #1}\par\vspace{5mm}}
\newcommand\foot{\vfill\noindent\hfill{\capfont Pingyuan Serif SC VERSION　·　based on Source Han Serif　·　SIL Open Font License 1.1}}

\begin{document}\color{ink}
% ---------------------------------------------------------------- page 1
\head{平远宋 SC　组版样张　Regular}
\begin{minipage}[t]{70mm}
CAP60
{\W{Light}\fontsize{60}{64}\selectfont 永國\par {\hangul 한}Ag\par}
\end{minipage}\hfill
\begin{minipage}[t]{95mm}
CAP16
{\W{Regular}\fontsize{16}{20}\selectfont あいうえおかきくけこ\par アイウエオカキクケコ\par 永東國書愛風雨春夏秋\par {\hangul 가나다라마바사아자차}\par}
\vspace{3mm}
CAP15
{\W{Regular}\fontsize{15}{19}\selectfont ABCDEFGHIJKLMNOPQ\par abcdefghijklmnopq 1234567890\par (\&) [?!] \{@\#\} “Ég” ‘Å’ 25°C — 2026\par}
\end{minipage}\hfill

\vspace{6mm}
\begin{minipage}[t]{84mm}
CAPBODY
{\fontsize{10.5}{18}\selectfont\parindent=2\zw BODYCN\par}
\vspace{3mm}
CAPMIX
{\fontsize{9}{15}\selectfont MIXED\par}
\end{minipage}\hfill
\begin{minipage}[t]{84mm}
CAPORIG
{\origCJK\origLat\fontsize{10.5}{18}\selectfont\parindent=2\zw BODYCN\par}
\vspace{3mm}
CAPEN
{\fontsize{9}{13}\selectfont\raggedright ENGLISH\par}
\end{minipage}

\vspace{6mm}
\begin{minipage}[t]{84mm}
CAPJA
{\paltCJK\fontsize{12}{20}\selectfont JA\par}
\end{minipage}\hfill
\begin{minipage}[t]{84mm}
CAPKO
{\hangul\fontsize{12}{20}\selectfont\raggedright KO\par}
\end{minipage}

\foot
\newpage
% ---------------------------------------------------------------- page 2: vertical + tatechuyoko
\head{平远宋 SC　竖排}
\noindent\begin{minipage}[t]{\linewidth}
\begin{minipage}[t]{82mm}
CAPV3
\par\vspace{1mm}
\hfill\begin{minipage}<t>[t]{106mm}
\origCJK\fontsize{12}{20}\selectfont VORIG\par
\end{minipage}
\end{minipage}\hfill
\begin{minipage}[t]{82mm}
CAPV1
\par\vspace{1mm}
\hfill\begin{minipage}<t>[t]{106mm}
\fontsize{12}{20}\selectfont VPY\par
\end{minipage}
\end{minipage}
\end{minipage}

\vspace{8mm}
\noindent\begin{minipage}[t]{\linewidth}
\begin{minipage}[t]{62mm}
CAPV32
\par\vspace{1mm}
\hfill\begin{minipage}<t>[t]{96mm}
\W{Regular}\fontsize{28}{38}\selectfont 人生代代无穷已，江月年年望相似。千载\tcy{26}秋。\par
\end{minipage}
\end{minipage}\hfill
\begin{minipage}[t]{102mm}
CAPV2
\par\vspace{1mm}
\hfill\begin{minipage}<t>[t]{96mm}
\W{Regular}\jaCJK\fontsize{16.5}{26}\selectfont VJA\par
\end{minipage}
\end{minipage}
\end{minipage}
\foot
\newpage
% ---------------------------------------------------------------- page 3
\head{平远宋 SC　字重与字号}
CAPWEIGHTS
WEIGHTS
\vspace{4.5mm}
CAPSIZES
SIZES
\vspace{4.5mm}
CAPPUNCT
{\W{Regular}\fontsize{24}{35}\selectfont 。、，．：；！？…‥{\chwsCJK「『《平远》』」}（）\par 〜ー・○●⊕⊙□■※①②③ ° ℃ Å →←↑↓\par}
\vspace{4mm}
CAPDETAIL
{\W{Regular}\fontsize{60}{66}\selectfont 永國国回そぱ°℃。\par}
\foot
\end{document}
'''

weights = '\n'.join(
    f'\\makebox[20mm][l]{{\\capfont {w}}}{{\\W{{{w}}}\\fontsize{{19.5}}{{29}}\\selectfont 平远宋 永東國書回 あアぱ {{\\hangul 한글}} Ag 0128}}\\par'
    for w in W
)
sizes = '\n'.join(
    f'\\makebox[20mm][l]{{\\capfont {s}pt}}{{\\W{{Regular}}\\fontsize{{{s}}}{{{s*1.6:.1f}}}\\selectfont '
    f'{"天地玄黄，宇宙洪荒。日月盈昃，辰宿列张。The quick brown fox." if s < 18 else "天地玄黄，宇宙洪荒。Quick fox." if s < 36 else "天地玄黄，宇宙洪荒。"}}}\\par'
    for s in (7, 8, 9, 10.5, 12, 14, 18, 24, 36)
)
rep = {
    'CAP60': cap('60pt Light'),
    'CAP16': cap('16pt'),
    'CAP15': cap('15pt'),
    'CAPBODY': cap('中文正文 10.5pt / 18pt'),
    'CAPMIX': cap('中英数混排 9pt / 15pt'),
    'CAPORIG': cap('思源宋体原版 10.5pt / 18pt'),
    'CAPEN': cap('English 9pt / 13pt'),
    'CAPJA': cap('日本語 12pt / 20pt'),
    'CAPKO': cap('한국어 12pt / 20pt'),
    'CAPV3': cap('思源宋体原版 竖排 12pt / 20pt'),
    'CAPV1': cap('中文竖排 12pt / 20pt'),
    'CAPV32': cap('竖排 28pt / 38pt'),
    'CAPV2': cap('日本語 縦組 16.5pt / 26pt'),
    'VORIG': v_cn_orig,
    'VPY': v_cn_py,
    'VJA': v_ja_py,
    'CAPWEIGHTS': cap('字重 19.5pt'),
    'WEIGHTS': weights,
    'CAPSIZES': cap('字号'),
    'SIZES': sizes,
    'CAPPUNCT': cap('标点与符号 24pt'),
    'CAPDETAIL': cap('60pt'),
    'BODYCN': body_cn,
    'MIXED': mixed,
    'ENGLISH': english,
    'JA': ja,
    'KO': ko,
    'VERSION': VERSION,
}
tex = tex.replace('@SHS_INDEX@', str(SHS_INDEX))
for k in sorted(rep, key=len, reverse=True):
    tex = tex.replace(k, rep[k])
with open(OUT, 'w', encoding='utf-8') as fh:
    fh.write(tex)
