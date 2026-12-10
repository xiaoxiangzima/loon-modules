#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Loon .plugin 静态校验器（CI 门禁）
用法: python3 verify.py loon/     # 校验目录下全部 .plugin，有错返回非 0
"""
import os
import re
import sys

ALLOWED_SECTIONS = {"argument", "rule", "rewrite", "script", "host", "mitm",
                    "general", "ip rewrite", "plugin", "server_local"}
POLICIES = {"DIRECT", "REJECT", "REJECT-IMG", "REJECT-DICT", "REJECT-ARRAY",
            "REJECT-DROP", "PROXY"}
RESIDUE = ["REJECT-NO-DROP", "pre-matching", "{{{", "%APPEND%", "script-update-interval",
           "[Map Local]", "[URL Rewrite]", "engine=jsc", "engine=webview", "{{{参数}}}"]

# Loon 3.5.1 (978)+ 新语法允许的动作
ACTIONS = re.compile(
    r"^(reject|reject_img|reject_dict|reject_array|reject_200"
    r"|reject\(\d+\)|reject_img\(\d+\)|reject_dict\(\d+\)|reject_array\(\d+\)"
    r"|header(_add|_del|_replace|_replace_regex)?|302|307|308|mock(_response_body|_request_body)?)$"
)


def check(path):
    errs, warns = [], []
    with open(path, encoding="utf-8") as f:
        lines = [l.rstrip("\n") for l in f]

    section, sections, arguments, scripts, rewrites, hosts = None, {}, [], [], [], []
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^\[(.+?)\]$", s)
        if m:
            section = m.group(1).strip().lower()
            sections[section] = sections.get(section, 0) + 1
            if section not in ALLOWED_SECTIONS:
                errs.append(f"L{i} 非法段落 [{section}]")
            continue
        for bad in RESIDUE:
            if bad in raw:
                errs.append(f"L{i} 残留 Surge 写法 {bad}")
        if section == "argument":
            name = s.split("=", 1)[0].strip()
            arguments.append(name)
            if "=" not in s:
                errs.append(f"L{i} Argument 缺少 =")
        elif section == "rule":
            parts = s.split(",")
            if len(parts) < 3:
                errs.append(f"L{i} 规则字段不足: {s[:60]}")
            elif not any(p.strip() in POLICIES for p in parts[1:]):
                errs.append(f"L{i} 未知策略 {parts[-1].strip()}")
            elif parts[-1].strip() not in POLICIES and parts[-1].strip() != "no-resolve":
                errs.append(f"L{i} 策略后出现异常字段 {parts[-1].strip()}")
        elif section == "rewrite":
            m3 = re.match(r"^(request|response)\s+if\s+\$\{url}\s*~=\s*/(.+)/([imsx]*)\s+then\s+(\S+)$", s)
            if m3:  # Loon 3.5.1 (978)+ 新语法
                rewrites.append(m3.group(2))
                try:
                    re.compile(m3.group(2).replace("\\/", "/"))
                except re.error as e:
                    errs.append(f"L{i} Rewrite 正则无法编译: {e}")
                act = m3.group(4)
                if not ACTIONS.match(act):
                    errs.append(f"L{i} 未知 Rewrite 动作 {act}")
                continue
            if re.search(r"\$\{url\}", s):
                errs.append(f"L{i} 新语法格式不合法（缺 then 或动作）: {s[:70]}")
                continue
            tok = s.split()
            if len(tok) < 2:
                errs.append(f"L{i} Rewrite 行不完整: {s[:60]}")
            else:
                rewrites.append(tok[0])
                try:
                    re.compile(tok[0].replace("\\/", "/"))
                except re.error as e:
                    errs.append(f"L{i} Rewrite 正则无法编译: {e}")
                if tok[1] == "-":
                    errs.append(f"L{i} Rewrite 残留 Surge 连接符 '- '")
        elif section == "script":
            m2 = re.match(r"^(http-request|http-response)\s+(\S+)\s+.*script-path=(\S+)", s)
            if not m2:
                errs.append(f"L{i} Script 行格式错误: {s[:60]}")
                continue
            scripts.append(m2.group(2))
            try:
                re.compile(m2.group(2).replace("\\/", "/"))
            except re.error as e:
                errs.append(f"L{i} Script 正则无法编译: {e}")
            if "script-path=" not in s:
                errs.append(f"L{i} Script 缺少 script-path")
            if not re.search(r"tag=\S+", s):
                warns.append(f"L{i} Script 未设置 tag，Loon 里难分辨")
            for k in re.findall(r"argument=\[(.*?)\]", s):
                for key in [x.strip("{} ") for x in k.split(",") if x.strip()]:
                    if key and key not in arguments:
                        errs.append(f"L{i} 脚本引用了未声明的参数 {{{key}}}")
            if "raw.githubusercontent.com" in s and "gh-proxy" not in s:
                warns.append(f"L{i} 脚本走 raw.githubusercontent.com，国内大概率拉不下来")
        elif section == "mitm":
            if "=" in s:
                hosts += [h.strip() for h in s.split("=", 1)[1].split(",") if h.strip()]

    if scripts and not hosts:
        errs.append("有 [Script] 但没有 [Mitm]")
    if not any(l.startswith("#!name") for l in lines):
        errs.append("缺少 #!name")

    # MITM 覆盖粗检：只提示，不判错
    flat = " ".join(hosts)
    for pat in rewrites + scripts:
        h = re.search(r"([a-z0-9-]+\.(?:com|cn|net|org|io|tv|me|xyz))", pat)
        if h and h.group(1) not in flat:
            warns.append(f"MITM 可能未覆盖 {h.group(1)}（若用通配符可忽略）")

    return errs, warns


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "loon"
    files = sorted(f for f in os.listdir(d) if f.endswith(".plugin"))
    if not files:
        print("没有 .plugin 文件")
        return 1
    bad = 0
    for f in files:
        errs, warns = check(os.path.join(d, f))
        status = "PASS" if not errs else "FAIL"
        print(f"[{status}] {f}" + (f"  ({len(warns)} 条提示)" if warns else ""))
        for e in errs:
            print("   ✗", e)
        for w in warns[:8]:
            print("   ·", w)
        bad += bool(errs)
    print(f"\n共 {len(files)} 个文件，{bad} 个未通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
