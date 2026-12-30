#!/usr/bin/env python3
"""maven_package.py ARTIFACTS SOURCE OUT VERSION: the four files of one library for Maven Central.

The main jar is the jar that passed the replay in the build of the library. Its classes and native libraries stay as they are.
Some builds save only a part of the files. Then this tool makes the absent jar from the Java source of the same commit and from the
native libraries of that build, byte for byte as they passed the replay. This tool sets the version, adds the licence texts and NOTICE, and leaves the native libraries out of the sources jar.
"""
import hashlib
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

PLATFORMS = ("linux-x86_64", "linux-aarch64", "macos-x86_64", "macos-aarch64", "windows-x86_64")
TARGETS = dict(zip(PLATFORMS, ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu", "x86_64-apple-darwin",
                               "aarch64-apple-darwin", "x86_64-pc-windows-msvc")))
STAMP = (2026, 1, 1, 0, 0, 0)


def one(name, found):
    """The one file of a kind; copies with the same bytes count as one."""
    kinds = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in found}
    if len(kinds) != 1:
        raise SystemExit(f"{name}: expected one file, found {sorted(str(p) for p in found)}")
    return next(iter(kinds.values()))


def names(path):
    with zipfile.ZipFile(path) as z:
        return [n for n in z.namelist() if not n.endswith("/")]


def is_main(path):
    have = names(path)
    return any(re.fullmatch(r"com/ricemath/.+\.class", n) for n in have) and all(
        any(n.startswith(f"native/{p}/") for n in have) for p in PLATFORMS)


def rewrite(source, target, keep, change, extra):
    """Copy a jar in name order with one fixed time; change(name, data) may give new data."""
    with zipfile.ZipFile(source) as z:
        files = {n: z.read(n) for n in z.namelist() if not n.endswith("/") and keep(n)}
    files = {n: change(n, d) for n, d in files.items()}
    files.update(extra)
    first = [n for n in ("META-INF/MANIFEST.MF",) if n in files]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for n in first + sorted(set(files) - set(first)):
            info = zipfile.ZipInfo(n, STAMP)
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(info, files[n])


def pack(folder, target):
    with zipfile.ZipFile(target, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\n\r\n")
        for p in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(p, p.relative_to(folder).as_posix())
    return target


def make(kind, artifacts, source, work):
    """Make a jar that the build did not save: main, sources or javadoc."""
    code = source / "java/src/main/java"
    files = sorted(str(p) for p in code.rglob("*.java"))
    folder = work / kind
    folder.mkdir()
    print("made here:", kind, "jar")
    if kind == "sources":
        return pack(code, work / "sources.jar")
    if kind == "javadoc":
        subprocess.run(["javadoc", "--release", "22", "-quiet", "-Xdoclint:none", "-d", str(folder), *files], check=True)
        return pack(folder, work / "javadoc.jar")
    subprocess.run(["javac", "--release", "22", "-d", str(folder), *files], check=True)
    for platform in PLATFORMS:
        found = [p for p in artifacts.rglob("*") if p.is_file() and re.fullmatch(r"(lib)?ricemath_\w+_capi\.(so|dylib|dll)", p.name)
                 and (platform in p.as_posix() or TARGETS[platform] in p.as_posix())]
        library = one(f"native library of {platform}", found)
        (folder / "native" / platform).mkdir(parents=True)
        (folder / "native" / platform / library.name).write_bytes(library.read_bytes())
    return pack(folder, work / "main.jar")


def main(artifacts, source, out, version):
    artifacts, source, out = map(pathlib.Path, (artifacts, source, out))
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[a-z]+\.\d+)?", version):
        raise SystemExit(f"not a release version: {version}")
    pom = (source / "java/pom.xml").read_text(encoding="utf-8")
    name = re.search(r"^  <artifactId>(ricemath-[a-z0-9-]+)</artifactId>", pom, re.M).group(1)
    line = re.search(r"^  <version>([^<$]+)</version>", pom, re.M)
    old = line.group(1)
    pom = pom[:line.start(1)] + version + pom[line.end(1):]
    jars = [p for p in artifacts.rglob("*.jar") if p.name.startswith(name)]
    side = ("-sources.jar", "-javadoc.jar")
    work = pathlib.Path(tempfile.mkdtemp())
    kinds = {"main": [p for p in jars if not p.name.endswith(side) and is_main(p)],
             "sources": [p for p in jars if p.name.endswith(side[0])], "javadoc": [p for p in jars if p.name.endswith(side[1])]}
    main_jar, sources, javadoc = (one(f"{k} jar", v) if v else make(k, artifacts, source, work) for k, v in kinds.items())
    if not any(n.endswith(".java") for n in names(sources)) or "index.html" not in names(javadoc):
        raise SystemExit("the sources jar or the javadoc jar has no content")
    texts = {f"META-INF/{f}": (source / f).read_bytes() for f in ("LICENSE-MIT", "LICENSE-APACHE")}
    if (source / "NOTICE").is_file():
        texts["META-INF/NOTICE"] = (source / "NOTICE").read_bytes()

    def change(n, data):
        if n.endswith("/pom.xml") and n.startswith("META-INF/maven/"):
            return pom.encode()
        if n.endswith("/pom.properties"):
            return data.replace(f"version={old}".encode(), f"version={version}".encode())
        if n == "META-INF/MANIFEST.MF":
            return re.sub(rb"(?m)^((?:Implementation|Specification|Bundle)-Version: )" + re.escape(old.encode()), rb"\g<1>" + version.encode(), data)
        return data

    out.mkdir(parents=True)
    unsigned = lambda n: not re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", n)  # noqa: E731
    rewrite(main_jar, out / f"{name}-{version}.jar", unsigned, change, texts)
    rewrite(sources, out / f"{name}-{version}-sources.jar", lambda n: not n.startswith("native/"), change, texts)
    rewrite(javadoc, out / f"{name}-{version}-javadoc.jar", lambda n: True, change, texts)
    (out / f"{name}-{version}.pom").write_text(pom, encoding="utf-8")
    with zipfile.ZipFile(main_jar) as a, zipfile.ZipFile(out / f"{name}-{version}.jar") as b:
        for n in a.namelist():
            if n.endswith(".class") or (n.startswith("native/") and not n.endswith("/")):
                if a.read(n) != b.read(n):
                    raise SystemExit(f"{n} changed")
    print(name, old, "->", version, "from", main_jar.name)


if __name__ == "__main__":
    main(*sys.argv[1:5])
