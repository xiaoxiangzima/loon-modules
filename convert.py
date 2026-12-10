#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Surge .sgmodule  ->  Loon .plugin  批量转换器（零第三方依赖，Python 3.8+）

用法:
    python3 convert.py                 # 读同目录 modules.txt，输出到 loon/
    python3 convert.py modules.txt loon
    python3 convert.py --url <sgmodule地址>   # 单文件调试，输出到 stdout

modules.txt 每行:
    输出名|上游地址          （输出名可省略，省略时取 URL 文件名）
    # 开头是注释
"""

import os
import re
import sys
import urllib.request

UA = {"User-Agent": "loon-sync/1.0 (+github actions)"}
# 脚本/图标若指向 raw.githubusercontent.com，默认套 gh-proxy 前缀（国内直连会失败）。
# 想保留原样：MIRROR=off python3 convert.py
MIRROR = os.environ.get("MIRROR", "https://gh-proxy.com/").strip()


def mirror(url):
    if not MIRROR or MIRROR.lower() == "off":
        return url
    if url.startswith("https://raw.githubusercontent.com/") and MIRROR not in url:
        return MIRROR + url
    return url

# Surge 与 Loon 的写法差异映射
RULE_POLICY = {
    "REJECT-NO-DROP": "REJECT",
    "REJECT-TINYGIF": "REJECT-IMG",
    "REJECT-DROP": "REJECT-DROP",
}
META_MAP = {
    "name": "name", "desc": "desc", "author": "author", "homepage": "homepage",
    "icon": "icon", "date": "date", "system": "system",
    "loon_version": "loon_version", "system_version": "system_version",
    "category": "tag",
}
META_DROP = {"raw-url", "tg-channel", "arguments", "arguments-desc", "type", "source"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def split_commas(s):
    """按逗号切分，但不切双引号里的逗号。"""
    out, buf, in_q = [], "", False
    for ch in s:
        if ch == '"':
            in_q = not in_q
            buf += ch
        elif ch == "," and not in_q:
            out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf)
    return [x.strip() for x in out if x.strip()]


def parse_kv(parts):
    d = {}
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            d[k.strip()] = v.strip().strip('"')
    return d


def parse_sgmodule(text):
    meta, sections, cur = {}, {}, None
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            continue
        if s.startswith("#!") and "=" in s:
            k, v = s[2:].split("=", 1)
            meta[k.strip().lower()] = v.strip()
            continue
        if s.startswith("#"):
            continue
        m = re.match(r"^\[(.+?)\]$", s)
        if m:
            cur = m.group(1).strip().lower()
            sections.setdefault(cur, [])
            continue
        if cur is None:
            continue
        sections[cur].append(s)
    return meta, sections


def clean_meta(meta):
    """把 #!arguments / #!arguments-desc 抽出，返回 (普通元数据, 参数定义)。"""
    plain = {}
    for k, v in meta.items():
        if k in ("arguments", "arguments-desc"):
            continue
        if k in ("icon", "homepage"):
            v = mirror(v)
        if k in META_DROP:
            continue
        plain[META_MAP.get(k, k)] = v

    args, descs = [], []
    raw_args = meta.get("arguments", "")
    if raw_args:
        for item in split_commas(raw_args):
            if ":" in item:
                n, dflt = item.rsplit(":", 1)
                args.append((n.strip(), dflt.strip()))
            else:
                args.append((item.strip(), ""))

    raw_desc = meta.get("arguments-desc", "")
    if raw_desc:
        raw_desc = raw_desc.replace("\\n", "\n")
        for line in raw_desc.splitlines():
            line = line.strip()
            if not line:
                continue
            line = re.sub(r"^\d+[.、)]\s*", "", line)
            descs.append(line)
    return plain, args, descs


def build_arguments(args, descs):
    """Surge 的参数列表 -> Loon [Argument]。0/1 用 switch，其余用 input。"""
    if not args:
        return [], []
    lines, warn = [], []
    desc_by_name = {}
    for i, d in enumerate(descs):
        title = re.split(r"[：:]", d, 1)[0].strip()
        if i < len(args):
            desc_by_name[args[i][0]] = (title, d)

    for name, dflt in args:
        tag, full = desc_by_name.get(name, (name, ""))
        tag = tag or name
        detail = full.replace("\\n", " ").strip()
        # Loon 的 desc 不能带换行和逗号外的特殊分隔，简单清洗
        detail = re.sub(r"\s+", " ", detail)
        detail = detail.replace(",", "，")
        if dflt in ("0", "1") and "引擎" not in name:
            v = "true" if dflt == "1" else "false"
            lines.append(f'{name} = switch,{v},tag={tag},desc={detail}')
        else:
            v = dflt if dflt else ""
            lines.append(f'{name} = input,"{v}",tag={tag},desc={detail}')
            if "引擎" in name or v in ("jsc", "webview"):
                warn.append(
                    f"参数「{name}」= {v}：Loon 没有脚本引擎选项，已转为普通输入框，脚本可忽略该项。")
    return lines, warn


def convert_rules(lines, warn):
    out = []
    for ln in lines:
        s = re.sub(r",\s*pre-matching\s*$", "", ln)
        if "pre-matching" in ln:
            warn.append(f"规则去掉了 Surge 专有的 pre-matching：{ln[:60]}…")
        parts = s.split(",")
        if len(parts) >= 3:
            pol = parts[-1].strip()
            if pol in RULE_POLICY and RULE_POLICY[pol] != pol:
                warn.append(f"策略 {pol} 在 Loon 不存在，已改为 {RULE_POLICY[pol]}（语义略有差异）")
                parts[-1] = RULE_POLICY[pol]
                s = ",".join(parts)
        out.append(s)
    return out


def convert_rewrite(url_rewrite, map_local, warn):
    out = []
    for ln in url_rewrite:
        # Surge: "^regex - reject" / "^regex - header-del X"  ->  Loon: "^regex reject"
        s = re.sub(r"\s+-\s+", " ", ln, count=1)
        if s != ln:
            warn.append(f"URL Rewrite 去掉了 Surge 的 “- ” 连接符：{ln[:60]}…")
        out.append(s)

    for ln in map_local:
        # Surge: "^regex data=\"...\" data-type=text status-code=200"
        m = re.match(r"^(\S+)\s+(.*)$", ln)
        if not m:
            warn.append(f"Map Local 行无法解析，已跳过：{ln[:60]}")
            continue
        pattern, params = m.group(1), m.group(2)
        kv = parse_kv(params.split())
        dtype = kv.get("data-type", "").lower()
        data = kv.get("data", "")
        if dtype in ("tiny-gif", "tinygif"):
            out.append(f"{pattern} reject-img")
            continue
        body = data.strip()
        if body.startswith("{"):
            out.append(f"{pattern} reject-dict")
            warn.append(f"Map Local 的自定义 JSON 已退化为空 {{}}，原内容在 Loon 无法本地映射：{pattern[:70]}…")
            continue
        if body.startswith("["):
            out.append(f"{pattern} reject-array")
            warn.append(f"Map Local 的自定义数组已退化为空 []：{pattern[:70]}…")
            continue
        out.append(f"{pattern} reject-200")
        warn.append(f"Map Local 的本地内容（{dtype or '未标注类型'}）在 Loon 无法等价，已退化为返回空 200：{pattern[:60]}…")
    return out


def convert_scripts(lines, warn):
    out = []
    for ln in lines:
        if "=" not in ln:
            continue
        name, body = ln.split("=", 1)
        name = name.strip()
        kv = parse_kv(split_commas(body))
        stype = kv.get("type", "http-response").strip().lower()
        if stype not in ("http-request", "http-response"):
            warn.append(f"脚本类型 {stype} Loon 不支持，已跳过：{name}")
            continue
        pattern = kv.get("pattern", "")
        if not pattern:
            warn.append(f"脚本 {name} 缺少 pattern，已跳过")
            continue
        if "{{{" in pattern:
            warn.append(f"脚本 {name} 的 pattern 用了 Surge 模板参数，Loon 不支持，原样保留需人工改：{name}")
        url = mirror(kv.get("script-path", ""))
        if not url:
            warn.append(f"脚本 {name} 缺少 script-path，已跳过")
            continue

        parts = [stype + " " + pattern, f"script-path={url}"]
        if kv.get("requires-body", "0") in ("1", "true"):
            parts.append("requires-body=true")
        if kv.get("binary-body-mode", "0") in ("1", "true"):
            parts.append("binary-body-mode=true")
        if kv.get("timeout"):
            parts.append(f"timeout={kv['timeout']}")

        arg = kv.get("argument", "")
        keys = re.findall(r"\{\{\{(.+?)\}\}\}", arg)
        if keys:
            keys = [k for k in keys if "引擎" not in k]
            if keys:
                parts.append("argument=[" + ",".join("{%s}" % k for k in keys) + "]")
        parts.append(f"tag={name}")
        out.append(", ".join(parts))
        if "max-size" in body:
            warn.append(f"脚本 {name} 的 max-size 已去掉（Loon 脚本语法无该参数）")
    return out


def convert_mitm(lines, warn):
    hosts = []
    for ln in lines:
        if "=" in ln:
            _, v = ln.split("=", 1)
            v = v.replace("%APPEND%", "").replace("%INSERT%", "")
            hosts += [h.strip() for h in v.split(",") if h.strip()]
    return hosts


def is_loon_native(url, text):
    if url.lower().split("?")[0].endswith(".lpx"):
        return True
    return bool(re.search(r"^\s*(request|response)\s+if\s", text, re.M))


def _mirror_url(u):
    if not MIRROR or MIRROR.lower() == "off" or u.startswith(MIRROR):
        return u
    if u.startswith("https://raw.githubusercontent.com/"):
        return MIRROR + u
    if re.match(r"^https://github\.com/[^/\"'\s]+/[^/\"'\s]+/releases/download/", u):
        return MIRROR + u
    return u


def mirror_all(text):
    """Loon 原生文件只做域名 -> 镜像替换，其余一个字不改。"""
    return re.sub(r"https://(?:raw\.githubusercontent\.com|github\.com/[^/\s\"'()]+/[^/\s\"'()]+/releases/download)/[^\s\"')]+",
                  lambda m: _mirror_url(m.group(0)), text)


def convert(url, name=None):
    text = fetch(url)
    if is_loon_native(url, text):
        plugin = mirror_all(text)
        stats = {"native": 1}
        for sec in re.findall(r"^\[(.+?)\]$", plugin, re.M):
            stats[sec.strip().lower()] = stats.get(sec.strip().lower(), 0) + 1
        return plugin, {"source": url, "stats": stats,
                        "warnings": ["Loon 原生文件，未做语法转换，仅把 raw.githubusercontent 换成镜像"]}
    meta, sec = parse_sgmodule(text)
    plain, args, descs = clean_meta(meta)
    warn = []

    arg_lines, w = build_arguments(args, descs)
    warn += w
    rules = convert_rules(sec.get("rule", []), warn)
    rewrites = convert_rewrite(sec.get("url rewrite", []), sec.get("map local", []), warn)
    scripts = convert_scripts(sec.get("script", []), warn)
    mitm = convert_mitm(sec.get("mitm", []), warn)

    for key in sec:
        if key not in ("rule", "url rewrite", "map local", "script", "mitm"):
            warn.append(f"段落 [{key}] Loon 无对应实现，已丢弃")

    if not plain.get("name"):
        plain["name"] = name or "转换插件"
    plain.setdefault("desc", "由 Surge 模块自动转换生成")
    plain["system"] = plain.get("system", "iOS,iPadOS")

    order = ["name", "desc", "author", "homepage", "icon",
             "system", "system_version", "loon_version", "tag", "date"]
    head = [f"#!{k} = {plain[k]}" for k in order if plain.get(k)]

    out = list(head)
    if arg_lines:
        out += ["[Argument]"] + arg_lines
    if rules:
        out += ["[Rule]"] + rules
    if rewrites:
        out += ["[Rewrite]"] + rewrites
    if scripts:
        out += ["[Script]"] + scripts
    if mitm:
        out += ["[Mitm]", "hostname = " + ", ".join(mitm)]

    plugin = "\n".join(out) + "\n"
    report = {
        "source": url,
        "stats": {"rule": len(rules), "rewrite": len(rewrites),
                  "script": len(scripts), "argument": len(arg_lines), "mitm": len(mitm)},
        "warnings": sorted(set(warn)),
    }
    return plugin, report


def main():
    argv = [a for a in sys.argv[1:]]
    if argv and argv[0] == "--url":
        plugin, report = convert(argv[1])
        print(plugin)
        for w in report["warnings"]:
            print("# ! " + w, file=sys.stderr)
        return

    listfile = argv[0] if argv else os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules.txt")
    outdir = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "loon")
    os.makedirs(outdir, exist_ok=True)

    targets = []
    with open(listfile, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                nm, u = line.split("|", 1)
            else:
                nm, u = "", line
            nm = nm.strip() or os.path.splitext(os.path.basename(u.rstrip("/")))[0]
            targets.append((nm, u.strip()))

    if not targets:
        print("modules.txt 里没有可转换的条目")
        raise SystemExit(1)

    index, failed = [], []
    for name, url in targets:
        try:
            plugin, report = convert(url, name)
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            failed.append((name, str(e)))
            continue
        path = os.path.join(outdir, name + ".plugin")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(plugin)
        with open(os.path.join(outdir, name + ".conversion.md"), "w", encoding="utf-8") as f:
            f.write(f"# {name} 转换报告\n\n源：{url}\n\n")
            f.write("| 项目 | 数量 |\n|---|---|\n")
            for k, v in report["stats"].items():
                f.write(f"| {k} | {v} |\n")
            f.write("\n## 需要人工确认\n")
            if report["warnings"]:
                for w in report["warnings"]:
                    f.write(f"- {w}\n")
            else:
                f.write("无\n")
        index.append((name, report["stats"], len(report["warnings"])))
        print(f"[OK] {name}: {report['stats']} warnings={len(report['warnings'])}")

    with open(os.path.join(outdir, "INDEX.md"), "w", encoding="utf-8") as f:
        f.write("# 已转换插件\n\n| 插件 | Rule | Rewrite | Script | Argument | MITM | 来源 | 待确认 |\n|---|---|---|---|---|---|---|---|\n")
        for name, s, wc in index:
            f.write(f"| {name}.plugin | {s.get('rule', 0)} | {s.get('rewrite', 0)} | {s.get('script', 0)} | "
                    f"{s.get('argument', 0)} | {s.get('mitm', 0)} | {'原生' if s.get('native') else '转换'} | {wc} |\n")
    if failed:
        print("\n失败：")
        for n, e in failed:
            print(f"  {n}: {e}")


if __name__ == "__main__":
    main()
