#!/usr/bin/env python3
"""Patch PNetLab 8.4.7 lab-shell.*.js so SVG shapes preserve fill-opacity,
stroke-opacity, opacity, and rect rx/ry across parse -> render -> serialize.

Usage:
  python3 patch-svg-opacity.py --apply [--root /opt/unetlab/html]
  python3 patch-svg-opacity.py --check [--root /opt/unetlab/html]
  python3 patch-svg-opacity.py --rollback [--root /opt/unetlab/html]
"""
import argparse, glob, hashlib, os, re, shutil, sys

MARKER = "fill-opacity"
BACKUP_SUFFIX = ".bak-svg-opacity"

# Identifier-agnostic regex rules (name, pattern, repl_builder, expected_count, check_substring)
RULES = [
    (
        "shape_attr_allowlist",
        re.compile(
            r'(?P<pre>new Set\(\["d","points","x","y","x1","y1","x2","y2","width","height","rx","ry","cx","cy","fill")'
            r'(?P<mid>,"stroke")'
            r'(?P<tail>,"stroke-width","stroke-dasharray","stroke-linejoin","stroke-linecap","vector-effect"\]\))'
        ),
        lambda m: m.group("pre") + ',"fill-opacity"' + m.group("mid") + ',"stroke-opacity","opacity"' + m.group("tail"),
        1,
        '"fill-opacity","stroke","stroke-opacity","opacity"',
    ),
    (
        "circle_square_parser",
        re.compile(
            r'fill:(?P<el>[A-Za-z_$][\w$]*)\.getAttribute\("fill"\)\|\|"none",'
            r'dash:(?P<d>[A-Za-z_$][\w$]*)&&(?P=d)!=="0,0"&&(?P=d)!=="0"\?(?P=d):null,'
            r'w:(?P<w>[A-Za-z_$][\w$]*),h:(?P<h>[A-Za-z_$][\w$]*)\};'
            r'return (?P<t>[A-Za-z_$][\w$]*)==="circle"&&\((?P<obj>[A-Za-z_$][\w$]*)\.cx=(?P<num>[A-Za-z_$][\w$]*)\('
        ),
        lambda m: (
            f'fill:{m.group("el")}.getAttribute("fill")||"none",'
            f'fillOpacity:{m.group("el")}.getAttribute("fill-opacity")||null,'
            f'strokeOpacity:{m.group("el")}.getAttribute("stroke-opacity")||null,'
            f'opacity:{m.group("el")}.getAttribute("opacity")||null,'
            f'dash:{m.group("d")}&&{m.group("d")}!=="0,0"&&{m.group("d")}!=="0"?{m.group("d")}:null,'
            f'w:{m.group("w")},h:{m.group("h")}}};'
            f'return {m.group("t")}==="square"&&({m.group("obj")}.rx={m.group("num")}({m.group("el")}.getAttribute("rx")),{m.group("obj")}.ry={m.group("num")}({m.group("el")}.getAttribute("ry"))),'
            f'{m.group("t")}==="circle"&&({m.group("obj")}.cx={m.group("num")}('
        ),
        1,
        'fillOpacity:',
    ),
    (
        "circle_square_serializer",
        re.compile(
            r'(?P<dv>[A-Za-z_$][\w$]*)=(?P<s>[A-Za-z_$][\w$]*)\.dash\?\' stroke-dasharray="\'\+(?P=s)\.dash\+\'"\':"";'
            r'let (?P<p>[A-Za-z_$][\w$]*);'
            r'if\((?P=s)\.shape==="ellipse"\)\{'
            r'const (?P<u>[A-Za-z_$][\w$]*)=(?P=s)\.cx!=null\?(?P=s)\.cx:(?P<r>[A-Za-z_$][\w$]*)/2,'
            r'(?P<f>[A-Za-z_$][\w$]*)=(?P=s)\.cy!=null\?(?P=s)\.cy:(?P<a>[A-Za-z_$][\w$]*)/2,'
            r'(?P<rx>[A-Za-z_$][\w$]*)=(?P=s)\.rx!=null\?(?P=s)\.rx:Math\.max\(0,(?P=r)/2-(?P<sw>[A-Za-z_$][\w$]*)/2\),'
            r'(?P<ry>[A-Za-z_$][\w$]*)=(?P=s)\.ry!=null\?(?P=s)\.ry:Math\.max\(0,(?P=a)/2-(?P=sw)/2\);'
            r'(?P=p)=\'<ellipse cx="\'\+(?P=u)\+\'" cy="\'\+(?P=f)\+\'" rx="\'\+(?P=rx)\+\'" ry="\'\+(?P=ry)\+\'" fill="\'\+\((?P=s)\.fill\|\|"none"\)\+\'" stroke="\'\+\((?P=s)\.stroke\|\|"#000000"\)\+\'" stroke-width="\'\+(?P=sw)\+\'"\'\+(?P=dv)\+"></ellipse>"\}'
            r'else (?P=p)=\'<rect x="\'\+(?P=sw)/2\+\'" y="\'\+(?P=sw)/2\+\'" width="\'\+Math\.max\(0,(?P=r)-(?P=sw)\)\+\'" height="\'\+Math\.max\(0,(?P=a)-(?P=sw)\)\+\'" fill="\'\+\((?P=s)\.fill\|\|"none"\)\+\'" stroke="\'\+\((?P=s)\.stroke\|\|"#000000"\)\+\'" stroke-width="\'\+(?P=sw)\+\'"\'\+(?P=dv)\+"></rect>";'
        ),
        lambda m: (
            f'{m.group("dv")}=({m.group("s")}.dash?\' stroke-dasharray="\'+{m.group("s")}.dash+\'"\':"")'
            f'+({m.group("s")}.fillOpacity!=null&&{m.group("s")}.fillOpacity!==""?\' fill-opacity="\'+{m.group("s")}.fillOpacity+\'"\':"")'
            f'+({m.group("s")}.strokeOpacity!=null&&{m.group("s")}.strokeOpacity!==""?\' stroke-opacity="\'+{m.group("s")}.strokeOpacity+\'"\':"")'
            f'+({m.group("s")}.opacity!=null&&{m.group("s")}.opacity!==""?\' opacity="\'+{m.group("s")}.opacity+\'"\':"");'
            f'let {m.group("p")};'
            f'if({m.group("s")}.shape==="ellipse"){{'
            f'const {m.group("u")}={m.group("s")}.cx!=null?{m.group("s")}.cx:{m.group("r")}/2,'
            f'{m.group("f")}={m.group("s")}.cy!=null?{m.group("s")}.cy:{m.group("a")}/2,'
            f'{m.group("rx")}={m.group("s")}.rx!=null?{m.group("s")}.rx:Math.max(0,{m.group("r")}/2-{m.group("sw")}/2),'
            f'{m.group("ry")}={m.group("s")}.ry!=null?{m.group("s")}.ry:Math.max(0,{m.group("a")}/2-{m.group("sw")}/2);'
            f'{m.group("p")}=\'<ellipse cx="\'+{m.group("u")}+\'" cy="\'+{m.group("f")}+\'" rx="\'+{m.group("rx")}+\'" ry="\'+{m.group("ry")}+\'" fill="\'+({m.group("s")}.fill||"none")+\'" stroke="\'+({m.group("s")}.stroke||"#000000")+\'" stroke-width="\'+{m.group("sw")}+\'"\'+{m.group("dv")}+"></ellipse>"}}'
            f'else{{const _rx={m.group("s")}.rx!=null?\' rx="\'+{m.group("s")}.rx+\'"\':"",_ry={m.group("s")}.ry!=null?\' ry="\'+{m.group("s")}.ry+\'"\':"";'
            f'{m.group("p")}=\'<rect x="\'+{m.group("sw")}/2+\'" y="\'+{m.group("sw")}/2+\'" width="\'+Math.max(0,{m.group("r")}-{m.group("sw")})+\'" height="\'+Math.max(0,{m.group("a")}-{m.group("sw")})+\'"\'+_rx+_ry+\' fill="\'+({m.group("s")}.fill||"none")+\'" stroke="\'+({m.group("s")}.stroke||"#000000")+\'" stroke-width="\'+{m.group("sw")}+\'"\'+{m.group("dv")}+"></rect>";}}'
        ),
        1,
        "s.fillOpacity!=null",
    ),
    (
        "primitives_renderer_5_tags",
        re.compile(
            r'(?P<fn>[A-Za-z_$][\w$]*)\((?P<el>[A-Za-z_$][\w$]*),"vector-effect",(?P<get>[A-Za-z_$][\w$]*)\((?P<item>[A-Za-z_$][\w$]*)\)\.attrs\["vector-effect"\]\|\|void 0\)'
        ),
        lambda m: (
            f'{m.group("fn")}({m.group("el")},"vector-effect",{m.group("get")}({m.group("item")}).attrs["vector-effect"]||void 0),'
            f'{m.group("fn")}({m.group("el")},"fill-opacity",{m.group("get")}({m.group("item")}).attrs["fill-opacity"]||void 0),'
            f'{m.group("fn")}({m.group("el")},"stroke-opacity",{m.group("get")}({m.group("item")}).attrs["stroke-opacity"]||void 0),'
            f'{m.group("fn")}({m.group("el")},"opacity",{m.group("get")}({m.group("item")}).attrs.opacity||void 0)'
        ),
        5,
        '.attrs["fill-opacity"]||void 0',
    ),
    (
        "circle_renderer",
        re.compile(
            r'(?P<fn>[A-Za-z_$][\w$]*)\((?P<el>[A-Za-z_$][\w$]*),"fill",(?P<get>[A-Za-z_$][\w$]*)\((?P<s>[A-Za-z_$][\w$]*)\)\.fill\),'
            r'(?P=fn)\((?P=el),"stroke",(?P=get)\((?P=s)\)\.stroke\),'
            r'(?P=fn)\((?P=el),"stroke-width",(?P=get)\((?P=s)\)\.strokeWidth\),'
            r'(?P=fn)\((?P=el),"stroke-dasharray",(?P=get)\((?P=s)\)\.dash\|\|void 0\)\}\)'
        ),
        lambda m: (
            f'{m.group("fn")}({m.group("el")},"fill",{m.group("get")}({m.group("s")}).fill),'
            f'{m.group("fn")}({m.group("el")},"fill-opacity",{m.group("get")}({m.group("s")}).fillOpacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"stroke",{m.group("get")}({m.group("s")}).stroke),'
            f'{m.group("fn")}({m.group("el")},"stroke-opacity",{m.group("get")}({m.group("s")}).strokeOpacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"opacity",{m.group("get")}({m.group("s")}).opacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"stroke-width",{m.group("get")}({m.group("s")}).strokeWidth),'
            f'{m.group("fn")}({m.group("el")},"stroke-dasharray",{m.group("get")}({m.group("s")}).dash||void 0)}})'
        ),
        1,
        '.fillOpacity||void 0',
    ),
    (
        "square_rect_renderer",
        re.compile(
            r'(?P<fn>[A-Za-z_$][\w$]*)\((?P<el>[A-Za-z_$][\w$]*),"width",(?P<wv>[A-Za-z_$][\w$]*)\),'
            r'(?P=fn)\((?P=el),"height",(?P<hv>[A-Za-z_$][\w$]*)\),'
            r'(?P=fn)\((?P=el),"fill",(?P<get>[A-Za-z_$][\w$]*)\((?P<s>[A-Za-z_$][\w$]*)\)\.fill\),'
            r'(?P=fn)\((?P=el),"stroke",(?P=get)\((?P=s)\)\.stroke\),'
            r'(?P=fn)\((?P=el),"stroke-width",(?P=get)\((?P=s)\)\.strokeWidth\),'
            r'(?P=fn)\((?P=el),"stroke-dasharray",(?P=get)\((?P=s)\)\.dash\|\|void 0\)\},\['
        ),
        lambda m: (
            f'{m.group("fn")}({m.group("el")},"width",{m.group("wv")}),'
            f'{m.group("fn")}({m.group("el")},"height",{m.group("hv")}),'
            f'{m.group("fn")}({m.group("el")},"rx",{m.group("get")}({m.group("s")}).rx!=null?{m.group("get")}({m.group("s")}).rx:void 0),'
            f'{m.group("fn")}({m.group("el")},"ry",{m.group("get")}({m.group("s")}).ry!=null?{m.group("get")}({m.group("s")}).ry:void 0),'
            f'{m.group("fn")}({m.group("el")},"fill",{m.group("get")}({m.group("s")}).fill),'
            f'{m.group("fn")}({m.group("el")},"fill-opacity",{m.group("get")}({m.group("s")}).fillOpacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"stroke",{m.group("get")}({m.group("s")}).stroke),'
            f'{m.group("fn")}({m.group("el")},"stroke-opacity",{m.group("get")}({m.group("s")}).strokeOpacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"opacity",{m.group("get")}({m.group("s")}).opacity||void 0),'
            f'{m.group("fn")}({m.group("el")},"stroke-width",{m.group("get")}({m.group("s")}).strokeWidth),'
            f'{m.group("fn")}({m.group("el")},"stroke-dasharray",{m.group("get")}({m.group("s")}).dash||void 0)}},['
        ),
        1,
        '.rx!=null?',
    ),
]

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for ch in iter(lambda: fh.read(65536), b""):
            h.update(ch)
    return h.hexdigest()

def find_bundles(root):
    return sorted(glob.glob(os.path.join(root, "themes", "*", "islands", "js", "lab-shell.*.js")))

def _sync_index_html_ver(bundle_path):
    """Ensure themes/<theme>/index.html carries ?v=azam-<sha8> matching bundle_path."""
    theme_dir = os.path.dirname(os.path.dirname(os.path.dirname(bundle_path)))
    idx = os.path.join(theme_dir, "index.html")
    if not os.path.isfile(idx):
        return False
    bname = os.path.basename(bundle_path)
    ver = "azam-" + sha256(bundle_path)[:8]
    with open(idx, "r", encoding="utf-8", errors="replace") as fh:
        html = fh.read()
    new_html = re.sub(
        rf'({re.escape(bname)})(?:\?v=[^"\'\s<>]+)?',
        rf'\1?v={ver}',
        html,
    )
    if new_html == html:
        return False
    tmp = idx + ".tmp-svg-opacity"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(new_html.replace("\r\n", "\n"))
    st = os.stat(idx)
    os.chmod(tmp, st.st_mode & 0o777)
    if hasattr(os, "chown"):
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
    os.replace(tmp, idx)
    return True

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--rollback", action="store_true")
    ap.add_argument("--root", default="/opt/unetlab/html")
    args = ap.parse_args()
    if not (args.apply or args.check or args.dry_run or args.rollback):
        args.apply = True

    bundles = find_bundles(args.root)
    if not bundles:
        print("NO_BUNDLES_FOUND", args.root)
        return 2

    rc = 0
    for b in bundles:
        bak = b + BACKUP_SUFFIX
        if args.rollback:
            if not os.path.isfile(bak):
                print(f"SKIP_NO_BACKUP {b}")
                continue
            tmp = b + ".tmp-svg-opacity"
            shutil.copy2(bak, tmp)
            if os.path.exists(b):
                st = os.stat(b)
                os.chmod(tmp, st.st_mode & 0o777)
                if hasattr(os, "chown"):
                    try:
                        os.chown(tmp, st.st_uid, st.st_gid)
                    except OSError:
                        pass
            os.replace(tmp, b)
            os.remove(bak)
            _sync_index_html_ver(b)
            print(f"ROLLED_BACK {b} sha256={sha256(b)}")
            continue

        s = open(b, "r", encoding="utf-8").read()
        already = all(s.count(chk) >= exp for _, _, _, exp, chk in RULES)
        if args.check or args.dry_run:
            status = "PATCHED" if already else "UNPATCHED"
            print(f"{status} {b} sha256={sha256(b)}")
            if args.check and not already:
                rc = 1
            continue

        if already:
            _sync_index_html_ver(b)
            print(f"ALREADY_PATCHED {b} sha256={sha256(b)}")
            continue

        # Verify every target matches exact expected count before mutating
        for name, pat, repl, exp, chk in RULES:
            matches = list(pat.finditer(s))
            if len(matches) != exp:
                print(f"ABORT {b} rule={name} expected={exp} found={len(matches)}")
                return 3

        if not os.path.isfile(bak):
            shutil.copy2(b, bak)
        for name, pat, repl, exp, chk in RULES:
            s = pat.sub(repl, s)
        tmp = b + ".tmp-svg-opacity"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(s)
        st = os.stat(b)
        os.chmod(tmp, st.st_mode & 0o777)
        if hasattr(os, "chown"):
            try:
                os.chown(tmp, st.st_uid, st.st_gid)
            except OSError:
                pass
        os.replace(tmp, b)
        _sync_index_html_ver(b)
        print(f"PATCHED {b} sha256={sha256(b)} backup={bak}")
    return rc

if __name__ == "__main__":
    sys.exit(main())
