# -*- coding: utf-8 -*-
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import flypy_sync as fs
import flypy_setup as setup


class TestPhoneParsing(unittest.TestCase):
    def test_parse_phone_line_actions_and_skips(self):
        self.assertEqual(fs.parse_phone_line("爱奇艺\taqyi"), ("爱奇艺", "aqyi", fs.ADD))
        self.assertEqual(fs.parse_phone_line("字幕\tzimu#固"), ("字幕", "zimu", fs.PIN))
        self.assertEqual(fs.parse_phone_line("字母\tzimu#删"), ("字母", "zimu", fs.DEL))
        # 多列额外 tab 不应污染编码
        self.assertEqual(fs.parse_phone_line("测试\tceui\t备注列"), ("测试", "ceui", fs.ADD))
        # 注释、命令、动态宏、模板、快符替换全部跳过
        for skipped in (
            "",
            "   ",
            "-- 注释\taaa",
            "$cmd(set(a=1),[配置])\tolpv",
            "$ddcmd(foo,bar)\tabc",
            "$date\torq",
            "[a|b]@test\tabc",
            "。\t;#\\",
            "只有词没有编码",
        ):
            self.assertIsNone(fs.parse_phone_line(skipped), msg="应跳过: %r" % skipped)

    def test_read_phone_priority_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "手动词库.txt")
            fs.write_text_atomic(p, "测试\tceui\n测试\tceui#固\n旧词\tjqci#删\n旧词\tjqci\n", bom=True)
            entries, meta = fs.read_phone(p)
            self.assertTrue(meta["exists"])
            self.assertTrue(meta["bom"])
            self.assertEqual(entries[("测试", "ceui")], fs.PIN)
            self.assertEqual(entries[("旧词", "jqci")], fs.DEL)

            out_p = os.path.join(td, "pc词库.txt")
            n, raw = fs.write_phone(out_p, entries)
            self.assertEqual(n, 2)
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            entries2, _ = fs.read_phone(out_p)
            self.assertEqual(entries2, entries)


class TestPCDictsAndWindDict(unittest.TestCase):
    def test_preserve_weight_position_zero_and_cand_id(self):
        with tempfile.TemporaryDirectory() as td:
            u_path = os.path.join(td, "user.dict.yaml")
            s_path = os.path.join(td, "shadow.dict.yaml")
            fs.write_text_atomic(
                u_path,
                "\n".join(fs.USER_HEADER_DEFAULT) + "\n# comment\naqyi\t爱奇艺\t42\n",
            )
            fs.write_text_atomic(
                s_path,
                "\n".join(fs.SHADOW_HEADER_DEFAULT)
                + "\n# comment\nbcxl\t宝箱\tpin\t0\tcand99\nzimu\t字母\tdelete\t\tcand7\n",
            )

            u_entries, u_hdr, _ = fs.read_pc_user(u_path)
            self.assertEqual(u_entries, {("爱奇艺", "aqyi"): "42"})

            s_entries, s_hdr = fs.read_pc_shadow(s_path)
            self.assertEqual(s_entries[("宝箱", "bcxl")], fs.ShadowEntry(fs.PIN, 0, "cand99"))
            self.assertEqual(s_entries[("字母", "zimu")], fs.ShadowEntry(fs.DEL, None, "cand7"))

            # 写回后完整保留
            fs.write_pc_user(u_path, u_hdr, u_entries)
            fs.write_pc_shadow(s_path, s_hdr, s_entries)
            u_entries2, _, _ = fs.read_pc_user(u_path)
            s_entries2, _ = fs.read_pc_shadow(s_path)
            self.assertEqual(u_entries2, u_entries)
            self.assertEqual(s_entries2, s_entries)

            # build_winddict 4 列 words + del 映射 + 保留 position=0 和 cand_id
            wd = fs.build_winddict(u_entries, s_entries)
            self.assertIn("aqyi\t爱奇艺\t42\t", wd)
            self.assertIn("pin\tbcxl\t宝箱\t0\tcand99", wd)
            self.assertIn("del\tzimu\t字母\t\tcand7", wd)
            self.assertNotIn("delete\t", wd)

    def test_custom_columns_order_and_escape(self):
        with tempfile.TemporaryDirectory() as td:
            u_path = os.path.join(td, "user.dict.yaml")
            fs.write_text_atomic(
                u_path,
                "---\ncolumns: [text, code, weight]\n...\nA\\\\B\tabcd\t9\n",
            )
            u_entries, _, _ = fs.read_pc_user(u_path)
            self.assertEqual(u_entries, {("A\\B", "abcd"): "9"})
            self.assertEqual(fs.unesc(fs.esc("a\\b\tc\nd")), "a\\b\tc\nd")


class TestConfigAndWebDAVUrl(unittest.TestCase):
    def test_strip_matching_quotes(self):
        self.assertEqual(fs._strip_matching_quotes('"hello"'), "hello")
        self.assertEqual(fs._strip_matching_quotes("'hello'"), "hello")
        # 仅一边有引号的密码不能被破坏
        self.assertEqual(fs._strip_matching_quotes('pass"word"'), 'pass"word"')
        self.assertEqual(fs._strip_matching_quotes('abc"'), 'abc"')
        self.assertEqual(fs._strip_matching_quotes("'xyz"), "'xyz")

    def test_build_webdav_base(self):
        # basedir 为空不能出现双斜杠
        self.assertEqual(
            fs.build_webdav_base("https://dav.jianguoyun.com/dav/", "", "小鹤音形"),
            "https://dav.jianguoyun.com/dav/%E5%B0%8F%E9%B9%A4%E9%9F%B3%E5%BD%A2/",
        )
        # 嵌套带中文与空格的 basedir 应逐段编码
        self.assertEqual(
            fs.build_webdav_base("https://example.com/dav", "/my dir/中文/", "小鹤音形"),
            "https://example.com/dav/my%20dir/%E4%B8%AD%E6%96%87/%E5%B0%8F%E9%B9%A4%E9%9F%B3%E5%BD%A2/",
        )

    def test_resolve_config_extra_files_and_pc_data_derivation(self):
        with tempfile.TemporaryDirectory() as td:
            wind = os.path.join(td, "WindInput")
            pc_data = os.path.join(wind, "userdata", "data", "flypy")
            os.makedirs(pc_data)
            with open(os.path.join(wind, "wind_input.exe"), "wb") as f:
                f.write(b"")
            ini = os.path.join(td, "ime.android.ini")
            fs.write_text_atomic(ini, "[ime]\nsysuserpath=手动词库.txt\nsysautowordpath=自动词库.txt\n")

            args = fs.build_arg_parser().parse_args(
                ["status", "--ini", ini, "--extra-file", "2.3.用户词库.txt"]
            )
            cfg = fs.resolve_config(args, conf_path=os.path.join(td, "none.conf"), environ={"FLYPY_PC_DATA": pc_data})
            # 单独设 FLYPY_PC_DATA 时仍能找到 wind_input.exe
            self.assertEqual(os.path.normcase(cfg.wind_exe), os.path.normcase(os.path.join(wind, "wind_input.exe")))
            # sysuserpath 已改成手动词库.txt，传入的旧默认名 2.3.用户词库.txt 不应被误过滤
            self.assertEqual(cfg.phone_files, ["手动词库.txt", "自动词库.txt", "2.3.用户词库.txt"])

    def test_cloud_retry_and_friendly_error(self):
        cloud = fs.Cloud(
            {"server": "https://dav.example.com/dav/", "basedir": "", "username": "u", "password": "p"},
            retries=2,
            backoff=0.0,
        )
        err_401 = urllib.error.HTTPError(cloud.base, 401, "Unauthorized", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err_401):
            with self.assertRaises(fs.WebDAVError) as ctx:
                cloud.get("a.txt")
            self.assertIn("401", str(ctx.exception))

        # 429 触发重试后成功
        err_429 = urllib.error.HTTPError(cloud.base, 429, "Too Many Requests", {}, None)
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.read.return_value = b"ok"
        with mock.patch("urllib.request.urlopen", side_effect=[err_429, fake_resp]) as m_open:
            self.assertEqual(cloud.get("a.txt"), b"ok")
            self.assertEqual(m_open.call_count, 2)


class TestSyncMergeAndBackup(unittest.TestCase):
    def test_pull_preserves_pc_pin_pos_and_detects_conflict(self):
        self.assertEqual(fs.DEFAULT_PIN_POS, 0)
        pc_adds = {("宝箱", "bcxl"): "15", ("原词", "yrci"): "8"}
        pc_shadow = {
            ("宝箱", "bcxl"): fs.ShadowEntry(fs.PIN, 0, "c0"),
            ("删词", "ujci"): fs.ShadowEntry(fs.DEL, None, ""),
        }
        ph = {
            ("宝箱", "bcxl"): fs.PIN,
            ("新置顶", "xvdg"): fs.PIN,
            ("删词", "ujci"): fs.ADD,  # 与 PC DEL 冲突
            ("手机删", "ujsj"): fs.DEL,
        }
        m_adds, m_shadow, conflicts = fs.compute_pull_merge(ph, pc_adds, pc_shadow, default_pin_pos=1)
        self.assertEqual(m_adds[("宝箱", "bcxl")], "15")
        self.assertEqual(m_adds[("新置顶", "xvdg")], "0")
        self.assertNotIn(("删词", "ujci"), m_adds)
        self.assertEqual(m_shadow[("宝箱", "bcxl")], fs.ShadowEntry(fs.PIN, 0, "c0"))
        self.assertEqual(m_shadow[("新置顶", "xvdg")], fs.ShadowEntry(fs.PIN, 1, ""))
        self.assertEqual(m_shadow[("手机删", "ujsj")].action, fs.DEL)
        self.assertEqual(conflicts, [("删词", "ujci")])

    def test_noop_pull_and_push_and_backup_prune(self):
        with tempfile.TemporaryDirectory() as td:
            pc_data = os.path.join(td, "pc")
            phone_dir = os.path.join(td, "phone")
            backup_root = os.path.join(td, "_backup")
            os.makedirs(pc_data)
            os.makedirs(phone_dir)

            fs.write_text_atomic(os.path.join(phone_dir, "手动词库.txt"), "测试\tceui\n", bom=True)
            cfg = fs.SyncConfig(
                pc_data=pc_data,
                pc_user=os.path.join(pc_data, "user.dict.yaml"),
                pc_shadow=os.path.join(pc_data, "shadow.dict.yaml"),
                phone_dir=phone_dir,
                phone_pc=os.path.join(phone_dir, fs.PC_DICT_FILENAME),
                phone_user_name="手动词库.txt",
                phone_auto_name="自动词库.txt",
                phone_files=["手动词库.txt"],
                backup_root=backup_root,
                backup_keep=2,
            )

            # 首次 pull 写入 PC
            out1 = []
            bm1 = fs.BackupManager(backup_root, keep=2, run_stamp="20260101-000001")
            with mock.patch.object(fs, "apply_pc", return_value=True) as m_apply:
                fs.cmd_pull(cfg, None, out1, bm1)
                self.assertEqual(m_apply.call_count, 1)

            # 第二次相同 pull 应触发 no-op，不写盘、不热生效
            out2 = []
            bm2 = fs.BackupManager(backup_root, keep=2, run_stamp="20260101-000002")
            with mock.patch.object(fs, "apply_pc", return_value=True) as m_apply:
                fs.cmd_pull(cfg, None, out2, bm2)
                self.assertEqual(m_apply.call_count, 0)
            self.assertTrue(any("无变更" in ln for ln in out2))

            # 首次 push 写出 pc词库.txt；第二次相同 push 跳过
            out_p1 = []
            _, changed1 = fs.cmd_push(cfg, None, out_p1, bm1)
            self.assertTrue(changed1)
            out_p2 = []
            _, changed2 = fs.cmd_push(cfg, None, out_p2, bm2)
            self.assertFalse(changed2)

            # 备份轮转：建 4 个目录，keep=2 应删掉最旧的 2 个
            for ts in ("20260101-000001", "20260101-000002", "20260101-000003", "20260101-000004"):
                os.makedirs(os.path.join(backup_root, ts), exist_ok=True)
            bm_prune = fs.BackupManager(backup_root, keep=2, run_stamp="20260101-000004")
            removed = bm_prune.prune()
            self.assertEqual(sorted(removed), ["20260101-000001", "20260101-000002"])
            self.assertEqual(sorted(os.listdir(backup_root)), ["20260101-000003", "20260101-000004"])

    def test_status_diff_accuracy_and_quiet_stdout(self):
        with tempfile.TemporaryDirectory() as td:
            pc_data = os.path.join(td, "pc")
            phone_dir = os.path.join(td, "phone")
            os.makedirs(pc_data)
            os.makedirs(phone_dir)
            fs.write_text_atomic(
                os.path.join(pc_data, "user.dict.yaml"),
                "\n".join(fs.USER_HEADER_DEFAULT) + "\naaa\t旧词\t0\n",
            )
            fs.write_text_atomic(
                os.path.join(pc_data, "shadow.dict.yaml"),
                "\n".join(fs.SHADOW_HEADER_DEFAULT) + "\nbbb\t要删\tdelete\t\t\n",
            )
            # 手机端把 旧词 改成 #删
            fs.write_text_atomic(os.path.join(phone_dir, "手动词库.txt"), "旧词\taaa#删\n", bom=True)
            cfg = fs.SyncConfig(
                pc_data=pc_data,
                pc_user=os.path.join(pc_data, "user.dict.yaml"),
                pc_shadow=os.path.join(pc_data, "shadow.dict.yaml"),
                phone_dir=phone_dir,
                phone_pc=os.path.join(phone_dir, fs.PC_DICT_FILENAME),
                phone_files=["手动词库.txt"],
            )
            out, detail = [], []
            fs.cmd_status(cfg, None, out, verbose=False, detail_out=detail)
            joined = "\n".join(out)
            # 旧词由 ADD -> DEL 必须被统计为 pull 变更；PC 的 delete 必须被统计为 push 项
            self.assertIn("需要 pull): 1 项变更", joined)
            self.assertIn("需要 push): 1 条（加 0 / 删 1 / 固 0）", joined)
            # 默认非 verbose 时详情只进 detail，不刷终端 out
            self.assertNotIn("-- 手机 -> PC 待同步 --", joined)
            self.assertTrue(any("旧词" in ln for ln in detail))

    def test_cloud_pull_removes_stale_cache_on_404(self):
        with tempfile.TemporaryDirectory() as td:
            cache = os.path.join(td, "_cloud")
            os.makedirs(cache)
            stale = os.path.join(cache, "自动词库.txt")
            fs.write_text_atomic(stale, "幽灵\tyylg\n", bom=True)

            cfg = fs.SyncConfig(
                phone_files=["手动词库.txt", "自动词库.txt"],
                cloud_cache=cache,
            )
            fake_cloud = mock.MagicMock()
            fake_cloud.get.side_effect = lambda name: (
                "正常\tvhih\n".encode("utf-8") if name == "手动词库.txt" else None
            )
            out = []
            fs.cloud_pull_files(fake_cloud, cfg, out, dry_run=False)
            self.assertTrue(os.path.exists(os.path.join(cache, "手动词库.txt")))
            self.assertFalse(os.path.exists(stale))

    def test_main_remote_dry_run_and_noop_skip_upload(self):
        with tempfile.TemporaryDirectory() as td:
            pc_data = os.path.join(td, "WindInput", "userdata", "data", "flypy")
            os.makedirs(pc_data)
            cache = os.path.join(td, "_cloud")
            backup_root = os.path.join(td, "_backup")
            log_dir = os.path.join(td, "_logs")

            fs.write_text_atomic(
                os.path.join(pc_data, "user.dict.yaml"),
                "\n".join(fs.USER_HEADER_DEFAULT) + "\naqyi\t爱奇艺\t0\n",
            )
            remote_files = {
                "手动词库.txt": b"\xef\xbb\xbf" + "测试\tceui\n".encode("utf-8"),
                "pc词库.txt": b"\xef\xbb\xbf" + "爱奇艺\taqyi\n".encode("utf-8"),
            }

            class FakeCloud:
                def __init__(self, cfg, subdir="小鹤音形", retries=3, backoff=1.0):
                    self.base = "https://dav.example.com/dav/ccflypy/"
                    self.puts = []

                def get(self, name):
                    return remote_files.get(name)

                def put(self, name, payload):
                    self.puts.append((name, payload))
                    remote_files[name] = payload
                    return 204

            created_clouds = []

            def make_cloud(*a, **kw):
                c = FakeCloud(*a, **kw)
                created_clouds.append(c)
                return c

            fake_env = {
                "FLYPY_PC_DATA": pc_data,
                "FLYPY_PHONE_FILES": "手动词库.txt",
                "FLYPY_WEBDAV_SERVER": "https://dav.example.com/dav/",
                "FLYPY_WEBDAV_USER": "u",
                "FLYPY_WEBDAV_PASSWORD": "p",
            }
            with mock.patch.object(fs, "Cloud", side_effect=make_cloud), \
                 mock.patch.object(fs, "CLOUD_CACHE", cache), \
                 mock.patch.object(fs, "BACKUP_ROOT", backup_root), \
                 mock.patch.object(fs, "CONFIG_FILE", os.path.join(td, "none.conf")), \
                 mock.patch.object(fs, "apply_pc", return_value=True), \
                 mock.patch.dict(os.environ, fake_env, clear=False):
                # 1) --remote --dry-run 只读拉取云端做真实比对，但不创建 _cloud 也不写 PC/云端
                rc = fs.main(["sync", "--remote", "--dry-run"])
                self.assertEqual(rc, 0)
                self.assertFalse(os.path.exists(cache))
                self.assertEqual(created_clouds[-1].puts, [])
                u_after_dry, _, _ = fs.read_pc_user(os.path.join(pc_data, "user.dict.yaml"))
                self.assertNotIn(("测试", "ceui"), u_after_dry)

                # 2) 真正 sync --remote：会 pull 新词到 PC，但 pc词库.txt 与云端一致所以跳过上传！
                rc2 = fs.main(["sync", "--remote", "--log-dir", log_dir])
                self.assertEqual(rc2, 0)
                u_after_sync, _, _ = fs.read_pc_user(os.path.join(pc_data, "user.dict.yaml"))
                self.assertIn(("测试", "ceui"), u_after_sync)
                self.assertEqual(created_clouds[-1].puts, [])
                self.assertTrue(os.path.exists(os.path.join(log_dir, "last-report.txt")))

                # 3) PC 新增一条词后再次 sync --remote：触发 push 上传，并备份云端旧 pc词库.txt
                fs.write_text_atomic(
                    os.path.join(pc_data, "user.dict.yaml"),
                    "\n".join(fs.USER_HEADER_DEFAULT) + "\naqyi\t爱奇艺\t0\nceui\t测试\t0\nxici\t新词\t0\n",
                )
                rc3 = fs.main(["sync", "--remote"])
                self.assertEqual(rc3, 0)
                self.assertEqual(len(created_clouds[-1].puts), 1)
                self.assertEqual(created_clouds[-1].puts[0][0], "pc词库.txt")
                self.assertIn("新词\txici".encode("utf-8"), created_clouds[-1].puts[0][1])
                # 确认备份目录里有旧版云端 pc词库.txt
                backup_dirs = sorted(os.listdir(backup_root))
                self.assertTrue(
                    any(os.path.exists(os.path.join(backup_root, d, "pc词库.txt")) for d in backup_dirs)
                )


class TestSetupHelpers(unittest.TestCase):
    def test_filter_matching_substring_and_glob(self):
        # 安卓原版默认子串规则（无 *）
        self.assertTrue(setup._pattern_matches("词库.txt", "2.3.用户词库.txt"))
        self.assertTrue(setup._pattern_matches(".", "pc词库.txt"))
        self.assertTrue(setup._pattern_matches("-win.txt", "abc-win.txt"))
        self.assertTrue(setup._pattern_matches(".bak", "手动词库.txt.bak"))
        # glob 规则（含 *）
        self.assertTrue(setup._pattern_matches("*词库.txt", "手动词库.txt"))
        self.assertTrue(setup._pattern_matches("*.*", "pc词库.txt"))

        # _merge_filter 不应重复追加已被 词库.txt 或 . 覆盖的文件
        self.assertEqual(
            setup._merge_filter("词库.txt", ["2.3.用户词库.txt", "sys-autoword.txt", "ime.android.ini"]),
            "词库.txt|sys-autoword.txt|ime.android.ini",
        )
        self.assertEqual(setup._merge_filter(".", ["pc词库.txt"]), ".")
        # 黑名单冲突检测能准确命中子串规则
        self.assertEqual(setup._filter_matches("binary-mbs|.ini", "ime.android.ini"), ".ini")

    def test_pick_slot_no_silent_overwrite(self):
        full = {"file5": "a.txt", "file6": "b.txt", "file7": "c.txt", "file8": "d.txt", "file9": "e.txt"}
        slot, overflow = setup._pick_slot(full, 5, 9)
        self.assertEqual(slot, "file10")
        self.assertTrue(overflow)

        existing = {"file5": "a.txt", "file7": "pc词库.txt"}
        slot2, overflow2 = setup._pick_slot(existing, 5, 9)
        self.assertEqual(slot2, "file7")
        self.assertFalse(overflow2)

    def test_cmd_unsafe_fields(self):
        bad = setup._find_cmd_unsafe_fields([("webdav-password", "abc;123"), ("webdav-user", "ok@example.com")])
        self.assertEqual(bad, ["webdav-password"])


if __name__ == "__main__":
    unittest.main()
