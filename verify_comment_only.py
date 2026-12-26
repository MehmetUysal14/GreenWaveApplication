"""Dondurulmuş etiketten (config-frozen) bu yana Python dosyalarında YALNIZCA yorum/docstring
değişikliği mi yapıldı? AST karşılaştırmasıyla doğrular (yorumlar AST'ye girmez).

Kullanım (git deposunun kökünde):  python verify_comment_only.py [etiket]
"""
from __future__ import annotations

import ast
import subprocess
import sys


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout


def normalized(src: str) -> str:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree)


def main(tag: str = "config-frozen") -> None:
    tracked = [f for f in git("ls-tree", "-r", "--name-only", tag).splitlines() if f.endswith(".py")]
    current = [f for f in git("ls-files", "--cached", "--others", "--exclude-standard").splitlines() if f.endswith(".py")]
    bad = False
    for f in sorted(set(tracked) | set(current)):
        if f not in tracked:
            print(f"  YENİ        {f}")
            continue
        if f not in current:
            print(f"  SİLİNMİŞ    {f}")
            continue
        old = git("show", f"{tag}:{f}")
        new = open(f, encoding="utf-8").read()
        try:
            same = normalized(old) == normalized(new)
        except SyntaxError as exc:
            print(f"  SÖZDİZİMİ HATASI {f}: {exc}")
            bad = True
            continue
        if same:
            if old.replace("\r\n", "\n") != new.replace("\r\n", "\n"):
                print(f"  yalnızca yorum/biçim   {f}")
        else:
            print(f"  MANTIK DEĞİŞMİŞ  ⚠   {f}")
            bad = True
    print("\nSONUÇ:", "mantık değişikliği var, yukarıdaki ⚠ dosyalara bak" if bad else
          "dondurulmuş sürümden bu yana mantık değişikliği YOK (yalnızca yorum/biçim ve yeni dosyalar)")


if __name__ == "__main__":
    main(*sys.argv[1:])
