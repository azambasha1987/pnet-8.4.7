#!/usr/bin/env python3
"""Patch PNetLab 8.4.7 lab-shell.*.js so SVG shapes preserve fill-opacity,
stroke-opacity, opacity, and rect rx/ry across parse -> render -> serialize.

Usage:
  python3 patch-svg-opacity.py --apply [--root /opt/unetlab/html]
  python3 patch-svg-opacity.py --check [--root /opt/unetlab/html]
  python3 patch-svg-opacity.py --rollback [--root /opt/unetlab/html]
"""
import argparse, glob, hashlib, os, shutil, sys

MARKER = "fill-opacity"
BACKUP_SUFFIX = ".bak-svg-opacity-20261231"

# (name, old, new, expected_count)
REPLACEMENTS = [
    (
        "shape_attr_allowlist_qU",
        'qU=new Set(["d","points","x","y","x1","y1","x2","y2","width","height","rx","ry","cx","cy","fill","stroke","stroke-width","stroke-dasharray","stroke-linejoin","stroke-linecap","vector-effect"])',
        'qU=new Set(["d","points","x","y","x1","y1","x2","y2","width","height","rx","ry","cx","cy","fill","fill-opacity","stroke","stroke-opacity","opacity","stroke-width","stroke-dasharray","stroke-linejoin","stroke-linecap","vector-effect"])',
        1,
    ),
    (
        "circle_square_parser",
        'fill:w.getAttribute("fill")||"none",dash:k&&k!=="0,0"&&k!=="0"?k:null,w:y,h:_};return t==="circle"&&(S.cx=',
        'fill:w.getAttribute("fill")||"none",fillOpacity:w.getAttribute("fill-opacity")||null,strokeOpacity:w.getAttribute("stroke-opacity")||null,opacity:w.getAttribute("opacity")||null,dash:k&&k!=="0,0"&&k!=="0"?k:null,w:y,h:_};return t==="square"&&(S.rx=Tr(w.getAttribute("rx")),S.ry=Tr(w.getAttribute("ry"))),t==="circle"&&(S.cx=',
        1,
    ),
    (
        "circle_square_serializer_sW",
        'd=s.dash?\' stroke-dasharray="\'+s.dash+\'"\':"";let p;if(s.shape==="ellipse"){const u=s.cx!=null?s.cx:r/2,f=s.cy!=null?s.cy:a/2,h=s.rx!=null?s.rx:Math.max(0,r/2-c/2),w=s.ry!=null?s.ry:Math.max(0,a/2-c/2);p=\'<ellipse cx="\'+u+\'" cy="\'+f+\'" rx="\'+h+\'" ry="\'+w+\'" fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+c+\'"\'+d+"></ellipse>"}else p=\'<rect x="\'+c/2+\'" y="\'+c/2+\'" width="\'+Math.max(0,r-c)+\'" height="\'+Math.max(0,a-c)+\'" fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+c+\'"\'+d+"></rect>";',
        'd=(s.dash?\' stroke-dasharray="\'+s.dash+\'"\':"")+(s.fillOpacity!=null&&s.fillOpacity!==""?\' fill-opacity="\'+s.fillOpacity+\'"\':"")+(s.strokeOpacity!=null&&s.strokeOpacity!==""?\' stroke-opacity="\'+s.strokeOpacity+\'"\':"")+(s.opacity!=null&&s.opacity!==""?\' opacity="\'+s.opacity+\'"\':"");let p;if(s.shape==="ellipse"){const u=s.cx!=null?s.cx:r/2,f=s.cy!=null?s.cy:a/2,h=s.rx!=null?s.rx:Math.max(0,r/2-c/2),w=s.ry!=null?s.ry:Math.max(0,a/2-c/2);p=\'<ellipse cx="\'+u+\'" cy="\'+f+\'" rx="\'+h+\'" ry="\'+w+\'" fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+c+\'"\'+d+"></ellipse>"}else{const _rx=s.rx!=null?\' rx="\'+s.rx+\'"\':"",_ry=s.ry!=null?\' ry="\'+s.ry+\'"\':"";p=\'<rect x="\'+c/2+\'" y="\'+c/2+\'" width="\'+Math.max(0,r-c)+\'" height="\'+Math.max(0,a-c)+\'"\'+_rx+_ry+\' fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+c+\'"\'+d+"></rect>";}',
        1,
    ),
    (
        "primitives_renderer_5_tags",
        'T(W,"vector-effect",n(de).attrs["vector-effect"]||void 0)',
        'T(W,"vector-effect",n(de).attrs["vector-effect"]||void 0),T(W,"fill-opacity",n(de).attrs["fill-opacity"]||void 0),T(W,"stroke-opacity",n(de).attrs["stroke-opacity"]||void 0),T(W,"opacity",n(de).attrs.opacity||void 0)',
        5,
    ),
    (
        "circle_renderer",
        'T(de,"fill",n(s).fill),T(de,"stroke",n(s).stroke),T(de,"stroke-width",n(s).strokeWidth),T(de,"stroke-dasharray",n(s).dash||void 0)})',
        'T(de,"fill",n(s).fill),T(de,"fill-opacity",n(s).fillOpacity||void 0),T(de,"stroke",n(s).stroke),T(de,"stroke-opacity",n(s).strokeOpacity||void 0),T(de,"opacity",n(s).opacity||void 0),T(de,"stroke-width",n(s).strokeWidth),T(de,"stroke-dasharray",n(s).dash||void 0)})',
        1,
    ),
    (
        "square_rect_renderer",
        'T(de,"width",qe),T(de,"height",le),T(de,"fill",n(s).fill),T(de,"stroke",n(s).stroke),T(de,"stroke-width",n(s).strokeWidth),T(de,"stroke-dasharray",n(s).dash||void 0)},[',
        'T(de,"width",qe),T(de,"height",le),T(de,"rx",n(s).rx!=null?n(s).rx:void 0),T(de,"ry",n(s).ry!=null?n(s).ry:void 0),T(de,"fill",n(s).fill),T(de,"fill-opacity",n(s).fillOpacity||void 0),T(de,"stroke",n(s).stroke),T(de,"stroke-opacity",n(s).strokeOpacity||void 0),T(de,"opacity",n(s).opacity||void 0),T(de,"stroke-width",n(s).strokeWidth),T(de,"stroke-dasharray",n(s).dash||void 0)},[',
        1,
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

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--apply", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--rollback", action="store_true")
    ap.add_argument("--root", default="/opt/unetlab/html")
    args = ap.parse_args()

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
            shutil.copy2(bak, b)
            print(f"ROLLED_BACK {b} sha256={sha256(b)}")
            continue

        s = open(b, "r", encoding="utf-8").read()
        already = all(new in s and s.count(new) >= exp for _, _, new, exp in REPLACEMENTS)
        if args.check:
            status = "PATCHED" if already else "UNPATCHED"
            print(f"{status} {b} sha256={sha256(b)}")
            if not already:
                rc = 1
            continue

        if already:
            print(f"ALREADY_PATCHED {b} sha256={sha256(b)}")
            continue

        # Verify every target matches exact expected count before mutating
        for name, old, new, exp in REPLACEMENTS:
            cnt = s.count(old)
            if cnt != exp:
                print(f"ABORT {b} rule={name} expected={exp} found={cnt}")
                return 3

        if not os.path.isfile(bak):
            shutil.copy2(b, bak)
        for name, old, new, exp in REPLACEMENTS:
            s = s.replace(old, new)
        tmp = b + ".tmp-svg-opacity"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(s)
        st = os.stat(b)
        os.chmod(tmp, st.st_mode & 0o777)
        os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, b)
        print(f"PATCHED {b} sha256={sha256(b)} backup={bak}")
    return rc

if __name__ == "__main__":
    sys.exit(main())
