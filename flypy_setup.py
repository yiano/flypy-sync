#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小鹤音形双端同步 · 一键配置向导（AI 辅助生成）

作用：
  1. 找到清风输入法和手机词库目录，写入 flypy_sync.conf（不用手动设环境变量）
  2. 生成手机端“一键配置”文本（含 WebDAV 设置、白名单、pc词库挂载位置）
  3. 可选地创建每天 09:30 的自动同步计划任务

用法：双击 一键配置.bat，或 python flypy_setup.py
"""
import os
import sys
import subprocess
import importlib.util
import fnmatch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _load_fs():
    spec = importlib.util.spec_from_file_location(
        "flypy_sync", os.path.join(HERE, "flypy_sync.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ask(prompt, default=None):
    hint = (" [%s]" % default) if default else ""
    try:
        s = input("%s%s: " % (prompt, hint)).strip()
    except EOFError:
        s = ""
    if not s and default is not None:
        return default
    return s


def _ask_yes(prompt, default_yes=True):
    s = _ask(prompt + (" [Y/n]" if default_yes else " [y/N]"), "")
    if not s:
        return default_yes
    return s.lower() in ("y", "yes", "是", "1")


def _ask_path(prompt, default=None, check=None):
    while True:
        s = _ask(prompt, default)
        s = s.strip().strip('"').strip("'")
        if not s:
            print("  路径不能为空。")
            continue
        p = os.path.abspath(s)
        if check and not check(p):
            print("  路径无效（%s），请重新输入。" % p)
            continue
        return p


def _ask_optional_path(prompt, default=None, check=None):
    """和 _ask_path 一样，但允许直接回车/输入 - 跳过（返回空字符串）。"""
    s = _ask(prompt, default or "")
    s = s.strip().strip('"').strip("'")
    if not s or s.lower() in ("-", "skip", "跳过", "无", "没有"):
        return ""
    p = os.path.abspath(s)
    if check and not check(p):
        print("  路径无效（%s），请重新输入。" % p)
        return _ask_optional_path(prompt, default, check)
    return p


DEFAULT_WEBDAV_FILTERS = {
    "upblockfilter": "binary-mbs|skins|.merge|.bak",
    "upwhitefilter": "词库.txt",
    "downblockfilter": "-win.txt",
    "downwhitefilter": ".",
}


def _merge_filter(existing, names):
    """保留原有过滤器条目，只把未被现有规则覆盖的文件名追加进去。"""
    parts = [p.strip() for p in (existing or "").split("|") if p.strip()]
    for n in names:
        if n and not any(fnmatch.fnmatch(n, p) for p in parts):
            parts.append(n)
    return "|".join(parts)


def _filter_matches(filter_value, name):
    for p in [x.strip() for x in (filter_value or "").split("|") if x.strip()]:
        if p == name or fnmatch.fnmatch(name, p):
            return p
    return None


def _pick_slot(section, start, end):
    """在 [assist_3_mb] / [assoc_mb] 段里找放 pc词库.txt 的位置。
    已配置过则沿用；否则用第一个空位（默认 ini 里 assist_3_mb 是 file5，assoc_mb 是 file11）。"""
    files = {k: (v or "").strip() for k, v in (section or {}).items() if k.startswith("file")}
    for k, v in files.items():
        if v == "pc词库.txt":
            return k
    for i in range(start, end + 1):
        k = "file%d" % i
        if not files.get(k):
            return k
    return "file%d" % start


def main():
    print()
    print("========== 小鹤音形双端同步 一键配置（AI 生成） ==========")
    print("前提：本机已装清风输入法（小鹤音形方案）；手机端装小鹤音形安卓版。")
    print("如需使用 WebDAV 同步，请准备 WebDAV 地址、账号和密码（坚果云需在网页「第三方应用管理」添加「应用密码」，不是登录密码；其他 WebDAV 服务填对应信息）。")
    print()

    fs = _load_fs()

    # ---------- 1. PC 端清风目录 ----------
    pc_detected = fs._detect_pc_root()
    print("[1/4] 清风输入法目录")
    if pc_detected and os.path.isdir(os.path.join(pc_detected, "userdata", "data", "flypy")):
        print("  自动检测到：", pc_detected)
        pc_root = _ask_path("  回车使用，或输入/粘贴新的 WindInput 目录路径",
                            pc_detected,
                            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")))
    else:
        print("  未自动找到。请找到清风便携版里的 WindInput 文件夹。")
        pc_root = _ask_path("  请输入 WindInput 目录路径", None,
                            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")))

    # ---------- 2. 手机配置文件 ime.android.ini ----------
    phone_detected = fs._detect_phone_dir()
    print()
    print("[2/4] 手机端配置文件 ime.android.ini")
    ini_path = ""
    phone_dir = ""
    if phone_detected and os.path.isdir(phone_detected):
        cand = os.path.join(phone_detected, "ime.android.ini")
        if os.path.isfile(cand):
            print("  自动检测到：", cand)
            s = _ask("  回车使用，或输入其他 ime.android.ini 路径（也可输入所在目录），输入 - 跳过", cand)
            s = s.strip().strip('"').strip("'")
            if s.lower() not in ("-", "skip", "跳过"):
                p = os.path.abspath(s)
                if os.path.isdir(p):
                    p = os.path.join(p, "ime.android.ini")
                if os.path.isfile(p):
                    ini_path = p
                else:
                    print("  路径不存在：", p)
        else:
            print("  检测到手机词库目录，但里面没有 ime.android.ini（默认配置下这是正常的）。")
    else:
        print("  电脑上没有自动检测到 ime.android.ini。")
    if not ini_path:
        print("  如果电脑上还没有：请先把手机上的 ime.android.ini 发到电脑（数据线 / QQ / 微信 / 网盘均可）。")
        print(r"  路径通常在：手机存储\Android\data\cc.flypy.input\files\ime\小鹤音形\ime.android.ini")
        print("  也可以输入 ime.android.ini 所在的整个目录。")
        while not ini_path:
            s = _ask("  请输入 ime.android.ini 的路径或所在目录（输入 - 跳过）")
            s = s.strip().strip('"').strip("'")
            if not s or s.lower() in ("-", "skip", "跳过"):
                print("  ⚠ 没有 ini 就无法知道你已占用的词库槽位：pc词库会按原版默认空位")
                print("    （assist_3_mb-file5 / assoc_mb-file11）写入，可能覆盖你自定义过的槽位。")
                print("    （全新安装、没改过词库槽位的话，这两个默认空位是安全的）")
                if _ask_yes("  仍要按默认槽位继续吗", False):
                    break
                continue
            p = os.path.abspath(s)
            if os.path.isdir(p):
                p = os.path.join(p, "ime.android.ini")
            if os.path.isfile(p):
                ini_path = p
            else:
                print("  找不到 ime.android.ini：", s)

    # 如果 ini 在本地同步目录里，就记下 phone_dir；否则只记 ini 路径（--remote 模式不需要本地目录）
    if ini_path:
        d = os.path.dirname(os.path.abspath(ini_path))
        if (phone_detected and os.path.normcase(d) == os.path.normcase(os.path.abspath(phone_detected))) or os.path.basename(d) == "小鹤音形":
            phone_dir = d
    sections = {}
    if ini_path and os.path.isfile(ini_path):
        try:
            sections = fs.read_ini_sections(ini_path)
        except OSError:
            sections = {}
    webdav = dict(sections.get("webdav", {}))
    ime = sections.get("ime", {})

    # ---------- 3. WebDAV 设置 ----------
    print()
    print("[3/4] WebDAV 同步配置")
    if not sections:
        print("  没有读到 ime.android.ini（正常：还没配置过同步时可能没有）。下面直接输入 WebDAV 信息，")
        print("  坚果云或其他 WebDAV 服务都可以；填完会写进 flypy_sync.conf。")
    found = {k: webdav.get(k, "") for k in ("server", "basedir", "username", "password")}
    use_existing = False
    if found["server"] and found["username"] and found["password"]:
        print("  检测到现有配置：")
        print("    server   =", found["server"])
        print("    basedir  =", found["basedir"] or "(空，默认用 ccfflypy 位置)")
        print("    username =", found["username"])
        print("    password = ******（已设置，%d 位）" % len(found["password"]))
        use_existing = _ask_yes("  沿用这份配置", True)

    if use_existing:
        server = found["server"]
        basedir = found["basedir"]
        username = found["username"]
        password = found["password"]
    else:
        server = _ask("  WebDAV 服务器地址", "https://dav.jianguoyun.com/dav/")
        basedir = _ask("  WebDAV 根目录名（小鹤音形会同步到它的「小鹤音形」子目录）",
                       found["basedir"] or "ccflypy")
        username = _ask("  WebDAV 账号（坚果云一般是邮箱）", found["username"] or "")
        while not username:
            print("  账号不能为空。")
            username = _ask("  WebDAV 账号", "")
        password = _ask("  WebDAV 密码/应用密码（坚果云用应用密码）", found["password"] or "")
        while not password:
            print("  密码不能为空。")
            password = _ask("  WebDAV 密码/应用密码", "")

    # 自动同步间隔（小时）：手机端 webdav-delay，默认 24；原版默认是关闭自动同步(auto=0)
    while True:
        delay_s = _ask("  自动同步间隔（小时）", "24")
        try:
            delay = int(delay_s)
            if delay <= 0:
                raise ValueError
            break
        except ValueError:
            print("  请输入正整数，例如 24。")

    # 手机端词库文件名：优先用 ime.android.ini 的值，否则用出厂默认
    user_file = ime.get("sysuserpath") or "2.3.用户词库.txt"
    auto_file = ime.get("sysautowordpath") or "sys-autoword.txt"
    print("  手机端用户词库文件：", user_file)
    print("  手机端自动造词文件：", auto_file)

    # pc词库 挂载槽位：按 ini 状况选空位；无 ini 时按原版默认空位 file5 / file11
    assist_slot = _pick_slot(sections.get("assist_3_mb", {}), 5, 9)
    assoc_slot = _pick_slot(sections.get("assoc_mb", {}), 11, 15)

    # ---------- 4. 写配置 + 生成手机端配置 ----------
    print()
    print("[4/4] 写入配置")
    conf_path = os.path.join(HERE, "flypy_sync.conf")
    conf = [
        "# 由 flypy_setup.py 生成；含 WebDAV 密码，请不要分享/提交到 git",
        "FLYPY_PC_ROOT=%s" % pc_root,
    ]
    if phone_dir:
        conf.append("FLYPY_PHONE_DIR=%s" % phone_dir)
    if ini_path:
        conf.append("FLYPY_WEBDAV_INI=%s" % ini_path)
    conf += [
        "FLYPY_WEBDAV_SERVER=%s" % server,
        "FLYPY_WEBDAV_USER=%s" % username,
        "FLYPY_WEBDAV_PASSWORD=%s" % password,
        "FLYPY_WEBDAV_BASEDIR=%s" % basedir,
    ]
    with open(conf_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(conf) + "\n")
    print("  已写入：", conf_path)

    # 读取现有黑白名单（没有 ini 时按原版默认），在其基础上只追加脚本需要的文件；
    # 原有条目原样保留，黑名单不主动修改。
    def _orig_filter(key):
        v = webdav.get(key)
        return DEFAULT_WEBDAV_FILTERS[key] if v is None else v

    up_block_orig = _orig_filter("upblockfilter")
    down_block_orig = _orig_filter("downblockfilter")
    up_white = _merge_filter(_orig_filter("upwhitefilter"),
                             [user_file, auto_file, "ime.android.ini"])
    down_white = _merge_filter(_orig_filter("downwhitefilter"), ["pc词库.txt"])
    print("  上传白名单（保留原设置并追加所需文件）：", up_white)
    print("  下载白名单（保留原设置并追加所需文件）：", down_white)

    blocked = []
    for name in (user_file, auto_file, "ime.android.ini"):
        pat = _filter_matches(up_block_orig, name)
        if pat:
            blocked.append(("upblockfilter", pat, name))
    pat = _filter_matches(down_block_orig, "pc词库.txt")
    if pat:
        blocked.append(("downblockfilter", pat, "pc词库.txt"))
    if blocked:
        print("  ⚠ 现有黑名单会挡住脚本需要的文件（不会自动改你的设置，请手动调整）：")
        for key, pat, name in blocked:
            print("     %s 里的 %s 挡住了 %s" % (key, pat, name))

    # 手机端一键配置：一行 $cmd(set(...)) + 直通码 olpv
    pairs = [
        ("webdav-basedir", basedir),
        ("webdav-server", server),
        ("webdav-username", username),
        ("webdav-password", password),
        ("webdav-upwhitefilter", up_white),
        ("webdav-downwhitefilter", down_white),
        ("webdav-auto", "1"),
        ("webdav-delay", str(delay)),
        ("assist_3_mb-%s" % assist_slot, "pc词库.txt"),
        ("assoc_mb-%s" % assoc_slot, "pc词库.txt"),
    ]
    settings = ";".join("%s=%s" % (k, v) for k, v in pairs)
    cmd_line = "$cmd(set(%s),[同步配置])\tolpv" % settings

    snippet_path = os.path.join(HERE, "手机端一键配置.txt")
    snippet = (
        "-- ===== 小鹤音形双端同步 · 一键配置（AI 生成）=====\n"
        "-- 用法：把下面以 $cmd 开头、以 olpv 结尾的那一行，复制到手机输入法用户词库文件的末尾保存，\n"
        "--       然后在手机输入法里依次打 oiz（重载词库）、olpv（选「同步配置」）。\n"
        "--       之后手机打 otbu 可立刻手动同步一次（或等自动同步）。\n"
        "-- 注意：本文件含 WebDAV 密码，不要发给别人。\n"
        + cmd_line + "\n"
    )
    with open(snippet_path, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(snippet)
    print("  已生成手机端配置：", snippet_path)
    print("    pc词库挂载位置：assist_3_mb-%s / assoc_mb-%s" % (assist_slot, assoc_slot))

    # 可选：创建计划任务
    bat_path = os.path.join(HERE, "同步.bat")
    if os.path.isfile(bat_path):
        print()
        if _ask_yes("创建计划任务（每天 09:30 自动同步，当前用户）", True):
            cmd = ["schtasks", "/Create", "/TN", "FlypyDictSync",
                   "/TR", '"%s" /quiet' % bat_path,
                   "/SC", "DAILY", "/ST", "09:30", "/RL", "LIMITED", "/F"]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="gbk", errors="replace", timeout=30)
                if r.returncode == 0:
                    print("  计划任务 FlypyDictSync 已创建。")
                else:
                    print("  创建计划任务失败：", (r.stdout or r.stderr or "").strip()[:200])
                    print("  可手动创建：在 cmd 里运行一次 同步.bat 测试通过后，用任务计划程序新建每天 09:30 运行")
                    print("  「%s /quiet」的任务。" % bat_path)
            except Exception as e:
                print("  创建计划任务失败：", e)
        else:
            print("  跳过计划任务。随时可双击 同步.bat 手动同步。")

    print()
    print("========== 配置完成 ==========")
    print("PC 端已就绪：以后双击 同步.bat 即可同步（或等每天 09:30 自动同步）。")
    print("手机端一次性操作：")
    print("  1. 把「手机端一键配置.txt」里以 $cmd 开头的那一行，复制到手机输入法用户词库文件末尾")
    print("     （出厂默认是内词库 2.3.用户词库.txt；用输入法自带的用户词库编辑入口也可以）")
    print("  2. 保存后，在手机输入法里打 oiz（重载词库）")
    print("  3. 再打 olpv，选择「同步配置」执行")
    print("  4. 手机端打 otbu 立刻同步一次（或等自动同步），然后电脑上双击 同步.bat 测试")
    if not ini_path:
        print()
        print("  ⚠ 本次没有读取 ime.android.ini，pc词库按原版默认空位挂载（assist_3_mb-file5 / assoc_mb-file11）。")
        print("    如果你在手机上自定义过这些槽位，请把 ime.android.ini 发到电脑后重新运行本向导。")
    print()
    input("按回车退出...")


if __name__ == "__main__":
    main()
