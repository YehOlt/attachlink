# setup_actions.py 无头单测：不启动 PowerShell，用假 Runner 模拟各步退出码，核对编排与结果文案
import contextlib
import importlib.util
import io
import os
import queue as _queue
import tempfile
import zipfile
from unittest import mock

# AttachLink 安装器动作层（setup_actions.py）无头单测：不启动 PowerShell，用假 Runner 模拟各步退出码，核对编排与结果文案。
# 用法：python packaging\test_setup_actions.py   期望末行 RESULT: PASS
# 本文件不进安装包：PyInstaller 只打包被 setup_gui.py 导入的模块。
# 日志隔离（2026-12-08 oracle S3）：所有用例的安装器日志都写进模块级临时目录，真实 %TEMP% 日志原封不动（见下方 _ISOLATED_LOG_DIR 与文件末尾守卫）。

spec = importlib.util.spec_from_file_location("setup_actions", os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup_actions.py"))
sa = importlib.util.module_from_spec(spec); spec.loader.exec_module(sa)

# 模块级日志隔离（2026-12-08 oracle S3）：从加载 sa 起就把「安装器日志」指到本进程私有的临时目录，
# 任何用例都不会往真实 %TEMP%\AttachLinkSetup.log 追加内容。少数用例需要「日志跟随自己设置的 TEMP」
# （见下文 m.10 一带把 os.environ["TEMP"] 指向沙箱的用例），在该用例作用域内用
# mock.patch.object(sa, "log_file_path", _REAL_LOG_FILE_PATH) 还原原函数。
_ISOLATED_LOG_DIR = tempfile.mkdtemp(prefix="AttachLinkSetup-test-logs-")
_REAL_LOG_FILE_PATH = sa.log_file_path
sa.log_file_path = lambda: os.path.join(_ISOLATED_LOG_DIR, "AttachLinkSetup.log")

def _log_state():
    """真实安装器日志的现状（存在与否、大小、mtime）——文件末尾守卫用"""
    try:
        st = os.stat(_REAL_LOG_FILE_PATH())
        return (True, st.st_size, st.st_mtime)
    except OSError:
        return (False, 0, 0.0)

_LOG_GUARD_BEFORE = _log_state()

# 全局打桩「卸载收尾清理」：本文件任何一个用例都不真去删 %TEMP% 里的看门狗日志、不清真实的更新临时目录。
# 2026-11-27 实测：下面「卸载成功 → OK」那个用例会走到 _uninstall_cleanup_tmp，把开发机上常驻看门狗的日志删掉
# （文件后半段只有一处局部打桩，没有覆盖到这里）。
_cleanup_calls = []
sa._uninstall_cleanup_tmp = lambda: _cleanup_calls.append(1)

# 全局打桩「安装器副本」两步（2.0 第八轮）：既有用例不碰真实的 %LOCALAPPDATA%\Programs\AttachLink。
# 文件末尾的专用用例把这两个名字换回真函数（显式传 target_path 打到临时目录），或换成自己的记录器。
_real_install_copy, _real_uninstall_copy = sa.install_installer_copy, sa.uninstall_installer_copy
sa.install_installer_copy = lambda outq, *a, **k: {"ok": True, "status": "not-frozen", "path": "", "message": ""}
sa.uninstall_installer_copy = lambda outq, *a, **k: {"ok": True, "status": "absent", "path": "", "message": "本机没有安装器副本"}

# 全局打桩「安装前检查 + 旧版清理」三个入口（2.0 第九轮）：既有 install_all 用例不去读本机真实的注册表 / 计划任务 / 文件。
# 文件末尾的专用用例把这三个名字换回真函数（用假 _Probe 与临时目录）。
_real_pre_check, _real_pre_clean, _real_post_verify = sa.preinstall_check, sa.preinstall_cleanup, sa.postinstall_verify
sa.preinstall_check = lambda outq, *a, **k: None
sa.preinstall_cleanup = lambda outq, pre, *a, **k: []
sa.postinstall_verify = lambda outq, pre, *a, **k: {"lines": [], "core": 0, "soft": 0}

class Q:
    def __init__(self): self.lines = []
    def put(self, x): self.lines.append(x)

ok = True
def check(cond, label):
    global ok
    print(("pass: " if cond else "FAIL: ") + label)
    if not cond: ok = False

def with_codes(codes):
    """让 Runner.run / run_elevated 依次返回 codes（Standard 用户级在前，Elevated 机器级在后）"""
    seq = {"run": iter([c for k, c in codes if k == "S"]), "run_elevated": iter([c for k, c in codes if k == "E"])}
    class FakeRunner:
        def __init__(self, outq): pass
        def run(self, args, cwd): return next(seq["run"])
        def run_elevated(self, target): return next(seq["run_elevated"])
    return FakeRunner

def run(action, codes, label=""):
    q = Q(); real = sa.Runner; sa.Runner = with_codes(codes)
    try: return sa.safe(action, q), q
    finally: sa.Runner = real

r, q = run(sa.install_all, [("S", 0), ("E", 0)])
check(r.kind == sa.OK and r.code == 0, "一键安装 两步成功 → OK / 0")
check("［1/2］" in "".join(map(str, q.lines)) and "［2/2］" in "".join(map(str, q.lines)), "一键安装 日志带 [1/2] [2/2] 步骤标题")
check("重新打开 Excel（及鼎信诺）" in r.dialog_text("X"), "一键安装成功文案")

r, q = run(sa.install_all, [("S", 2)])
check(r.kind == sa.FAIL and r.code == 2 and r.hint == "请先关闭所有 Excel（含鼎信诺）与 WPS（表格、文字、演示都算）后重试", "第一步 Excel 在运行 → FAIL / 2，带原因提示")
check(not any("［2/2］" in str(x) for x in q.lines), "第一步失败不继续第二步")

# 2026-12-08：一键安装中途状态说明——用户级刚换成新版本、机器级（鼎信诺环境）还是旧版 / 不完整时，上面
# build\install.ps1 打印的「⚠ …请再点一次「一键安装」…」提示块是中途状态，紧接着补一行说明「下一步［2/2］会自动
# 同步」；全新安装 / 同版本覆盖不提示，判定自身出错也不提示。判定走真逻辑（临时目录冒充机器级 + 包内 payload）。
_STALE_NOTE = ("[安装检查] 说明：上面带「⚠」的那段是一键安装中途的状态——用户级刚换成新版本，鼎信诺环境（机器级）"
               "还是原来的；下一步「" + sa._STEP2_LABEL + "」会自动同步，不需要另外再点「一键安装」。")

def _wb(data, path):
    with open(path, "wb") as f:
        f.write(data)

def _stale_dirs(m_xlam=None, m_watchdog=None, m_launcher=None,
                p_xlam=b"PKG-XLAM", p_watchdog=b"PKG-WD", p_launcher=b"PKG-LN"):
    """造一套临时「机器级部署目录 + 包内 payload 目录」，返回 (mdir, pdir)；参数为 None 表示不写该文件"""
    mdir = tempfile.mkdtemp(prefix="AttachLink-stale-machine-")
    pdir = tempfile.mkdtemp(prefix="AttachLink-stale-payload-")
    os.makedirs(os.path.join(pdir, "dist"))
    os.makedirs(os.path.join(pdir, "scripts"))
    _wb(p_xlam, os.path.join(pdir, "dist", "AttachLink.xlam"))
    _wb(p_watchdog, os.path.join(pdir, "scripts", "watchdog.ps1"))
    _wb(p_launcher, os.path.join(pdir, "dist", "AttachLink.WatchdogLauncher.exe"))
    if m_xlam is not None: _wb(m_xlam, os.path.join(mdir, "AttachLink.xlam"))
    if m_watchdog is not None: _wb(m_watchdog, os.path.join(mdir, "watchdog.ps1"))
    if m_launcher is not None: _wb(m_launcher, os.path.join(mdir, "AttachLink.WatchdogLauncher.exe"))
    return mdir, pdir

def _run_install_with_dirs(mdir, pdir):
    """打桩 health_check / testkit_start（既有全局桩已覆盖 preinstall_* 与 postinstall_verify），跑 install_all"""
    with mock.patch.object(sa, "_machine_dir", lambda: mdir), \
         mock.patch.object(sa, "payload_dir", lambda: pdir), \
         mock.patch.object(sa, "health_check", lambda outq, **k: sa.ActionResult(sa.OK, 0, "健康检查：0 项异常", "")), \
         mock.patch.object(sa, "testkit_start", lambda outq: ""):
        return run(sa.install_all, [("S", 0), ("E", 0)])

mdir, pdir = _stale_dirs(m_xlam=b"OLD-XLAM")   # 机器级 xlam 与包内不同
r, q = _run_install_with_dirs(mdir, pdir)
_txt = [str(x) for x in q.lines]
_i12 = next(i for i, t in enumerate(_txt) if "［1/2］" in t)
_i22 = next(i for i, t in enumerate(_txt) if "［2/2］" in t and "中途的状态" not in t)
check(r.kind == sa.OK and r.code == 0, "中途状态说明 判定命中 → 安装照常完成 OK / 0")
check(any(t.strip() == _STALE_NOTE for t in _txt), "中途状态说明 机器级 xlam 与包内不同 → 输出说明行（全文一致）")
_inote = next(i for i, t in enumerate(_txt) if t.strip() == _STALE_NOTE)
check(_i12 < _inote < _i22, "中途状态说明 位置在「［1/2］…」之后、「［2/2］…」之前")

mdir, pdir = _stale_dirs()                     # 机器级什么都没有（全新安装）
r, q = _run_install_with_dirs(mdir, pdir)
check(r.kind == sa.OK and not any("一键安装中途的状态" in str(x) for x in q.lines),
      "中途状态说明 全新安装（机器级没有 xlam）→ 不输出")

mdir, pdir = _stale_dirs(m_xlam=b"PKG-XLAM", m_watchdog=b"PKG-WD", m_launcher=b"PKG-LN")   # 同版本覆盖
r, q = _run_install_with_dirs(mdir, pdir)
check(r.kind == sa.OK and not any("一键安装中途的状态" in str(x) for x in q.lines),
      "中途状态说明 机器级与包内完全一致（同版本覆盖）→ 不输出")

mdir, pdir = _stale_dirs(m_xlam=b"PKG-XLAM")   # xlam 一致但缺看门狗
r, q = _run_install_with_dirs(mdir, pdir)
check(r.kind == sa.OK and any(t.strip() == _STALE_NOTE for t in [str(x) for x in q.lines]),
      "中途状态说明 机器级有 xlam 但缺 watchdog.ps1 → 输出说明行")

mdir, pdir = _stale_dirs(m_xlam=b"OLD-XLAM")   # 判定自身抛异常 → 不提示、安装照常
with mock.patch.object(sa, "_machine_dir", lambda: (_ for _ in ()).throw(RuntimeError("判定炸了"))), \
     mock.patch.object(sa, "payload_dir", lambda: pdir), \
     mock.patch.object(sa, "health_check", lambda outq, **k: sa.ActionResult(sa.OK, 0, "健康检查：0 项异常", "")), \
     mock.patch.object(sa, "testkit_start", lambda outq: ""):
    r, q = run(sa.install_all, [("S", 0), ("E", 0)])
check(r.kind == sa.OK and r.code == 0 and not any("一键安装中途的状态" in str(x) for x in q.lines),
      "中途状态说明 判定自身抛异常 → 照常完成、不输出、不报错")

r, q = run(sa.install_all, [("S", 0), ("E", 1223)])
check(r.kind == sa.PARTIAL and r.code == 1223, "第二步 UAC 取消 → PARTIAL / 1223")
check("不使用鼎信诺的同事" in r.dialog_text("日志位置"), "UAC 取消文案区分两类同事")

r, q = run(sa.install_all, [("S", 0), ("E", 5)])
check(r.kind == sa.PARTIAL and r.code == 5, "第二步其他失败 → PARTIAL / 5")

r, q = run(sa.standard_install, [("S", 0)])
check("一键安装" in r.dialog_text("X") and "更多选项" not in r.dialog_text("X"), "仅安装加载项成功文案：指向「一键安装」，且不再提单独部署")

r, q = run(sa.deploy_elevated, [("E", 1223)])
check(r.kind == sa.FAIL and r.code == 1223 and "授权被取消" in r.title, "单独部署 UAC 取消 → FAIL / 1223")

r, q = run(sa.uninstall, [("S", 8)])
check(r.kind == sa.FAIL and r.code == 8, "卸载 exit 8 → FAIL / 8")
r, q = run(sa.uninstall, [("S", 9)])
check(r.kind == sa.FAIL and r.code == 9 and "加载项列表" in r.title, "卸载 exit 9 → FAIL / 9")
r, q = run(sa.uninstall, [("S", 0)])
check(r.kind == sa.OK, "卸载成功 → OK")

def boom(outq): raise RuntimeError("模拟异常")
r = sa.safe(boom, Q())
check(r.kind == sa.FAIL and r.code == 1 and "模拟异常" in r.body, "safe() 把异常转成 FAIL / 1")

check(set(sa.CLI_ACTIONS) == {"/install-all", "/install", "/deploy-elevated", "/uninstall", "/uninstall-elevated", "/healthcheck"}, "静默参数表完整（含 /healthcheck）")

# 版本读取（回归：VERSION_FILE 曾被重复拼接成 payload\payload\VERSION.txt，发布包显示「未知版本」）
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "payload"))
    with open(os.path.join(d, "payload", "VERSION.txt"), "w", encoding="utf-8") as fh:
        fh.write("9.9.9\n")
    real_payload_dir = sa.payload_dir
    sa.payload_dir = lambda: os.path.join(d, "payload")
    try:
        check(sa.read_version() == "9.9.9", "read_version：在 payload_dir() 下直接读 VERSION.txt")
        with contextlib.redirect_stdout(io.StringIO()):
            check(sa.selfcheck() == 3, "selfcheck：载荷齐全但缺 VERSION.txt 之外的文件时返回 3（临时目录无载荷）")
            for n in ["dist\\AttachLink.xlam", "scripts\\setup.ps1", "scripts\\watchdog.ps1", "dist\\AttachLink.WatchdogLauncher.exe",
                      "dist\\AttachLink.Watchdog.exe", "build\\install.ps1", "build\\install-elevated.ps1", "run-elevated.ps1", "elevated-capture.ps1"]:
                os.makedirs(os.path.dirname(os.path.join(d, "payload", n)), exist_ok=True)
                open(os.path.join(d, "payload", n), "w").close()
            with contextlib.redirect_stdout(io.StringIO()):
                check(sa.selfcheck() == 3, "selfcheck：缺第 11 个文件 scripts\\healthcheck.ps1 → 3")
            open(os.path.join(d, "payload", "scripts", "healthcheck.ps1"), "w").close()
            with contextlib.redirect_stdout(io.StringIO()):
                check(sa.selfcheck() == 0, "selfcheck：11 个载荷齐全且版本可读 → 0")
            os.remove(os.path.join(d, "payload", "dist", "AttachLink.WatchdogLauncher.exe"))
            buf_miss = io.StringIO()
            with contextlib.redirect_stdout(buf_miss):
                check(sa.selfcheck() == 3, "selfcheck：缺 dist\\AttachLink.WatchdogLauncher.exe → 3")
            check("缺失" in buf_miss.getvalue() and "dist\\AttachLink.WatchdogLauncher.exe" in buf_miss.getvalue(),
                  "selfcheck：缺启动器 exe 时缺失清单报出该文件名")
            open(os.path.join(d, "payload", "dist", "AttachLink.WatchdogLauncher.exe"), "w").close()
            os.remove(os.path.join(d, "payload", "dist", "AttachLink.Watchdog.exe"))
            buf_miss_wd = io.StringIO()
            with contextlib.redirect_stdout(buf_miss_wd):
                check(sa.selfcheck() == 3, "selfcheck：缺 dist\\AttachLink.Watchdog.exe → 3")
            check("缺失" in buf_miss_wd.getvalue() and "dist\\AttachLink.Watchdog.exe" in buf_miss_wd.getvalue(),
                  "selfcheck：缺 .NET 看门狗 exe 时缺失清单报出该文件名")
            open(os.path.join(d, "payload", "dist", "AttachLink.Watchdog.exe"), "w").close()
            open(os.path.join(d, "payload", "VERSION.txt"), "w").close()   # 版本文件变空
            with contextlib.redirect_stdout(io.StringIO()):
                check(sa.selfcheck() == 3, "selfcheck：VERSION.txt 为空 → 3（不再静默显示未知版本）")
    finally:
        sa.payload_dir = real_payload_dir

# run_cli 的纯逻辑分支（不触发安装）：未知参数 → 1
with contextlib.redirect_stdout(io.StringIO()):
    check(sa.run_cli("/no-such-mode") == 1, "未知静默参数 → 1")

# =====================================================================
# 健康检查（v1.5.0）：协议行解析、kind 映射、install_all 自动合并、CLI 透传（全部打桩，不跑真脚本）
# =====================================================================

HC_FAIL_LINES = [
    "HC\tuser.file\tok\t用户级加载项文件在位（C:\\Users\\u\\AppData\\Roaming\\Microsoft\\AddIns\\AttachLink.xlam）",
    "HC\tmachine.deploy\tok\t机器级看门狗已部署（计划任务 + Program Files 目录均在位）",
    "HC\tmachine.heartbeat\tfail\t看门狗可能未运行：日志 300 秒未刷新",
    "HCHINT\tmachine.heartbeat\t确认没有安全软件禁用任务 → 管理员 PowerShell 执行 Start-ScheduledTask",
    "HC\tmachine.conf\tinfo\t父进程白名单生效中：sjp7.exe（仅附着这些进程拉起的 Excel）",
    "HC\tSUMMARY\tok=2 warn=0 fail=1 skip=0 info=1",
]
HC_OK_LINES = [
    "HC\tuser.file\tok\t用户级加载项文件在位",
    "HC\tmachine.deploy\tskip\t未部署机器级看门狗——不使用鼎信诺（管理员运行）时属正常",
    "HC\tmachine.heartbeat\tskip\t未部署机器级看门狗——不使用鼎信诺（管理员运行）时属正常",
    "HC\tmachine.task\tskip\t未部署机器级看门狗——不使用鼎信诺（管理员运行）时属正常",
    "HC\tSUMMARY\tok=1 warn=0 fail=0 skip=3 info=0",
]
HC_WARN_LINES = [
    "HC\tuser.version\twarn\t用户级副本与安装包版本不一致（前 16 位 abc 与 def），请重新安装",
    "HCHINT\tuser.version\t点「一键安装」覆盖安装即可同步版本",
    "HC\tSUMMARY\tok=0 warn=1 fail=0 skip=0 info=0",
]


def with_install_and_hc(step_codes, hc_lines=None, hc_code=0):
    """打桩 Runner：healthcheck.ps1 的调用推送 hc_lines 并返回 hc_code；其余 run / run_elevated 依次返回 step_codes。
    返回 (FakeRunner 类, hc_args 字典)——hc_args["args"] 记录了健康检查收到的命令行参数。"""
    steps = iter(step_codes)
    hc_args = {}

    class FakeRunner:
        def __init__(self, outq): self.outq = outq
        def run(self, args, cwd):
            if any("healthcheck.ps1" in str(a) for a in args):
                hc_args["args"] = [str(a) for a in args]
                for ln in (hc_lines if hc_lines is not None else []):
                    self.outq.put(ln)
                return hc_code
            return next(steps)
        def run_elevated(self, target): return next(steps)
    return FakeRunner, hc_args


def run_patched(action, fake_runner):
    q = Q(); real = sa.Runner; sa.Runner = fake_runner
    try: return sa.safe(action, q), q
    finally: sa.Runner = real

# --- 协议行解析：条目提取 + 状态计数 + HCHINT 回填 + 非协议行忽略 + BOM 容忍 ---
items, summary = sa._parse_hc_lines(HC_FAIL_LINES)
check(len(items) == 4 and summary == {"ok": 2, "warn": 0, "fail": 1, "skip": 0, "info": 1}, "协议行解析：条目数与状态计数")
check(items[2]["id"] == "machine.heartbeat" and items[2]["hint"].startswith("确认没有安全软件"), "协议行解析：HCHINT 回填到同 id 条目")
items2, summary2 = sa._parse_hc_lines(["\ufeffHC\tuser.file\tok\t首行带 BOM", "垃圾行", "", "$ healthcheck ..."])
check(len(items2) == 1 and items2[0]["status"] == "ok" and summary2 is None, "协议行解析：BOM 行可解析、非协议行忽略、无 SUMMARY → None")

# --- health_check 三种 kind 映射 ---
fake, _ = with_install_and_hc([], HC_FAIL_LINES, 10)
r, q = run_patched(sa.health_check, fake)
check(r.kind == sa.FAIL and r.code == 10 and r.title == "健康检查：1 项异常", "health_check：有 fail → FAIL / 10 /「健康检查：1 项异常」")
check(r.hint == "确认没有安全软件禁用任务 → 管理员 PowerShell 执行 Start-ScheduledTask", "health_check：hint=第一个 fail 项的处置提示")
check(r.body.splitlines()[0].startswith("通过 2 项，需留意 0 项，异常 1 项，跳过 0 项"), "health_check：body 首行是汇总")
check(any(l.startswith("· machine.heartbeat") and "Start-ScheduledTask" in l for l in r.body.splitlines()), "health_check：body 每个 fail 一行（消息+处置提示）")
joined = "".join(map(str, q.lines))
check("【通过】user.file" in joined and "【异常】machine.heartbeat" in joined and "【信息】machine.conf" in joined, "health_check：人读行带【通过】【异常】【信息】前缀（info 也推）")
check("【异常】  ↳ 确认没有安全软件" in joined, "health_check：处置提示以「↳」跟随同前缀推送")
check("[健康检查] 健康检查：1 项异常；退出码 10" in joined, "health_check：末尾记一条结论+退出码")

fake, _ = with_install_and_hc([], HC_WARN_LINES, 0)
r, _ = run_patched(sa.health_check, fake)
check(r.kind == sa.PARTIAL and r.code == 0 and r.title == "健康检查：1 项需留意", "health_check：只有 warn → PARTIAL / 0 /「健康检查：1 项需留意」")

fake, _ = with_install_and_hc([], HC_OK_LINES, 0)
r, _ = run_patched(sa.health_check, fake)
check(r.kind == sa.OK and r.code == 0 and r.title == "健康检查：全部正常", "health_check：机器级整组 skip 不计入 warn/fail → OK / 全部正常")
check(r.hint is None and "需留意 0 项，异常 0 项" in r.body.splitlines()[0], "health_check：全过时 hint=None、汇总计数正确")

fake, _ = with_install_and_hc([], ["HC\tscript\tfail\t健康检查脚本自身出错：boom", "HC\tSUMMARY\tok=0 warn=0 fail=1 skip=0 info=0"], 1)
r, _ = run_patched(sa.health_check, fake)
check(r.kind == sa.FAIL and r.code == 1 and "boom" in r.body, "health_check：脚本自身出错 → FAIL / 1（非致命，只记一行）")

fake, hc_args = with_install_and_hc([], HC_OK_LINES, 0)
r, _ = run_patched(lambda outq: sa.health_check(outq, heartbeat_wait_s=7), fake)
check("-HeartbeatWaitSeconds" in hc_args["args"] and hc_args["args"][hc_args["args"].index("-HeartbeatWaitSeconds") + 1] == "7"
      and "-PayloadDir" in hc_args["args"], "health_check：命令行带 -PayloadDir 与 -HeartbeatWaitSeconds（透传参数）")

fake, _ = with_install_and_hc([], ["$ healthcheck.ps1 ...", "输出完全不像协议"], 1)
r, _ = run_patched(sa.health_check, fake)
check(r.kind == sa.FAIL and r.code == 1 and r.title == "健康检查：未获得结果", "health_check：输出不可解析 → FAIL / 1 / 未获得结果")

# --- install_all：第二步之后自动健康检查并合并 ---
fake, hc_args = with_install_and_hc([0, 0], HC_FAIL_LINES, 10)
r, q = run_patched(sa.install_all, fake)
check(r.kind == sa.PARTIAL and r.code == 0, "install_all：两步成功+健康 fail → OK 降级 PARTIAL，退出码不变（0）")
check(r.title == "安装完成，但健康检查发现 1 项异常", "install_all：降级标题「安装完成，但健康检查发现 N 项异常」")
check("■ 健康检查：发现 1 项异常（详情见日志，可点「健康检查」重新查看）" in r.body, "install_all：body 末尾追加 ■ 健康检查行")
check(hc_args["args"][hc_args["args"].index("-HeartbeatWaitSeconds") + 1] == "15", "install_all：自动健康检查等待 15 秒心跳")
check("【异常】machine.heartbeat" in "".join(map(str, q.lines)), "install_all：健康检查人读行进界面日志")

fake, _ = with_install_and_hc([0, 1223], HC_FAIL_LINES, 10)
r, _ = run_patched(sa.install_all, fake)
check(r.kind == sa.PARTIAL and r.code == 1223 and r.title == "加载项已安装，鼎信诺环境未部署", "install_all：UAC 取消+健康 fail → 仍 PARTIAL / 1223，标题保持")
check("■ 健康检查：发现 1 项异常" in r.body, "install_all：PARTIAL 的 body 也追加健康检查行")

fake, hc_args = with_install_and_hc([2], HC_FAIL_LINES, 10)
r, _ = run_patched(sa.install_all, fake)
check(r.kind == sa.FAIL and r.code == 2 and "args" not in hc_args, "install_all：第一步失败 → 直接返回，不跑健康检查")

fake, _ = with_install_and_hc([0, 0], HC_OK_LINES, 0)
r, _ = run_patched(sa.install_all, fake)
check(r.kind == sa.OK and r.code == 0 and r.title == "一键安装完成" and "■ 健康检查" not in r.body, "install_all：健康全过（含机器级 skip）→ 保持 OK，body 不追加")

fake, _ = with_install_and_hc([0, 0], HC_WARN_LINES, 0)
r, _ = run_patched(sa.install_all, fake)
# NB-5：README 承诺「有需留意 / 异常项时结果会列出」→ 只有 warn 时不降级、退出码不变，但结论必须并进正文
check(r.kind == sa.OK and r.code == 0 and r.title == "一键安装完成", "install_all：健康只有 warn → 保持 OK / 0（不降级）")
check("■ 健康检查：1 项需留意" in r.body and "· user.version" in r.body and "点「一键安装」覆盖安装即可同步版本" in r.body,
      "install_all：健康只有 warn → 正文追加「■ 健康检查：N 项需留意：· id 消息（处置：提示）」")

def hc_boom(outq, heartbeat_wait_s=0): raise RuntimeError("hc boom")
real_hc = sa.health_check; sa.health_check = hc_boom
fake, _ = with_install_and_hc([0, 0], None, 0)
try:
    r, q = run_patched(sa.install_all, fake)
finally:
    sa.health_check = real_hc
check(r.kind == sa.OK and r.code == 0 and r.title == "一键安装完成", "install_all：健康检查自身出错 → 只记一行，安装结果与退出码不受影响")
check(any("健康检查" in str(x) and "出错" in str(x) for x in q.lines), "install_all：健康检查出错留了日志行")

# --- run_cli /healthcheck：退出码透传 + 日志快照（打桩，不写真实日志文件） ---
saved = {}
real_runner, real_append, real_save = sa.Runner, sa.append_log_file, sa.save_log_beside_exe
sa.append_log_file = lambda text: None
sa.save_log_beside_exe = lambda text, note="", **kw: saved.setdefault("called", True)   # **kw：run_cli 现在会传 target_dir=（交接模式）
fake, _ = with_install_and_hc([], HC_FAIL_LINES, 10)
sa.Runner = fake
try:
    with contextlib.redirect_stdout(io.StringIO()):
        rc = sa.run_cli("/healthcheck")
finally:
    sa.Runner, sa.append_log_file, sa.save_log_beside_exe = real_runner, real_append, real_save
check(rc == 10, "run_cli /healthcheck：退出码透传（脚本 10 → CLI 10）")
check(saved.get("called"), "run_cli /healthcheck：日志快照另存到 exe 旁被调用")



# ---------------- v1.4.5：检查更新 / 一键更新 ----------------
import sys as _sys
from unittest import mock

_su = sa.setup_update  # setup_actions 实际引用的更新模块对象（打桩要打在它身上）

def patch_update(fetch=None, run_update=None, replace=None):
    """给 setup_update 打桩（fetch_manifest / run_update / replace_old_exe），返回还原用的列表"""
    patches = []
    if fetch is not None:
        patches.append(mock.patch.object(_su, "fetch_manifest", fetch))
    if run_update is not None:
        patches.append(mock.patch.object(_su, "run_update", run_update))
    if replace is not None:
        patches.append(mock.patch.object(_su, "replace_old_exe", replace))
    return [p for p in [pm.__enter__() for pm in patches]], patches

def unpatch(entered, managers):
    for pm in managers:
        pm.__exit__(None, None, None)

MANIFEST_OK = {"version": "1.5.0", "url": "https://github.com/jasonisbrave/attachlink/releases/download/v1.5.0/AttachLink-1.5.0.zip",
               "sha256_zip": "a" * 64, "sha256_exe": "b" * 64, "size_zip": 100}

# check_update：有新版本 → PARTIAL / 20 + 固定格式的一行提示
entered, mgrs = patch_update(fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None: (MANIFEST_OK, ""))
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.PARTIAL and r.code == 20 and r.title == "发现新版本 v1.5.0",
      "check_update：有新版本 → PARTIAL / 20 / 发现新版本标题")
check(r.hint == "点「一键更新」即可自动下载并安装", "check_update：hint 指向一键更新")
check(any(str(x).strip() == "检查更新：最新 v1.5.0（当前 v1.4.4）" for x in q.lines),
      "check_update：日志含「检查更新：最新 vX（当前 vY）」固定行")
check(not any(str(x).startswith("发布说明：") for x in q.lines) and "发布说明" not in r.body,
      "check_update：清单没有 notes_url 时不输出发布说明行")
# 同一条线（本机装的就是 2.0 线）绝不带「换线提示：」（2026-12-09 DS-R1 界面提提示条靠这个前缀区分）
check(not any(ln.startswith("换线提示：") for ln in r.body.splitlines()),
      "check_update：同线有新版本 → 正文没有「换线提示：」行")
# 清单带 notes_url：body 与日志各带一行「发布说明：<地址>」（界面据此显示链接）
NOTES = "https://github.com/jasonisbrave/attachlink/releases/tag/v1.5.0"
entered, mgrs = patch_update(fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None: (dict(MANIFEST_OK, notes_url=NOTES), ""))
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(("\n发布说明：" + NOTES) in r.body and any(str(x).strip() == "发布说明：" + NOTES for x in q.lines),
      "check_update：清单带 notes_url → body 与日志各一行「发布说明：<地址>」")

# check_update：已是最新 → OK / 0（直连取得，文案不带缓存延迟说明）
entered, mgrs = patch_update(fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None: (dict(MANIFEST_OK, version="1.4.4"), ""))
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.OK and r.code == 0 and r.title == "已是最新版本" and "缓存延迟" not in r.body,
      "check_update：已是最新（直连）→ OK / 0，文案无缓存延迟说明")

# check_update：已是最新且经加速镜像取得（直连不可达）→ 文案注明可能有缓存延迟
entered, mgrs = patch_update(fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None: (dict(MANIFEST_OK, version="1.4.4"), "https://gh-proxy.com/"))
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.OK and "缓存延迟" in r.body and "Releases 页面手动下载" in r.body,
      "check_update：经镜像取得已是最新 → 文案注明可能有缓存延迟")

# check_update：清单拉取失败 → FAIL / 21，hint 含 Releases 手动下载入口
def fetch_boom(mirror=None, log=print, manifest_url=None, current_version=None):
    raise _su.UpdateError("network", "获取更新清单失败：…")
entered, mgrs = patch_update(fetch=fetch_boom)
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.FAIL and r.code == 21 and "github.com/jasonisbrave/attachlink/releases" in r.hint,
      "check_update：失败 → FAIL / 21，hint 给出手动下载地址")

# apply_update：成功交接 → OK / hint=EXIT_AFTER（界面据此关闭自己）；【进度】行格式固定
def run_update_ok(**kw):
    assert kw.get("action") == "/install-all", "apply_update 默认动作应为 /install-all"
    kw["progress"](128, 256)
    kw["progress"](256, 256)
    kw["out"]("已启动新版本安装器（PID 99）")
    return "已启动新版本安装器（PID 99）"
entered, mgrs = patch_update(run_update=run_update_ok)
try:
    r, q = run(lambda q: sa.apply_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.OK and r.code == 0 and r.title == "已启动新版本安装器", "apply_update：交接成功 → OK")
check(r.hint == "EXIT_AFTER", "apply_update：成功时 hint = EXIT_AFTER（固定标记）")
check("本窗口即将关闭" in r.body and "管理员授权" in r.body, "apply_update：正文说明交接行为")
progress_lines = [str(x).rstrip("\n") for x in q.lines if str(x).startswith("【进度】")]
check(progress_lines == ["【进度】128\t256\t50%", "【进度】256\t256\t100%"],
      "apply_update：【进度】行格式 = 已下载\\t总字节\\t百分比%")

# apply_update：已是最新 → OK；失败 → FAIL / 22 / title 更新失败
entered, mgrs = patch_update(run_update=lambda **kw: "当前已是最新版本 v1.4.4")
try:
    r, _q = run(lambda q: sa.apply_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.OK and r.code == 0 and r.title == "已是最新版本", "apply_update：已是最新 → OK")
entered, mgrs = patch_update(run_update=lambda **kw: "失败：获取更新清单失败（network）建议：…")
try:
    r, _q = run(lambda q: sa.apply_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.FAIL and r.code == 22 and r.title == "更新失败" and r.body.startswith("失败："),
      "apply_update：失败 → FAIL / 22 / 更新失败")

# run_cli：识别 /check-update 与 /update，并把附加参数透传
class _Recorder:
    def __init__(self, ret): self.ret = ret; self.calls = []
    def __call__(self, *a, **kw): self.calls.append((a, kw)); return self.ret

saved = (sa.check_update, sa._apply_update, sa.save_log_beside_exe)
try:
    sa.save_log_beside_exe = lambda *a, **k: ""   # 不往源码目录写日志快照
    rec = _Recorder(sa.ActionResult(sa.OK, 0, "已是最新版本", "…"))
    sa.check_update = rec
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/check-update"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/check-update")
    check(code == 0 and rec.calls and rec.calls[0][0][1:] == (None, None),
          "run_cli：/check-update → 退出码 0，附加参数缺省为 None")
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/check-update", "--mirror", "https://m/",
                                          "--manifest-url", "http://127.0.0.1:9/j"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/check-update")
    check(rec.calls[-1][0][1:] == ("https://m/", "http://127.0.0.1:9/j"),
          "run_cli：--mirror / --manifest-url 透传给 check_update")

    rec2 = _Recorder(sa.ActionResult(sa.FAIL, 22, "更新失败", "失败：…"))
    sa._apply_update = rec2
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/update", "--update-dry-run"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/update")
    check(code == 22 and rec2.calls[0][1].get("dry_run") is True
          and rec2.calls[0][1].get("action") == "/install-all",
          "run_cli：/update → --update-dry-run 识别、默认动作 /install-all、退出码取 ActionResult.code")
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/update"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/update")
    check(rec2.calls[-1][1].get("dry_run") is False, "run_cli：/update 不带开关时 dry_run=False")
finally:
    sa.check_update, sa._apply_update, sa.save_log_beside_exe = saved

# run_cli：--updated-from 交接参数在任何动作前生效（这里以 /selfcheck 承载）
saved2 = (sa.setup_update.replace_old_exe,)
def _hand(ok, status, message, backup=None):
    return {"ok": ok, "status": status, "message": message, "backup": backup}
rec3 = _Recorder(_hand(True, "replaced", "旧安装器已替换为新版本"))
try:
    sa.setup_update.replace_old_exe = rec3
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/selfcheck", "--updated-from", "C:\\old\\AttachLinkSetup.exe", "--wait-pid", "123"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/selfcheck")
    check(rec3.calls and rec3.calls[0][0][0] == "C:\\old\\AttachLinkSetup.exe"
          and rec3.calls[0][1].get("wait_pid") == "123",
          "run_cli：--updated-from / --wait-pid 解析并交给 replace_old_exe")
    check(code == 3, "run_cli：交接后继续执行本行动作（/selfcheck 在无载荷环境返回 3）")
    # 没带 --updated-from 时不触发
    rec3.calls.clear()
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/no-such-mode"]):
        with contextlib.redirect_stdout(io.StringIO()):
            sa.run_cli("/no-such-mode")
    check(not rec3.calls, "run_cli：无 --updated-from 不调用 replace_old_exe")
finally:
    sa.setup_update.replace_old_exe = saved2[0]

# ---------------- v1.4.5 补修：公开交接入口 / 快照目录 / 环境变量清单地址钩子 ----------------

# (补修3) 公开入口 handle_update_handoff：与旧名互为别名、行为一致
saved_h = (_su.replace_old_exe,)
try:
    rec_h = _Recorder(_hand(True, "replaced", "旧安装器已替换为新版本"))
    _su.replace_old_exe = rec_h
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "--updated-from", "C:\\old\\AttachLinkSetup.exe", "--wait-pid", "77"]):
        sa.handle_update_handoff()
    check(hasattr(sa, "_handle_updated_from") and sa._handle_updated_from is sa.handle_update_handoff,
          "handle_update_handoff：与旧名 _handle_updated_from 互为别名")
    check(rec_h.calls and rec_h.calls[0][0][0] == "C:\\old\\AttachLinkSetup.exe"
          and rec_h.calls[0][1].get("wait_pid") == "77",
          "handle_update_handoff：公开入口解析 --updated-from/--wait-pid 并调用 replace_old_exe")
    rec_h.calls.clear()
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/selfcheck"]):
        sa.handle_update_handoff()
    check(not rec_h.calls, "handle_update_handoff：无 --updated-from 时不动作")
finally:
    _su.replace_old_exe = saved_h[0]

# (补修2) 交接模式日志快照写到旧安装器所在目录
with tempfile.TemporaryDirectory() as d:
    old_exe = os.path.join(d, "old", "AttachLinkSetup.exe")
    os.makedirs(os.path.dirname(old_exe))
    check(sa._log_beside_dir(["x", "--updated-from", old_exe, "--wait-pid", "1"]) == os.path.dirname(old_exe),
          "_log_beside_dir：--updated-from → 旧安装器所在目录")
    check(sa._log_beside_dir(["x", "/selfcheck"]) is None, "_log_beside_dir：无交接参数 → None")
    check(sa._log_beside_dir(["x", "--updated-from", os.path.join(d, "ghost", "a.exe")]) is None,
          "_log_beside_dir：旧目录不存在 → None（维持现状）")
    saved_s = (sa.check_update, sa.save_log_beside_exe)
    try:
        sa.check_update = _Recorder(sa.ActionResult(sa.OK, 0, "已是最新版本", "…"))
        with mock.patch.object(_sys, "argv", ["setup_gui.py", "/check-update", "--updated-from", old_exe]):
            with contextlib.redirect_stdout(io.StringIO()):
                code = sa.run_cli("/check-update")
        snap = os.path.join(os.path.dirname(old_exe), "AttachLinkSetup.log")
        check(code == 0 and os.path.isfile(snap)
              and "[silent /check-update" in open(snap, encoding="utf-8").read(),
              "run_cli：交接模式日志快照写到旧安装器所在目录")
    finally:
        sa.check_update, sa.save_log_beside_exe = saved_s

# ---------------- v1.5.0（oracle B 复核）：交接结果向上传播，界面 / CLI 如实呈现 ----------------

# B-2-1 handle_update_handoff 返回结构化结果：等待超时 / 覆盖失败 / 抛异常 三种失败都必须传播到返回值
def argv_with_handoff():
    return ["setup_gui.py", "/install-all", "--updated-from", "C:\\old dir\\AttachLinkSetup.exe", "--wait-pid", "123"]

saved_ho = _su.replace_old_exe
try:
    # 等待旧进程超时
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(False, "failed", "等待旧安装器进程（PID 123）退出超时（15 秒），本次未替换")
    with mock.patch.object(_sys, "argv", argv_with_handoff()):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is True and hand["ok"] is False and "超时" in hand["message"]
          and hand["old_exe"] == "C:\\old dir\\AttachLinkSetup.exe" and hand["status"] == "failed",
          "handle_update_handoff：等待旧进程超时 → attempted/ok=False/message 含原因/status 传播（向上传播）")
    # 覆盖失败（杀毒锁定 / 目录不可写）
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(False, "failed", "替换旧安装器失败（已回滚）：[Errno 13] Permission denied")
    with mock.patch.object(_sys, "argv", argv_with_handoff()):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is True and hand["ok"] is False and "已回滚" in hand["message"],
          "handle_update_handoff：覆盖失败 → ok=False（向上传播）")
    # 替换失败且回滚也失败：backup 路径必须透传
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(False, "failed", "替换旧安装器失败：原位置目前没有安装器", "C:\\old dir\\AttachLinkSetup.exe.bak-abc123")
    with mock.patch.object(_sys, "argv", argv_with_handoff()):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is True and hand["ok"] is False
          and hand["backup"] == "C:\\old dir\\AttachLinkSetup.exe.bak-abc123" and hand["status"] == "failed",
          "handle_update_handoff：回滚也失败 → backup 路径透传（向上传播）")
    # 抛异常
    def boom_replace(old, wait_pid=None): raise RuntimeError("模拟交接异常")
    _su.replace_old_exe = boom_replace
    with mock.patch.object(_sys, "argv", argv_with_handoff()):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is True and hand["ok"] is False and "模拟交接异常" in hand["message"],
          "handle_update_handoff：replace_old_exe 抛异常 → ok=False，message 为异常说明（不向上抛）")
    # 成功
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(True, "replaced", "旧安装器已替换为新版本")
    with mock.patch.object(_sys, "argv", argv_with_handoff()):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is True and hand["ok"] is True and "已替换" in hand["message"]
          and hand["status"] == "replaced" and hand["backup"] is None,
          "handle_update_handoff：替换成功 → ok=True，status/backup 传播")
    # 未尝试
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/install-all"]):
        hand = sa.handle_update_handoff()
    check(hand["attempted"] is False and hand["ok"] is None and hand["message"] == ""
          and hand["status"] is None,
          "handle_update_handoff：无 --updated-from → attempted=False / ok=None")
finally:
    _su.replace_old_exe = saved_ho

# B-2-2 handoff_summary_line 纯函数：按 status 区分措辞
_hand_ok = {"attempted": True, "ok": True, "status": "replaced", "backup": None,
            "message": "旧安装器已替换为新版本", "old_exe": "C:\\old\\AttachLinkSetup.exe"}
_hand_fail = {"attempted": True, "ok": False, "status": "failed", "backup": None,
              "message": "等待旧安装器进程（PID 123）退出超时（15 秒），本次未替换",
              "old_exe": "C:\\old\\AttachLinkSetup.exe"}
check(sa.handoff_summary_line(None, "D:\\tmp\\x") == "" and sa.handoff_summary_line({"attempted": False}, "D:\\tmp\\x") == "",
      "handoff_summary_line：未尝试 → 空串")
check(sa.handoff_summary_line(_hand_ok, "D:\\tmp\\x") == "已由旧版本安装器交接启动，旧安装器文件已更新",
      "handoff_summary_line：replaced → 「旧安装器文件已更新」")
check(sa.handoff_summary_line(dict(_hand_ok, status="recreated"), "D:\\tmp\\x")
      == "已由旧版本安装器交接启动；原位置的安装器此前已不存在，已按新版本重建",
      "handoff_summary_line：recreated → 已按新版本重建")
check(sa.handoff_summary_line(dict(_hand_ok, status="same"), "D:\\tmp\\x")
      == "已由旧版本安装器交接启动（旧安装器即本安装器）",
      "handoff_summary_line：same → 旧安装器即本安装器")
check(sa.handoff_summary_line(dict(_hand_ok, ok=False, status="missing",
                                 message="旧安装器文件已不存在，且原位置不可写（Permission denied），未替换"),
                              "D:\\tmp\\guid").startswith(
      "已由旧版本安装器交接启动；旧安装器文件已不存在，且原位置不可写（Permission denied），未替换"
      "——本安装器位于 D:\\tmp\\guid，请把它放到固定位置"),
      "handoff_summary_line：missing → 如实说明未替换并给出本安装器位置")
_line = sa.handoff_summary_line(_hand_fail, "D:\\tmp\\guid")
check(_line.startswith("已由旧版本安装器交接启动；旧安装器文件未能替换（等待旧安装器进程（PID 123）退出超时")
      and "D:\\tmp\\guid" in _line and "复制到原来的安装器位置" in _line,
      "handoff_summary_line：failed → 如实说明未替换并给出本安装器位置与手动复制建议")
_line_bak = sa.handoff_summary_line(dict(_hand_fail, message="替换旧安装器失败：原位置目前没有安装器",
                                         backup="C:\\old\\AttachLinkSetup.exe.bak-abc123"), "D:\\tmp\\guid")
check("旧文件的备份保留在：C:\\old\\AttachLinkSetup.exe.bak-abc123" in _line_bak
      and "原位置目前没有安装器，请把该备份改回原名" in _line_bak,
      "handoff_summary_line：failed 且 backup 非空 → 追加备份路径与改回提示")

# B-2-3 run_cli：交接失败不改退出码，但 [结果] 行与最终打印行必须追加提示
saved_cli = (sa.check_update, sa.append_log_file, sa.save_log_beside_exe, _su.replace_old_exe)
logged = []
try:
    sa.check_update = lambda q, mirror=None, manifest_url=None: sa.ActionResult(sa.OK, 0, "已是最新版本", "…")
    sa.append_log_file = lambda text: logged.append(text)
    sa.save_log_beside_exe = lambda *a, **k: ""
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(False, "failed", "替换旧安装器失败（已回滚）：被占用")
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/check-update", "--updated-from", "C:\\old\\AttachLinkSetup.exe"]):
        with contextlib.redirect_stdout(io.StringIO()) as out_buf:
            code = sa.run_cli("/check-update")
    check(code == 0, "run_cli：交接失败 → 退出码不变（安装动作本身可能成功）")
    check(any("；注意：旧安装器文件未替换：替换旧安装器失败（已回滚）：被占用" in t for t in logged),
          "run_cli：交接失败 → 日志 [结果] 行追加「；注意：旧安装器文件未替换：<原因>」")
    check("；注意：旧安装器文件未替换：替换旧安装器失败（已回滚）：被占用" in out_buf.getvalue(),
          "run_cli：交接失败 → 最终打印行同样追加提示")
    # 交接成功不追加提示
    logged.clear()
    _su.replace_old_exe = lambda old, wait_pid=None: _hand(True, "replaced", "旧安装器已替换为新版本")
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/check-update", "--updated-from", "C:\\old\\AttachLinkSetup.exe"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/check-update")
    check(code == 0 and not any("未替换" in t for t in logged), "run_cli：交接成功 → 无提示追加")
finally:
    sa.check_update, sa.append_log_file, sa.save_log_beside_exe, _su.replace_old_exe = saved_cli

# (补修4) 环境变量 ATTACHLINK_UPDATE_MANIFEST_URL：仅回环地址生效
_env = "ATTACHLINK_UPDATE_MANIFEST_URL"
saved_f, saved_ru = _su.fetch_manifest, _su.run_update
try:
    _su.fetch_manifest = _Recorder((MANIFEST_OK, ""))
    with mock.patch.dict(os.environ, {_env: "http://127.0.0.1:9/j"}):
        with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
            r, q = run(lambda q: sa.check_update(q), [])
    check(_su.fetch_manifest.calls[0][1].get("manifest_url") == "http://127.0.0.1:9/j",
          "check_update：环境变量（回环）→ 作为默认清单地址传给 fetch_manifest")
    check(_su.fetch_manifest.calls[0][1].get("current_version") == "1.4.4",
          "check_update：当前版本传给 fetch_manifest（供直连复核判断）")
    with mock.patch.dict(os.environ, {_env: "https://example.com/latest.json"}):
        with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
            r, q = run(lambda q: sa.check_update(q), [])
    check(_su.fetch_manifest.calls[-1][1].get("manifest_url") is None
          and any("已忽略" in str(x) for x in q.lines),
          "check_update：环境变量（非回环）→ 忽略并写一行日志说明")
    os.environ.pop(_env, None)
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, q = run(lambda q: sa.check_update(q), [])
    check(_su.fetch_manifest.calls[-1][1].get("manifest_url") is None,
          "check_update：未设置环境变量 → None")

    rec_ru = _Recorder("已启动新版本安装器（PID 5）")
    _su.run_update = rec_ru
    with mock.patch.dict(os.environ, {_env: "http://localhost:9/j"}):
        r, q = run(lambda q: sa.apply_update(q), [])
    check(rec_ru.calls[0][1].get("manifest_url") == "http://localhost:9/j",
          "apply_update：环境变量（回环 localhost）→ 传给 run_update")
    with mock.patch.dict(os.environ, {_env: "ftp://example.com/x"}):
        r, q = run(lambda q: sa.apply_update(q), [])
    check(rec_ru.calls[-1][1].get("manifest_url") is None and any("已忽略" in str(x) for x in q.lines),
          "apply_update：环境变量（非 http/https）→ 忽略并写日志说明")
finally:
    _su.fetch_manifest = saved_f
    _su.run_update = saved_ru
    os.environ.pop(_env, None)

# ---------------- v1.5.0（council 修复批 A）：卸载 / 部署退出码映射与残留清单 ----------------

RESIDUE_LINES = [
    "⚠ 卸载未完全成功，以下项目未能清除：",
    "  - 加载项副本：C:\\Users\\u\\AppData\\Roaming\\Microsoft\\AddIns\\AttachLink.xlam（文件未能删除）",
    "  - 受信任位置登记：HKCU:\\…\\15.0\\…\\AttachLink（注册表键未能删除）",
    "请关闭所有 Excel（含鼎信诺、WPS 表格）后重新运行卸载；仍失败则按上方清单手动处理。",
]

check(sa._extract_residue_lines(RESIDUE_LINES) == [
    "加载项副本：C:\\Users\\u\\AppData\\Roaming\\Microsoft\\AddIns\\AttachLink.xlam（文件未能删除）",
    "受信任位置登记：HKCU:\\…\\15.0\\…\\AttachLink（注册表键未能删除）",
], "_extract_residue_lines：从子进程输出截取「- 」残留行，遇普通行即停止")

class _ScriptRunner:
    """假 Runner：run / run_elevated 依次返回 codes；run 先把预设输出行进 outq（供残留清单截取）"""
    def __init__(self, codes, lines=None):
        self.seq = {"run": iter([c for k, c in codes if k == "S"]), "run_elevated": iter([c for k, c in codes if k == "E"])}
        self.lines = lines or []
    def make(self):
        seq, lines = self.seq, self.lines
        class R:
            def __init__(self, outq): self.outq = outq
            def run(self, args, cwd):
                for ln in lines: self.outq.put(ln)
                return next(seq["run"])
            def run_elevated(self, target): return next(seq["run_elevated"])
        return R

# 这一段原本在这里局部打桩收尾清理；文件开头已改为全局打桩（见那里的注释），这里保留为双保险
_saved_cleanup = sa._uninstall_cleanup_tmp
sa._uninstall_cleanup_tmp = lambda: None
try:
    fake = _ScriptRunner([("S", 2)]).make()
    r, q = run_patched(sa.uninstall, fake)
    check(r.kind == sa.FAIL and r.code == 2 and "卸载未执行" in r.title and "加载项文件被占用" in r.title,
          "卸载 exit 2 → FAIL / 2 /「卸载未执行：Excel 正在运行或加载项文件被占用」")

    fake = _ScriptRunner([("S", 10)], RESIDUE_LINES).make()
    r, q = run_patched(sa.uninstall, fake)
    check(r.kind == sa.FAIL and r.code == 10 and "有残留" in r.title, "卸载 exit 10 → FAIL / 10 /「有残留」")
    check("加载项副本" in r.body and "受信任位置登记" in r.body, "卸载 exit 10 → 正文截入子进程输出的残留清单")

    fake = _ScriptRunner([("S", 9)]).make()
    r, q = run_patched(sa.uninstall, fake)
    check(r.kind == sa.FAIL and r.code == 9, "卸载 exit 9 → FAIL / 9（既有契约不变）")

    fake = _ScriptRunner([("S", 0)]).make()
    r, q = run_patched(sa.uninstall, fake)
    check(r.kind == sa.OK and r.code == 0 and "核验无残留" in r.body, "卸载 exit 0 → OK，正文如实带「按事实核验无残留」")

    # 2026-12-09 council DS-R2：8 / 9 / 10 的正文要说清「机器实际是什么状态、下一步该做什么」
    fake = _ScriptRunner([("S", 10)], RESIDUE_LINES).make()
    r, q = run_patched(sa.uninstall, fake)
    check("（用户级加载项与机器级看门狗分别核验，见清单）" in r.body
          and "请关闭所有 Excel / WPS 表格后重新运行卸载" in r.body
          and "安装器副本（功能区「检查更新」用的那份）" in r.body,
          "卸载 exit 10 → 正文说明分别核验、给出下一步，并交代安装器副本等这次没清理")
    fake = _ScriptRunner([("S", 9)]).make()
    r, q = run_patched(sa.uninstall, fake)
    check("加载项列表（Excel「文件 → 选项 → 加载项」里的那条登记）未能完全清理" in r.body
          and "通常重新打开 Excel 后会自行消失" in r.body and "重新运行卸载" in r.body
          and sa._UNINSTALL_LEFTOVER_NOTE in r.body,
          "卸载 exit 9 → 正文说清只是登记没清、多半会自行消失，仍不行才重新卸载")
    fake = _ScriptRunner([("S", 8)], RESIDUE_LINES).make()
    r, q = run_patched(sa.uninstall, fake)
    check("机器级看门狗仍有残留，或管理员授权被取消" in r.body and "加载项副本：C:" in r.body
          and "重新运行卸载并允许管理员授权" in r.body
          and "build\\install-elevated.ps1 -Uninstall" in r.body
          and sa._UNINSTALL_LEFTOVER_NOTE in r.body,
          "卸载 exit 8 → 正文带核验到的残留清单与两步下一步（重新卸载允许授权 / 管理员脚本）")

    fake = _ScriptRunner([("E", 12)]).make()
    r, q = run_patched(sa.deploy_elevated, fake)
    check(r.kind == sa.FAIL and r.code == 12 and "其他管理员账户" in r.title,
          "单独部署 exit 12 → FAIL / 12 /「使用了其他管理员账户授权」")

    fake = _ScriptRunner([("E", 0)]).make()
    r, q = run_patched(sa.deploy_elevated, fake)
    check(r.kind == sa.OK and "已部署并请求启动" in r.body and "15 秒后的健康检查" in r.body,
          "部署成功文案：「已部署并请求启动（15 秒后的健康检查会核对其心跳）」，不再先说「已启动」")

    fake = _ScriptRunner([("E", 8)]).make()
    r, q = run_patched(sa.uninstall_elevated_only, fake)
    check(r.kind == sa.FAIL and r.code == 8 and "未完全成功" in r.title, "机器级卸载 exit 8 → FAIL / 8 / 未完全成功")
    fake = _ScriptRunner([("E", 0)]).make()
    r, q = run_patched(sa.uninstall_elevated_only, fake)
    check(r.kind == sa.OK and "核验无残留" in r.body, "机器级卸载 exit 0 → OK，正文如实带核验表述")
finally:
    sa._uninstall_cleanup_tmp = _saved_cleanup

fake, _hc = with_install_and_hc([0, 12], HC_OK_LINES, 0)
r, q = run_patched(sa.install_all, fake)
check(r.kind == sa.PARTIAL and r.code == 12 and "其他管理员账户" in r.title,
      "install_all 第二步 exit 12 → PARTIAL / 12 /「使用了其他管理员账户授权」文案")

# ---------------- 2026-11-30 现场（装了 360 的备用机）：计划任务登记后核对不符 → install-elevated.ps1 exit 13 ----------------
# 此前登记报错也被当成成功（「一键安装完成」+ 健康检查一项需留意），而看门狗根本没有在跑
with contextlib.redirect_stdout(io.StringIO()):
    fake = _ScriptRunner([("E", 13)]).make()
    r, q = run_patched(sa.deploy_elevated, fake)
check(r.kind == sa.FAIL and r.code == 13 and "计划任务没能登记" in r.title and "安全软件" in r.body and r.hint == sa._HINTS[13],
      "单独部署 exit 13 → FAIL / 13 /「计划任务没能登记成预期的样子」，正文与提示指向安全软件")
fake, _hc = with_install_and_hc([0, 13], HC_OK_LINES, 0)
r, q = run_patched(sa.install_all, fake)
check(r.kind == sa.PARTIAL and r.code == 13 and "计划任务没能登记" in r.title
      and "日常使用 Excel 里的加载项功能不受影响" in r.body and "信任区" in r.body,
      "install_all 第二步 exit 13 → PARTIAL / 13：不再报「一键安装完成」，正文说明安全软件处置")
fake, _hc = with_install_and_hc([0, 13], HC_FAIL_LINES, 10)
r, q = run_patched(sa.install_all, fake)
check(r.kind == sa.PARTIAL and r.code == 13 and r.title.startswith("加载项已安装"),
      "install_all exit 13 + 健康 fail → 仍 PARTIAL / 13，标题保持（不被健康检查改写成「安装完成」）")



# ---------------- v1.6.0（R3）：图形界面日志快照写到旧安装器所在目录 ----------------
# 缺陷：界面三处收尾 save_log_beside_exe(...) 没传 target_dir，交接模式下快照落进 %TEMP% 更新
# 临时目录（用户看不到），而不是旧安装器所在目录。修复后统一走模块级 save_gui_log_snapshot。
import ast as _ast

_HERE_PACK = os.path.dirname(os.path.abspath(__file__))
if _HERE_PACK not in _sys.path:
    _sys.path.insert(0, _HERE_PACK)   # setup_gui 的 import setup_actions / setup_update 需要
_sys.modules.setdefault("setup_actions", sa)   # 复用同一模块对象（打桩 sa.exe_dir 才生效）
_spec_gui = importlib.util.spec_from_file_location("setup_gui", os.path.join(_HERE_PACK, "setup_gui.py"))
sg = importlib.util.module_from_spec(_spec_gui)
_sys.modules.setdefault("setup_gui", sg)
_spec_gui.loader.exec_module(sg)   # 模块级只有常量与函数定义；Tk 窗口在 App.__init__，import 不开窗

with tempfile.TemporaryDirectory() as d:
    old_exe = os.path.join(d, "old", "AttachLinkSetup.exe")
    os.makedirs(os.path.dirname(old_exe))
    open(old_exe, "w").close()
    exe_dir_tmp = os.path.join(d, "exedir")
    os.makedirs(exe_dir_tmp)
    real_exe_dir = sa.exe_dir
    sa.exe_dir = lambda: exe_dir_tmp   # 源码态 exe_dir() 指向 packaging/ 源码目录，打桩到临时目录
    try:
        # (a) 交接模式：--updated-from <旧exe> → 快照落在旧安装器所在目录且内容一致
        with mock.patch.object(_sys, "argv", ["setup_gui.py", "--updated-from", old_exe, "--wait-pid", "7"]):
            got = sg.save_gui_log_snapshot("gui-log-text", "note-1")
        snap_old = os.path.join(os.path.dirname(old_exe), "AttachLinkSetup.log")
        check(got == snap_old and os.path.isfile(snap_old)
              and open(snap_old, encoding="utf-8").read() == "gui-log-text\nnote-1\n",
              "save_gui_log_snapshot：交接模式快照写到旧安装器所在目录且内容一致")
        check(not os.path.exists(os.path.join(exe_dir_tmp, "AttachLinkSetup.log")),
              "save_gui_log_snapshot：交接模式不写 exe 所在目录")
        os.remove(snap_old)
        # (b) 无 --updated-from → 回落 exe 所在目录
        with mock.patch.object(_sys, "argv", ["setup_gui.py"]):
            got = sg.save_gui_log_snapshot("plain-log")
        snap_exe = os.path.join(exe_dir_tmp, "AttachLinkSetup.log")
        check(got == snap_exe and os.path.isfile(snap_exe)
              and open(snap_exe, encoding="utf-8").read() == "plain-log",
              "save_gui_log_snapshot：无交接参数 → 快照写 exe 所在目录")
        os.remove(snap_exe)
        # (c) --updated-from 指向不存在的目录 → 回落 exe 所在目录
        with mock.patch.object(_sys, "argv", ["setup_gui.py", "--updated-from", os.path.join(d, "ghost", "a.exe")]):
            got = sg.save_gui_log_snapshot("fallback-log")
        check(got == snap_exe and os.path.isfile(snap_exe)
              and open(snap_exe, encoding="utf-8").read() == "fallback-log",
              "save_gui_log_snapshot：旧目录不存在 → 回落 exe 所在目录")
    finally:
        sa.exe_dir = real_exe_dir

# (d) 静态守卫：setup_gui.py 里每一处 save_log_beside_exe( 调用都必须带 target_dir 且在辅助函数内
_gui_src = open(os.path.join(_HERE_PACK, "setup_gui.py"), encoding="utf-8").read()
check('if __name__ == "__main__":' in _gui_src,
      "setup_gui：有 __main__ 守卫（import 不创建 Tk 窗口）")

class _CallGuard(_ast.NodeVisitor):
    """记录每一处 save_log_beside_exe( 调用的（外层函数名, 是否带 target_dir）"""
    def __init__(self):
        self.stack = []
        self.calls = []
    def visit_FunctionDef(self, node):
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()
    def visit_Call(self, node):
        if isinstance(node.func, _ast.Name) and node.func.id == "save_log_beside_exe":
            self.calls.append((self.stack[-1] if self.stack else "<module>",
                               any(k.arg == "target_dir" for k in node.keywords)))
        self.generic_visit(node)

_guard = _CallGuard()
_guard.visit(_ast.parse(_gui_src))
check(len(_guard.calls) >= 1, "setup_gui：save_log_beside_exe 仍被调用（经 save_gui_log_snapshot）")
check(all(fn == "save_gui_log_snapshot" and has_target for fn, has_target in _guard.calls),
      f"setup_gui：每一处 save_log_beside_exe( 都在 save_gui_log_snapshot 内且带 target_dir（实际 { _guard.calls }）")
check(hasattr(sg, "save_gui_log_snapshot"), "setup_gui：模块级辅助函数 save_gui_log_snapshot 存在")

# ---------------- (S1) 2026-12-08：功能区入口在途关窗先落盘日志快照；测试自动关窗钩子只对回环清单地址生效 ----------------
# 不开窗口：用 sg.App.__new__ 造壳对象，root / logbox / worker 全部用桩。
import types as _types

def _shell_app(worker_alive, ribbon_check, current_action="check_update", ribbon_exit_code=None):
    app = sg.App.__new__(sg.App)
    destroys = []
    app.worker = _types.SimpleNamespace(is_alive=lambda: worker_alive)
    app.ribbon_check = ribbon_check
    app.current_action = current_action
    app.ribbon_exit_code = ribbon_exit_code
    app.root = _types.SimpleNamespace(destroy=lambda: destroys.append(1))
    app.logbox = _types.SimpleNamespace(get=lambda a, b: "log line 1\nlog line 2\n")
    return app, destroys

# (a) 在途关窗（ribbon_check + check_update 还没结束）：先落盘快照（带说明）再关窗，退出码 21，不弹警告
_app, _destroys = _shell_app(worker_alive=True, ribbon_check=True)
_snaps, _warns = [], []
with mock.patch.object(sg, "save_gui_log_snapshot", lambda *a, **k: _snaps.append(a) or "snap-path"), \
     mock.patch.object(sg.messagebox, "showwarning", side_effect=lambda *a, **k: _warns.append(1)):
    _app._on_close()
check(_app.ribbon_exit_code == 21 and _snaps == [("log line 1\nlog line 2\n", sg.CLOSED_INFLIGHT_NOTE)]
      and len(_destroys) == 1 and not _warns,
      "GUI 在途关窗：先落盘快照（末尾带「检查更新尚未结束就关窗」说明）再关窗，退出码 21，不弹警告")

# (b) 检查还没开始就关窗（worker 已结束、队列空、无结果）：退出码 21、快照带「还没有结果」说明（2026-12-08 补充：
# 探针发现「开窗 400ms 内关窗」这条路径原先会漏成退出码 0——功能区入口没有结果绝不能退出 0）
_app, _destroys = _shell_app(worker_alive=False, ribbon_check=True, current_action="", ribbon_exit_code=None)
_app.outq = _queue.Queue()
_snaps, _warns = [], []
with mock.patch.object(sg, "save_gui_log_snapshot", lambda *a, **k: _snaps.append(a) or "snap-path"), \
     mock.patch.object(sg.messagebox, "showwarning", side_effect=lambda *a, **k: _warns.append(1)):
    _app._on_close()
check(_app.ribbon_exit_code == 21 and _snaps == [("log line 1\nlog line 2\n", sg.CLOSED_NO_RESULT_NOTE)]
      and len(_destroys) == 1 and not _warns,
      "GUI 无结果关窗（功能区入口）：检查还没开始就关窗 → 退出码 21，快照带「还没有结果」说明")

# (b2) 关窗时队列里已有结果、界面还没取走：先取完队列（日志进日志框、随快照落盘），按结果给退出码
def _drain_case(kind, code):
    app, destroys = _shell_app(worker_alive=False, ribbon_check=True, current_action="check_update", ribbon_exit_code=None)
    app.outq = _queue.Queue()
    app.logbox = _types.SimpleNamespace()
    lines = []
    app.logbox.insert = lambda *a: lines.append(a[1])
    app.logbox.get = lambda a, b: "".join(lines)
    app.logbox.see = lambda *a: None
    app.logbox.configure = lambda **k: None
    app.status = _types.SimpleNamespace(configure=lambda **k: None)
    app._hide_banner = lambda: None
    app._show_banner = lambda **k: None
    app._set_buttons_state = lambda state: None
    app.ver = "1.0.0"
    app.outq.put("日志一行 A"); app.outq.put("日志一行 B")
    app.outq.put(("__DONE__", sa.ActionResult(kind, code, "标题X", "正文X", "")))
    snaps = []
    with mock.patch.object(sg, "save_gui_log_snapshot", lambda *a, **k: snaps.append(a) or "snap-path"), \
         mock.patch.object(sg.messagebox, "showwarning", side_effect=AssertionError("不应弹警告")):
        app._on_close()
    return app, destroys, lines, snaps

_app, _destroys, _lines, _snaps = _drain_case(sa.FAIL, 21)
check(_app.ribbon_exit_code == 21 and len(_destroys) == 1 and _lines[:2] == ["日志一行 A\n", "日志一行 B\n"]
      and _snaps and _snaps[0][0].startswith("日志一行 A\n日志一行 B\n"),
      "GUI 队列已有失败结果：取完队列再关窗 → 退出码 21，两行日志进了快照")
_app, _destroys, _lines, _snaps = _drain_case(sa.OK, 0)
check(_app.ribbon_exit_code == 0 and len(_destroys) == 1 and _lines[:2] == ["日志一行 A\n", "日志一行 B\n"]
      and _snaps == [("日志一行 A\n日志一行 B\n",)],
      "GUI 队列已有「已是最新」结果：取完队列再关窗 → 退出码 0，快照不带说明")
_app, _destroys, _lines, _snaps = _drain_case(sa.PARTIAL, 20)
check(_app.ribbon_exit_code == 20 and len(_destroys) == 1
      and _snaps and _snaps[0][0].startswith("日志一行 A\n日志一行 B\n") and len(_snaps[0]) == 1,
      "GUI 队列已有「有新版本」结果：取完队列再关窗 → 退出码 20，快照不带说明")

# (c) 普通启动在途关窗（ribbon_check=False）：仍弹警告、不 destroy、不存快照
_app, _destroys = _shell_app(worker_alive=True, ribbon_check=False)
_snaps, _warns = [], []
with mock.patch.object(sg, "save_gui_log_snapshot", lambda *a, **k: _snaps.append(a) or "snap-path"), \
     mock.patch.object(sg.messagebox, "showwarning", side_effect=lambda *a, **k: _warns.append(1)):
    _app._on_close()
check(len(_warns) == 1 and not _destroys and not _snaps,
      "GUI 普通启动在途关窗：仍弹警告等待完成，不销毁窗口、不留快照")

# (d) _test_autoclose_ms：无环境变量 → None；非回环清单地址 → None；回环清单地址 + 合法毫秒 → 生效；非法值 → None
_env_saved = {k: os.environ.get(k) for k in (sg.TEST_AUTOCLOSE_ENV, sa.ENV_MANIFEST_URL)}
try:
    for k in _env_saved:
        os.environ.pop(k, None)
    check(sg._test_autoclose_ms() is None, "GUI 测试钩子：没设环境变量 → None（正常使用恒为 None）")
    os.environ[sg.TEST_AUTOCLOSE_ENV] = "1500"
    os.environ[sa.ENV_MANIFEST_URL] = "https://example.com/x.json"
    check(sg._test_autoclose_ms() is None, "GUI 测试钩子：毫秒已设但清单地址不是回环 → None")
    os.environ[sa.ENV_MANIFEST_URL] = "http://127.0.0.1:9/x.json"
    check(sg._test_autoclose_ms() == 1500, "GUI 测试钩子：回环清单地址 + ATTACHLINK_TEST_AUTOCLOSE_MS=1500 → 1500")
    os.environ[sg.TEST_AUTOCLOSE_ENV] = "abc"
    check(sg._test_autoclose_ms() is None, "GUI 测试钩子：毫秒值非法（abc）→ None")
finally:
    for k, v in _env_saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v



# ---------------- 测试包配套：测试记录工具（只带 payload\testkit\TESTKIT_ON 的测试包才有） ----------------
# 全部打桩：候选目录与定位文件指到临时目录（不碰真实桌面），_run_ps_file 不启动 PowerShell。

def _make_test_payload(root, marker=True, drop=None):
    """只造测试记录相关的文件（健康检查脚本、watchdog.ps1、xlam 在正式包的必需清单里也有，这里一并造出）"""
    files = ["testkit\\AttachLinkTestRecorder.ps1", "testkit\\start-recording.cmd", "testkit\\stop-and-pack.cmd",
             "scripts\\healthcheck.ps1", "scripts\\watchdog.ps1", "dist\\AttachLink.xlam"]
    if marker:
        files.append("testkit\\TESTKIT_ON")
    for rel in files:
        if rel == drop:
            continue
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")

def _patch_testkit(payload, cands, locator, run_result=None):
    """把 payload_dir / testkit_candidates / testkit_locator / _run_ps_file / log_file_path 指到临时对象；返回 calls 列表"""
    calls = []
    def fake_run(script, *extra, timeout=90):
        calls.append((script, extra))
        if run_result is not None:
            return run_result
        return (0, "RECORDER_STARTED\n") if "Start" in extra else (0, "RECORDER_STOPPED\n")
    return {
        "payload_dir": lambda: payload, "testkit_candidates": lambda: list(cands), "testkit_locator": lambda: locator,
        "_run_ps_file": fake_run, "log_file_path": lambda: os.path.join(os.path.dirname(locator), "no-such-setup.log"),
    }, calls

def _apply_patch(mapping):
    saved = {k: getattr(sa, k) for k in mapping}
    for k, v in mapping.items():
        setattr(sa, k, v)
    return saved

def _restore(saved):
    for k, v in saved.items():
        setattr(sa, k, v)

with tempfile.TemporaryDirectory() as d:
    saved = {k: getattr(sa, k) for k in ("payload_dir", "testkit_candidates", "testkit_locator", "_run_ps_file", "log_file_path")}
    try:
        # 非测试包：没有标记 → 不启用，两个钩子什么都不做
        os.makedirs(os.path.join(d, "plain"))
        _make_test_payload(os.path.join(d, "plain"), marker=False)
        sa.payload_dir = lambda: os.path.join(d, "plain")
        check(sa.testkit_enabled() is False and sa.testkit_payload_files() == [], "testkit：没有 TESTKIT_ON 标记 → 不启用（正式发布包）")
        boom_calls = []
        sa._run_ps_file = lambda *a, **k: boom_calls.append(a) or (0, "RECORDER_STARTED")
        check(sa.testkit_start(Q()) == "" and sa.testkit_stop(Q()) == "" and not boom_calls, "testkit：非测试包 testkit_start / testkit_stop 返回空串且不运行任何进程")
        # 测试包：标记在 → 六个内嵌文件都算必需；自检据此判断
        tp = os.path.join(d, "testkit")
        _make_test_payload(tp)
        sa.payload_dir = lambda: tp
        check(sa.testkit_enabled() is True and len(sa.testkit_payload_files()) == 6
              and "testkit\\AttachLinkTestRecorder.ps1" in sa.testkit_payload_files()
              and "dist\\AttachLink.xlam" in sa.testkit_payload_files(), "testkit：标记在 → 启用，必需清单 6 项（工具 3 项 + 迷你安装包 3 项）")
        with contextlib.redirect_stdout(io.StringIO()):
            rc_full = sa.selfcheck()   # 只有这 6 个文件、没有正式包的其余载荷 → 仍应为 3（缺 VERSION.txt 等）
        check(rc_full == 3, "testkit：selfcheck 的正式包必需清单不受影响（缺 VERSION.txt 等 → 3）")
        for n in ["VERSION.txt", "dist\\AttachLink.WatchdogLauncher.exe", "dist\\AttachLink.Watchdog.exe", "scripts\\setup.ps1",
                  "build\\install.ps1", "build\\install-elevated.ps1", "run-elevated.ps1", "elevated-capture.ps1"]:
            path = os.path.join(tp, n)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("9.9.9" if n == "VERSION.txt" else "x")
        with contextlib.redirect_stdout(io.StringIO()) as buf_on:
            rc_on = sa.selfcheck()
        check(rc_on == 0 and "测试包" in buf_on.getvalue() and "testkit\\AttachLinkTestRecorder.ps1" in buf_on.getvalue(),
              "testkit：测试包载荷齐全 → selfcheck 0，输出列出 testkit 文件并注明是测试包")
        os.remove(os.path.join(tp, "testkit", "stop-and-pack.cmd"))
        with contextlib.redirect_stdout(io.StringIO()) as buf_miss_tk:
            rc_miss = sa.selfcheck()
        check(rc_miss == 3 and "缺失" in buf_miss_tk.getvalue() and "testkit\\stop-and-pack.cmd" in buf_miss_tk.getvalue(),
              "testkit：测试包缺 testkit\\stop-and-pack.cmd → selfcheck 3 并报出该文件")
        open(os.path.join(tp, "testkit", "stop-and-pack.cmd"), "w").close()
        # testkit_start：放到第一个可写候选目录（中文名），写定位文件，运行 Start，返回并入安装正文的说明
        kit = os.path.join(d, "kit")
        mapping, calls = _patch_testkit(tp, [kit], os.path.join(d, "loc", "testkit-dir.txt"))
        saved2 = _apply_patch(mapping)
        try:
            q = Q()
            note = sa.testkit_start(q)
        finally:
            _restore(saved2)
        installed_ok = all(os.path.isfile(os.path.join(kit, n)) for n in
                           ["AttachLinkTestRecorder.ps1", "重新开始记录.cmd", "停止记录并打包.cmd",
                            "hc\\scripts\\healthcheck.ps1", "hc\\scripts\\watchdog.ps1", "hc\\dist\\AttachLink.xlam"])
        loc_text = open(os.path.join(d, "loc", "testkit-dir.txt"), encoding="mbcs").read()
        check(installed_ok, "testkit_start：工具三件（cmd 用中文名）+ 迷你安装包三件都放到候选目录")
        check(loc_text == kit, "testkit_start：定位文件内容就是目录本身（不带换行，供 Stop-and-Pack.cmd 的 set /p 读取）")
        check(calls and calls[0][0] == os.path.join(kit, "AttachLinkTestRecorder.ps1") and calls[0][1] == ("-Mode", "Start"),
              "testkit_start：用安装到的脚本运行 -Mode Start")
        check("已自动开始" in note and "停止记录并打包.cmd" in note and "桌面" not in note,
              "testkit_start：返回「已自动开始」说明并指向「停止记录并打包.cmd」（临时目录不是桌面，不写「桌面」）")
        # 桌面候选：说明里写「桌面「AttachLink_test」文件夹」
        desk = os.path.join(d, "Desktop", sa.TESTKIT_FOLDER_NAME)
        mapping, calls = _patch_testkit(tp, [desk], os.path.join(d, "loc", "testkit-dir.txt"))
        saved2 = _apply_patch(mapping)
        try:
            note_desk = sa.testkit_start(Q())
        finally:
            _restore(saved2)
        check("桌面「AttachLink_test」文件夹" in note_desk, "testkit_start：目录在桌面下时说明写「桌面「AttachLink_test」文件夹」")
        # 启动失败（进程没有给出标记）→ 说明里写「启动失败」，不抛异常
        mapping, calls = _patch_testkit(tp, [kit], os.path.join(d, "loc", "testkit-dir.txt"), run_result=(1, "boom"))
        saved2 = _apply_patch(mapping)
        try:
            q = Q()
            note_fail = sa.testkit_start(q)
        finally:
            _restore(saved2)
        check("启动失败" in note_fail and "重新开始记录.cmd" in note_fail and any("启动失败" in str(x) for x in q.lines),
              "testkit_start：脚本没给出 RECORDER_STARTED → 返回「启动失败」说明并留一行日志")
        # 没有可写目录 → 「未能启动」
        mapping, calls = _patch_testkit(tp, [], os.path.join(d, "loc", "testkit-dir.txt"))
        saved2 = _apply_patch(mapping)
        try:
            note_none = sa.testkit_start(Q())
        finally:
            _restore(saved2)
        check("未能启动" in note_none and not calls, "testkit_start：没有可写候选目录 → 「未能启动」，不运行脚本")
        # testkit_stop：找到脚本 → 运行 Stop -NoPack（只停不打包）
        mapping, calls = _patch_testkit(tp, [kit], os.path.join(d, "loc", "testkit-dir.txt"))
        saved2 = _apply_patch(mapping)
        try:
            note_stop = sa.testkit_stop(Q())
            note_nr = sa.testkit_stop(Q())
        finally:
            _restore(saved2)
        check(calls and all(c[1] == ("-Mode", "Stop", "-NoPack") for c in calls) and "已停止" in note_stop and "已停止" in note_nr,
              "testkit_stop：运行 -Mode Stop -NoPack；已停止 / 本来就没在运行 都返回说明")
        mapping, calls = _patch_testkit(tp, [os.path.join(d, "nowhere")], os.path.join(d, "loc", "testkit-dir.txt"))
        saved2 = _apply_patch(mapping)
        try:
            check(sa.testkit_stop(Q()) == "" and not calls, "testkit_stop：候选目录里没有脚本 → 空串、不运行")
        finally:
            _restore(saved2)
    finally:
        _restore(saved)

# install_all / uninstall 的接线：钩子的说明并入正文；钩子自身出错不影响结论与退出码
def _with_testkit(start=None, stop=None):
    real_start, real_stop = sa.testkit_start, sa.testkit_stop
    sa.testkit_start = start if start is not None else (lambda outq: "")
    sa.testkit_stop = stop if stop is not None else (lambda outq: "")
    return real_start, real_stop

fake, _ = with_install_and_hc([0, 0], HC_OK_LINES, 0)
saved_tk = _with_testkit(start=lambda outq: "■ 测试记录：NOTE-START")
try:
    r, _ = run_patched(sa.install_all, fake)
finally:
    sa.testkit_start, sa.testkit_stop = saved_tk
check(r.kind == sa.OK and r.code == 0 and r.body.endswith("■ 测试记录：NOTE-START") and r.title == "一键安装完成",
      "install_all：testkit_start 的说明追加在正文末尾，结论与退出码不变")

def tk_boom(outq): raise RuntimeError("tk boom")
saved_tk = _with_testkit(start=tk_boom)
try:
    fake, _ = with_install_and_hc([0, 0], HC_OK_LINES, 0)
    r, q = run_patched(sa.install_all, fake)
finally:
    sa.testkit_start, sa.testkit_stop = saved_tk
check(r.kind == sa.OK and r.code == 0 and "■ 测试记录" not in r.body and any("[测试记录] 自身出错" in str(x) for x in q.lines),
      "install_all：testkit_start 自身出错 → 只记一行，安装结果与退出码不受影响")

started = []
fake, _ = with_install_and_hc([2], None, 0)   # 第一步就失败：不应启动记录
saved_tk = _with_testkit(start=lambda outq: started.append(1) or "■ 测试记录：SHOULD-NOT")
try:
    r, _ = run_patched(sa.install_all, fake)
finally:
    sa.testkit_start, sa.testkit_stop = saved_tk
check(r.kind == sa.FAIL and not started, "install_all：第一步失败直接返回，不启动测试记录")

saved_tk = _with_testkit(stop=lambda outq: "■ 测试记录：NOTE-STOP")
try:
    r, _ = run(sa.uninstall, [("S", 0)])
finally:
    sa.testkit_start, sa.testkit_stop = saved_tk
check(r.kind == sa.OK and r.code == 0 and r.title == "卸载完成" and r.body.endswith("■ 测试记录：NOTE-STOP"),
      "uninstall：卸载成功后 testkit_stop 的说明并入正文")

saved_tk = _with_testkit(stop=tk_boom)
try:
    r, q = run(sa.uninstall, [("S", 0)])
finally:
    sa.testkit_start, sa.testkit_stop = saved_tk
check(r.kind == sa.OK and r.code == 0 and "■ 测试记录" not in r.body and any("停止记录时出错" in str(x) for x in q.lines),
      "uninstall：testkit_stop 自身出错 → 只记一行，卸载结论不受影响")

check(len(_cleanup_calls) >= 1, "卸载成功的用例走到了收尾清理（文件开头已全局打桩：不碰真实 %TEMP% 的看门狗日志与更新临时目录）")

# ---------------- 2026-12-08 oracle T2 / S2：退出码 2 文案 / 版本读不出 ----------------

# (T2) standard_install：退出码 2 = scripts\setup.ps1 -NonInteractive 检测到 Excel 在跑，这一步没有执行
r, _ = run(sa.standard_install, [("S", 2)])
check(r.kind == sa.FAIL and r.code == 2 and r.title == "加载项安装未执行：Excel / WPS（表格、文字、演示）正在运行"
      and "本次安装没有执行" in r.body and "已安装的内容未做任何改动" in r.body and r.hint == sa._HINTS[2],
      "standard_install：退出码 2 → 如实「安装未执行：Excel 正在运行」，不再笼统说「安装失败」")
r, _ = run(sa.standard_install, [("S", 3)])
check(r.kind == sa.FAIL and r.code == 3 and r.title == "加载项安装失败（退出码 3）",
      "standard_install：退出码 3 → 仍是笼统旧标题「加载项安装失败（退出码 3）」（对照）")

# (S2) check_update：当前版本号读不出 → FAIL / 21 如实报失败，不联网、不说「已是最新」
_rec_fetch = _Recorder((MANIFEST_OK, ""))
entered, mgrs = patch_update(fetch=_rec_fetch)
try:
    with mock.patch.object(sa, "read_version", lambda: "未知版本"):
        r, q = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.FAIL and r.code == 21 and r.title == "检查更新失败"
      and "读不出当前安装的版本号" in r.body and "已是最新版本" not in r.body
      and r.hint == sa._HINTS[21] and not _rec_fetch.calls,
      "check_update：当前版本读不出 → FAIL / 21，不调用 fetch_manifest、不说「已是最新」")

# (S2 对照) 版本号正常 + 清单同版本 → 仍是「已是最新版本」、退出码 0
entered, mgrs = patch_update(fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None: (dict(MANIFEST_OK, version="1.4.4"), ""))
try:
    with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
        r, _ = run(lambda q: sa.check_update(q), [])
finally:
    unpatch(entered, mgrs)
check(r.kind == sa.OK and r.code == 0 and r.title == "已是最新版本",
      "check_update：版本号正常 + 清单同版本 → 仍是「已是最新版本」（对照）")

# (GLM-R1 + GLM-R3) 清单说没有新版本、已装的加载项字节不同时，先分清「已装的是不是本安装器这条产品线」：
# 夹具在临时目录里现造一份最小 xlam（zip 只含 xl/vbaProject.bin），不依赖真实 dist\
def _make_xlam(path, marker=True, salt=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = (b"ID=\"{00000000-0000-0000-0000-000000000000}\"\r\nModule=AttachLinkCellRef\r\n" if marker
            else b"ID=\"{00000000-0000-0000-0000-000000000000}\"\r\nModule=AttachLinkCore\r\n") + salt
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/vbaProject.bin", blob)
    return path

def _run_check_with_installed(make_installed, manifest_version="1.4.4", extra=None):
    """在临时 payload / 用户级加载项下跑一次 check_update（清单版本默认 1.4.4 = 没有新版本），返回 (结果, 输出)"""
    with tempfile.TemporaryDirectory() as d:
        ref = os.path.join(d, "payload", "dist", "AttachLink.xlam")
        _make_xlam(ref, marker=True)
        user = make_installed(os.path.join(d, "user", "AttachLink.xlam"))
        empty = os.path.join(d, "machine")
        os.makedirs(empty, exist_ok=True)
        saved = (sa.payload_dir, sa._user_addin_path, sa._machine_dir)
        sa.payload_dir = lambda: os.path.join(d, "payload")
        sa._user_addin_path = lambda: user
        sa._machine_dir = lambda: empty
        try:
            entered, mgrs = patch_update(
                fetch=lambda mirror=None, log=print, manifest_url=None, current_version=None:
                (dict(MANIFEST_OK, version=manifest_version, **(extra or {})), ""))
            try:
                with mock.patch.object(sa, "read_version", lambda: "1.4.4"):
                    return run(lambda q: sa.check_update(q), [])
            finally:
                unpatch(entered, mgrs)
        finally:
            sa.payload_dir, sa._user_addin_path, sa._machine_dir = saved

# (a) 已装的是另一条产品线（1.x 的 xlam）+ 清单说没有新版本 → 换线文案，不许说「上次的更新没有安装完成」
r, q = _run_check_with_installed(lambda p: _make_xlam(p, marker=False))
check(r.kind == sa.PARTIAL and r.code == 20 and r.title == "本机装的是另一条产品线",
      "check_update：已装为另一条产品线 → PARTIAL / 20 / 换线标题")
check("1.x 线的 AttachLink" in r.body and "2.0 线" in r.body and "点「一键安装」即可" in r.body
      and "上次的更新没有安装完成" not in r.body and "上次的更新没有安装完成" not in r.hint,
      "check_update：换线文案讲清两条线、不谎称「上次的更新没有安装完成」")
check("2.0 线 v1.4.4" in r.hint, "check_update：换线时 hint 指向一键安装并给出目标版本")

# (a2) 二轮 DS-R1：已装的是另一条产品线 + 清单比本安装器新 → 仍 PARTIAL / 20、标题仍是「发现新版本」，
#      但正文必须单独一行以「换线提示：」开头，说清「点一键更新是换线，不是原线升级」——
#      界面按这个前缀把提示提进提示条，只说正文用户看不见（2026-12-09 补）。
r, q = _run_check_with_installed(lambda p: _make_xlam(p, marker=False), manifest_version="1.4.5")
check(r.kind == sa.PARTIAL and r.code == 20 and r.title == "发现新版本 v1.4.5",
      "check_update：另一条线 + 清单更高 → PARTIAL / 20 / 标题「发现新版本 v1.4.5」")
_cross = [ln for ln in r.body.splitlines() if ln.startswith("换线提示：")]
check(len(_cross) == 1 and "换线" in _cross[0] and "1.x 线" in _cross[0] and "2.0 线" in _cross[0],
      "check_update：另一条线 + 清单更高 → 正文单独一行「换线提示：」讲清换线（1.x → 2.0）")
check("一键更新" in r.body, "check_update：另一条线 + 清单更高 → 正文仍指向「一键更新」")
check("2.0 线 v1.4.5" in r.hint, "check_update：另一条线 + 清单更高 → hint 给出换线目标版本")

# (a3) 带发布说明地址时：换线提示与「发布说明：」各占一行，互不影响
_r, _q = _run_check_with_installed(lambda p: _make_xlam(p, marker=False), manifest_version="1.4.5",
                                   extra={"notes_url": "https://example.com/notes"})
check(all(any(ln.startswith(p) for ln in _r.body.splitlines()) for p in ("换线提示：", "发布说明：")),
      "check_update：换线时「换线提示：」与「发布说明：」各占一行共存")

# (b) 已装的是本线（有 2.0 专属模块）但字节不同 → 保持原来的文案与退出码
r, q = _run_check_with_installed(lambda p: _make_xlam(p, marker=True, salt=b"rebuilt"))
check(r.kind == sa.PARTIAL and r.code == 20 and r.title == "本机装的不是本安装器的版本"
      and "上次的更新没有安装完成" in r.body and "另一条产品线" not in r.body,
      "check_update：已装为本线但字节不同 → 仍是「本机装的不是本安装器的版本」")

# (c) 已装的加载项读不出（不是 zip）→ 中性文案，两种可能并列
def _not_a_zip(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(b"not a zip")
    return p
r, q = _run_check_with_installed(_not_a_zip)
check(r.kind == sa.PARTIAL and r.code == 20 and "读不出已装的是哪条产品线" in r.body
      and "上次的更新没有安装完成" in r.body and "别的产品线" in r.body,
      "check_update：已装加载项读不出 → 中性文案并列两种可能")

# (a4) 读不出已装的是哪条线 + 清单更高（2026-12-09 oracle C-02）→ 标题仍是「发现新版本」（界面据此显示
#      「一键更新」），但正文必须单独一行「换线提示：」讲清「一键更新会把本机换成本安装器这条线的版本：
#      可能是换线，也可能是换版本」，hint 也不能只说「一键更新即可自动下载并安装」。
r, q = _run_check_with_installed(_not_a_zip, manifest_version="1.4.5")
check(r.kind == sa.PARTIAL and r.code == 20 and r.title == "发现新版本 v1.4.5",
      "check_update：读不出哪条线 + 清单更高 → PARTIAL / 20 / 标题「发现新版本 v1.4.5」")
_a4 = [ln for ln in r.body.splitlines() if ln.startswith("换线提示：")]
check(len(_a4) == 1 and "读不出已装的是哪条产品线" in _a4[0] and "2.0 线" in _a4[0]
      and "换线而不是原线升级" in _a4[0] and "换回旧版本" in _a4[0],
      "check_update：读不出哪条线 + 清单更高 → 正文单独一行「换线提示：」说明读不出哪条线、两种可能都讲")
check("换线" in r.hint and "2.0 线" in r.hint and "v1.4.5" in r.hint
      and r.hint != "点「一键更新」即可自动下载并安装",
      "check_update：读不出哪条线 + 清单更高 → hint 写明换成哪条线的哪个版本，不再只说「一键更新即可」")
check(any("换线提示：" in str(x) for x in q.lines),
      "check_update：读不出哪条线 + 清单更高 → 换线提示写进日志（功能区入口只看日志）")
_r, _q = _run_check_with_installed(_not_a_zip, manifest_version="1.4.5",
                                    extra={"notes_url": "https://example.com/notes"})
check(all(any(ln.startswith(pfx) for ln in _r.body.splitlines()) for pfx in ("换线提示：", "发布说明：")),
      "check_update：读不出哪条线 + 清单更高 + 带发布说明 → 「换线提示：」与「发布说明：」各占一行共存")

# ---------------- 2.0 第八轮（2026-12-08）：安装器副本 + 功能区「检查更新」入口 ----------------
# 约定：副本 = %LOCALAPPDATA%\Programs\AttachLink\AttachLinkSetup.exe；安装成功后放置 / 刷新，卸载时删除；
# 运行中的 exe 删不掉但可以改名 → 改成独一无二的名字，交给隐藏 cmd 在它退出后删除（只删那个名字）。
# 全部打到临时目录：真函数一律显式传 target_path，_local_appdata 只在 mock 里指向临时目录；Tk 窗口一律 withdraw。
import re as _re
import time as _time


def _wf(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def _rf(path):
    with open(path, "rb") as fh:
        return fh.read()


def _gone(path, seconds):
    deadline = _time.time() + seconds
    while _time.time() < deadline and os.path.exists(path):
        _time.sleep(0.2)
    return not os.path.exists(path)


# 从这里起换回真函数（上面的全局打桩只保护既有用例）；真函数一律显式传 target_path，打到临时目录
sa.install_installer_copy, sa.uninstall_installer_copy = _real_install_copy, _real_uninstall_copy

# 本节的日志一律不落盘：不往用户真实的 %TEMP%\AttachLinkSetup.log 追加测试行（setup_gui 按名字另有一份绑定，两个都打掉）
sa.append_log_file = lambda text: None
sg.append_log_file = lambda text: None


# (a) 路径与约定（与功能区模块 src\AttachLinkUpdate.bas 对表）
with tempfile.TemporaryDirectory() as d:
    base = os.path.join(d, "Local")
    p = sa.installer_copy_path(base)
    check(p == os.path.join(base, "Programs", "AttachLink", "AttachLinkSetup.exe"),
          "installer_copy_path：固定在 …\\Programs\\AttachLink\\AttachLinkSetup.exe")
check(sa.RIBBON_CHECK_MODE == "/ribbon-check-update"
      and sa.RELEASES_URL == "https://github.com/jasonisbrave/attachlink/releases"
      and sa.INSTALLER_COPY_EXE_NAME == "AttachLinkSetup.exe" and sa.is_frozen() is False,
      "安装器副本：参数 / 发布页地址 / 文件名约定；源码运行时 is_frozen() 为 False")
_vba_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "AttachLinkUpdate.bas")
if os.path.isfile(_vba_path):
    _vba = open(_vba_path, encoding="utf-8").read()
    check(bool(_re.search(r'CHECK_ARG\s+As String\s*=\s*"/ribbon-check-update"', _vba))
          and bool(_re.search(r'INSTALLER_NAME\s+As String\s*=\s*"AttachLinkSetup\.exe"', _vba))
          and bool(_re.search(r'INSTALLER_DIR\s+As String\s*=\s*"\\Programs\\AttachLink"', _vba)),
          "安装器副本：功能区模块 AttachLinkUpdate.bas 的参数名与副本路径和安装器这一侧一致")
else:
    check(False, "安装器副本：找不到 src\\AttachLinkUpdate.bas，无法对表功能区那一侧的约定")

# (b) 清理残留：只认预期位置与两个固定前缀；副本不在才连日志、空目录一起清
with tempfile.TemporaryDirectory() as d:
    base = os.path.join(d, "Local")
    folder = os.path.join(base, "Programs", "AttachLink")
    os.makedirs(folder)
    other = os.path.join(d, "elsewhere")
    junk_other = _wf(os.path.join(other, "AttachLinkSetup.exe.bak-123"))
    with mock.patch.object(sa, "_local_appdata", lambda: base):
        check(sa._sweep_copy_dir(other) == 0 and os.path.exists(junk_other),
              "_sweep_copy_dir：不是预期位置的目录不动")
        check(sa._sweep_copy_dir(os.path.join(d, "no-such-dir")) == 0, "_sweep_copy_dir：目录不存在 → 0")
        stale = [_wf(os.path.join(folder, n)) for n in ("AttachLinkSetup.exe.bak-abc", "AttachLinkSetup.exe.remove-me-1-abcd")]
        keep = _wf(os.path.join(folder, "other.txt"), b"keep")
        logf = _wf(os.path.join(folder, "AttachLinkSetup.log"), b"log")
        n = sa._sweep_copy_dir(folder)
        check(n == 3 and not any(os.path.exists(f) for f in stale) and not os.path.exists(logf)
              and os.path.exists(keep) and os.path.isdir(folder),
              "_sweep_copy_dir：预期位置 → 清 .bak-* / .remove-me-*；副本不在 → 连日志一起清；别的文件和目录保留")
        copy_path = _wf(os.path.join(folder, "AttachLinkSetup.exe"), b"me")
        _wf(logf, b"log")
        _wf(stale[0], b"x")
        check(sa._sweep_copy_dir(folder) == 1 and os.path.exists(logf) and os.path.exists(copy_path),
              "_sweep_copy_dir：副本还在 → 日志快照保留，只清残留文件")

    # (c) 放置 / 刷新副本（只在发布版下进行；源码运行不动磁盘）
    me = _wf(os.path.join(d, "download", "AttachLinkSetup.exe"), b"ME-V1")
    q = Q()
    res = sa.install_installer_copy(q, running_exe=me, target_path=copy_path)
    check(res["status"] == "not-frozen" and res["ok"] is False and _rf(copy_path) == b"me",
          "install_installer_copy：源码运行 → not-frozen，不往磁盘写")
    check(any("源码运行" in str(x) for x in q.lines), "install_installer_copy：源码运行也记一行日志")
    with mock.patch.object(sa, "is_frozen", lambda: True), mock.patch.object(sa, "_local_appdata", lambda: base):
        q = Q()
        res = sa.install_installer_copy(q, running_exe=me, target_path=copy_path)
        check(res["ok"] is True and res["status"] == "installed" and _rf(copy_path) == b"ME-V1",
              "install_installer_copy：发布版 → 把本安装器复制到副本位置（installed）")
        check(any("已放置 / 更新" in str(x) and copy_path in str(x) and "检查更新" in str(x) for x in q.lines),
              "install_installer_copy：日志写明副本位置与用途（功能区「检查更新」）")
        _wf(me, b"ME-V2")
        res = sa.install_installer_copy(Q(), running_exe=me, target_path=copy_path)
        check(res["ok"] is True and res["status"] == "installed" and _rf(copy_path) == b"ME-V2",
              "install_installer_copy：覆盖安装 → 副本刷新成新内容（旧副本不留下）")
        res = sa.install_installer_copy(Q(), running_exe=copy_path, target_path=copy_path)
        check(res["ok"] is True and res["status"] == "same" and _rf(copy_path) == b"ME-V2",
              "install_installer_copy：本安装器就是副本 → same，不自己复制自己")
        base2 = os.path.join(d, "Local2")
        _wf(os.path.join(base2, "Programs", "AttachLink"), b"not-a-dir")     # 目标目录被同名文件挡住
        q = Q()
        res = sa.install_installer_copy(q, running_exe=me, target_path=sa.installer_copy_path(base2))
        check(res["ok"] is False and res["status"] == "failed" and any("不影响安装结果" in str(x) for x in q.lines),
              "install_installer_copy：放不下 → failed 只记一行，不抛异常")

    # (d) 卸载时删除副本
    with mock.patch.object(sa, "_local_appdata", lambda: base):
        try:
            os.remove(copy_path)
            _wf(stale[0], b"x")
            q = Q()
            res = sa.uninstall_installer_copy(q, target_path=copy_path)
            check(res["ok"] is True and res["status"] == "absent" and "顺手清理" in res["message"]
                  and not os.path.exists(stale[0]) and any("无需删除" in str(x) for x in q.lines),
                  "uninstall_installer_copy：本来没有副本 → absent，顺手清上次留下的文件")
            os.remove(keep)          # 目录里只剩副本 = 真实卸载时的样子（Re-Filing 已先一步移除）
            _wf(copy_path, b"OLD")
            q = Q()
            res = sa.uninstall_installer_copy(q, target_path=copy_path)
            check(res["ok"] is True and res["status"] == "removed" and not os.path.exists(copy_path)
                  and not os.path.exists(folder) and res["message"] == "安装器副本已删除",
                  "uninstall_installer_copy：副本没在运行 → removed，副本与空目录一起消失")
            # 本安装器就是副本（从功能区打开的窗口里点了卸载）：改名 + 交给后台删除；之后以改后的名字为准
            _wf(copy_path, b"ME")
            calls = []
            def _later(renamed, fld):
                calls.append((renamed, fld)); return True
            with mock.patch.object(sa, "_running_exe_for_copy", lambda: copy_path):
                q = Q()
                res = sa.uninstall_installer_copy(q, target_path=copy_path, delete_later=_later)
                check(res["status"] == "deferred" and res["ok"] is True and calls == [(res["path"], folder)],
                      "uninstall_installer_copy：本安装器就是副本 → deferred，把改名文件和目录交给后台删除")
                check(res["path"].startswith(copy_path + ".remove-me-") and os.path.exists(res["path"])
                      and not os.path.exists(copy_path) and _rf(res["path"]) == b"ME",
                      "uninstall_installer_copy：运行中的副本删不掉 → 改成独一无二的名字，内容不变")
                check("本安装器就是那份副本" in res["message"] and "自动删除" in res["message"]
                      and any(res["message"] in str(x) and res["path"] in str(x) for x in q.lines),
                      "uninstall_installer_copy：deferred 的说明写明原因、去向，并进日志")
            check(sa._RENAMED_SELF == res["path"] and sa._running_exe_for_copy() == res["path"],
                  "卸载后给自己改过名 → 之后「本安装器」以改后的名字为准")
            os.remove(res["path"])
            sa._RENAMED_SELF = None      # 下面换场景：本安装器不再是副本
            # 后台删除没安排上：如实说「已改名」，不说「自动删除」
            _wf(copy_path, b"ME")
            with mock.patch.object(sa, "_running_exe_for_copy", lambda: copy_path):
                res = sa.uninstall_installer_copy(Q(), target_path=copy_path, delete_later=lambda r, f: False)
                check(res["status"] == "deferred" and res["ok"] is False and "自动删除" not in res["message"]
                      and "已改名" in res["message"],
                      "uninstall_installer_copy：后台删除没安排上 → ok=False，说明里不承诺自动删除")
                os.remove(res["path"])
                _wf(copy_path, b"ME")
                def _boom_later(r, f):
                    raise OSError("spawn failed")
                res = sa.uninstall_installer_copy(Q(), target_path=copy_path, delete_later=_boom_later)
                check(res["status"] == "deferred" and res["ok"] is False and "安排自动删除时出错" in res["message"],
                      "uninstall_installer_copy：后台删除启动出错 → ok=False，说明里带原因和手动删除提示")
                os.remove(res["path"])
            # 副本被别的进程开着（另一个「检查更新」窗口）：删不掉 → 同样改名 + 后台删除；自己不受影响
            _wf(copy_path, b"OTHER")
            with mock.patch.object(sa, "_RENAMED_SELF", None):
                with mock.patch.object(sa.os, "remove", side_effect=PermissionError(13, "in use")):
                    res = sa.uninstall_installer_copy(Q(), target_path=copy_path, delete_later=_later)
                check(res["status"] == "deferred" and "正在使用" in res["message"] and sa._RENAMED_SELF is None
                      and calls[-1] == (res["path"], folder),
                      "uninstall_installer_copy：副本正被别的窗口使用 → deferred（正在使用），不算到自己头上")
            os.remove(res["path"])
            # 不是文件（同名文件夹）：不动，如实记 failed
            os.makedirs(copy_path)
            q = Q()
            res = sa.uninstall_installer_copy(q, target_path=copy_path)
            check(res["status"] == "failed" and os.path.isdir(copy_path) and any("不是文件" in str(x) for x in q.lines),
                  "uninstall_installer_copy：副本位置是个文件夹 → 不按副本处理，只记一行")
            os.rmdir(copy_path)
        finally:
            sa._RENAMED_SELF = None

# (e) 后台删除：命令行文本 + 真实 cmd 的行为（隐藏窗口；被占用就等，解除后删；到期放手）
with tempfile.TemporaryDirectory() as d:
    folder = os.path.join(d, "Prog", "AttachLink")
    copy_path = os.path.join(folder, "AttachLinkSetup.exe")
    log_path = os.path.join(folder, "AttachLinkSetup.log")
    rn = os.path.join(folder, "AttachLinkSetup.exe.remove-me-1-unit")
    cmd = sa._delete_later_command(rn, folder)
    check(cmd.startswith("cmd.exe /d /c ") and f"in (1,1,{sa._DELETE_LATER_SECONDS // 2})" in cmd
          and f'"{rn}"' in cmd and f'"{copy_path}"' in cmd and f'"{log_path}"' in cmd and f'rd "{folder}"' in cmd,
          "后台删除命令：cmd /d /c + 轮次上限 + 只认改名文件 / 副本 / 日志 / 目录这几个固定路径")
    # e1 被占用：等到解除再删；副本不在 → 连日志和空目录一起清
    _wf(rn, b"renamed")
    _wf(log_path, b"log")
    fh = open(rn, "rb")          # 独占句柄 = 正在运行的 exe（删不掉）
    try:
        with mock.patch.object(sa, "_DELETE_LATER_SECONDS", 60):
            check(sa._spawn_delete_later(rn, folder) is True, "后台删除：隐藏 cmd 启动成功（返回 True）")
            _time.sleep(3.5)
            check(os.path.exists(rn), "后台删除：文件还被占用时不删、继续等")
            fh.close()
            check(_gone(rn, 20), "后台删除：占用解除后删掉改名文件")
            _took = _time.time()
            check(_gone(folder, 20), "后台删除：副本不在 → 连日志快照和空目录一起清")
            print(f"info: 后台删除（60 秒上限）从文件删掉到目录清掉用了 {_time.time() - _took:.1f} 秒")
    finally:
        if not fh.closed:
            fh.close()
    # e2 副本还在（卸载后又装了一次）：只删改名文件，副本和目录都留着
    folder2 = os.path.join(d, "Prog2", "AttachLink")
    copy2 = _wf(os.path.join(folder2, "AttachLinkSetup.exe"), b"new")
    rn2 = _wf(os.path.join(folder2, "AttachLinkSetup.exe.remove-me-2-unit"), b"r")
    with mock.patch.object(sa, "_DELETE_LATER_SECONDS", 8):
        check(sa._spawn_delete_later(rn2, folder2) is True, "后台删除：第二个实例启动成功")
        check(_gone(rn2, 20), "后台删除：没被占用的改名文件很快删掉")
        _time.sleep(1.5)
        check(os.path.exists(copy2) and os.path.isdir(folder2),
              "后台删除：副本还在 → 只删改名文件，新放的副本和目录不动")
    # e3 一直被占用：到期放手退出，不会无限挂着
    folder3 = os.path.join(d, "Prog3", "AttachLink")
    rn3 = _wf(os.path.join(folder3, "AttachLinkSetup.exe.remove-me-3-unit"), b"r")
    fh3 = open(rn3, "rb")
    try:
        with mock.patch.object(sa, "_DELETE_LATER_SECONDS", 8):
            sa._spawn_delete_later(rn3, folder3)
            _time.sleep(12)
            check(os.path.exists(rn3), "后台删除：到期仍被占用 → 文件保留")
            fh3.close()
            _time.sleep(3)
            check(os.path.exists(rn3), "后台删除：到期已放手退出（之后解锁也不会再被删）")
    finally:
        if not fh3.closed:
            fh3.close()

# (f) 功能区入口的检查动作：结果原样返回；多几行说明；失败给发布页
saved_f = (sa.check_update, sa.is_elevated)
try:
    for kind, code, title in ((sa.OK, 0, "已是最新版本"), (sa.PARTIAL, 20, "发现新版本 v9.9.9"),
                              (sa.FAIL, 21, "检查更新失败")):
        rec = _Recorder(sa.ActionResult(kind, code, title, "body"))
        sa.check_update = rec
        sa.is_elevated = lambda: False
        q = Q()
        res = sa.ribbon_check_update(q, "https://m/", "http://127.0.0.1:9/j")
        txt = "".join(q.lines)
        check(res.kind == kind and res.code == code and res.title == title
              and rec.calls and rec.calls[0][0][1:] == ("https://m/", "http://127.0.0.1:9/j"),
              f"ribbon_check_update：{title} → 结果原样返回（退出码 {code}），附加参数透传")
        check(bool(q.lines) and q.lines[0].startswith("这是从 Excel 功能区「检查更新」打开的窗口"),
              f"ribbon_check_update：{title} → 日志第一行说明这是功能区打开的窗口")
        check((sa.RELEASES_URL in txt) == (kind == sa.FAIL),
              f"ribbon_check_update：{title} → {'失败时给出发布页地址' if kind == sa.FAIL else '不失败不给发布页地址'}")
        check("管理员身份运行" not in txt, f"ribbon_check_update：{title} → 普通权限不加管理员提示")
    sa.is_elevated = lambda: True
    q = Q()
    sa.ribbon_check_update(q)
    txt = "".join(q.lines)
    check("管理员身份运行" in txt and sa.installer_copy_path() in txt and "普通桌面" in txt,
          "ribbon_check_update：Excel 以管理员身份运行 → 提示到普通桌面重新运行，并给出副本的实际路径")
finally:
    sa.check_update, sa.is_elevated = saved_f

# (g) 命令行 /ribbon-check-update --silent：退出码同 /check-update，附加参数透传
saved_g = (sa.ribbon_check_update, sa.save_log_beside_exe, sa.append_log_file)
try:
    sa.save_log_beside_exe = lambda *a, **k: ""   # 不往源码目录写日志快照
    sa.append_log_file = lambda text: None        # 不往用户真实的 %TEMP%\AttachLinkSetup.log 追加测试行
    rec = _Recorder(sa.ActionResult(sa.OK, 0, "已是最新版本", "…"))
    sa.ribbon_check_update = rec
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/ribbon-check-update"]):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sa.run_cli("/ribbon-check-update")
    check(code == 0 and rec.calls and rec.calls[0][0][1:] == (None, None),
          "run_cli：/ribbon-check-update → 退出码 0，附加参数缺省为 None")
    with mock.patch.object(_sys, "argv", ["setup_gui.py", "/ribbon-check-update", "--mirror", "https://m/",
                                          "--manifest-url", "http://127.0.0.1:9/j"]):
        with contextlib.redirect_stdout(io.StringIO()):
            sa.run_cli("/ribbon-check-update")
    check(rec.calls[-1][0][1:] == ("https://m/", "http://127.0.0.1:9/j"),
          "run_cli：/ribbon-check-update 的 --mirror / --manifest-url 透传")
    for kind, code, title in ((sa.PARTIAL, 20, "发现新版本 v9.9.9"), (sa.FAIL, 21, "检查更新失败")):
        rec.ret = sa.ActionResult(kind, code, title, "…")
        with mock.patch.object(_sys, "argv", ["setup_gui.py", "/ribbon-check-update"]):
            with contextlib.redirect_stdout(io.StringIO()):
                got = sa.run_cli("/ribbon-check-update")
        check(got == code, f"run_cli：/ribbon-check-update {title} → 退出码 {code}")
finally:
    sa.ribbon_check_update, sa.save_log_beside_exe, sa.append_log_file = saved_g

# (h) 启动分流：/ribbon-check-update 开窗口（退出码 = 检查结果）；带 --silent 走命令行；其它启动不变
class _FakeApp:
    last = None
    exit_code = 0
    def __init__(self, handoff=None, autostart_install=False, ribbon_check=False):
        self.handoff, self.autostart_install, self.ribbon_check = handoff, autostart_install, ribbon_check
        _FakeApp.last = self
    def run(self):
        return _FakeApp.exit_code

def _main(argv):
    with mock.patch.object(_sys, "argv", argv):
        try:
            sg.main()
            return "no-exit"
        except SystemExit as e:
            return e.code

saved_h = (sg.App, sg.handle_update_handoff, sg.run_cli)
try:
    hand = {"attempted": True, "ok": True, "message": "m", "old_exe": "o", "status": "replaced", "backup": None}
    sg.handle_update_handoff = lambda: hand
    sg.App = _FakeApp
    _FakeApp.exit_code = 20
    check(_main(["AttachLinkSetup.exe", "/ribbon-check-update"]) == 20
          and _FakeApp.last.ribbon_check is True and _FakeApp.last.handoff is hand
          and _FakeApp.last.autostart_install is False,
          "main：/ribbon-check-update → 功能区窗口模式（先做交接自检），退出码取关窗时的检查结果")
    check(_main(["AttachLinkSetup.exe", "/RIBBON-CHECK-UPDATE", "--manifest-url", "http://127.0.0.1:9/j"]) == 20
          and _FakeApp.last.ribbon_check is True,
          "main：参数不分大小写；带 --manifest-url 仍开窗口")
    rec_cli = _Recorder(21)
    sg.run_cli = rec_cli
    check(_main(["AttachLinkSetup.exe", "/ribbon-check-update", "--silent"]) == 21
          and rec_cli.calls and rec_cli.calls[0][0] == ("/ribbon-check-update",),
          "main：/ribbon-check-update --silent → 走命令行，不开窗口")
    check(_main(["AttachLinkSetup.exe", "/ribbon-check-update", "--SILENT"]) == 21,
          "main：--silent 不分大小写")
    rec_cli.calls.clear()
    _FakeApp.exit_code = 0
    check(_main(["AttachLinkSetup.exe"]) == "no-exit" and _FakeApp.last.ribbon_check is False
          and _FakeApp.last.autostart_install is False and _FakeApp.last.handoff is hand and not rec_cli.calls,
          "main：普通启动不变（不传功能区标记）")
    _main(["AttachLinkSetup.exe", "--autostart-install"])
    check(_FakeApp.last.autostart_install is True and _FakeApp.last.ribbon_check is False,
          "main：--autostart-install 的交接启动不变")
    check(_main(["AttachLinkSetup.exe", "/check-update"]) == 21
          and rec_cli.calls and rec_cli.calls[-1][0] == ("/check-update",),
          "main：/check-update 仍走命令行")
finally:
    sg.App, sg.handle_update_handoff, sg.run_cli = saved_h

# (i) 窗口逻辑（Tk 根窗口一律 withdraw，不上桌面）
class _HiddenRoot(sg.tk.Tk):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.withdraw()

saved_i = (sg.tk.Tk, sg.save_gui_log_snapshot, sa.check_update)
apps = []
snap_calls = []
try:
    sg.tk.Tk = _HiddenRoot
    sg.save_gui_log_snapshot = lambda text, *a, **k: snap_calls.append(text)
    app = sg.App(handoff=None, ribbon_check=True)
    apps.append(app)
    check("（从功能区打开）" in app.root.title() and app.ribbon_check is True and app.ribbon_exit_code is None,
          "App（功能区模式）：标题注明「从功能区打开」，退出码初始为空")
    _after = app.root.tk.call("after", "info")
    _scripts = [app.root.tk.call("after", "info", i)[0] for i in _after]
    check(any("act_check_update" in s for s in _scripts) and any("_drain_queue" in s for s in _scripts),
          "App（功能区模式）：已排定「打开后自动检查」，队列轮询照常")
    plain = sg.App(handoff=None)
    apps.append(plain)
    _scripts_plain = [plain.root.tk.call("after", "info", i)[0] for i in plain.root.tk.call("after", "info")]
    check(not any("act_check_update" in s for s in _scripts_plain) and "（从功能区打开）" not in plain.root.title(),
          "App（普通启动）：不自动检查，标题不变")
    _ok = sa.ActionResult(sa.OK, 0, "已是最新版本", "当前版本 v1 已是最新。")
    _new = sa.ActionResult(sa.PARTIAL, 20, "发现新版本 v9.9.9", "最新版本为 v9.9.9（当前 v1）。", "点「一键更新」即可自动下载并安装")
    _bad = sa.ActionResult(sa.FAIL, 21, "检查更新失败", "未能获取最新版本信息。", "可稍后重试")
    for result, want in ((_ok, 0), (_new, 20), (_bad, 21)):
        a = sg.App(handoff=None, ribbon_check=True)
        apps.append(a)
        a.root.mainloop = lambda: None
        a._finish_check(result)
        check(a.ribbon_exit_code == want and a.run() == want and a.status.cget("text").startswith(("✓ " if want == 0 else "⚠ ")),
              f"App（功能区模式）：{result.title} → 退出码 {want}，状态栏照常显示结果")
    a = sg.App(handoff=None, ribbon_check=True)
    apps.append(a)
    a._finish_check(_bad)
    _log_bad = a.logbox.get("1.0", "end-1c")
    check("检查更新失败" in _log_bad and sa.RELEASES_URL in _log_bad and "可稍后重试" in _log_bad,
          "App（功能区模式）：检查失败 → 日志里写明原因、建议和发布页地址")
    a = sg.App(handoff=None, ribbon_check=True)
    apps.append(a)
    a._finish_check(_new)
    check("一键更新" in a.logbox.get("1.0", "end-1c") and "先保存并关闭 Excel" in a.logbox.get("1.0", "end-1c"),
          "App（功能区模式）：有新版本 → 日志里说明怎么更新（先保存并关闭 Excel）")
    plain._finish_check(_new)
    check(plain.ribbon_exit_code is None, "App（普通启动）：检查结果不产生退出码")
    # 关窗：功能区窗口空闲时直接关并存日志快照
    a = sg.App(handoff=None, ribbon_check=True)
    apps.append(a)
    destroyed = []
    a.root.destroy = lambda: destroyed.append(1)
    n0 = len(snap_calls)
    a._on_close()
    check(destroyed == [1] and len(snap_calls) == n0 + 1, "App（功能区模式）：空闲时关窗 → 直接关，并留日志快照")
    destroyed2 = []
    plain.root.destroy = lambda: destroyed2.append(1)
    n1 = len(snap_calls)
    plain._on_close()
    check(destroyed2 == [1] and len(snap_calls) == n1, "App（普通启动）：空闲时关窗行为不变（直接关）")
    # 检查进行中关窗：功能区窗口允许中断（退出码 21）；普通窗口照旧拒绝
    class _Alive:
        def is_alive(self):
            return True

    a = sg.App(handoff=None, ribbon_check=True)
    apps.append(a)
    a.worker = _Alive()
    a.current_action = "check_update"
    destroyed = []
    a.root.destroy = lambda: destroyed.append(1)
    warns = []
    with mock.patch.object(sg.messagebox, "showwarning", lambda *ar, **kw: warns.append(ar)):
        a._on_close()
        check(destroyed == [1] and a.ribbon_exit_code == 21 and not warns,
              "App（功能区模式）：检查进行中关窗 → 允许（退出码 21），不弹「正在进行」")
        plain.worker = _Alive()
        plain.current_action = "check_update"
        destroyed2 = []
        plain.root.destroy = lambda: destroyed2.append(1)
        plain._on_close()
        check(not destroyed2 and len(warns) == 1, "App（普通启动）：检查进行中关窗 → 照旧弹窗拒绝")
        # 功能区窗口里点了安装 / 更新：同样拒绝半途关窗
        for action in ("install_all", "apply_update", "uninstall"):
            a.worker = _Alive()
            a.current_action = action
            a.root.destroy = lambda: destroyed.append(9)
            before = len(destroyed)
            a._on_close()
            check(len(destroyed) == before and len(warns) == 2,
                  f"App（功能区模式）：{action} 进行中关窗 → 拒绝半途关窗")
            warns.pop()
        a.worker = None
        a.current_action = ""
finally:
    sg.tk.Tk, sg.save_gui_log_snapshot, sa.check_update = saved_i
    for _a in apps:
        try:
            _a.root.__dict__.pop("destroy", None)
            _a.root.destroy()
        except Exception:
            pass

# (j) 接线：安装成功 → 放置副本；卸载成功 → 删除副本；失败不碰；副本步骤出问题不改结论
saved_j = (sa.install_installer_copy, sa.uninstall_installer_copy)
try:
    calls = []
    def _rec_install(outq, *a, **k):
        calls.append("install")
        return {"ok": True, "status": "installed", "path": "X", "message": "已放置 / 更新"}
    def _rec_uninstall(status, message):
        def stub(outq, *a, **k):
            calls.append("uninstall")
            return {"ok": True, "status": status, "path": "X", "message": message}
        return stub
    def _boom(outq, *a, **k):
        raise RuntimeError("boom")
    sa.install_installer_copy, sa.uninstall_installer_copy = _rec_install, _rec_uninstall("absent", "本机没有安装器副本")
    r, q = run(sa.install_all, [("S", 0), ("E", 0)])
    check(calls == ["install"] and r.kind == sa.OK and r.code == 0, "一键安装成功 → 放置安装器副本一次，结论不变")
    calls.clear()
    r, q = run(sa.standard_install, [("S", 0)])
    check(calls == ["install"] and r.kind == sa.OK and r.code == 0 and "安装器副本" not in r.dialog_text("X"),
          "仅安装加载项成功 → 也放置安装器副本一次，结果正文不加话")
    calls.clear()
    r, q = run(sa.standard_install, [("S", 2)])
    check(not calls and r.code == 2, "安装失败（Excel 在运行）→ 不碰安装器副本")
    sa.install_installer_copy = _boom
    r, q = run(sa.standard_install, [("S", 0)])
    check(r.kind == sa.OK and r.code == 0 and any("不影响安装结果" in str(x) for x in q.lines),
          "放置副本时出异常 → 只记一行，安装结论不变")
    sa.install_installer_copy = _rec_install
    calls.clear()
    sa.uninstall_installer_copy = _rec_uninstall("removed", "安装器副本已删除")
    r, q = run(sa.uninstall, [("S", 0)])
    check(calls == ["uninstall"] and r.kind == sa.OK and r.code == 0 and "安装器副本已删除" in r.body,
          "卸载成功 → 删除安装器副本一次，正文如实写明")
    sa.uninstall_installer_copy = _rec_uninstall("deferred", "本安装器就是那份副本，正在运行、现在删不掉：已改名，它关闭后自动删除")
    r, q = run(sa.uninstall, [("S", 0)])
    check("它关闭后自动删除" in r.body and r.code == 0, "卸载成功（本安装器就是副本）→ 正文说明改名文件会自动删除")
    sa.uninstall_installer_copy = _rec_uninstall("absent", "本机没有安装器副本")
    r, q = run(sa.uninstall, [("S", 0)])
    check("安装器副本" not in r.body and r.code == 0, "卸载成功（本来没有副本）→ 正文不加话")
    calls.clear()
    r, q = run(sa.uninstall, [("S", 8)])
    check(not calls and r.code == 8, "卸载有残留（exit 8）→ 不碰安装器副本")
    sa.uninstall_installer_copy = _boom
    r, q = run(sa.uninstall, [("S", 0)])
    check(r.kind == sa.OK and r.code == 0 and any("不影响卸载结果" in str(x) for x in q.lines),
          "删除副本时出异常 → 只记一行，卸载结论不变")
finally:
    sa.install_installer_copy, sa.uninstall_installer_copy = saved_j

# (k) 网络标记（Zone.Identifier）：用户从网上下载的安装器带着它。功能区「检查更新」是经 ShellExecute 启动副本的，
#     副本若带着网络标记，就可能每次都被「Windows 已保护你的电脑」拦一下。副本必须是逐字节复制（只写主数据流）。
import ctypes as _ctypes
import inspect as _inspect
import shutil as _shutil
from ctypes import wintypes as _wt


class _WIN32_FIND_STREAM_DATA(_ctypes.Structure):
    _fields_ = [("StreamSize", _ctypes.c_longlong), ("cStreamName", _ctypes.c_wchar * 296)]


def _streams(path):
    """枚举文件的 NTFS 数据流名（'::$DATA'、':Zone.Identifier:$DATA' …）；读不了返回空表。"""
    k32 = _ctypes.WinDLL("kernel32", use_last_error=True)
    k32.FindFirstStreamW.argtypes = [_wt.LPCWSTR, _ctypes.c_int, _ctypes.POINTER(_WIN32_FIND_STREAM_DATA), _wt.DWORD]
    k32.FindFirstStreamW.restype = _wt.HANDLE
    k32.FindNextStreamW.argtypes = [_wt.HANDLE, _ctypes.POINTER(_WIN32_FIND_STREAM_DATA)]
    k32.FindNextStreamW.restype = _ctypes.c_int
    k32.FindClose.argtypes = [_wt.HANDLE]
    data = _WIN32_FIND_STREAM_DATA()
    handle = k32.FindFirstStreamW(path, 0, _ctypes.byref(data), 0)      # 0 = FindStreamInfoStandard
    if handle is None or handle in (-1, 0xFFFFFFFFFFFFFFFF):
        return []
    names = []
    try:
        while True:
            names.append(str(data.cStreamName))
            if not k32.FindNextStreamW(handle, _ctypes.byref(data)):
                break
    finally:
        k32.FindClose(handle)
    return names


def _has_motw(path):
    return any(s.startswith(":Zone.Identifier") for s in _streams(path))


with tempfile.TemporaryDirectory() as d:
    me = _wf(os.path.join(d, "download", "AttachLinkSetup.exe"), b"ME-MOTW")
    with open(me + ":Zone.Identifier", "wb") as f:
        f.write(b"[ZoneTransfer]\r\nZoneId=3")
    check(_has_motw(me) and "::$DATA" in _streams(me),
          "网络标记：测试用的源文件带着 Zone.Identifier（前提；这台机器的临时目录不支持数据流时这条会失败）")
    base = os.path.join(d, "Local")
    copy_path = sa.installer_copy_path(base)
    with mock.patch.object(sa, "is_frozen", lambda: True), mock.patch.object(sa, "_local_appdata", lambda: base):
        res = sa.install_installer_copy(Q(), running_exe=me, target_path=copy_path)
    check(res["ok"] is True and res["status"] == "installed" and _rf(copy_path) == b"ME-MOTW",
          "网络标记：带标记的源文件照样能放置副本（内容逐字节相同）")
    check(not _has_motw(copy_path) and _streams(copy_path) == ["::$DATA"],
          f"install_installer_copy：副本不带网络标记，只有主数据流（实际：{_streams(copy_path)}）")
    check(_has_motw(me), "网络标记：源文件自己的标记没被动（不去清用户下载目录里的文件）")
    c2 = os.path.join(d, "copy2.exe")
    _shutil.copy2(me, c2)
    if _sys.version_info >= (3, 14):
        check(_has_motw(c2), "对照：这台机器的 Python 上 shutil.copy2 会把网络标记一起带过去（所以副本那一段只能用 copyfile）")
    else:
        print("note: Python", _sys.version.split()[0], "上 copy2 没带网络标记；对照项跳过")
    os.makedirs(os.path.join(d, "ready"))
    tmp_ready, err = sa.setup_update._copy_self_ready(me, os.path.join(d, "ready"))
    check(tmp_ready is not None and err == "" and not _has_motw(tmp_ready),
          "_copy_self_ready：复制出来的临时文件不带网络标记")
    src_copy = (_inspect.getsource(sa.setup_update._copy_self_ready)
                + _inspect.getsource(sa.install_installer_copy))
    check("copyfile" in _inspect.getsource(sa.setup_update._copy_self_ready) and "copy2" not in src_copy
          and "CopyFile2" not in src_copy and "copystat" not in src_copy,
          "源码约束：放置副本只用 shutil.copyfile（逐字节），不换成 copy2 / CopyFile2 / copystat")

# ---- (l) 更新频道分离（2.0 第八轮第三段，2026-12-08）：清单尚未发布 / 拿到别的产品线的清单 ----
saved_l = _su.fetch_manifest
try:
    os.environ.pop("ATTACHLINK_UPDATE_MANIFEST_URL", None)
    check(_su.MANIFEST_URL == "https://github.com/jasonisbrave/attachlink/releases/download/latest-2.0/latest.json"
          and _su.PRODUCT_LINE == "2.0" and _su.EXPECTED_MAJOR == 2 and _su.CHANNEL_TAG == "latest-2.0",
          "更新频道：本安装器是 2.0 线，清单地址 = latest-2.0 通道版本下的 latest.json")
    note_20 = sa._not_published_note()
    check(note_20.startswith("说明：2.0 线的更新清单要等这条产品线的正式版发布后才会出现在 GitHub 的「latest-2.0」版本里")
          and "不代表安装器有问题" in note_20 and note_20.endswith(sa.RELEASES_URL),
          f"未发布说明（2.0 线）：写明等正式版发布、不是安装器的问题、附发布页（实际 {note_20!r}）")
    with mock.patch.object(_su, "PRODUCT_LINE", "1.x"), mock.patch.object(_su, "CHANNEL_TAG", None):
        note_1x = sa._not_published_note()
    check("1.x 线" in note_1x and "GitHub「最新版」里" in note_1x and "latest-2.0" not in note_1x,
          f"未发布说明（1.x 线）：说法随产品线常量变化（实际 {note_1x!r}）")

    def _np(mirror=None, log=print, manifest_url=None, current_version=None):
        err = _su.UpdateError("network", "获取更新清单失败，尝试过的地址：x")
        err.not_published = True
        raise err

    _su.fetch_manifest = _np
    with mock.patch.object(sa, "read_version", lambda: "2.0.0"):
        r, q = run(lambda q: sa.check_update(q), [])
    txt = "\n".join(str(x) for x in q.lines)
    check(r.kind == sa.FAIL and r.code == 21 and r.title == "检查更新失败" and "github.com/jasonisbrave/attachlink/releases" in r.hint,
          "check_update：清单尚未发布 → 仍是 FAIL / 21「检查更新失败」+ 手动下载提示")
    check(r.body == "未能获取最新版本信息（这条产品线的更新清单还没有发布）。",
          f"check_update：正文写明「这条产品线的更新清单还没有发布」（实际 {r.body!r}）")
    check("获取更新清单失败，尝试过的地址：x" in txt and note_20 in txt,
          "check_update：清单尚未发布 → 日志 = 失败原因 + 说明 + 发布页")
    with mock.patch.object(sa, "read_version", lambda: "2.0.0"):
        r2, q2 = run(lambda q: sa.ribbon_check_update(q), [])
    txt2 = "\n".join(str(x) for x in q2.lines)
    check(r2.kind == sa.FAIL and r2.code == 21 and note_20 in txt2 and "可手动到发布页查看和下载" in txt2,
          "ribbon_check_update：清单尚未发布 → 日志里有说明、发布页出现（说明行 + 原有的发布页一行）")

    def _cross(mirror=None, log=print, manifest_url=None, current_version=None):
        raise _su.UpdateError(
            "manifest",
            "获取更新清单失败，尝试过的地址：x：清单属于另一条产品线（channel=1.x，本安装器是 2.0 线），已忽略该清单")

    _su.fetch_manifest = _cross
    with mock.patch.object(sa, "read_version", lambda: "2.0.0"):
        r3, q3 = run(lambda q: sa.check_update(q), [])
    txt3 = "\n".join(str(x) for x in q3.lines)
    check(r3.kind == sa.FAIL and r3.code == 21 and r3.body == "未能获取最新版本信息。" and note_20 not in txt3
          and "清单属于另一条产品线（channel=1.x，本安装器是 2.0 线）" in txt3,
          "check_update：拿到的是别的产品线的清单 → 失败（不说「已是最新」），原因写进日志，不加「未发布」说明")

    def _plain(mirror=None, log=print, manifest_url=None, current_version=None):
        raise _su.UpdateError("network", "获取更新清单失败：…")

    _su.fetch_manifest = _plain
    with mock.patch.object(sa, "read_version", lambda: "2.0.0"):
        r4, q4 = run(lambda q: sa.check_update(q), [])
    check(r4.kind == sa.FAIL and r4.code == 21 and r4.body == "未能获取最新版本信息。"
          and note_20 not in "\n".join(str(x) for x in q4.lines),
          "check_update：普通网络失败 → 正文与日志不变（不带 not_published 标记就没有说明行）")

    # 静默入口的退出码：未发布仍是 21
    saved_m = (sa.check_update, sa.append_log_file, sa.save_log_beside_exe)
    try:
        os.environ.pop("ATTACHLINK_UPDATE_MANIFEST_URL", None)
        _su.fetch_manifest = _np
        _log_np = []
        buf = io.StringIO()
        with mock.patch.object(_sys, "argv", ["AttachLinkSetup.exe", "/ribbon-check-update", "--silent"]), \
             contextlib.redirect_stdout(buf), \
             mock.patch.object(sa, "append_log_file", _log_np.append), \
             mock.patch.object(sa, "save_log_beside_exe", lambda *a, **k: ""), \
             mock.patch.object(sa, "read_version", lambda: "2.0.0"):
            code_np = sa.run_cli("/ribbon-check-update")
        out_np = buf.getvalue()
        _logtxt = "\n".join(str(x) for x in _log_np)      # 静默队列每次 put 落一行
        check(code_np == 21 and note_20 in _logtxt and "获取更新清单失败，尝试过的地址：x" in _logtxt
              and "检查更新失败" in out_np and "退出码 21" in out_np,
              f"run_cli /ribbon-check-update --silent：清单未发布 → 退出码 21，日志含说明与发布页（实际 {code_np}；stdout={out_np!r}；log 尾={_logtxt[-300:]!r}）")
    finally:
        sa.check_update, sa.append_log_file, sa.save_log_beside_exe = saved_m
finally:
    _su.fetch_manifest = saved_l

# ---- (m) 安装前检查 + 旧版清理（2.0 第九轮，2026-12-08）----
# 真函数 + 假 _Probe + 临时目录：不读本机真实的注册表与计划任务，不碰真实的 %APPDATA% / %LOCALAPPDATA% / %ProgramFiles%。
_RealProbe = sa._Probe                                  # 真探测类（假探测的文件方法还用它查临时目录里的真文件）
_real_scan, _real_stop_rec = sa.scan_installed, sa.stop_testkit_recorder
_OR = sa._PRE_OFFICE_ROOT
_UX = _OR + r"\16.0\Excel"
_TL = _UX + r"\Security\Trusted Locations"
_TRUST_U = "%APPDATA%\\Microsoft\\AddIns\\"
_TRUST_M = "C:\\Program Files\\AttachLink\\"


def _reg_all(trust_u=_TRUST_U, trust_m=_TRUST_M):
    """「装过旧版」的注册表：他路径登记 3 条（其中 1 条是禁用形态）、库目录自身的登记 2 条、无关加载项 1 条、两级受信任位置"""
    return {
        ("HKCU", _OR): ["16.0", "Common"],
        ("HKLM", _OR): ["16.0"],
        ("HKCU", _UX + r"\Options"): [
            ("OPEN", r'"D:\old\AttachLink.xlam"'),
            ("OPEN1", '/A "E:\\x\\AttachLink.xlam"'),
            ("OPEN2", "C:\\Program Files\\Microsoft Office\\Root\\Office16\\EXCEL.EXE"),
            ("OPEN3", r'"C:\tools\Other.xlam"'),
            ("OPEN4", '"AttachLink.xlam"'),
            ("OPEN5", r'"%APPDATA%\Microsoft\AddIns\AttachLink.xlam"'),
        ],
        ("HKCU", _UX + r"\Add-in Manager"): [(r"F:\old2\AttachLink.xlam", "")],
        ("HKCU", _TL): ["AttachLink"],
        ("HKCU", _TL + r"\AttachLink"): [("Path", trust_u), ("Description", "x")],
        ("HKLM", _TL): ["AttachLink"],
        ("HKLM", _TL + r"\AttachLink"): [("Path", trust_m)],
    }


def _reg_fixed(env, trust_u=_TRUST_U, trust_m=None):
    """「装好之后」的注册表：只剩库目录自身的登记（没有他路径登记），两级受信任位置都指向临时机器上的预期路径"""
    reg = _reg_all(trust_u=trust_u, trust_m=(os.path.join(env["pw"], "AttachLink") + "\\" if trust_m is None else trust_m))
    reg[("HKCU", _UX + r"\Options")] = [("OPEN2", "x"), ("OPEN4", '"AttachLink.xlam"')]
    reg.pop(("HKCU", _UX + r"\Add-in Manager"), None)
    return reg


def _reg_user_fixed():
    """用户级已换好之后的注册表：只剩库目录自身的登记，没有他路径登记（机器级受信任位置与「装过旧版」时相同）"""
    reg = _reg_all()
    reg[("HKCU", _UX + r"\Options")] = [("OPEN2", "x"), ("OPEN4", '"AttachLink.xlam"')]
    reg.pop(("HKCU", _UX + r"\Add-in Manager"), None)
    return reg


def _wipe(env):
    """把临时机器上的 AttachLink 文件全部删掉（模拟「没装过」）——只动 _fake_machine 的临时目录之下的路径"""
    import shutil
    p = _paths(env)
    for f in (p["uxlam"], p["copy"]):
        if os.path.isfile(f):
            os.remove(f)
    for d in (p["mdir"], os.path.dirname(p["copy"])):
        shutil.rmtree(d, ignore_errors=True)


class _FakeProbe:
    """假探测：文件 / 目录查临时目录里的真文件；注册表、计划任务、记录器状态用给定的答案；raise_in 里的方法直接抛异常"""
    is_file = staticmethod(os.path.isfile)
    is_dir = staticmethod(os.path.isdir)

    def __init__(self, reg=None, task=False, recorder=("none", ""), raise_in=()):
        self.reg, self.task, self.rec, self.raise_in = (reg or {}), task, recorder, set(raise_in)

    def list_dir(self, path):
        return _RealProbe.list_dir(path)

    def reg_values(self, hive, path):
        if "reg_values" in self.raise_in:
            raise OSError("模拟注册表读不了")
        return [x for x in self.reg.get((hive, path), []) if isinstance(x, tuple)]

    def reg_subkeys(self, hive, path):
        if "reg_subkeys" in self.raise_in:
            raise OSError("模拟注册表读不了")
        return [x for x in self.reg.get((hive, path), []) if isinstance(x, str)]

    def task_exists(self, name):
        return self.task

    def recorder_status(self):
        return self.rec


def _put(path, data=b"OLD"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


@contextlib.contextmanager
def _fake_machine():
    """把路径全指到临时目录：APPDATA、ProgramFiles / ProgramW6432（环境变量）、%LOCALAPPDATA%（_local_appdata）、payload_dir、记录器候选目录"""
    with tempfile.TemporaryDirectory() as root:
        env = {"ro": os.path.join(root, "Roaming"), "la": os.path.join(root, "Local"),
               "pf": os.path.join(root, "PF"), "pw": os.path.join(root, "PF64"), "pay": os.path.join(root, "payload")}
        for k in ("ro", "la", "pf", "pw"):
            os.makedirs(env[k])
        os.makedirs(os.path.join(env["pay"], "dist"))
        os.makedirs(os.path.join(env["pay"], "scripts"))
        for n in ("AttachLink.xlam", "AttachLink.Watchdog.exe", "AttachLink.WatchdogLauncher.exe"):
            _put(os.path.join(env["pay"], "dist", n), b"NEW-" + n.encode())
        _put(os.path.join(env["pay"], "scripts", "watchdog.ps1"), b"NEW-watchdog.ps1")
        env["tk"] = os.path.join(env["la"], "AttachLink", "testkit")
        os.makedirs(env["tk"])
        # 2026-12-09 oracle D2-05：_machine_dir() 以 ProgramW6432 优先，沙箱必须同时重定向它，
        # 否则沙箱里解析出的是真实的 C:\Program Files\AttachLink。
        saved_env = {k: os.environ.get(k) for k in ("APPDATA", "ProgramFiles", "ProgramW6432")}
        os.environ["APPDATA"], os.environ["ProgramFiles"] = env["ro"], env["pf"]
        os.environ["ProgramW6432"] = env["pw"]
        saved_fn = (sa._local_appdata, sa.payload_dir, sa.testkit_candidates, sa._Probe)
        sa._local_appdata = lambda: env["la"]
        sa.payload_dir = lambda: env["pay"]
        sa.testkit_candidates = lambda: [env["tk"]]
        try:
            yield env
        finally:
            sa._local_appdata, sa.payload_dir, sa.testkit_candidates, sa._Probe = saved_fn
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def _paths(env):
    return {
        "uxlam": os.path.join(env["ro"], "Microsoft", "AddIns", "AttachLink.xlam"),
        "mdir": os.path.join(env["pw"], "AttachLink"),
        "copy": os.path.join(env["la"], "Programs", "AttachLink", "AttachLinkSetup.exe"),
    }


def _write_old(env):
    """临时机器上「装过旧版」：用户级加载项（旧内容）、机器级四个文件（旧内容）、安装器副本"""
    p = _paths(env)
    _put(p["uxlam"], b"OLD-user")
    for n in sa.PRE_MACHINE_FILES + sa.PRE_MACHINE_FILES_DEFAULT:
        _put(os.path.join(p["mdir"], n), b"OLD-" + n.encode())
    _put(p["copy"], b"OLD-setup")


def _write_new(env, user=True, machine=True):
    """临时机器上「已换成本包」：用户级（以及可选的机器级）文件内容 = payload"""
    p = _paths(env)
    if user:
        _put(p["uxlam"], b"NEW-AttachLink.xlam")
    if machine:
        for n in sa.PRE_MACHINE_FILES + sa.PRE_MACHINE_FILES_DEFAULT:
            _put(os.path.join(p["mdir"], n), b"NEW-" + n.encode())


def _txt(q):
    return "".join(str(x) for x in q.lines)


def _log_block(lines):
    """装完核对的结论在日志里应有的样子（与产品一致）：明细行先写（「· x」→「[安装检查] x」），
    结论行最后写（「■ 安装检查：X」→「[安装检查] X」），每行各自前面空一行"""
    def _one(ln):
        if ln.startswith("■ 安装检查："):
            ln = ln[len("■ 安装检查："):]
        elif ln.startswith("· "):
            ln = ln[2:]
        return "\n[安装检查] " + ln + "\n"

    details = [ln for ln in lines if not ln.startswith("■ 安装检查：")]
    concl = [ln for ln in lines if ln.startswith("■ 安装检查：")]
    return "".join(_one(ln) for ln in details + concl)


# (m.1) 扫描：装过旧版（八项全有）→ 逐项查到，顺序固定，不读版本号
with _fake_machine() as env:
    p = _paths(env)
    _write_old(env)
    probe = _FakeProbe(reg=_reg_all(), task=True, recorder=("running", env["tk"]))
    info = _real_scan(probe)
    check(list(info["found"]) == list(sa.PRE_ORDER) and info["notes"] == [] and info["recorder"] == ("running", env["tk"]),
          f"扫描：装过旧版（八项全有）→ 八项都查到、顺序固定、没有「无法确认」（实际 {list(info['found'])}）")
    check(info["found"][sa.PRE_USER_REG] == ["加载项登记指向其它路径：D:\\old\\AttachLink.xlam",
                                             "加载项登记指向其它路径：E:\\x\\AttachLink.xlam（已禁用形态）",
                                             "加载项登记指向其它路径：F:\\old2\\AttachLink.xlam"],
          f"扫描：他路径登记 = OPEN / OPENn 里的 3 条（禁用形态注明）；库目录自身的登记与无关加载项不算（实际 {info['found'][sa.PRE_USER_REG]}）")
    check(info["found"][sa.PRE_MACHINE_DIR] == ["机器级部署目录：" + p["mdir"] + "（AttachLink.xlam、watchdog.ps1、AttachLink.WatchdogLauncher.exe、AttachLink.Watchdog.exe）"]
          and info["found"][sa.PRE_MACHINE_TASK] == ["计划任务：AttachLink Watchdog"]
          and info["found"][sa.PRE_USER_TRUST] == ["用户级受信任位置：" + _TRUST_U]
          and info["found"][sa.PRE_MACHINE_TRUST] == ["机器级受信任位置：" + _TRUST_M]
          and info["found"][sa.PRE_INSTALLER_COPY] == ["安装器副本：" + p["copy"]]
          and info["found"][sa.PRE_USER_XLAM] == ["用户级加载项：" + p["uxlam"]]
          and info["found"][sa.PRE_TESTKIT] == ["测试记录器正在记录（" + env["tk"] + "）"],
          "扫描：各项明细文案（用户级加载项 / 机器级目录列出文件 / 计划任务 / 两级受信任位置 / 安装器副本 / 记录器）")
    q = Q()
    back = _real_pre_check(q, probe)
    lines = [str(x).strip() for x in q.lines]
    check(back == info and lines[0] == "安装检查：检测到已安装的 AttachLink（用户级加载项、指向其它路径的加载项登记、用户级受信任位置、"
          "机器级部署目录、计划任务、机器级受信任位置、安装器副本、正在记录的测试记录器）"
          "——不论版本，一律按旧版处理，先清除旧版留下的内容再安装。",
          f"安装前检查日志：开头一句汇总（列出查到的项 + 不论版本按旧版处理）（实际 {lines[0] if lines else None}）")
    check(lines[1] == "· 用户级加载项：" + p["uxlam"] and lines[2] == "· 加载项登记指向其它路径：D:\\old\\AttachLink.xlam"
          and lines[-1] == "· 测试记录器正在记录（" + env["tk"] + "）" and len(lines) == 11,
          f"安装前检查日志：其后逐项一行（八项共 10 行明细）（实际共 {len(lines)} 行）")
    check("版本号" not in _txt(q).replace("不论版本", "").replace("检测到的旧版内容", ""),
          "安装前检查日志：不读版本号、不做版本比较（日志里没有版本号）")

# (m.2) 扫描：没装过 → 「全新安装」
with _fake_machine() as env:
    probe = _FakeProbe()
    info = _real_scan(probe)
    q = Q()
    _real_pre_check(q, probe)
    lines = [str(x).strip() for x in q.lines]
    check(info["found"] == {} and info["notes"] == [] and lines == ["安装检查：本机没有安装过 AttachLink，按全新安装处理。"],
          f"安装前检查日志：一项都没有 → 只有一句「本机没有安装过 AttachLink，按全新安装处理。」（实际 {lines}）")
    q = Q()
    v = _real_post_verify(q, info, machine_deployed=True)
    check(v == {"lines": ["■ 安装检查：本机原先没有安装过 AttachLink，已按全新安装处理。"], "core": 0, "soft": 0,
                "machine_pending": False, "log_last": "[安装检查] 本机原先没有安装过 AttachLink，已按全新安装处理。"},
          f"装完核对：安装前没查到任何项 → 一行「已按全新安装处理」，不计问题（实际 {v}）")
    check(_txt(q) == "\n[安装检查] 本机原先没有安装过 AttachLink，已按全新安装处理。\n",
          f"装完核对日志：全新安装的这一行结论同时写进日志（前缀「[安装检查] 」，与正文逐字相同）（实际 {_txt(q)!r}）")
    check(_real_pre_clean(Q(), info) == [] and _real_pre_clean(Q(), None) == [],
          "旧版清理：没有记录器在记录（或检查没做成）→ 什么都不做")
    # 一项都没查到、但有几项没能确认 → 不说「没有安装过」，如实说没查到 + 几项无法确认（仍按全新安装处理）
    probe_u = _FakeProbe(task="查询出错（退出码 1）", recorder=("unknown", "退出码 1：xx"), raise_in={"reg_values", "reg_subkeys"})
    info_u = _real_scan(probe_u)
    q = Q()
    _real_pre_check(q, probe_u)
    lines = [str(x).strip() for x in q.lines]
    n_unc = len(info_u["notes"])
    check(info_u["found"] == {} and n_unc == 5
          and lines[0] == f"安装检查：没有查到已安装的 AttachLink（有 {n_unc} 项无法确认，见下），按全新安装处理。"
          and len(lines) == 1 + n_unc and all(x.startswith("· ") and "无法确认" in x for x in lines[1:])
          and "没有安装过" not in _txt(q),
          f"安装前检查日志：一项都没查到、但有 {n_unc} 项无法确认 → 不说「没有安装过」，逐项列出（实际 {lines}）")
    q = Q()
    v = _real_post_verify(q, info_u, machine_deployed=True)
    check(v == {"lines": [f"■ 安装检查：安装前没有查到旧版内容（有 {n_unc} 项当时无法确认），已按全新安装完成。"], "core": 0, "soft": 0,
                "machine_pending": False,
                "log_last": f"[安装检查] 安装前没有查到旧版内容（有 {n_unc} 项当时无法确认），已按全新安装完成。"},
          f"装完核对：安装前没查到、但有项无法确认 → 正文如实说，不说「原先没有安装过」（实际 {v}）")
    check(_txt(q) == f"\n[安装检查] 安装前没有查到旧版内容（有 {n_unc} 项当时无法确认），已按全新安装完成。\n",
          f"装完核对日志：这一行结论同样写进日志（实际 {_txt(q)!r}）")

# (m.3) 扫描：想查但查不了 → 只记「无法确认」，其它项照常
with _fake_machine() as env:
    _write_old(env)
    probe = _FakeProbe(reg=_reg_all(), task="查询出错（退出码 1）", recorder=("unknown", "退出码 1：xx"), raise_in={"reg_values"})
    info = _real_scan(probe)
    q = Q()
    _real_pre_check(q, probe)
    lines = [str(x).strip() for x in q.lines]
    check(sa.PRE_USER_XLAM in info["found"] and sa.PRE_USER_REG not in info["found"] and sa.PRE_USER_TRUST not in info["found"]
          and sa.PRE_MACHINE_TASK not in info["found"],
          "扫描：注册表读不了 / 计划任务查不了 → 这几项不算「查到」，也不算「没有」")
    check(any(n == "计划任务：无法确认（查询出错（退出码 1））" for n in info["notes"])
          and any(n.startswith("测试记录器：无法确认是否在记录（退出码 1：xx）") for n in info["notes"])
          and sum(n.endswith("：无法确认（模拟注册表读不了）") for n in info["notes"]) == 3,
          f"扫描：查不了的项各有「无法确认」说明（注册表 3 处 + 计划任务 + 记录器）（实际 {info['notes']}）")
    check(lines[0].startswith("安装检查：检测到已安装的 AttachLink（用户级加载项、机器级部署目录")
          and any(x.startswith("· 计划任务：无法确认") for x in lines)
          and "· 用户级受信任位置：无法确认（模拟注册表读不了）" in lines
          and "· 机器级受信任位置：无法确认（模拟注册表读不了）" in lines and "· 加载项登记：无法确认（模拟注册表读不了）" in lines,
          f"安装前检查日志：「无法确认」的说明也逐行写出（以 · 开头），汇总句只列查到的项（实际 {lines}）")

# (m.4) 解析规则（纯函数）：禁用前缀、库目录登记、受信任位置取 Path 值、路径比较、Office 版本
check(sa._foreign_registrations(_FakeProbe(reg=_reg_all())) == [
    ("D:\\old\\AttachLink.xlam", False), ("E:\\x\\AttachLink.xlam", True), ("F:\\old2\\AttachLink.xlam", False)],
    "解析：他路径登记 = OPEN / OPENn 的值 + Add-in Manager 的值名；/A 前缀算禁用形态；库目录自身与无关加载项不算")
with _fake_machine() as env:
    check(sa._trusted_locations(_FakeProbe(reg=_reg_all()), "HKCU") == [_TRUST_U]
          and sa._trusted_locations(_FakeProbe(reg=_reg_all()), "HKLM") == [_TRUST_M],
          "解析：受信任位置 = 名为 AttachLink 的子键的 Path 值，按 hive 分开")
    check(sa._same_path("%APPDATA%\\Microsoft\\AddIns\\", os.path.join(env["ro"], "Microsoft", "AddIns"))
          and sa._same_path('"C:\\Program Files\\AttachLink\\"', "c:\\program files\\attachlink")
          and not sa._same_path("C:\\Program Files\\AttachLink", "C:\\Program Files\\AttachLink2"),
          "解析：路径比较展开环境变量、去引号与尾部分隔符、不分大小写")
    check(sa._office_versions(_FakeProbe(reg=_reg_all())) == ["16.0"] and sa._office_versions(_FakeProbe()) == [],
          "解析：Office 版本 = HKCU 与 HKLM 下 x.y 形式的子键；没有 → 空表（不会去读别的路径）")

# (m.5) 停止正在进行的测试记录：先问状态，在记录才停；打包 / 不打包 / 没停掉 / 没找到包
with _fake_machine() as env:
    tk = env["tk"]
    _put(os.path.join(tk, sa.TESTKIT_SCRIPT), b"# recorder")
    rec_dir = os.path.join(tk, "test-records")
    monitor = _put(os.path.join(rec_dir, "monitor-1.log"), b"log")
    zip_path = os.path.join(tk, "AttachLink-test-records-PC-20261208-080000.zip")
    calls = []

    def fake_run(script_, *extra, timeout=90):
        calls.append((extra, timeout))
        if "Stop" in extra and "NoPack" not in extra:
            _put(zip_path, b"PK")
            return 0, "记录已停止…\n"
        return 0, "RECORDER_STOPPED\n"

    def seq(*states):
        it = iter(states)
        return lambda: next(it)

    saved_m5 = (sa._recorder_status, sa._run_ps_file, sa.stop_testkit_recorder, sa.testkit_enabled)
    try:
        sa._recorder_status, sa._run_ps_file = seq(("running", tk), ("stopped", tk)), fake_run
        q = Q()
        note = _real_stop_rec(q, pack=True)
        check(calls == [(("-Mode", "Stop"), 200)], f"停止记录（打包）：在记录 → 只再调一次 Stop（不带 -NoPack，超时放宽到 200 秒）（实际 {calls}）")
        check(_txt(q).index("先停止并打包（可能要一两分钟，请稍候）") < _txt(q).index("已停止并打包"),
              "停止记录：动手之前先在窗口里说一声「先停止并打包（可能要一两分钟，请稍候）」，免得看着像卡住")
        check(note.startswith("■ 测试记录：原来正在进行的记录已停止，已有记录打包成：\n")
              and note.endswith("AttachLink-test-records-PC-20261208-080000.zip\n（记录文件和测试文件夹都保留）")
              and "已停止并打包" in _txt(q),
              f"停止记录（打包）：正文写明已停止 + 新记录包的路径 + 记录文件和测试文件夹都保留（实际 {note!r}）")
        check(os.path.isfile(monitor) and os.path.isdir(rec_dir), "停止记录（打包）：不删记录文件、不删记录目录")
        os.remove(zip_path)
        calls.clear()
        sa._recorder_status, sa._run_ps_file = seq(("running", tk), ("stopped", tk)), fake_run
        q2 = Q()
        note2 = _real_stop_rec(q2, pack=False)
        check(calls == [(("-Mode", "Stop", "-NoPack"), 60)]
              and note2 == "■ 测试记录：原来正在进行的记录已停止（没有打包），记录文件都保留在「" + tk + "」。",
              f"停止记录（不打包）：Stop -NoPack（60 秒）；正文写明没有打包、文件都保留（实际 {calls} / {note2!r}）")
        check("先停止（可能要一两分钟，请稍候）" in _txt(q2) and "先停止并打包" not in _txt(q2),
              "停止记录（不打包）：动手前也先说一声，提示语里不提「打包」")
        calls.clear()
        sa._recorder_status, sa._run_ps_file = seq(("stopped", tk)), fake_run
        check(_real_stop_rec(Q(), pack=True) == "" and calls == [], "停止记录：没有在记录 → 不运行任何东西、返回空串")
        sa._recorder_status, sa._run_ps_file = seq(("none", "")), fake_run
        check(_real_stop_rec(Q(), pack=True) == "" and calls == [], "停止记录：本机没有记录工具 → 不运行任何东西")
        sa._recorder_status, sa._run_ps_file = seq(("running", tk), ("running", tk)), fake_run
        note3 = _real_stop_rec(Q(), pack=True)
        check(note3.startswith("■ 测试记录：原来正在进行的记录没能停止（不影响安装）"), f"停止记录：停不掉 → 正文写明没能停止、不影响安装（实际 {note3!r}）")
        os.remove(zip_path)                                   # 上面这一轮的假 Stop 又建了包；下一轮要试「没有新包」
        sa._recorder_status, sa._run_ps_file = seq(("running", tk), ("stopped", tk)), (lambda script_, *extra, timeout=90: (0, "记录已停止…\n"))
        note4 = _real_stop_rec(Q(), pack=True)
        check(note4.startswith("■ 测试记录：原来正在进行的记录已停止，但没能自动打包（不影响安装）；记录文件都保留在")
              and "停止记录并打包.cmd" in note4, f"停止记录（打包）：没找到新记录包 → 如实说没能自动打包，文件都保留（实际 {note4!r}）")
        check(os.path.isfile(monitor) and os.path.isdir(rec_dir), "停止记录（各分支走完后）：记录文件与记录目录都还在")
        # preinstall_cleanup：记录器在记录才停；正式包（不是测试包）也停
        sa.testkit_enabled = lambda: False
        got = []
        sa.stop_testkit_recorder = lambda outq, pack=True: got.append(pack) or "■ 测试记录：X"
        info_r = {"found": {sa.PRE_TESTKIT: ["测试记录器正在记录（x）"]}, "notes": [], "recorder": ("running", tk)}
        check(_real_pre_clean(Q(), info_r) == ["■ 测试记录：X"] and got == [True],
              "旧版清理：安装前查到记录器在记录 → 先停止并打包（即使本包不是测试包）")
        check(_real_pre_clean(Q(), {"found": {}, "notes": [], "recorder": ("stopped", tk)}) == [] and got == [True],
              "旧版清理：记录器没在记录 → 不动")
    finally:
        sa._recorder_status, sa._run_ps_file, sa.stop_testkit_recorder, sa.testkit_enabled = saved_m5


# (m.7) 装完核对
with _fake_machine() as env:
    p = _paths(env)
    _write_old(env)
    info = _real_scan(_FakeProbe(reg=_reg_all(), task=True))
    saved_p, saved_rs = sa._Probe, sa._recorder_status
    try:
        # 一切都换好了
        _write_new(env, user=True, machine=True)
        sa._Probe = _FakeProbe(reg=_reg_fixed(env), task=True)
        q = Q()
        v = _real_post_verify(q, info, machine_deployed=True)
        check(v["core"] == 0 and v["soft"] == 0
              and v["lines"] == ["■ 安装检查：安装前查到的旧版内容已全部清除，现在都是本包的版本。"]
              and _txt(q) == "\n[安装检查] 安装前查到的旧版内容已全部清除，现在都是本包的版本。\n",
              f"装完核对：查到的每一项都是本包的版本 / 已清除 → 一行结论；日志里也只有这一行结论、没有问题明细（实际 {v} / {_txt(q)!r}）")
        # 都还是旧的（并且受信任位置不对、计划任务没了）→ 6 项核心
        _write_old(env)
        sa._Probe = _FakeProbe(reg=_reg_all(trust_u="D:\\evil\\", trust_m="E:\\evil\\"), task=False)
        q = Q()
        v2 = _real_post_verify(q, info, machine_deployed=True)
        check(v2["core"] == 6 and v2["soft"] == 0
              and v2["lines"][0] == "■ 安装检查：安装前查到的旧版内容还有 6 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）",
              f"装完核对：都还是旧的 → 用户级加载项 / 他路径登记 / 用户级受信任位置 / 机器级目录 / 计划任务 / 机器级受信任位置 = 6 项核心（实际 {v2['core']}/{v2['soft']}）")
        items = [ln for ln in v2["lines"] if ln.startswith("· ")]
        check(len(items) == 6 and any("用户级加载项还不是本包的版本" in ln for ln in items) and any("仍有指向其它路径的加载项登记" in ln for ln in items)
              and any("用户级受信任位置不是预期的路径：D:\\evil\\" in ln for ln in items)
              and any("机器级部署目录里还不是本包的版本：AttachLink.Watchdog.exe、AttachLink.WatchdogLauncher.exe、AttachLink.xlam、watchdog.ps1" in ln for ln in items)
              and any("计划任务 AttachLink Watchdog 不在了" in ln for ln in items)
              and any("机器级受信任位置不是预期的路径" in ln for ln in items),
              f"装完核对：正文里逐项列出（· 开头）（实际 {items}）")
        check(_txt(q) == _log_block(v2["lines"]) and len(v2["lines"]) == 7,
              f"装完核对日志：结论那一行 + 6 项明细同时写进日志，与正文里逐字相同、每行前缀「[安装检查] 」（实际 {len(v2['lines'])} 行）")
        # 机器级没部署成（UAC 取消）：机器级各项不核对、不计问题
        _write_new(env, user=True, machine=False)
        sa._Probe = _FakeProbe(reg=_reg_fixed(env), task=True)
        q3 = Q()
        v3 = _real_post_verify(q3, info, machine_deployed=False)
        check(v3["core"] == 0 and v3["soft"] == 0 and v3.get("machine_pending") is True
              and v3["lines"] == ["■ 安装检查：用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。"],
              f"装完核对：机器级没部署成 → 不核对机器级、不计问题，正文说清「用户级已换好；机器级仍是原来装的版本」（实际 {v3}）")
        check(_txt(q3) == _log_block(v3["lines"]),
              f"装完核对日志：UAC 取消时「用户级已换好；机器级的几项这次没有核对」这一行同样写进日志（实际 {_txt(q3)!r}）")
        # 机器级没部署成（任何退出码）：机器级各项都不核对，只说「机器级的几项这次没有核对」
        v3b = _real_post_verify(Q(), info, machine_deployed=False)
        check(v3b["core"] == 0 and v3b["soft"] == 0 and v3b.get("machine_pending") is True
              and v3b["lines"] == ["■ 安装检查：用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。"],
              f"装完核对：机器级没部署成 → 只说「机器级的几项这次没有核对」（实际 {v3b['lines']}）")
        # 可选项：正式包装上后记录器还在记录、安装器副本没刷新 → 只加说明，不改结论
        info_tk = {"found": {sa.PRE_TESTKIT: ["x"], sa.PRE_INSTALLER_COPY: ["y"]}, "notes": [], "recorder": ("running", env["tk"])}
        saved_f, saved_r, saved_e = sa.is_frozen, sa._running_exe_for_copy, sa.testkit_enabled
        try:
            sa.is_frozen, sa._running_exe_for_copy, sa.testkit_enabled = (lambda: True), (lambda: os.path.join(env["pay"], "me.exe")), (lambda: False)
            sa._recorder_status = lambda: ("running", env["tk"])
            v4 = _real_post_verify(Q(), info_tk, machine_deployed=True)
        finally:
            sa.is_frozen, sa._running_exe_for_copy, sa.testkit_enabled = saved_f, saved_r, saved_e
        check(v4["core"] == 0 and v4["soft"] == 2 and any("安装器副本没有刷新成本包的版本" in ln for ln in v4["lines"])
              and any("测试记录器仍在记录（本包不是测试包）" in ln for ln in v4["lines"]),
              f"装完核对：安装器副本没刷新、记录器仍在记录 → 可选问题，只加说明行（实际 {v4}）")
        # 计划任务查询自己出错（返回错误文字）→ 是「没能核对」，不是「计划任务没了」
        _write_new(env, user=True, machine=True)
        sa._Probe = _FakeProbe(reg=_reg_fixed(env), task="查询出错（退出码 1）")
        q = Q()
        v4b = _real_post_verify(q, info, machine_deployed=True)
        check(v4b["core"] == 0 and v4b["soft"] == 1
              and v4b["lines"] == ["■ 安装检查：安装前查到的旧版内容还有 1 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）",
                                   "· 计划任务：装完后没能核对（查询出错（退出码 1））"]
              and "不在了" not in _txt(q) and _txt(q) == _log_block(v4b["lines"])
              and "[安装检查] 计划任务：装完后没能核对（查询出错（退出码 1））" in _txt(q),
              f"装完核对：计划任务查询自己出错 → 只说没能核对，不说计划任务没了；日志里同样这两行（实际 {v4b['lines']}）")
        # 既有旧版内容还在、又有没能核对的项：结论行点明共几项，明细（核心与可选）都逐条列出，正文与日志一致
        _write_old(env)
        _write_new(env, user=False, machine=True)
        sa._Probe = _FakeProbe(reg=_reg_fixed(env), task="查询出错（退出码 1）")
        q = Q()
        v4c = _real_post_verify(q, info, machine_deployed=True)
        check(v4c["core"] == 1 and v4c["soft"] == 1 and v4c["lines"] == [
                  "■ 安装检查：安装前查到的旧版内容还有 2 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）",
                  "· 用户级加载项还不是本包的版本：" + p["uxlam"],
                  "· 计划任务：装完后没能核对（查询出错（退出码 1））"]
              and _txt(q) == _log_block(v4c["lines"]),
              f"装完核对：旧版内容还在 + 有项没能核对 → 结论行列旧版内容、单列一句「另有 1 项」；没能核对的那一项明细只在日志里（实际 {v4c} / {_txt(q)!r}）")
        _write_new(env)
        # 核对自身出错 → 只记一句，不抛异常
        boom_p = _FakeProbe(reg=_reg_all(), task=True)

        def _boom_reg(hive, path):
            raise RuntimeError("模拟核对出错")
        boom_p.reg_values = _boom_reg
        sa._Probe = boom_p
        q = Q()
        v5 = _real_post_verify(q, info, machine_deployed=False)
        check(v5["core"] == 0 and v5["soft"] == 2 and v5["lines"] == [
                  "■ 安装检查：安装前查到的旧版内容还有 2 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）；机器级的几项这次没有核对。",
                  "· 加载项登记：装完后没能核对（模拟核对出错）",
                  "· 用户级受信任位置：装完后没能核对（模拟核对出错）"],
              f"装完核对：某一项核对自身出错 → 记一句、不抛异常（实际 {v5['lines']}）")
        check(_txt(q) == _log_block(v5["lines"]) and "模拟核对出错" in _txt(q),
              f"装完核对日志：「有 N 项装完后没能核对」和机器级那一句都写进日志，没能核对的明细跟着列出（实际 {_txt(q)!r}）")
        check(_real_post_verify(Q(), None, machine_deployed=True) == {"lines": [], "core": 0, "soft": 0,
                                                                      "machine_pending": False, "log_last": ""},
              "装完核对：安装前检查没做成（info 为空）→ 不写任何结论")
    finally:
        sa._Probe, sa._recorder_status = saved_p, saved_rs

# (m.8) 接进一键安装：顺序、第一步失败不清理、检查自身出错不影响结论、UAC 取消时的说明、核心问题 → PARTIAL
src_all = _inspect.getsource(sa.install_all)
order = [src_all.index(k) for k in ("preinstall_check(outq)", "standard_install(outq,", "preinstall_cleanup(outq, pre)",
                                    "deploy_elevated(outq,", "postinstall_verify(outq,")]
check(order == sorted(order), "一键安装源码：安装前检查在 [1/2] 之前；清理在用户级装好之后；装完核对在最后")
i_start, i_verify, i_refresh = src_all.index("testkit_start(outq)"), src_all.index("postinstall_verify(outq,"), src_all.index("testkit_resnapshot_log(")
check(i_start < i_verify < i_refresh, "一键安装源码：先照常启动记录器 → 再装完核对 → 最后才刷新日志快照（记录器的启动不推迟）")
saved_m8 = (sa.preinstall_check, sa.preinstall_cleanup, sa.postinstall_verify, sa.scan_installed, sa.health_check, sa.testkit_start,
            sa.testkit_resnapshot_log, sa.standard_install, sa.stop_testkit_recorder, sa._Probe, sa.testkit_enabled, sa._log_size)
try:
    sa.preinstall_check, sa.preinstall_cleanup, sa.postinstall_verify = _real_pre_check, _real_pre_clean, _real_post_verify
    sa.health_check = lambda outq, heartbeat_wait_s=0: sa.ActionResult(sa.OK, 0, "健康检查：通过", "")
    sa.testkit_start = lambda outq: ""
    sa.testkit_enabled = lambda: True
    sa.testkit_resnapshot_log = lambda last_line="", wait_s=3.0: ""   # 这一节只关心结论，不去真复制日志文件
    sa._log_size = lambda: 0   # 这几个用例不去查真实的 %TEMP% 日志文件
    stop_calls = []
    sa.stop_testkit_recorder = lambda outq, pack=True: stop_calls.append(pack) or "■ 测试记录：旧记录已停止（测试桩）"
    real_std = sa.standard_install
    with _fake_machine() as env:
        p = _paths(env)

        def wrap_std(user_new=True, machine_new=True):
            """代替 standard_install：跑完原来的之后，把临时机器上的文件换成本包（模拟这一步真的装好了）"""
            def f(outq, label=""):
                res = real_std(outq, label)
                _write_new(env, user=user_new, machine=machine_new)
                return res
            return f

        after_ok = _FakeProbe(reg=_reg_fixed(env), task=True)
        scan_empty = lambda probe=None: _real_scan(_FakeProbe())

        def scan_old(**kw):
            def f(probe=None):
                _write_old(env)
                return _real_scan(_FakeProbe(reg=_reg_all(), task=True, **kw))
            return f

        # A 装过旧版（含机器级、记录器在记录）+ UAC 取消：用户级换好、机器级还是旧的
        sa.standard_install, sa.scan_installed, sa._Probe = wrap_std(user_new=True, machine_new=False), scan_old(recorder=("running", env["tk"])), after_ok
        r, q = run(sa.install_all, [("S", 0), ("E", 1223)])
        t = _txt(q)
        check(stop_calls == [True] and "■ 测试记录：旧记录已停止（测试桩）" in r.body,
              "一键安装：安装前查到记录器在记录 → 用户级装好后先停止并打包，说明并进正文")
        i0, i1, i2, i3 = t.index("安装前检查（只读，不改任何东西"), t.index("安装检查：检测到已安装的 AttachLink"), t.index("［1/2］"), t.rindex("［2/2］")
        check(i0 < i1 < i2 < i3, "一键安装日志顺序：动手前先说一声 → 安装检查 → [1/2] 用户级 → [2/2]")
        check(r.kind == sa.PARTIAL and r.code == 1223 and r.title == "加载项已安装，鼎信诺环境未部署",
              "一键安装：UAC 取消时结论与退出码不变（PARTIAL / 1223）")
        note = ("这次没有完成机器级部署（管理员授权被取消），C:\\Program Files\\AttachLink 和计划任务里仍是原来装的版本；"
                "重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。")
        check(note in t and "■ 安装检查：" + note in r.body, "一键安装：UAC 取消 + 安装前查到机器级 → 日志与正文都说明「机器级仍是原来装的版本」")
        concl3 = "用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。"
        check("■ 安装检查：" + concl3 in r.body and "已全部清除" not in r.body,
              "一键安装：UAC 取消时安装检查的结论不说「已全部清除」，而是「用户级已换好；机器级的几项这次没有核对」")
        check("[安装检查] " + concl3 in t,
              "一键安装日志：UAC 取消时核对的结论同样写进日志（不只是提示框里有）")
        # B 装完后核心项还是旧的 → OK 降为 PARTIAL（退出码不变）
        sa.standard_install = wrap_std(user_new=False, machine_new=True)
        sa.scan_installed = lambda probe=None: (_write_old(env), {"found": {sa.PRE_USER_XLAM: ["用户级加载项：x"]}, "notes": [], "recorder": ("none", "")})[1]
        r2, q2 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r2.kind == sa.PARTIAL and r2.code == 0 and r2.title == "安装完成，但安装检查发现 1 项旧版内容仍在"
              and "■ 安装检查：安装前查到的旧版内容还有 1 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）" in r2.body,
              f"一键安装：装完后核心项还是旧的 → 结论降为 PARTIAL（退出码不变）、标题点明几项（实际 {r2.kind}/{r2.code}/{r2.title}）")
        check("[安装检查] 安装前查到的旧版内容还有 1 项没有清除或换成本包的版本（明细见日志里带 [安装检查] 的行）" in _txt(q2)
              and "[安装检查] 用户级加载项还不是本包的版本：" in _txt(q2),
              "一键安装日志：还有旧版内容时，结论那一行和明细都写进日志")
        # C 装过旧版、这次全部装好 → OK + 一行结论
        sa.standard_install, sa.scan_installed = wrap_std(user_new=True, machine_new=True), scan_old()
        r3, q3 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r3.kind == sa.OK and r3.code == 0 and "■ 安装检查：安装前查到的旧版内容已全部清除，现在都是本包的版本。" in r3.body
              and "仍是原来装的版本" not in r3.body and stop_calls == [True],
              "一键安装：装过旧版、这次全部装好 → OK / 0 + 正文一行「已全部清除，现在都是本包的版本」")
        t3 = _txt(q3)
        check(t3.count("[安装检查] 安装前查到的旧版内容已全部清除，现在都是本包的版本。") == 1
              and t3.endswith("\n[安装检查] 安装前查到的旧版内容已全部清除，现在都是本包的版本。\n")
              and all("[安装检查] " + ln[len("■ 安装检查："):] in t3 for ln in r3.body.splitlines() if ln.startswith("■ 安装检查：")),
              "一键安装日志：核对的结论写进日志，是日志的最后一块，与正文里同样的措辞、前缀「[安装检查] 」")
        # D 没装过 → OK + 「全新安装」（先把 A–C 留在临时机器上的文件清掉）
        _wipe(env)
        sa.scan_installed = scan_empty
        r4, q4 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r4.kind == sa.OK and "安装检查：本机没有安装过 AttachLink，按全新安装处理。" in _txt(q4)
              and "■ 安装检查：本机原先没有安装过 AttachLink，已按全新安装处理。" in r4.body and stop_calls == [True],
              "一键安装：没装过 → 日志「按全新安装处理」、正文「已按全新安装处理」，不动记录器")
        check("[安装检查] 本机原先没有安装过 AttachLink，已按全新安装处理。" in _txt(q4),
              "一键安装日志：全新安装的结论同样写进日志")
        # E 第一步失败（Excel 开着）→ 不清理、不动记录器
        sa.scan_installed = scan_old(recorder=("running", env["tk"]))
        r5, q5 = run(sa.install_all, [("S", 2)])
        check(r5.kind == sa.FAIL and r5.code == 2 and stop_calls == [True] and "安装检查：检测到已安装的 AttachLink" in _txt(q5)
              and "■ 安装检查：" not in r5.body,
              "一键安装：第一步失败 → 直接返回失败，安装检查照常写在日志里，但不停止记录、不清理任何东西")
        # F/G/H 检查、清理、核对自身出错 → 只记一行，结论不变
        sa.standard_install, sa.scan_installed = real_std, scan_empty

        def boom_check(outq, probe=None):
            raise RuntimeError("模拟安装检查出错")
        sa.preinstall_check = boom_check
        r6, q6 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r6.kind == sa.OK and r6.code == 0 and "[安装检查] 自身出错（不影响安装结果）：模拟安装检查出错" in _txt(q6)
              and "■ 安装检查：" not in r6.body,
              "一键安装：安装检查自身出错 → 只记一行，结论与退出码不变，正文不写安装检查结论")
        sa.preinstall_check = _real_pre_check

        def boom_clean(outq, pre):
            raise RuntimeError("模拟清理出错")
        sa.preinstall_cleanup = boom_clean
        r7, q7 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r7.kind == sa.OK and "[安装检查] 清理旧版内容时出错（不影响安装结果）：模拟清理出错" in _txt(q7),
              "一键安装：清理旧版内容时出错 → 只记一行，结论不变")
        sa.preinstall_cleanup = _real_pre_clean

        def boom_verify(outq, pre, *a, **k):
            raise RuntimeError("模拟核对出错")
        sa.postinstall_verify = boom_verify
        r8, q8 = run(sa.install_all, [("S", 0), ("E", 0)])
        check(r8.kind == sa.OK and "[安装检查] 装完核对自身出错（不影响安装结果）：模拟核对出错" in _txt(q8),
              "一键安装：装完核对自身出错 → 只记一行，结论不变")
        sa.postinstall_verify = _real_post_verify
    # I UAC 取消、但安装前没查到机器级内容 → 不写「机器级仍是原来装的版本」
    with _fake_machine() as env:
        sa.scan_installed = scan_empty
        r9, q9 = run(sa.install_all, [("S", 0), ("E", 1223)])
        check(r9.code == 1223 and "仍是原来装的版本" not in _txt(q9) and "仍是原来装的版本" not in r9.body,
              "一键安装：UAC 取消、但安装前没查到机器级内容 → 不写「机器级仍是原来装的版本」")
    # J 计划任务没登记成（13）：机器级的文件这时可能已经换了一部分 → 不能说「仍是原来装的版本」，办法也不是「允许管理员授权」
    with _fake_machine() as env:
        p = _paths(env)
        _write_old(env)

        def std_then_files(outq, label=""):
            res = real_std(outq, label)
            _write_new(env, user=True, machine=True)
            return res
        sa.standard_install, sa._Probe = std_then_files, _FakeProbe(reg=_reg_fixed(env), task=True)
        sa.scan_installed = lambda probe=None: _real_scan(_FakeProbe(reg=_reg_all(), task=True))
        r10, q10 = run(sa.install_all, [("S", 0), ("E", 13)])
        note10 = ("这次没有完成机器级部署（计划任务没能登记成预期的样子）——部署目录里的文件已换成本包的版本，"
                  "但计划任务不对、看门狗没有在运行；重新运行「一键安装」并允许管理员授权后才会恢复正常。")
        vlines10 = [ln for ln in r10.body.splitlines() if ln.startswith("■ 安装检查：")]
        check(r10.code == 13 and note10 in _txt(q10) and "■ 安装检查：" + note10 in r10.body
              and "■ 安装检查：用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。" in r10.body
              and not any("仍是原来装的版本" in ln for ln in vlines10)
              and "已全部清除" not in r10.body,
              f"一键安装：计划任务没登记成（13）→ 如实说「文件已换、任务不对、看门狗没运行」（实际 {vlines10}）")
        check("[安装检查] 用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。" in _txt(q10),
              "一键安装日志：13 的结论同样写进日志")
        # K 用了别的管理员账户（12）：提权脚本一行没跑 → 机器级仍是原来装的版本；办法是改用当前登录账户的管理员身份
        _write_old(env)
        r11, q11 = run(sa.install_all, [("S", 0), ("E", 12)])
        note11 = ("这次没有完成机器级部署（使用了其他管理员账户授权），C:\\Program Files\\AttachLink 和计划任务里仍是原来装的版本；"
                  "重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。")
        check(r11.code == 12 and note11 in _txt(q11) and "■ 安装检查：" + note11 in r11.body
              and "■ 安装检查：用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。" in r11.body
              and "已全部清除" not in r11.body,
              f"一键安装：其它管理员账户授权（12）→ 机器级仍是原来装的版本（实际 {r11.body!r}）")
        check("[安装检查] 用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。" in _txt(q11),
              "一键安装日志：12 的结论同样写进日志")
finally:
    (sa.preinstall_check, sa.preinstall_cleanup, sa.postinstall_verify, sa.scan_installed, sa.health_check, sa.testkit_start,
     sa.testkit_resnapshot_log, sa.standard_install, sa.stop_testkit_recorder, sa._Probe, sa.testkit_enabled, sa._log_size) = saved_m8

# (m.9) 源码约束：检测只在用户权限下做；任务名不进命令行；清理不删记录文件
src_task = _inspect.getsource(_RealProbe.task_exists)
check("PRE_PROBE_TASK_ENV" in src_task and "Get-ScheduledTask -TaskName $n" in src_task and sa.MACHINE_TASK_NAME not in src_task,
      "源码约束：计划任务名经环境变量交给 PowerShell，不出现在命令行里")
src_scan = _inspect.getsource(sa.scan_installed) + _inspect.getsource(sa.preinstall_check) + _inspect.getsource(_RealProbe)
check("run_elevated" not in src_scan and "Start-Process" not in src_scan and "runas" not in src_scan,
      "源码约束：安装前检查不提权、不运行安装 / 卸载")
src_stop = _inspect.getsource(sa.stop_testkit_recorder) + _inspect.getsource(sa.preinstall_cleanup)
check("os.remove" not in src_stop and "rmtree" not in src_stop and "unlink" not in src_stop and "rmdir" not in src_stop,
      "源码约束：停止旧记录不删任何文件（只停进程 + 打包）")
check(sa.PRE_TESTKIT_REINSTALL_PACKS is True, "开关缺省：重新安装时把旧的一次测试记录停止并打包")
check(sa._machine_not_deployed_reason(1223) == "管理员授权被取消" and sa._machine_not_deployed_reason(12) == "使用了其他管理员账户授权"
      and sa._machine_not_deployed_reason(13) == "计划任务没能登记成预期的样子" and sa._machine_not_deployed_reason(7) == "部署失败，退出码 7",
      "UAC 取消 / 其它原因的说法")
n13 = sa._machine_pending_note(13)
check(n13.startswith("这次没有完成机器级部署（计划任务没能登记成预期的样子）——部署目录里的文件已换成本包的版本")
      and "仍是原来装的版本" not in n13 and n13.endswith("才会恢复正常。"),
      "机器级没部署成的说明：13 → 文件已换成本包、计划任务不对、看门狗没运行；不说「仍是原来装的版本」")
n1223 = sa._machine_pending_note(1223)
check(n1223 == "这次没有完成机器级部署（管理员授权被取消），C:\\Program Files\\AttachLink 和计划任务里仍是原来装的版本；"
      "重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。",
      "机器级没部署成的说明：授权被取消 → 机器级仍是原来装的版本，办法是允许管理员授权")
check(sa._machine_pending_note(12) == "这次没有完成机器级部署（使用了其他管理员账户授权），C:\\Program Files\\AttachLink 和计划任务里仍是原来装的版本；"
      "重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。",
      "机器级没部署成的说明：其它管理员账户 → 机器级仍是原来装的版本")
note7 = sa._machine_pending_note(7)
check(note7.startswith("这次没有完成机器级部署（部署失败，退出码 7）：部署一开始就停了旧的看门狗（计划任务与进程），"
                       "C:\\Program Files\\AttachLink 里的文件和计划任务可能还是原来装的版本，看门狗则可能已经停了；")
      and note7.endswith("；重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。") and "仍是原来装的版本" not in note7,
      f"机器级没部署成的说明：其它退出码 → 文件可能还是原来装的版本、看门狗可能已经停了（实际 {note7}）")
src_note = _inspect.getsource(sa._machine_pending_note)
check("run_elevated" not in src_note and "Start-Process" not in src_note, "源码约束：机器级没部署成的说明只是文字，不提权、不运行任何东西")

# (m.10) 测试包带回的日志快照：装完核对之后再复制一次覆盖，快照里带上核对的结论；记录器的启动不推迟
import threading as _threading
_last = "■ 安装检查：安装前查到的旧版内容已全部清除，现在都是本包的版本。"
_last_log = "[安装检查] " + _last   # 产品里 log_last 是带前缀的日志行（按整行相等比对）
# 上面的界面节把 sa.append_log_file 打成了不落盘的桩；这里要真的写日志文件（写进下面的临时目录），
# 所以另载一份独立的 setup_actions 模块，只借用它那个真的 append_log_file，不动 sa 上的桩
_spec_log = importlib.util.spec_from_file_location("setup_actions_log", os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup_actions.py"))
_sal = importlib.util.module_from_spec(_spec_log); _spec_log.loader.exec_module(_sal)
_real_append = _sal.append_log_file
saved_m10 = sa.testkit_enabled
saved_temp = os.environ.get("TEMP")
try:
    with _fake_machine() as env:
        # 安装器日志重定向到临时目录：这些用例绝不读写真实的 %TEMP%\AttachLinkSetup.log
        logdir = os.path.join(env["la"], "TEMP")
        os.makedirs(logdir)
        os.environ["TEMP"] = logdir
        _lfp_patch = mock.patch.object(sa, "log_file_path", _REAL_LOG_FILE_PATH); _lfp_patch.start()   # 日志跟随本用例设置的 TEMP
        try:
            snap = os.path.join(env["tk"], sa.TESTKIT_LOG_SNAPSHOT)
            script = os.path.join(env["tk"], sa.TESTKIT_SCRIPT)

            def _snap_text():
                with open(snap, encoding="utf-8") as fh:
                    return fh.read()

            sa.testkit_enabled = lambda: True
            _real_append("===== AttachLinkSetup /install-all @ 上一次运行 =====")
            _real_append("[结果] 上一次运行的结论（退出码 0）")
            _put(script, b"# recorder")
            real_cands = sa.testkit_candidates
            sa.testkit_candidates = lambda: []
            try:
                t0 = _time.time()
                got = sa.testkit_resnapshot_log(_last_log, wait_s=0.3)
            finally:
                sa.testkit_candidates = real_cands
            check(got == "" and not os.path.exists(snap) and _time.time() - t0 < 1.0, "日志快照：没有记录工具目录 → 不复制")
            _real_append("[安装检查] " + _last)
            t0 = _time.time()
            got = sa.testkit_resnapshot_log(_last_log, wait_s=3.0)
            check(got == snap and _time.time() - t0 < 1.0 and "[安装检查] " + _last in _snap_text()
                  and open(snap, "rb").read() == open(sa.log_file_path(), "rb").read(),
                  "日志快照：结论已经在日志里 → 立刻复制，快照里有这一行、与日志逐字节相同")
            # 窗口模式下结论要等界面线程稍后才落盘 → 等它真的写进日志再复制
            _real_append("===== AttachLinkSetup /install-all @ 这一次运行 =====")
            for _ in range(3):
                _real_append("[结果] 这一次运行中间的另一行")   # 把上一轮的结论挤出日志末尾三行
            timer = _threading.Timer(0.4, lambda: _real_append("[安装检查] " + _last))
            timer.start()
            t0 = _time.time()
            got = sa.testkit_resnapshot_log(_last_log, wait_s=3.0)
            took = _time.time() - t0
            timer.join()
            check(got == snap and 0.35 <= took < 2.0 and _snap_text().count("[安装检查] " + _last) == 2,
                  f"日志快照：结论还没落盘 → 等它真的写进日志再复制，也不多等（这次等了 {took:.2f} 秒）")
            t0 = _time.time()
            got = sa.testkit_resnapshot_log("■ 这一行永远不会出现", wait_s=0.3)
            took = _time.time() - t0
            check(got == snap and 0.25 <= took < 2.0 and _snap_text() == sa.full_log_text(),
                  f"日志快照：等不到那一行（超时）→ 照样复制当前的日志，不报错（这次等了 {took:.2f} 秒）")
            os.remove(snap)
            sa.testkit_enabled = lambda: False
            check(sa.testkit_resnapshot_log(_last_log, wait_s=3.0) == "" and not os.path.exists(snap), "日志快照：正式包 → 什么都不做")
            sa.testkit_enabled = lambda: True
            os.remove(sa.log_file_path())
            got = sa.testkit_resnapshot_log(_last_log, wait_s=0.2)
            check(got == "" and not os.path.exists(snap), "日志快照：安装器日志不在 → 返回空串，不抛异常")
            check(sa.testkit_resnapshot_log("", wait_s=0.2) == "", "日志快照：没有要等的结论行 → 不复制")
            src_snap = _inspect.getsource(sa.testkit_resnapshot_log)
            check("shutil.copyfile" in src_snap
                  and not any(k in src_snap for k in ("os.remove", "rmtree", "_run_ps_file", "run_elevated", "Start-Process")),
                  "源码约束：刷新日志快照只是复制一个文件，不删东西、不运行任何东西")
        finally:
            _lfp_patch.stop()
            sa.testkit_enabled = saved_m10
finally:
    if saved_temp is None:
        os.environ.pop("TEMP", None)
    else:
        os.environ["TEMP"] = saved_temp

# 接进一键安装：放置记录工具时照旧先复制一次、启动记录器；装完核对之后再刷新快照 → 快照里有核对的结论
saved_m10b = (sa.testkit_enabled, sa.testkit_start, sa.testkit_resnapshot_log, sa.health_check, sa.preinstall_check,
              sa.preinstall_cleanup, sa.postinstall_verify, sa.scan_installed, sa.standard_install, sa._Probe, sa._log_size)
saved_temp = os.environ.get("TEMP")
try:
    with _fake_machine() as env:
        os.makedirs(os.path.join(env["la"], "TEMP"))
        os.environ["TEMP"] = os.path.join(env["la"], "TEMP")   # 安装器日志写到临时目录，不碰真实的 %TEMP% 日志
        _lfp_patch = mock.patch.object(sa, "log_file_path", _REAL_LOG_FILE_PATH); _lfp_patch.start()   # 日志跟随本用例设置的 TEMP
        try:
            snap = os.path.join(env["tk"], sa.TESTKIT_LOG_SNAPSHOT)
            calls = []
            real_refresh, real_std = sa.testkit_resnapshot_log, sa.standard_install

            def fake_start(outq):
                """代替 testkit_start：放到临时目录，并像真函数那样在启动记录器之前先复制一次日志快照（那时还没有核对的结论）"""
                calls.append("start")
                _put(os.path.join(env["tk"], sa.TESTKIT_SCRIPT), b"# recorder")
                _shutil.copyfile(sa.log_file_path(), snap)
                outq.put("\n[测试记录] 记录工具已放到：" + env["tk"] + "\n")
                return "■ 测试记录：已自动开始（测试桩）"

            def spy_refresh(expect="", wait_s=3.0):
                calls.append(("refresh", expect))
                return real_refresh(expect, wait_s=wait_s)

            def std_then_files(outq, label=""):
                res = real_std(outq, label)
                _write_new(env, user=True, machine=True)
                return res

            class LogQ(Q):
                """像静默模式的 _FileQueue 那样：进队列的每一行（去掉行尾换行）同时落进日志文件"""
                def put(self, x):
                    super().put(x)
                    if isinstance(x, str):
                        _real_append(x.rstrip("\n"))

            def _run_install():
                real_runner = sa.Runner
                sa.Runner = with_codes([("S", 0), ("E", 0)])
                try:
                    q = LogQ()
                    return sa.safe(sa.install_all, q)
                finally:
                    sa.Runner = real_runner

            def _snap_text():
                with open(snap, encoding="utf-8") as fh:
                    return fh.read()

            sa.testkit_enabled, sa.testkit_start, sa.testkit_resnapshot_log = (lambda: True), fake_start, spy_refresh
            sa.preinstall_check, sa.preinstall_cleanup, sa.postinstall_verify = _real_pre_check, _real_pre_clean, _real_post_verify
            sa.health_check = lambda outq, heartbeat_wait_s=0: sa.ActionResult(sa.OK, 0, "健康检查：通过", "")
            sa.standard_install, sa._Probe = std_then_files, _FakeProbe(reg=_reg_fixed(env), task=True)
            sa.scan_installed = lambda probe=None: (_write_old(env), _real_scan(_FakeProbe(reg=_reg_all(), task=True)))[1]
            _real_append("[结果] 上一次运行的结论（退出码 0）")   # 模拟日志里留着更早一次运行的结论

            # L1 一切正常：先放置并启动记录器，装完核对之后才刷新快照
            r = _run_install()
            text = _snap_text()
            _last_log = "[安装检查] 安装前查到的旧版内容已全部清除，现在都是本包的版本。"
            check(r.kind == sa.OK and calls == ["start", ("refresh", _last_log)],
                  f"一键安装（测试包）：先照常放置并启动记录器，装完核对之后才刷新一次日志快照，等的就是最后那行结论（实际 {calls}）")
            _full = sa.full_log_text()
            # 这一行写进日志时前面还带一个空行（队列里的行以「\n」开头）；快照是在它写进日志之前复制的
            _cut = _full.rfind("\n[测试记录] 日志快照已更新")
            check(text.index("[测试记录] 记录工具已放到：") < text.index(_last_log) and text.endswith(_last_log + "\n")
                  and _cut > 0 and text == _full[:_cut],
                  "一键安装（测试包）：刷新后的快照里有核对的结论，排在「记录工具已放到」之后，是快照的最后一块，与复制那一刻的安装器日志相同")
            # L2 安装前检查自身没做成 → 没有核对结论 → 不刷新快照（记录器照常启动）
            calls.clear()

            def boom_check(outq, probe=None):
                raise RuntimeError("模拟安装检查出错")
            sa.preinstall_check = boom_check
            r = _run_install()
            check(r.kind == sa.OK and calls == ["start", ("refresh", "")],
                  f"一键安装（测试包）：没有核对结论 → 刷新快照这一步空转（不复制），记录器照常启动（实际 {calls}）")
            # L3 装完核对自身出错 → 出错说明写进日志；没有核对结论，快照不刷新（记录器照常启动）
            calls.clear()
            sa.preinstall_check = _real_pre_check
            err_line = "[安装检查] 装完核对自身出错（不影响安装结果）：模拟核对出错"

            def boom_verify(outq, pre, *a, **k):
                raise RuntimeError("模拟核对出错")
            sa.postinstall_verify = boom_verify
            r = _run_install()
            check(r.kind == sa.OK and calls == ["start", ("refresh", "")] and err_line in sa.full_log_text(),
                  f"一键安装（测试包）：核对自身出错 → 出错说明进日志，快照这一步空转（实际 {calls}）")
        finally:
            _lfp_patch.stop()
            (sa.testkit_enabled, sa.testkit_start, sa.testkit_resnapshot_log, sa.health_check, sa.preinstall_check,
             sa.preinstall_cleanup, sa.postinstall_verify, sa.scan_installed, sa.standard_install, sa._Probe, sa._log_size) = saved_m10b
finally:
    if saved_temp is None:
        os.environ.pop("TEMP", None)
    else:
        os.environ["TEMP"] = saved_temp


# 守卫（2026-12-08 oracle S3）：全套用例跑完，真实安装器日志必须与开跑前完全一致（大小与 mtime 都不变）
check(_log_state() == _LOG_GUARD_BEFORE, "守卫：真实安装器日志全程未被改动（大小与 mtime 不变）")
print(f"real log untouched: {_REAL_LOG_FILE_PATH()}")
# 2026-12-09 oracle D2-05：机器级目录以标准变量 ProgramW6432 为准（原先的 ProgramW6432Node 不是系统变量）。
# 只看取值那一行代码——docstring 里保留了 ProgramW6432Node 的历史说明，不能因此误报。
_src_mdir = _inspect.getsource(sa._machine_dir)
_mdir_base_line = next(ln for ln in _src_mdir.splitlines() if "base = os.environ.get" in ln)
check('os.environ.get("ProgramW6432")' in _mdir_base_line and 'os.environ.get("ProgramW6432Node")' not in _mdir_base_line,
      "机器级目录：_machine_dir 的取值行读标准变量 ProgramW6432，不再读不存在的 ProgramW6432Node")
with mock.patch.dict(os.environ, {"ProgramFiles": r"C:\Program Files (x86)", "ProgramW6432": r"C:\Program Files"}):
    _env_mdir = sa._machine_dir()
check(_env_mdir == os.path.join(r"C:\Program Files", "AttachLink"),
      "机器级目录：32 位程序里 ProgramFiles=(x86)、ProgramW6432=C:\\Program Files → 取 ProgramW6432")
_env_saved = {k: os.environ.pop(k, None) for k in ("ProgramW6432",)}
try:
    os.environ["ProgramFiles"] = r"D:\PF32"
    check(sa._machine_dir() == os.path.join(r"D:\PF32", "AttachLink"),
          "机器级目录：没有 ProgramW6432（32 位系统）→ 退回 ProgramFiles")
    os.environ.pop("ProgramFiles", None)
    check(sa._machine_dir() == os.path.join(r"C:\Program Files", "AttachLink"),
          "机器级目录：两个变量都没有 → 退回写死的 C:\\Program Files")
finally:
    for k, v in _env_saved.items():
        if v is not None:
            os.environ[k] = v

print("RESULT:", "PASS" if ok else "FAIL")
# 退出码与结果一致（2026-12-09 复核 P3）：只看退出码的自动化 / 回归驱动不能把 RESULT: FAIL 当成通过
raise SystemExit(0 if ok else 1)
