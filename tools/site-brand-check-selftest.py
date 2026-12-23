#!/usr/bin/env python3
"""Proof that site-brand-check.py actually runs: break each assertion, watch it go red.

    python3 tools/site-brand-check-selftest.py

Mutates the working tree one assertion at a time, runs the gate, restores, and
requires a non-zero exit every time. An assertion only ever seen passing is not
known to run at all, so this is the gate's own gate. Exits 0 only when every
case went red AND the tree came back green.

Run it on a clean tree: a mutation that cannot apply is a hard error, and
uncommitted edits are what make one stop applying.
"""

import pathlib
import re
import shutil  # noqa: F401
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
# sys.executable, NOT a bare "python3" (fixed 2026-09-13). There is no `python3`
# on Windows, so this self-test exited 9009 before running a single case and
# reported the baseline as "already red", which reads like a real finding. The
# interpreter running this script is by definition one that exists.
GATE = (sys.executable, "tools/site-brand-check.py")


def run():
    p = subprocess.run(GATE, cwd=ROOT, capture_output=True, text=True)
    tags = sorted(set(re.findall(r"^\s*\[([^\]]+)\]", p.stdout, re.M)))
    return p.returncode, tags


def edit_text(rel, fn):
    """Apply one mutation, returning the restore. Bytes are kept verbatim so the
    restore is exact.

    LINE ENDINGS ARE NORMALISED BEFORE THE MUTATION RUNS (2026-09-13). Every
    multi-line pattern in the case list below is written with `\\n`, and git
    checks these files out with CRLF on Windows, so those patterns matched
    nothing and `edit_text` raised "mutation changed nothing" mid-run. That is
    the same species as the bare `python3` above: this self-test was authored on
    a machine with LF endings and had never gone green on this one. The restore
    still writes the ORIGINAL bytes, so normalising here cannot leave the
    working tree re-ended.
    """
    path = ROOT / rel
    original = path.read_bytes()
    mutated = fn(original.decode().replace("\r\n", "\n"))
    assert mutated.encode() != original.replace(b"\r\n", b"\n"), (
        f"mutation for {rel} changed nothing"
    )
    path.write_text(mutated, newline="\n")
    return lambda: path.write_bytes(original)


def edit_many(rels, fn):
    restores = [edit_text(rel, fn) for rel in rels]
    return lambda: [r() for r in restores]


def delete(rel):
    path = ROOT / rel
    original = path.read_bytes()
    path.unlink()
    return lambda: path.write_bytes(original)


def corrupt(rel):
    path = ROOT / rel
    original = path.read_bytes()
    path.write_bytes(b"not a jpeg at all")
    return lambda: path.write_bytes(original)


PORTRAIT = "assets/img/ian-byline.jpg"


def repatch_file(rel, fn):
    """Swap a binary file for a variant built from its own bytes, returning the
    restore."""
    path = ROOT / rel
    original = path.read_bytes()
    path.write_bytes(fn(original))
    return lambda: path.write_bytes(original)


def repatch_portrait(fn):
    """Swap the portrait for a defective variant built from its own bytes.

    Built rather than shipped, so the selftest stays stdlib-only and carries no
    fixture images of its own.
    """
    return repatch_file(PORTRAIT, fn)


def _sof_offset(raw):
    """Byte offset of the frame header, where a JPEG declares its dimensions."""
    i = 2
    while i + 3 < len(raw):
        if raw[i] != 0xFF:
            return None
        m = raw[i + 1]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return i
        i += 2 + int.from_bytes(raw[i + 2 : i + 4], "big")
    return None


def with_declared_size(raw, w, h):
    i = _sof_offset(raw)
    assert i is not None, "no frame header in the portrait"
    out = bytearray(raw)
    out[i + 5 : i + 7] = h.to_bytes(2, "big")
    out[i + 7 : i + 9] = w.to_bytes(2, "big")
    return bytes(out)


def with_exif_orientation_6(raw):
    """Insert a minimal EXIF block saying "rotate me", the first upload's defect."""
    tiff = (
        b"MM\x00\x2a\x00\x00\x00\x08"  # big-endian, IFD0 at offset 8
        b"\x00\x01"  # one entry
        b"\x01\x12\x00\x03\x00\x00\x00\x01\x00\x06\x00\x00"  # orientation = 6
        b"\x00\x00\x00\x00"
    )  # no next IFD
    payload = b"Exif\x00\x00" + tiff
    seg = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    return raw[:2] + seg + raw[2:]


def add_page(rel):
    path = ROOT / rel
    path.write_text("<!DOCTYPE html><html><head></head><body></body></html>")
    return path.unlink


CASES = [
    # assertion 1
    (
        "1  light accent reuses the dark lilac",
        "1",
        lambda: edit_text(
            "assets/css/tokens.css",
            lambda t: t.replace("--accent:    #6d28c4;", "--accent:    #c4a7f5;"),
        ),
    ),
    (
        "1  a token is missing",
        "1",
        lambda: edit_text(
            "assets/css/tokens.css",
            lambda t: t.replace("  --on-brand:  #121018;", "", 1),
        ),
    ),
    (
        "1  no prefers-color-scheme block",
        "1",
        lambda: edit_text(
            "assets/css/tokens.css",
            lambda t: t.replace(
                "@media (prefers-color-scheme: light)", "@media (min-width: 1px)", 1
            ),
        ),
    ),
    ("1  tokens.css deleted", "1", lambda: delete("assets/css/tokens.css")),
    # assertion 1b, Ian's correction: square or portrait, never a circle
    (
        "1b the masthead portrait is rounded to a circle",
        "1b",
        lambda: edit_text(
            "assets/css/tokens.css",
            lambda s: s.replace(
                "border-radius: 4px; object-fit: cover;",
                "border-radius: 50%; object-fit: cover;",
            ),
        ),
    ),
    (
        "1b the masthead portrait gets a pill radius",
        "1b",
        lambda: edit_text(
            "assets/css/tokens.css",
            lambda s: s.replace(
                "border-radius: 4px; object-fit: cover;",
                "border-radius: 40px; object-fit: cover;",
            ),
        ),
    ),
    # assertion 2. The links carry a cache stamp since 2026-10-22, so the
    # patterns allow one rather than naming today's hash.
    (
        "2  stylesheet links reordered",
        "2",
        lambda: edit_text(
            "about/index.html",
            lambda t: re.sub(
                r'(<link rel="stylesheet" href="/assets/css/tokens\.css[^"]*" />)\n'
                r'(<link rel="stylesheet" href="/assets/css/site\.css[^"]*" />)',
                r"\2\n\1",
                t,
                count=1,
            ),
        ),
    ),
    (
        "2  tokens.css link dropped from a page",
        "2",
        lambda: edit_text(
            "writing/index.html",
            lambda t: re.sub(
                r'[ \t]*<link rel="stylesheet" href="/assets/css/tokens\.css[^"]*" />\n',
                "",
                t,
                count=1,
            ),
        ),
    ),
    # assertion 3
    (
        "3  a motif file is deleted",
        "3",
        lambda: delete("assets/img/botanical/tulip.svg"),
    ),
    (
        "3  a motif exists but nothing references it",
        "3",
        lambda: edit_many(
            [
                "projects/brain-chiari-dashboard/index.html",
                "projects/financial-edge-connector/index.html",
                "templates/media-page.html",
            ],
            lambda t: t.replace("botanical/tulip.svg", "botanical/cosmos.svg"),
        ),
    ),
    # assertion 3b
    (
        "3b a page loses its motif",
        "3b",
        lambda: edit_text(
            "404.html",
            lambda t: re.sub(
                r'[ \t]*<span class="deco deco--foot">.*?</span>\n',
                "",
                t,
                count=1,
                flags=re.S,
            ),
        ),
    ),
    # assertion 4
    (
        "4  a hex colour appears in an inline style",
        "4",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace(
                'style="width:22px;flex:0 0 22px"',
                'style="width:22px;flex:0 0 22px;color:#c4a7f5"',
            ),
        ),
    ),
    # assertion 4b
    (
        "4b co-op becomes internship",
        "4b",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace("Fall 2027 co-op cycle", "Fall 2027 internship cycle"),
        ),
    ),
    (
        "4b the availability line says Summer 2027",
        "4b",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace(
                "Open for the Fall 2027 co-op cycle",
                "Open for the Summer 2027 co-op cycle",
            ),
        ),
    ),
    # assertion 5
    (
        "5  one word changed in body copy",
        "5",
        lambda: edit_text(
            "about/index.html",
            lambda t: t.replace(
                '<p class="lede muted">Data science and economics at Northeastern',
                '<p class="lede muted">Data science and economics at Northwestern',
                1,
            ),
        ),
    ),
    # Retargeted 2026-09-13: the single "Selected work" heading became three
    # sections (On PyPI / Paid work / Research), so the old fixture matched
    # nothing and this self-test aborted mid-run rather than reporting a miss.
    # A fixture that no longer exists in the page is a broken test, not a
    # passing one, which is why edit_text asserts instead of shrugging.
    (
        "5  a word is deleted from body copy",
        "5",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace(
                '<h2 id="paid-heading">Paid work</h2>',
                '<h2 id="paid-heading">Paid</h2>',
                1,
            ),
        ),
    ),
    (
        "5  two words swapped, count unchanged",
        "5",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace(
                "Email is the best way to reach me.",
                "Email is the way best to reach me.",
                1,
            ),
        ),
    ),
    # assertion 5b
    (
        "5b a meta description is shortened",
        "5b",
        lambda: edit_text(
            "about/index.html",
            lambda t: t.replace(
                "Ian Solberg is a data science and economics undergraduate at "
                "Northeastern University, class of 2028, currently a marketing "
                "analyst co-op at Wayfair and an undergraduate researcher in "
                "the Loth Lab.",
                "Ian Solberg.",
                1,
            ),
        ),
    ),
    (
        "5b the page title changes",
        "5b",
        lambda: edit_text(
            "writing/index.html",
            lambda t: re.sub(
                r"<title>[^<]*</title>", "<title>Blog</title>", t, count=1
            ),
        ),
    ),
    (
        "5  an unauthorised word is added",
        "5",
        lambda: edit_text(
            "writing/index.html",
            lambda t: t.replace("</main>", "<p>Bonus sentence.</p></main>", 1),
        ),
    ),
    (
        "5  a whole sentence is silently dropped",
        "5",
        lambda: edit_text(
            "index.html",
            lambda t: t.replace(
                '<div class="prose"><p>Email is the best way to reach me.</p></div>',
                '<div class="prose"></div>',
                1,
            ),
        ),
    ),
    # assertion 6. The last three are the real upload's actual defects: it came
    # in sideways with the rotation only in EXIF, 5712x4284, and 3.4 MB.
    ("6  the portrait is deleted", "6", lambda: delete("assets/img/ian-byline.jpg")),
    (
        "6  the portrait is not a JPEG",
        "6",
        lambda: corrupt("assets/img/ian-byline.jpg"),
    ),
    (
        "6  the portrait is landscape",
        "6",
        lambda: repatch_portrait(lambda raw: with_declared_size(raw, 400, 320)),
    ),
    (
        "6  the portrait is a tall strip",
        "6",
        lambda: repatch_portrait(lambda raw: with_declared_size(raw, 200, 600)),
    ),
    (
        "6  the portrait is a full-size phone photo",
        "6",
        lambda: repatch_portrait(lambda raw: with_declared_size(raw, 5712, 4284)),
    ),
    (
        "6  the portrait weighs megabytes",
        "6",
        lambda: repatch_portrait(lambda raw: raw + b"\x00" * 400_000),
    ),
    (
        "6  the portrait is upright only via EXIF",
        "6",
        lambda: repatch_portrait(with_exif_orientation_6),
    ),
    # assertion 7, the 2026-10-22 defect: site.css changed and the pages kept
    # pointing browsers at the copy they had cached.
    (
        "7  site.css changes without a restamp",
        "7",
        lambda: edit_text("assets/css/site.css", lambda t: t + "\n/* edited */\n"),
    ),
    (
        "7  the resume changes without a restamp",
        "7",
        lambda: repatch_file(
            "assets/resume/ian-solberg-resume.pdf", lambda raw: raw + b"\n%changed\n"
        ),
    ),
    (
        "7  a page links the stylesheet unstamped",
        "7",
        lambda: edit_text(
            "index.html",
            lambda t: re.sub(
                r'(href="/assets/css/site\.css)\?v=[^"]*"', r'\1"', t, count=1
            ),
        ),
    ),
    # scope
    ("sc a page is added", "scope", lambda: add_page("extra.html")),
]


def main() -> int:
    code, base_tags = run()
    base_tags = set(base_tags)
    if code == 0:
        print("baseline           exit=0  PASS, nothing outstanding\n")
    else:
        print(f"baseline           exit={code}  already red on {sorted(base_tags)}")
        print(
            "                   (each case below must fire its own assertion "
            "ON TOP of those)\n"
        )

    bad = 0
    for label, want_tag, mutate in CASES:
        restore = mutate()
        try:
            code, tags = run()
        finally:
            restore()
        tags = set(tags)
        fired = want_tag in tags and want_tag not in base_tags
        verdict = "RED " if fired else "MISS"
        bad += not fired
        extra = sorted(tags - base_tags - {want_tag})
        print(
            f"{verdict}  exit={code}  {label:52s} -> [{want_tag}]"
            + (f" +{extra}" if extra else "")
        )

    code, tags = run()
    same = set(tags) == base_tags
    print(
        f"\nrestored           exit={code}  "
        + ("back to baseline" if same else f"DRIFTED to {sorted(tags)}")
    )
    if not same:
        bad += 1
    if bad:
        print(f"\n{bad} case(s) did not behave")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
