#!/usr/bin/env python3
"""Patch PNETLab 8.4.7 lab-shell island so customText boxes preserve border / box-shadow / box-sizing.

Root causes fixed:
  1. Upstream CSS allowlist CH omits "box-shadow" and "box-sizing", so Ni()
     rejects those properties when parsing <textobject> HTML.
  2. Upstream yi() parser only extracts bg, padding, border-radius, and font
     properties from <div style="...">, discarding border, box-shadow, and
     box-sizing.
  3. Upstream xf() serializer omits border, box-shadow, and box-sizing when
     re-serializing text objects after manual drag, resize, or text edit.
  4. Upstream JH() Svelte text renderer omits border, box-shadow, and box-sizing
     on the live canvas wrapper element.

Also maintains `?v=azam3` cache-busting on themes/*/index.html.
"""

import glob
import hashlib
import os
import re
import shutil
import sys

THEME_INDEX_GLOBS = [
    "/opt/unetlab/html/themes/default/index.html",
    "/opt/unetlab/html/themes/*/index.html",
]
LAB_SHELL_GLOBS = [
    "/opt/unetlab/html/themes/default/islands/js/lab-shell.*.js",
    "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js",
]

PATCH_MARKER = "/* AZAM-PATCH:DECO-STYLES */"
PATCH_MARKER_V2 = "/* AZAM-PATCH:DECO-STYLES-V2 */"
PATCH_MARKER_V3 = "/* AZAM-PATCH:DECO-STYLES-V3 */"
CACHE_VERSION = "azam5"

# 1. CSS allowlist CH: new Set([...,"border-radius",...])
CH_RE = re.compile(
    r'(new\s+Set\(\[[^\]]*?"border-collapse","border-radius")([^\]]*?\]\))'
)

# 2. yi() textobject parser: extract border, box-shadow, box-sizing alongside bg/pad/radius
YI_RE = re.compile(
    r'(?P<head>(?P<san>[A-Za-z_$][\w$]*)\("background-color",(?P<style>[A-Za-z_$][\w$]*)\["background-color"\]\)\|\|\((?P=style)\.background&&!/\\s\|url\\\(\|,/\.test\((?P=style)\.background\)\?(?P=san)\("background-color",(?P=style)\.background\):null\)\|\|null,)'
    r'(?P<pad>[A-Za-z_$][\w$]*)=(?P=san)\("padding",(?P=style)\.padding\),'
    r'(?P<rad>[A-Za-z_$][\w$]*)=(?P=san)\("border-radius",(?P=style)\["border-radius"\]\),'
    r'(?P<mid>(?:[^{}]|\{[^}]*\})*?\{[^{}]*?)'
    r'bg:(?P<bg>[A-Za-z_$][\w$]*),pad:(?P=pad),radius:(?P=rad),font:(?P<font>[A-Za-z_$][\w$]*)\}'
)

# 3. xf() textobject serializer: emit border, box-shadow, box-sizing
XF_RE = re.compile(
    r'(?P<obj>[A-Za-z_$][\w$]*)\.radius&&\((?P<out>[A-Za-z_$][\w$]*)\+=" border-radius:"\+(?P=obj)\.radius\+";"\),'
    r'(?P=obj)\.rotate&&\((?P=out)\+=" transform:rotate\("\+(?P=obj)\.rotate\+"deg\); transform-origin:center center;"\);'
)

# 4. JH() Svelte reactive style builder for .pnq-text
JH_RE = re.compile(
    r'(?P<var>[A-Za-z_$][\w$]*)=(?P<eff>[A-Za-z_$][\w$]*)\(\(\)=>\((?P<get>[A-Za-z_$][\w$]*)\((?P<st>[A-Za-z_$][\w$]*)\)\.bg\?`background-color:\$\{(?P=get)\((?P=st)\)\.bg\};`:""\)'
    r'\+\((?P=get)\((?P=st)\)\.pad\?`padding:\$\{(?P=get)\((?P=st)\)\.pad\};`:""\)'
    r'\+\((?P=get)\((?P=st)\)\.radius\?`border-radius:\$\{(?P=get)\((?P=st)\)\.radius\};`:""\)\)'
)

# 5. CSS sanitizer allowlist (identifier-agnostic: mW/wW/R4/yW in 8.4.6, iY/sY/ME/lY in 8.4.7)
MW_RE = re.compile(
    r'(?P<pre>[A-Za-z_$][\w$]*=new Set\(\[[^\]]*?"list-style-type","opacity"[^\]]*?)(?P<post>\]\))'
)
WW_RE = re.compile(
    r'(?P<ww>[A-Za-z_$][\w$]*)=/\^\(block\|inline\|inline-block\|list-item\|table\|table-row\|table-cell\)\$/i'
)
BG_CHECK_RE = re.compile(
    r'a==="background"&&!(?P<r4>[A-Za-z_$][\w$]*)\.test\(i\)'
)

# 6. Yw() / Iy() inline commit (identifier-agnostic): preserve width/height/outer deco styles & never flatten rich inner HTML
YW_RE = re.compile(
    r'function (?P<fn>[A-Za-z_$][\w$]*)\((?P<ev>[A-Za-z_$][\w$]*)\)\{const (?P<d>[A-Za-z_$][\w$]*)=(?P=ev)&&(?P=ev)\.detail\|\|\{\},\{nodeId:(?P<nid>[A-Za-z_$][\w$]*)\}=(?P=d);'
    r'if\((?P=nid)==null\|\|(?P<get>[A-Za-z_$][\w$]*)\((?P<ro>[A-Za-z_$][\w$]*)\)\)return;'
    r'const (?P<M>[A-Za-z_$][\w$]*)=(?P<lr>[A-Za-z_$][\w$]*)\((?P=nid)\),(?P<ce>[A-Za-z_$][\w$]*)=(?P<xa>[A-Za-z_$][\w$]*)\((?P=M)\),(?P<me>[A-Za-z_$][\w$]*)=(?P=ce)\?(?P<ca>[A-Za-z_$][\w$]*)\((?P=ce)\):null;'
    r'!(?P=me)\|\|(?P=me)\.type!=="text"\|\|\('
    r'(?P=me)\.inner=\{\.\.\.(?P=me)\.inner\|\|\{\},html:(?P<T4>[A-Za-z_$][\w$]*)\((?P=d)\.text\|\|""\)\},'
    r'(?P=me)\.font=\{\.\.\.(?P=me)\.font\|\|\{\},size:\((?P=d)\.size\|0\)\+"px",family:(?P=d)\.family\|\|null,weight:(?P=d)\.bold\?"700":"normal",color:(?P=d)\.color\|\|null,align:(?P=d)\.align\|\|null\},'
    r'(?P=me)\.rotate=(?P=d)\.rotate\|0,(?P=me)\.width=null,(?P=me)\.height=null,'
    r'(?P=d)\.fill\?\((?P=me)\.bg=(?P=d)\.fill,(?P=me)\.pad=(?P=me)\.pad\|\|"2px 6px",(?P=me)\.radius=(?P=me)\.radius\|\|"4px"\):\((?P=me)\.bg=null,(?P=me)\.pad=null,(?P=me)\.radius=null\),'
    r'(?P<ny>[A-Za-z_$][\w$]*)\((?P=M),(?P=me),(?P=ce)\.name!=null\?String\((?P=ce)\.name\):""\)\)\}'
)
YW_847_RE = re.compile(
    r'function (?P<fn>[A-Za-z_$][\w$]*)\((?P<ev>[A-Za-z_$][\w$]*)\)\{const (?P<d>[A-Za-z_$][\w$]*)=(?P=ev)&&(?P=ev)\.detail\|\|\{\},\{nodeId:(?P<nid>[A-Za-z_$][\w$]*)\}=(?P=d);'
    r'if\((?P=nid)==null\|\|(?P<get>[A-Za-z_$][\w$]*)\((?P<ro>[A-Za-z_$][\w$]*)\)\)return;'
    r'const (?P<M>[A-Za-z_$][\w$]*)=(?P<lr>[A-Za-z_$][\w$]*)\((?P=nid)\),(?P<ce>[A-Za-z_$][\w$]*)=(?P<xa>[A-Za-z_$][\w$]*)\((?P=M)\),(?P<me>[A-Za-z_$][\w$]*)=(?P=ce)\?(?P<ca>[A-Za-z_$][\w$]*)\((?P=ce)\):null;'
    r'if\(!(?P=me)\|\|(?P=me)\.type!=="text"\)return;'
    r'const (?P<mt>[A-Za-z_$][\w$]*)=(?P=d)\.textChanged\?(?P<qE>[A-Za-z_$][\w$]*)\((?P=d)\.text\|\|""\):(?P<jd>[A-Za-z_$][\w$]*)\((?P=me)\.inner\?\.html\|\|"",(?P=d)\);'
)

# 7. Modal Text properties dialog (identifier-agnostic): never flatten rich inner HTML or wipe outer bg/alpha/pad/radius
MODAL_DOLLAR_RE = re.compile(
    r'function (?P<fn>[A-Za-z_$][\w$]*)\((?P<ke>[A-Za-z_$][\w$]*)\)\{const (?P<we>[A-Za-z_$][\w$]*)=\{\.\.\.(?P<o>[A-Za-z_$][\w$]*)\(\),inner:\{\.\.\.(?P=o)\(\)\.inner\|\|\{\}\},font:\{\.\.\.(?P=o)\(\)\.font\|\|\{\}\}\};'
    r'let (?P<U>[A-Za-z_$][\w$]*)=n\((?P<y>[A-Za-z_$][\w$]*)\);(?P=ke)&&!(?P=U)\.trim\(\)&&\((?P=U)=""\),'
    r'(?P=we)\.inner\.html=(?P<T4>[A-Za-z_$][\w$]*)\((?P=U)\);'
    r'(?P<qdef>const [A-Za-z_$][\w$]*=[A-Za-z_$][\w$]*\.find\(.*?\)\|\|[A-Za-z_$][\w$]*\[0\];)return (?P<fassign>(?P=we)\.font=\{[^}]+\}),'
    r'n\((?P<V>[A-Za-z_$][\w$]*)\)\?\((?P=we)\.bg=null,(?P=we)\.pad=null,(?P=we)\.radius=null\):\((?P<fbranch>(?P=we)\.bg=[A-Za-z_$][\w$]*\(.*?\)),(?P=we)\.pad=(?P=o)\(\)\.pad\|\|"2px 6px",(?P=we)\.radius=(?P=o)\(\)\.radius\|\|"4px"\),'
    r'(?P=we)\.rotate=(?P<rot>n\([A-Za-z_$][\w$]*\)\|0),(?P=we)\.z=(?P<zv>1e3\+\(n\([A-Za-z_$][\w$]*\)\|0\)),(?P=we)\}'
)

# 7b. Upgrade path for already-applied V2 modal branch -> V3 (preserves exact outer bg string when RGB+alpha unchanged)
MODAL_V2_BG_RE = re.compile(
    r'if\(_azmrich\)\{if\(n\((?P<V>[A-Za-z_$][\w$]*)\)\)\{(?P<we>[A-Za-z_$][\w$]*)\.bg=(?P<o>[A-Za-z_$][\w$]*)\(\)\.bg\|\|null;(?P=we)\.pad=(?P=o)\(\)\.pad\|\|null;(?P=we)\.radius=(?P=o)\(\)\.radius\|\|null\}else\{(?P=we)\.bg=(?P<zs>[A-Za-z_$][\w$]*\([^;]+?\));(?P=we)\.pad=(?P=o)\(\)\.pad\|\|"2px 6px";(?P=we)\.radius=(?P=o)\(\)\.radius\|\|"4px"\}\}'
)

# 7c. F4() CSS length limit (200 -> 300 to match Layer 1) + visibility guard (identifier-agnostic)
F4_LEN_RE = re.compile(
    r'!\(!(?P<k>[A-Za-z_$][\w$]*)\|\|!(?P<v>[A-Za-z_$][\w$]*)\|\|(?P=v)\.length>200\|\|!(?P<mw>[A-Za-z_$][\w$]*)\.has\((?P=k)\)\|\|(?P<yw>[A-Za-z_$][\w$]*)\.test\((?P=v)\)\)'
)

# 8. ca() + rf(): preserve custom data-pnq-* attributes (e.g. data-pnq-sop-hdr="1") across drag/resize/edit (identifier-agnostic)
CA_DPNQ_RE = re.compile(
    r'return (?P<imgv>[A-Za-z_$][\w$]*)&&\((?P<inner>[A-Za-z_$][\w$]*)\.image=(?P=imgv)\),\{id:String\(e\.id\),type:"text",left:(?P<left>[A-Za-z_$][\w$]*),top:(?P<top>[A-Za-z_$][\w$]*),width:(?P<w>[A-Za-z_$][\w$]*),height:(?P<h>[A-Za-z_$][\w$]*),z:(?P<z>[A-Za-z_$][\w$]*),rotate:(?P<rot>[A-Za-z_$][\w$]*),inner:(?P=inner),bg:(?P<bg>[A-Za-z_$][\w$]*),pad:(?P<pad>[A-Za-z_$][\w$]*),radius:(?P<rad>[A-Za-z_$][\w$]*),border:_azbdr,shadow:_azshd,boxSizing:_azbsz,font:(?P<font>[A-Za-z_$][\w$]*)\}'
)
RF_DPNQ_RE = re.compile(
    r'return\'<div id="customText\'\+e\.id\+\'" class="customShape customText context-menu ck-content" data-path="\'\+e\.id\+\'" name="\'\+(?P<esc>[A-Za-z_$][\w$]*)\(t\|\|""\)\+\'" style=\'\+s\+r\+s\+">"\+i\+"</div>"'
)

INDEX_SCRIPT_RE_TMPL = r'(/themes/[^/"\'\s>]+/islands/js/{fname})(?:\?[^"\'\s>]+)?'
INDEX_ANY_LABSHELL_RE = re.compile(
    r'(/themes/[^/"\'\s>]+/islands/js/lab-shell\.[^/"\'\s>?]+\.js)(\?[^"\'\s>]+)?'
)


def log(msg, level="INFO"):
    print(f"[{level}] {msg}")


def _atomic_write_text(target_path, content, st_stat=None):
    parent = os.path.dirname(target_path) or "."
    tmp_path = os.path.join(parent, f".{os.path.basename(target_path)}.tmp.{os.getpid()}")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    if st_stat is not None:
        os.chmod(tmp_path, st_stat.st_mode & 0o777)
        if hasattr(os, "chown"):
            try:
                os.chown(tmp_path, st_stat.st_uid, st_stat.st_gid)
            except OSError:
                pass
    else:
        os.chmod(tmp_path, 0o644)
        try:
            shutil.chown(tmp_path, user="www-data", group="www-data")
        except (LookupError, PermissionError, OSError):
            pass
    os.replace(tmp_path, target_path)


def _discover_targets(explicit_paths=None, root="/"):
    if explicit_paths:
        return [p for p in explicit_paths if os.path.isfile(p)]
    seen = set()
    targets = []
    globs = LAB_SHELL_GLOBS if root == "/" else [
        os.path.join(root, p.lstrip("/")) for p in LAB_SHELL_GLOBS
    ]
    for pattern in globs:
        for path in sorted(glob.glob(pattern)):
            name = os.path.basename(path)
            if name.endswith(".orig") or ".tmp." in name:
                continue
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            targets.append(path)
    return targets


def _theme_index_for_bundle(bundle_path):
    islands_js_dir = os.path.dirname(bundle_path)
    islands_dir = os.path.dirname(islands_js_dir)
    theme_dir = os.path.dirname(islands_dir)
    candidate = os.path.join(theme_dir, "index.html")
    return candidate if os.path.isfile(candidate) else None


def _apply_hunks(content):
    new_content = content

    # 1. CH allowlist
    ch_matches = list(CH_RE.finditer(new_content))
    if len(ch_matches) != 1:
        return None, f"Expected 1 CH allowlist match, found {len(ch_matches)}"
    m = ch_matches[0]
    tail = m.group(2)
    extra = ""
    if '"box-shadow"' not in tail:
        extra += ',"box-shadow"'
    if '"box-sizing"' not in tail:
        extra += ',"box-sizing"'
    if extra:
        new_content = new_content[:m.start()] + m.group(1) + extra + tail + new_content[m.end():]

    # 2. yi() parser
    yi_matches = list(YI_RE.finditer(new_content))
    if len(yi_matches) != 1:
        return None, f"Expected 1 yi() textobject parser match, found {len(yi_matches)}"
    m = yi_matches[0]
    san = m.group("san")
    st = m.group("style")
    pad = m.group("pad")
    rad = m.group("rad")
    bg = m.group("bg")
    font = m.group("font")
    yi_repl = (
        f"{m.group('head')}{pad}={san}(\"padding\",{st}.padding),"
        f"{rad}={san}(\"border-radius\",{st}[\"border-radius\"]),"
        f"_azbdr={san}(\"border\",{st}.border),"
        f"_azshd={san}(\"box-shadow\",{st}[\"box-shadow\"]),"
        f"_azbsz={san}(\"box-sizing\",{st}[\"box-sizing\"]),"
        f"{m.group('mid')}"
        f"bg:{bg},pad:{pad},radius:{rad},border:_azbdr,shadow:_azshd,boxSizing:_azbsz,font:{font}}}"
    )
    new_content = new_content[:m.start()] + yi_repl + new_content[m.end():]

    # 3. xf() serializer
    xf_matches = list(XF_RE.finditer(new_content))
    if len(xf_matches) != 1:
        return None, f"Expected 1 xf() serializer match, found {len(xf_matches)}"
    m = xf_matches[0]
    obj = m.group("obj")
    out = m.group("out")
    xf_repl = (
        f'{PATCH_MARKER}{obj}.radius&&({out}+=" border-radius:"+{obj}.radius+";"),'
        f'{obj}.border&&({out}+=" border:"+{obj}.border+";"),'
        f'{obj}.shadow&&({out}+=" box-shadow:"+{obj}.shadow+";"),'
        f'{obj}.boxSizing&&({out}+=" box-sizing:"+{obj}.boxSizing+";"),'
        f'{obj}.rotate&&({out}+=" transform:rotate("+{obj}.rotate+"deg); transform-origin:center center;");'
    )
    new_content = new_content[:m.start()] + xf_repl + new_content[m.end():]

    # 4. JH() renderer
    jh_matches = list(JH_RE.finditer(new_content))
    if len(jh_matches) != 1:
        return None, f"Expected 1 JH() Svelte renderer match, found {len(jh_matches)}"
    m = jh_matches[0]
    var = m.group("var")
    eff = m.group("eff")
    get = m.group("get")
    st_v = m.group("st")
    jh_repl = (
        f'{var}={eff}(()=>({get}({st_v}).bg?`background-color:${{{get}({st_v}).bg}};`:"")'
        f'+({get}({st_v}).pad?`padding:${{{get}({st_v}).pad}};`:"")'
        f'+({get}({st_v}).radius?`border-radius:${{{get}({st_v}).radius}};`:"")'
        f'+({get}({st_v}).border?`border:${{{get}({st_v}).border}};`:"")'
        f'+({get}({st_v}).shadow?`box-shadow:${{{get}({st_v}).shadow}};`:"")'
        f'+({get}({st_v}).boxSizing?`box-sizing:${{{get}({st_v}).boxSizing}};`:""))'
    )
    new_content = new_content[:m.start()] + jh_repl + new_content[m.end():]

    return new_content, None


def _apply_v2_hunks(content):
    """Apply lossless rich-HTML editor, CSS allowlist, and data-pnq-* preservation hunks (idempotent over v1)."""
    new_content = content

    # 5a. mW CSS property allowlist
    mw_m = list(MW_RE.finditer(new_content))
    if len(mw_m) == 1:
        m = mw_m[0]
        extras = [
            "flex-direction", "flex-wrap", "justify-content", "align-items",
            "align-self", "gap", "min-width", "min-height", "overflow",
            "overflow-wrap", "word-break", "text-shadow", "outline",
            "border-top-left-radius", "border-top-right-radius",
            "border-bottom-left-radius", "border-bottom-right-radius",
            "background-image",
        ]
        add = "".join(f',"{p}"' for p in extras if f'"{p}"' not in m.group("pre"))
        if add:
            new_content = new_content[:m.start()] + m.group("pre") + add + m.group("post") + new_content[m.end():]
    elif '"flex-direction"' not in new_content:
        return None, f"Expected 1 mW CSS allowlist match, found {len(mw_m)}"

    # 5b. wW/sY display allowlist (flex / inline-flex / grid / inline-grid)
    ww_m = list(WW_RE.finditer(new_content))
    if len(ww_m) == 1:
        m = ww_m[0]
        new_content = new_content[:m.start()] + f'{m.group("ww")}=/^(block|inline|inline-block|flex|inline-flex|grid|inline-grid|list-item|table|table-row|table-cell)$/i' + new_content[m.end():]
    elif "inline-flex" not in new_content:
        return None, f"Expected 1 display regex match, found {len(ww_m)}"

    # 5c. Allow CSS gradients on background / background-image while blocking url()/expression/etc.
    bg_m = list(BG_CHECK_RE.finditer(new_content))
    if len(bg_m) == 1:
        m = bg_m[0]
        r4 = m.group("r4")
        bg_repl = f'((a==="background"||a==="background-image")&&!{r4}.test(i)&&!/^(repeating-)?(linear|radial|conic)-gradient\\([^;{{}}<>\\\\]+\\)$/i.test(i))'
        new_content = new_content[:m.start()] + bg_repl + new_content[m.end():]
    elif "linear|radial|conic" not in new_content:
        return None, f"Expected 1 background check match, found {len(bg_m)}"

    # 6. Yw() (8.4.6) / Iy() (8.4.7) inline commit: never destroy rich inner HTML or resize dims on edit
    rich_re = r'/<(div|span|table|ul|ol|li|strong|b|em|i|u|code|pre|blockquote|h[1-6]|hr)\b|<p\b[^>]*\bstyle\s*=/i'
    yw_m = list(YW_RE.finditer(new_content))
    yw847_m = list(YW_847_RE.finditer(new_content)) if not yw_m else []
    if len(yw_m) == 1:
        m = yw_m[0]
        fn_y = m.group("fn")
        ev, d, nid, get, ro = m.group("ev"), m.group("d"), m.group("nid"), m.group("get"), m.group("ro")
        M, lr, ce, xa, me, ca, t4, ny = m.group("M"), m.group("lr"), m.group("ce"), m.group("xa"), m.group("me"), m.group("ca"), m.group("T4"), m.group("ny")
        yw_repl = (
            f'function {fn_y}({ev}){{{PATCH_MARKER_V2}const {d}={ev}&&{ev}.detail||{{}},{{nodeId:{nid}}}={d};'
            f'if({nid}==null||{get}({ro}))return;'
            f'const {M}={lr}({nid}),{ce}={xa}({M}),{me}={ce}?{ca}({ce}):null;'
            f'if(!{me}||{me}.type!=="text")return;'
            f'const _azoh={me}.inner&&{me}.inner.html||"",_azrich={rich_re}.test(_azoh)||!!({me}.border||{me}.shadow);'
            f'if(typeof {d}.html==="string"&&{d}.html){{{me}.inner={{...{me}.inner||{{}},html:{d}.html}}}}'
            f'else if(!_azrich){{{me}.inner={{...{me}.inner||{{}},html:{t4}({d}.text||"")}}}}'
            f'if(!_azrich){{{me}.font={{...{me}.font||{{}},size:({d}.size|0)+"px",family:{d}.family||null,weight:{d}.bold?"700":"normal",color:{d}.color||null,align:{d}.align||null}},'
            f'{d}.fill?({me}.bg={d}.fill,{me}.pad={me}.pad||"2px 6px",{me}.radius={me}.radius||"4px"):({me}.bg=null,{me}.pad=null,{me}.radius=null)}}'
            f'else if({d}.fill){{{me}.bg={d}.fill}}'
            f'{me}.rotate={d}.rotate|0,'
            f'{ny}({M},{me},{ce}.name!=null?String({ce}.name):"")}}'
        )
        new_content = new_content[:m.start()] + yw_repl + new_content[m.end():]
    elif len(yw847_m) == 1:
        # 8.4.7 Iy(d) already keeps font/width/height/bg untouched unless sent in detail; guard rich HTML against textChanged flatten.
        m = yw847_m[0]
        me, d, mt, qE, jd = m.group("me"), m.group("d"), m.group("mt"), m.group("qE"), m.group("jd")
        fn_y, ev, nid, get, ro = m.group("fn"), m.group("ev"), m.group("nid"), m.group("get"), m.group("ro")
        M, lr, ce, xa, ca = m.group("M"), m.group("lr"), m.group("ce"), m.group("xa"), m.group("ca")
        yw847_repl = (
            f'function {fn_y}({ev}){{{PATCH_MARKER_V2}const {d}={ev}&&{ev}.detail||{{}},{{nodeId:{nid}}}={d};'
            f'if({nid}==null||{get}({ro}))return;'
            f'const {M}={lr}({nid}),{ce}={xa}({M}),{me}={ce}?{ca}({ce}):null;'
            f'if(!{me}||{me}.type!=="text")return;'
            f'const _azoh={me}.inner?.html||"",_azrich={rich_re}.test(_azoh)||!!({me}.border||{me}.shadow);'
            f'const {mt}=(typeof {d}.html==="string"&&{d}.html)?{d}.html:({d}.textChanged&&!_azrich?{qE}({d}.text||""):_azrich?_azoh:{jd}(_azoh,{d}));'
        )
        new_content = new_content[:m.start()] + yw847_repl + new_content[m.end():]
    elif PATCH_MARKER_V2 not in new_content:
        return None, f"Expected 1 Yw()/Iy() inline commit match, found 8.4.6={len(yw_m)}, 8.4.7={len(yw847_m)}"

    # 7. Modal Text properties dialog: preserve rich inner HTML & outer deco styles + exact bg string
    md_m = list(MODAL_DOLLAR_RE.finditer(new_content))
    if len(md_m) != 1:
        return None, f"Expected 1 modal Text dialog match, found {len(md_m)}"
    m = md_m[0]
    fn_m = m.group("fn")
    ke, we, o, U, y, t4 = m.group("ke"), m.group("we"), m.group("o"), m.group("U"), m.group("y"), m.group("T4")
    qdef, fassign, V, fbranch, rot, zv = m.group("qdef"), m.group("fassign"), m.group("V"), m.group("fbranch"), m.group("rot"), m.group("zv")
    zs_expr = fbranch.split("=", 1)[1]
    md_repl = (
        f'function {fn_m}({ke}){{const {we}={{...{o}(),inner:{{...{o}().inner||{{}}}},font:{{...{o}().font||{{}}}}}};'
        f'const _azmh={o}().inner&&{o}().inner.html||"",_azmrich={rich_re}.test(_azmh)||!!({o}().border||{o}().shadow);'
        f'let {U}=n({y});{ke}&&!{U}.trim()&&({U}="");'
        f'if(!_azmrich){{{we}.inner.html={t4}({U})}}'
        f'{qdef}{fassign};'
        f'if(_azmrich){{if(n({V})){{{we}.bg={o}().bg||null;{we}.pad={o}().pad||null;{we}.radius={o}().radius||null}}else{{const _aznb={zs_expr};const _azob={o}().bg||"";{we}.bg=(_azob&&_aznb.replace(/\\s+/g,"").toLowerCase()===_azob.replace(/\\s+/g,"").toLowerCase())?_azob:_aznb;{we}.pad={o}().pad||"2px 6px";{we}.radius={o}().radius||"4px"}}}}'
        f'else{{if(n({V})){{{we}.bg=null;{we}.pad=null;{we}.radius=null}}else{{{fbranch};{we}.pad={o}().pad||"2px 6px";{we}.radius={o}().radius||"4px"}}}}'
        f'{we}.rotate={rot};{we}.z={zv};return {we}}}'
    )
    new_content = new_content[:m.start()] + md_repl + new_content[m.end():]

    # 8. ca() + rf(): preserve data-pnq-* attributes (e.g. data-pnq-sop-hdr="1")
    ca_m = list(CA_DPNQ_RE.finditer(new_content))
    if len(ca_m) == 1:
        m = ca_m[0]
        ca_repl = (
            'const _azdpnq=[];for(const _at of Array.from(a.attributes||[])){if(/^data-pnq-[a-z0-9-]+$/i.test(_at.name))_azdpnq.push(_at.name.toLowerCase()+"=\\""+String(_at.value||"").replace(/"/g,"&quot;")+"\\"")}'
            f'return {m.group("imgv")}&&({m.group("inner")}.image={m.group("imgv")}),{{id:String(e.id),type:"text",left:{m.group("left")},top:{m.group("top")},width:{m.group("w")},height:{m.group("h")},z:{m.group("z")},rotate:{m.group("rot")},inner:{m.group("inner")},bg:{m.group("bg")},pad:{m.group("pad")},radius:{m.group("rad")},border:_azbdr,shadow:_azshd,boxSizing:_azbsz,font:{m.group("font")},dataPnq:_azdpnq.length?" "+_azdpnq.join(" "):""}}'
        )
        new_content = new_content[:m.start()] + ca_repl + new_content[m.end():]
    rf_m = list(RF_DPNQ_RE.finditer(new_content))
    if len(rf_m) == 1:
        m = rf_m[0]
        rf_repl = f'return\'<div id="customText\'+e.id+\'" class="customShape customText context-menu ck-content" data-path="\'+e.id+\'"\'+(e.dataPnq||"")+\' name="\'+{m.group("esc")}(t||"")+\'" style=\'+s+r+s+">"+i+"</div>"'
        new_content = new_content[:m.start()] + rf_repl + new_content[m.end():]

    return new_content, None


def _apply_v3_hunks(content):
    """Apply V3 hunks (B8 visibility/font/300-char F4 + B10 modal bg alpha preservation). Idempotent over V2."""
    new_content = content

    # 9a. Add "visibility" and "font" to mW allowlist
    mw_m = list(MW_RE.finditer(new_content))
    if len(mw_m) == 1:
        m = mw_m[0]
        add = "".join(f',"{p}"' for p in ("visibility", "font") if f'"{p}"' not in m.group("pre"))
        if add:
            new_content = new_content[:m.start()] + m.group("pre") + add + m.group("post") + new_content[m.end():]
    elif '"visibility"' not in new_content or '"font"' not in new_content:
        return None, f"Expected 1 mW allowlist match for V3 visibility/font, found {len(mw_m)}"

    # 9b. Raise F4() value length cap 200 -> 300 and validate visibility strictly (visible|hidden)
    f4_m = list(F4_LEN_RE.finditer(new_content))
    if len(f4_m) == 1:
        m = f4_m[0]
        k, v, mw, yw = m.group("k"), m.group("v"), m.group("mw"), m.group("yw")
        f4_repl = f'!(!{k}||!{v}||{v}.length>300||!{mw}.has({k})||{yw}.test({v})||({k}==="visibility"&&!/^(visible|hidden)$/i.test({v})))'
        new_content = new_content[:m.start()] + f4_repl + new_content[m.end():]
    elif '.length>300' not in new_content:
        return None, f"Expected 1 F4 length check match, found {len(f4_m)}"

    # 9c. Upgrade already-applied V2 modal branch in-place to preserve exact outer bg string
    if PATCH_MARKER_V2 in new_content and PATCH_MARKER_V3 not in new_content:
        mv2 = list(MODAL_V2_BG_RE.finditer(new_content))
        if len(mv2) == 1:
            m = mv2[0]
            we, o, V, zs = m.group("we"), m.group("o"), m.group("V"), m.group("zs")
            repl = (
                f'if(_azmrich){{if(n({V})){{{we}.bg={o}().bg||null;{we}.pad={o}().pad||null;{we}.radius={o}().radius||null}}'
                f'else{{const _aznb={zs};const _azob={o}().bg||"";{we}.bg=(_azob&&_aznb.replace(/\\s+/g,"").toLowerCase()===_azob.replace(/\\s+/g,"").toLowerCase())?_azob:_aznb;{we}.pad={o}().pad||"2px 6px";{we}.radius={o}().radius||"4px"}}}}'
            )
            new_content = new_content[:m.start()] + repl + new_content[m.end():]
        new_content = new_content.replace(PATCH_MARKER_V2, f"{PATCH_MARKER_V2}{PATCH_MARKER_V3}", 1)

    return new_content, None


def patch_lab_shell_file(target_path, dry_run=False, check_mode=False):
    with open(target_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    fname = os.path.basename(target_path)
    if PATCH_MARKER_V3 in content and '"visibility"' in content and ".length>300" in content and "e.dataPnq" in content:
        log(f"{fname}: Already patched for customText decoration styles + lossless rich-HTML preservation (v3).", "FIXED")
        return "patched"

    # Upstream resolution check
    if (
        re.search(r'boxSizing\s*:\s*[A-Za-z_$][\w$]*\("box-sizing"', content)
        and 'box-shadow:' in content
        and 'e.border&&' in content
        and not YW_RE.search(content)
        and not YW_847_RE.search(content)
        and not MODAL_DOLLAR_RE.search(content)
        and '"visibility"' in content
        and ".length>300" in content
    ):
        log(f"{fname}: Upstream lab-shell already preserves border/box-shadow/box-sizing, rich HTML, visibility & 300-char CSS.", "UPSTREAM RESOLVED")
        return "upstream"

    if PATCH_MARKER_V2 in content:
        v2_content = content
    elif PATCH_MARKER in content:
        v2_content, err2 = _apply_v2_hunks(content)
        if err2:
            log(f"{fname}: v2 hunk failed: {err2}.", "WARN")
            return "failed"
    else:
        base_content, err = _apply_hunks(content)
        if err:
            log(f"{fname}: {err}.", "WARN")
            return "failed"
        v2_content, err2 = _apply_v2_hunks(base_content)
        if err2:
            log(f"{fname}: v2 hunk failed: {err2}.", "WARN")
            return "failed"

    new_content, err3 = _apply_v3_hunks(v2_content)
    if err3:
        log(f"{fname}: v3 hunk failed: {err3}.", "WARN")
        return "failed"

    if check_mode:
        log(f"{fname}: Needs decoration style preservation v3 patch (--check failed).", "WARN")
        return "failed"
    if dry_run:
        log(f"{fname}: Would patch customText decoration styles + lossless rich-HTML editor/modal/CSS/data-pnq/visibility/font (v3).", "APPLIED")
        return "patched"

    st_stat = os.stat(target_path)
    backup_path = target_path + ".orig"
    if not os.path.exists(backup_path):
        shutil.copy2(target_path, backup_path)
        log(f"Created backup: {backup_path}", "BACKUP")

    _atomic_write_text(target_path, new_content, st_stat=st_stat)
    log(f"{fname}: Patched customText decoration styles + lossless rich-HTML v3 preservation.", "APPLIED")
    return "patched"


def _file_ver(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def update_theme_index(bundles, dry_run=False, check_mode=False):
    updated_ok = True
    by_index = {}
    for bpath in bundles:
        idx = _theme_index_for_bundle(bpath)
        if idx:
            by_index.setdefault(idx, []).append(bpath)

    for idx_path, bpaths in sorted(by_index.items()):
        with open(idx_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        new_content = content
        matched = False
        applied_vers = []
        for bpath in bpaths:
            bname = os.path.basename(bpath)
            bver = _file_ver(bpath)
            pat = re.compile(INDEX_SCRIPT_RE_TMPL.format(fname=re.escape(bname)))
            if pat.search(new_content):
                matched = True
                applied_vers.append(bver)
                new_content = pat.sub(rf"\1?v={bver}", new_content)

        ver_label = ",".join(applied_vers) or CACHE_VERSION
        if not matched:
            log(f"{idx_path}: No matching lab-shell script tag found for {', '.join(os.path.basename(p) for p in bpaths)}.", "WARN")
            updated_ok = False
            continue

        if new_content == content:
            try:
                disp = os.path.relpath(idx_path, os.path.join(os.path.dirname(os.path.dirname(idx_path))))
            except ValueError:
                disp = idx_path
            log(f"{disp}: lab-shell cache-buster ?v={ver_label} already set.", "FIXED")
            continue

        if check_mode:
            log(f"{idx_path}: Missing ?v={ver_label} cache-buster on lab-shell script tag (--check failed).", "WARN")
            updated_ok = False
            continue
        if dry_run:
            log(f"{idx_path}: Would bump lab-shell cache-buster to ?v={ver_label}.", "APPLIED")
            continue

        st_stat = os.stat(idx_path)
        backup_path = idx_path + ".orig"
        if not os.path.exists(backup_path):
            shutil.copy2(idx_path, backup_path)
            log(f"Created backup: {backup_path}", "BACKUP")

        _atomic_write_text(idx_path, new_content, st_stat=st_stat)
        log(f"{idx_path}: Updated lab-shell cache-buster to ?v={ver_label}.", "APPLIED")

    return updated_ok


def _has_remaining_azam_marker(idx_path):
    theme_dir = os.path.dirname(idx_path)
    for js_path in sorted(glob.glob(os.path.join(theme_dir, "islands", "js", "lab-shell.*.js"))):
        if not os.path.isfile(js_path):
            continue
        with open(js_path, "r", encoding="utf-8", errors="replace") as jf:
            if "AZAM-PATCH:" in jf.read():
                return True
    return False


def rollback(bundles, root="/"):
    restored = 0
    for bpath in bundles:
        backup = bpath + ".orig"
        if os.path.isfile(backup):
            st_stat = os.stat(bpath) if os.path.exists(bpath) else os.stat(backup)
            with open(backup, "r", encoding="utf-8", errors="replace") as f:
                orig = f.read()
            _atomic_write_text(bpath, orig, st_stat=st_stat)
            os.remove(backup)
            log(f"Restored {bpath} from .orig backup.", "INFO")
            restored += 1

    globs = THEME_INDEX_GLOBS if root == "/" else [
        os.path.join(root, p.lstrip("/")) for p in THEME_INDEX_GLOBS
    ]
    for pattern in globs:
        for idx_path in sorted(glob.glob(pattern)):
            if not os.path.isfile(idx_path):
                continue
            if _has_remaining_azam_marker(idx_path):
                log(f"Keeping ?v=azam* in {idx_path} (sibling lab-shell.*.js still contains AZAM-PATCH: marker).", "INFO")
                continue
            with open(idx_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            cleaned = INDEX_ANY_LABSHELL_RE.sub(
                lambda m: m.group(1) if str(m.group(2) or "").startswith("?v=azam") else m.group(0),
                content,
            )
            if cleaned != content:
                st_stat = os.stat(idx_path)
                _atomic_write_text(idx_path, cleaned, st_stat=st_stat)
                log(f"Removed ?v={CACHE_VERSION} from {idx_path}.", "INFO")
                restored += 1

    log(f"Decoration styles rollback complete ({restored} change(s)).", "INFO")
    return True


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Patch PNETLab 8.4.7 lab-shell customText decoration styles")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--root", default="/")
    ap.add_argument("explicit", nargs="*")
    ns = ap.parse_args()

    check_mode = ns.check
    dry_run = ns.dry_run
    rollback_mode = ns.rollback
    explicit = ns.explicit

    bundles = _discover_targets(explicit, root=ns.root)
    if not bundles:
        log("No matching lab-shell.*.js bundle found under /opt/unetlab/html/themes/.", "WARN")
        sys.exit(1 if check_mode else 0)

    if rollback_mode:
        sys.exit(0 if rollback(bundles, root=ns.root) else 1)

    all_ok = True
    patched_bundles = []
    for bpath in bundles:
        state = patch_lab_shell_file(bpath, dry_run=dry_run, check_mode=check_mode)
        if state == "failed":
            all_ok = False
        elif state == "patched":
            patched_bundles.append(bpath)

    if not explicit and patched_bundles:
        if not update_theme_index(patched_bundles, dry_run=dry_run, check_mode=check_mode):
            all_ok = False

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
