# -*- coding: utf-8 -*-
r"""
AttachLink 安装器 —— 动作层（v1.6.0）
- 业务逻辑全部走内嵌的 PowerShell 脚本（setup.ps1 / install-elevated.ps1 / healthcheck.ps1），本模块只负责
  编排、退出码解读与结果文案，不含任何界面代码；界面见 setup_gui.py（不复制业务逻辑，单一事实源）。
- 动作（均接收一个带 .put(line) 的队列对象，逐行推送日志；返回 ActionResult）：
    install_all        一键安装 = standard_install 成功后再 deploy_elevated，最后自动 health_check
    standard_install   仅安装加载项（用户级）
    deploy_elevated    仅部署鼎信诺环境（机器级看门狗，弹 UAC）——界面不提供单独入口，只供 install_all
                       内部调用与 /deploy-elevated 自动化维护用；只装过加载项的机器重新「一键安装」覆盖即可
    uninstall          一键卸载（用户级 + 机器级看门狗；检测到机器级时弹一次 UAC）
    health_check       健康检查（纯只读：跑 scripts\healthcheck.ps1，逐条推送【通过】【留意】【异常】【跳过】
                       【信息】五种前缀的人读行；kind=ok/partial/fail，code=脚本退出码 0/10/1）
    check_update       检查更新（拉发布清单并与当前版本比较；不联网不安装）
    apply_update       一键更新（下载并校验新安装器 → 交接给新安装器安装；本进程随后退出）
  - 更新频道（2.0 线，2026-12-08 加）：check_update / apply_update 取的是【本安装器这条产品线】的清单——
    2.0 线 = 固定标签 latest-2.0 的「通道版本」里的 latest.json（1.x 线继续用 GitHub「最新版」）。
    清单的 channel 与签过名的 version 主版本号都必须属于本线，否则按「不是本产品线的清单」不采用。
    产品线常量与两道判断都在 setup_update.py 顶部「产品线」一段（移植到 1.x 线时只改那一段与标了
    「【频道分离】」的挂钩）。正式版发布前（线上只有测试包）2.0 线没有线上清单，「检查更新」会如实
    显示失败并给出发布页——属预期现象，不是安装器坏了。
 - testkit_start /    测试包配套（仅带 payload\testkit\TESTKIT_ON 标记的测试包）：一键安装结束后把记录工具放到
    testkit_stop       桌面并自动开始记录 / 卸载时停止记录；正式发布包里这两个函数不做任何事
 - 附带工具：第三方 Re-Filing 不随本安装器分发（2026-12-14 改）：界面「下载 Re-Filing 最新版」把它下到用户
   自选的文件夹（setup_refiling_fetch.py：取官方清单、核 SHA-256、写 .part 后原子替换），此后由 Re-Filing 自己
   在原地更新；安装器不安装、不建快捷方式、卸载也不碰那个文件夹。
  - 安装器副本（2.0 第八轮，2026-12-08 加；整段可单独撤掉）：安装成功后（首次安装、覆盖安装、一键更新交接后的
    那次安装）把正在运行的安装器自己复制到 %LOCALAPPDATA%\Programs\AttachLink\AttachLinkSetup.exe，功能区
    「检查更新」异步启动这份副本（参数 /ribbon-check-update），不占用 Excel。卸载时删除副本（仅当它在预期位置）。
    用脚本手动安装的机器没有安装器、也就没有副本——功能区那一侧自动退回「打开发布页」。
    这一段的全部代码：常量 INSTALLER_COPY_* / RIBBON_CHECK_MODE / RELEASES_URL、is_frozen / installer_copy_path /
    install_installer_copy / uninstall_installer_copy / ribbon_check_update / is_elevated，以及
    standard_install、uninstall、run_cli 里的三处调用（都带「安装器副本」或「功能区」字样的注释）。
  - 安装前检查 + 旧版清理（2.0 第九轮，2026-12-08 加；整段可单独撤掉）：一键安装开始前，只在用户权限下检测旧版可能
    留下的内容（用户级加载项 / 指向其它路径的加载项登记 / 用户级与机器级受信任位置 / 机器级部署目录 / 计划任务 /
    安装器副本 / 正在记录的测试记录器），不读版本号、不比较版本——查到就一律按旧版处理；清掉覆盖安装清不掉的旧版
    残留（正在记录的测试记录），装完后再核对一遍，结论并进结果正文、
    同时写进安装器日志（测试包带回的日志快照在核对之后重新复制，也带上了）。
    用户级与机器级的同名组件仍由原来的覆盖安装处理（只弹一次 UAC），这部分没有改。
    这一段的全部代码：常量 PRE_* / MACHINE_TASK_NAME / PRE_PROBE_TASK_ENV / PRE_TESTKIT_REINSTALL_PACKS、_Probe /
    scan_installed / preinstall_check / preinstall_cleanup / stop_testkit_recorder / postinstall_verify /
    testkit_resnapshot_log，以及 install_all 里标了「2.0 第九轮」的几处调用。
- 静默参数（供自动化验证 / 高级用户）：
    AttachLinkSetup.exe /install-all        一键安装（= /install 成功后接着 /deploy-elevated，成功后自动健康检查）
    AttachLinkSetup.exe /install            仅安装加载项（标准安装）
    AttachLinkSetup.exe /deploy-elevated    仅部署鼎信诺环境（弹 UAC；自动化 / 维护用，界面无此入口）
    AttachLinkSetup.exe /uninstall          一键卸载（用户级 + 机器级看门狗；检测到机器级时弹一次 UAC）
    AttachLinkSetup.exe /uninstall-elevated 仅卸载机器级（弹 UAC，兼容保留）
    AttachLinkSetup.exe /healthcheck        健康检查（纯只读；机器级各项在未部署时显示【跳过】属正常）
    AttachLinkSetup.exe /selfcheck          自检（校验内嵌文件完整性）
    AttachLinkSetup.exe /check-update       检查更新（0=已是最新，20=有新版本，21=检查失败）
    AttachLinkSetup.exe /update             一键更新（0=已交接或已是最新/试运行，22=失败）
      /check-update 与 /update 的附加参数：--update-dry-run（只下载校验不安装）、
      --mirror <加速前缀>、--manifest-url <清单地址>（指向回环地址时允许 http，供本地测试）
    AttachLinkSetup.exe /ribbon-check-update  功能区「检查更新」用的窗口模式（见下文「安装器副本」）：
      打开安装器窗口并自动开始检查，关闭窗口时的退出码同 /check-update（0=已是最新，20=有新版本，21=检查失败）；
      不需要管理员权限。附加 --silent 时不开窗口，按静默方式检查并返回同样的退出码（自动化验证用），
      并接受 /check-update 的 --mirror、--manifest-url；窗口模式不读这两个参数，清单地址只认环境变量
      ATTACHLINK_UPDATE_MANIFEST_URL（仅回环地址，供本地验证）
- 更新交接参数（由新安装器在交接时自动携带，勿手工构造）：
    --updated-from <旧exe路径> [--wait-pid <旧进程pid>]
    任何启动方式下检测到 --updated-from，都会先尝试把旧安装器文件替换为本安装器的副本
    （等 --wait-pid 指定的旧进程退出后再动文件），替换结果记入日志，然后继续执行本行动作。
    交接模式下，命令行结束时的日志快照写到【旧安装器所在目录】（新安装器运行在 %TEMP% 更新
    临时目录里，快照写在那里用户看不到）；目录不存在/不可写时维持现状写 exe 所在目录。
    界面图形模式请调用本模块的公开入口 handle_update_handoff()（run_cli 已自动调用）。
- 界面层本地演示钩子：环境变量 ATTACHLINK_UPDATE_MANIFEST_URL 提供默认清单地址——只在
  check_update / apply_update 未显式传入 manifest_url 时读取，且只接受回环主机
  （127.0.0.1 / localhost）的 http/https 地址，其余值忽略并写一行日志说明。
- 退出码：0 成功；2 Excel 在运行（安装）/ 卸载预检未通过（Excel 在运行或加载项文件被占用，卸载未执行）；
  3 安装包不完整；8 卸载未完全成功（机器级残留或 UAC 取消）；9 加载项列表清理未完全成功（仅登记残留）；
  10 卸载未完全成功（用户级有残留清单）；12 鼎信诺环境未部署（使用了其他管理员账户授权）；
  13 鼎信诺环境未部署（计划任务登记后核对不符，多半是安全软件拦截）；
  1223 UAC 被取消；20 有新版本（/check-update、/ribbon-check-update）；21 检查更新失败（/check-update、
  /ribbon-check-update）；22 一键更新失败；
  1 其他失败（含健康检查脚本自身出错）。健康检查的 10 = 有 fail（仅 /healthcheck 与安装后的自动检查）。
  /install-all 任一步失败即返回该步退出码（第一步失败不会继续第二步；第二步失败时用户级已装好，
  结果为「部分完成」而非全失败）。健康检查不改变 /install-all 的退出码，只把结论合并进标题与正文。
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid
import zipfile
from dataclasses import dataclass

import setup_update  # 同目录模块：更新的网络与文件逻辑（清单/下载/校验/解压/交接）都在那里，本模块只做编排与文案

VERSION_FILE = "VERSION.txt"   # 相对 payload_dir()；曾误写成 "payload\VERSION.txt" 导致读到 payload\payload\… 而显示「未知版本」
APP_TITLE = "AttachLink 安装器"
ENV_MANIFEST_URL = "ATTACHLINK_UPDATE_MANIFEST_URL"   # 界面层本地演示钩子：默认清单地址（仅允许回环主机）
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}

# 结果类别：成功 / 部分完成（用户级已装好，机器级未完成）/ 失败
OK, PARTIAL, FAIL = "ok", "partial", "fail"
UAC_CANCELLED = 1223
TASK_REGISTER_FAILED = 13   # install-elevated.ps1：计划任务登记后核对不符（安全软件拦截 / 更新不了旧任务）

_HINTS = {
    1: "常见原因：Excel 或 WPS 表格仍开着、占用了加载项文件；或本机 PowerShell 执行策略是 AllSigned / Restricted、"
       "PowerShell 被系统禁用——这时备用入口 scripts\\setup.ps1 也同样运行不了，需联系 IT 放行后重试",
    2: "请先关闭所有 Excel（含鼎信诺）与 WPS（表格、文字、演示都算）后重试",
    3: "安装包不完整，请联系分发人",
    8: "卸载未完全成功（机器级看门狗残留或 UAC 被取消），详见日志",
    9: "加载项列表登记未能完全清理，请关闭所有 Excel 后重新运行卸载；详见日志里的警告",
    10: "卸载未完全成功（有残留），请关闭所有 Excel / WPS 表格后重新运行卸载，仍失败则按清单手动处理",
    12: "请用当前登录账户的管理员身份重新授权；如果当前账户不是管理员，请联系维护者",
    13: "计划任务没能登记成预期的样子，多半是安全软件（如 360）拦截了对计划任务的修改或创建："
        "请把本安装器和 C:\\Program Files\\AttachLink 加入安全软件的信任区（或先暂时退出安全软件）后重新「一键安装」；仍不行请把日志发给维护者",
    21: "未能获取最新版本信息，可稍后重试，或手动到 https://github.com/jasonisbrave/attachlink/releases 下载",
    22: "自动更新未完成，可重试一次，或手动到 https://github.com/jasonisbrave/attachlink/releases 下载",
}

# 卸载分支 setup.ps1 打印残留清单的标记行（「卸载未完全成功，以下项目未能清除：」），
# 其后以「- 」开头的行即残留项——据此从子进程输出里把清单截进结果正文。
_RESIDUE_MARKER = "以下项目未能清除"
# 卸载没走到最后（退出码 8 / 9 / 10）时如实说明：这些收尾只在完全成功（退出码 0）时才做（2026-12-09 council DS-R2）
_UNINSTALL_LEFTOVER_NOTE = ("\n\n注：安装器副本（功能区「检查更新」用的那份）与测试记录器这次没有清理；"
                            "重新运行一次卸载、完全成功后才会一并清掉。")

# 测试包配套的「测试记录」工具（只有 build\make-exe.ps1 -TestKit 构建的测试包携带，正式发布包没有）。
# payload\testkit\TESTKIT_ON 标记存在时：一键安装结束后把记录脚本和两个 cmd 放到桌面的 AttachLink_test
# 文件夹并自动开始记录（selfcheck 同时核对这几个文件）；卸载时停止后台记录（文件与已有记录保留）。
# 正式发布包没有这个目录，行为与之前完全一致。
TESTKIT_DIR = "testkit"
TESTKIT_MARKER = "TESTKIT_ON"
TESTKIT_SCRIPT = "AttachLinkTestRecorder.ps1"
# 内嵌文件（相对 payload_dir()）→ 落到记录工具文件夹里的相对路径。前三个是工具本身（cmd 改成中文名方便
# 同事辨认）；后三个是一份「迷你安装包」，让记录工具文件夹里的健康检查能独立运行（与安装器同款脚本、
# 同款版本比对），同事删掉安装器之后「停止并打包」照样带一份健康检查结果。
TESTKIT_FILES = {
    "testkit\\AttachLinkTestRecorder.ps1": "AttachLinkTestRecorder.ps1",
    "testkit\\start-recording.cmd": "重新开始记录.cmd",
    "testkit\\stop-and-pack.cmd": "停止记录并打包.cmd",
    "scripts\\healthcheck.ps1": "hc\\scripts\\healthcheck.ps1",
    "scripts\\watchdog.ps1": "hc\\scripts\\watchdog.ps1",
    "dist\\AttachLink.xlam": "hc\\dist\\AttachLink.xlam",
}
TESTKIT_FOLDER_NAME = "AttachLink_test"
TESTKIT_LOCATOR_FILE = "testkit-dir.txt"   # %LOCALAPPDATA%\AttachLink\ 下的一行文本：记录工具实际所在的目录
TESTKIT_LOG_SNAPSHOT = "AttachLinkSetup-install.log"   # 记录工具文件夹里的一份安装器日志快照（放置工具时复制一次，装完核对后再覆盖一次）
# 脚本输出的 ASCII 标记行（不依赖控制台编码）
TESTKIT_STARTED = "RECORDER_STARTED"
TESTKIT_STOPPED = "RECORDER_STOPPED"
TESTKIT_NOT_RUNNING = "RECORDER_NOT_RUNNING"


class _TeeQueue:
    """转发队列：把子进程输出行推给界面（或落盘队列）的同时留一份副本，供截取残留清单。"""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.lines = []

    def put(self, x) -> None:
        self.lines.append(x)
        self.inner.put(x)


def _extract_residue_lines(lines) -> list:
    """从子进程输出截取「以下项目未能清除：」之后的「- 残留项」行。"""
    out, on = [], False
    for raw in lines:
        ln = str(raw).rstrip("\r\n")
        if _RESIDUE_MARKER in ln:
            on = True
            continue
        if on:
            s = ln.strip()
            if s.startswith("- "):
                out.append(s[2:].strip())
            elif s:
                break
    return out


# ---------------- 路径与日志文件 ----------------

def payload_dir() -> str:
    """PyInstaller onefile 运行时解包目录；源码直跑时用 packaging/payload"""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, "payload")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "payload")


def read_version() -> str:
    try:
        with open(os.path.join(payload_dir(), VERSION_FILE), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "未知版本"


def log_file_path() -> str:
    return os.path.join(os.environ.get("TEMP", "."), "AttachLinkSetup.log")


def exe_dir() -> str:
    """安装器 exe 所在目录（分发 zip 的解压文件夹）"""
    if hasattr(sys, "frozen"):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def save_log_beside_exe(text: str, extra_note: str = "", target_dir: str | None = None) -> str:
    """把日志快照另存到安装器所在目录（AttachLinkSetup.log，覆盖写），返回目标路径。
    target_dir 显式给出时写该目录（交接模式：--updated-from 的旧安装器所在目录——新安装器
    从 %TEMP% 临时目录启动，快照写在那里用户看不到）；目标不可写时静默失败返回空串（提示回落到 %TEMP% 路径）。"""
    target = os.path.join(target_dir if target_dir else exe_dir(), "AttachLinkSetup.log")
    try:
        with open(target, "w", encoding="utf-8") as f:
            f.write(text)
            if extra_note:
                f.write("\n" + extra_note + "\n")
        return target
    except OSError:
        return ""


def append_log_file(text: str) -> None:
    try:
        with open(log_file_path(), "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass


def full_log_text() -> str:
    try:
        with open(log_file_path(), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


# 安装日志末尾挑错误行用的标记（2026-12-08 council A：PowerShell 子进程的错误 / 异常 / 失败行的常见字样；
# 「占用」「未能」：build\install.ps1 报「文件被占用：…」时不带「错误 / 失败」字样，2026-12-08 修复轮独立复核补上）
_TAIL_ERROR_MARKERS = ("错误", "失败", "异常", "占用", "未能", "Error", "Exception")
# 这些是本安装器自己写的结论 / 分隔行，不算子进程的错误信息；
# 「+ 所在位置 …」「+ CategoryInfo …」「+ FullyQualifiedErrorId …」是 PowerShell 报错的后续行，
# 不是错误本身（2026-12-08 评审会 A：结果正文只放错误行，最多 3 行、每行最多 200 字）
_TAIL_SKIP_PREFIXES = ("[结果]", "=====", "[silent", "[安装检查]", "[健康检查]",
                       "+ 所在位置", "+ CategoryInfo", "+ FullyQualifiedErrorId")
# scripts/setup.ps1 在子脚本失败后补的那句通用话：真正的错误在它上面，留着它只会挤掉有用的行
_TAIL_SKIP_EXACT = ("安装失败，请把上方错误信息反馈给分发人。",)


def _is_tail_noise(ln: str) -> bool:
    """安装器自己写的结论 / 分隔行、健康检查行，以及 PowerShell 报错的装饰行——都不是错误本身，不进正文。
    装饰行 = 「At 文件:行 char:列」的位置行、以「+ 」开头的源码回显（throw 那一行的源码也带「占用 / 失败」字样，
    不滤掉会把真正的错误行挤出正文）、CategoryInfo、FullyQualifiedErrorId（2026-12-08 真机回归后补全）。"""
    if ln.startswith(_TAIL_SKIP_PREFIXES) or ln in _TAIL_SKIP_EXACT:
        return True
    if ln.startswith("+ "):
        return True
    # 位置行：英文「At D:\x.ps1:3 char:9」「At line:5 char:9」，中文「所在位置 D:\x.ps1:3 字符: 9」「所在位置 行:5 字符: 9」
    return (ln.startswith("At ") and " char:" in ln) or ln.startswith("所在位置")


# 这一次运行的起点：安装器每个动作开头写的标题行、上一次动作的结论行
_RUN_BOUNDARY_PREFIXES = ("===== AttachLinkSetup ", "[结果]")

# build\install.ps1 在「用于注销的 Excel 实例超时没退出、已由卸载程序结束」时写的那句话（取其中一段）
_FORCED_STOP_MARK = "结束它后继续清理"


def _log_tail_errors(max_lines: int = 3, scan: int = 40, max_chars: int = 200, lines=None) -> str:
    """安装以退出码 1 失败时，从安装日志（%TEMP%\\AttachLinkSetup.log）**这一次运行**的末尾若干条非空行里
    挑出错误 / 异常 / 失败行，最多 max_lines 行、每行最多 max_chars 个字符（超长截断加「…」），
    拼成一段（\\n 分隔）；挑不出或读不到日志返回空串。
    只看这一次运行：日志是跨运行追加的，从最后一个「=====」标题行或「[结果]」结论行之后算起——
    这一次失败写得短时，整份日志的末尾会带出上一次成功运行的收尾，健康检查里「无错误关键字」
    「且无异常」这类字样会被当成错误行（2026-12-08 真机回归发现）。
    再只看末尾：子进程的错误就落在它刚输出完的位置。
    行的来源二选一：给了 lines（这一次子进程输出的内存副本）就直接用它；没给才去读安装日志。
    界面那一路必须给 lines——日志是界面线程隔一会儿才把队列里的行落盘，子进程刚失败就去读文件，
    可能只读得到标题、读不到这一次的报错，提示时有时无（2026-12-08 oracle 复核发现 1）。"""
    if lines is None:
        try:
            with open(log_file_path(), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return ""
    nonempty = [ln.strip() for ln in lines if ln.strip()]
    # 这一次的结论行要等动作结束才写，所以最后一个边界通常就是这一次的标题行；
    # 这一次没写标题行时，就是上一次的结论行——两种情况都取「最后一个边界之后」
    bounds = [i for i, ln in enumerate(nonempty) if ln.startswith(_RUN_BOUNDARY_PREFIXES)]
    this_run = nonempty[bounds[-1] + 1:] if bounds else nonempty
    tail = [ln for ln in this_run[-scan:] if not _is_tail_noise(ln)]
    hits = [ln for ln in tail if any(m in ln for m in _TAIL_ERROR_MARKERS)]
    out = []
    for ln in hits[-max_lines:]:
        if len(ln) > max_chars:
            ln = ln[:max_chars - 1] + "…"
        out.append(ln)
    return "\n".join(out)


def _log_size() -> int:
    """安装器日志当前的大小（读不到按 0 计）"""
    try:
        return os.path.getsize(log_file_path())
    except OSError:
        return 0


# ---------------- 结果对象 ----------------

@dataclass
class ActionResult:
    kind: str       # OK / PARTIAL / FAIL
    code: int       # 退出码（静默模式返回给调用方）
    title: str      # 状态栏一句话
    body: str       # 弹窗正文（不含日志位置）
    hint: str = ""  # 失败原因提示（仅失败类）

    def dialog_text(self, log_where: str) -> str:
        """弹窗全文：正文 +（失败原因）+ 日志位置"""
        if self.kind == OK:
            return self.body
        if self.kind == PARTIAL:
            return self.body + "\n\n" + log_where + "\n如需排查，请把该日志发送给分发人。"
        text = self.body
        if self.hint:
            text += "\n\n" + self.hint
        return text + "\n\n" + log_where + "\n请把该日志发送给分发人排查。"


def _failed(code: int, title: str, body: str) -> ActionResult:
    return ActionResult(FAIL, code, title, body, _HINTS.get(code, ""))


def safe(action, outq) -> ActionResult:
    """执行动作，未预期异常转成失败结果（调用方线程不抛异常）"""
    try:
        return action(outq)
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[异常] {e}\n")
        return ActionResult(FAIL, 1, "发生异常", f"执行过程中出现异常：{e}")


# ---------------- PowerShell 调用 ----------------

class Runner:
    """运行 PowerShell 子进程，stdout 逐行送入队列"""

    def __init__(self, outq) -> None:
        self.outq = outq

    def run(self, args: list, cwd: str) -> int:
        self.outq.put("$ " + " ".join(args[:4]) + " ...\n")
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            self.outq.put(line)
        proc.stdout.close()
        return proc.wait()

    def run_elevated(self, target: str) -> int:
        """经 run-elevated.ps1 提权运行目标脚本：UAC 由系统弹出，日志回传临时文件"""
        return self.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             os.path.join(payload_dir(), "run-elevated.ps1"), target],
            payload_dir(),
        )


def _ps(script_rel: str, extra: list | None = None) -> list:
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            os.path.join(payload_dir(), script_rel)]
    return args + (extra or [])


# ---------------- 动作 ----------------

def standard_install(outq, label: str = "") -> ActionResult:
    """用户级：复制 xlam → 受信任位置 → 注册启用加载项"""
    if label:
        outq.put("\n" + label + "\n")
    # 留一份这次子进程输出的内存副本：失败正文从它里面挑，不等界面线程把队列里的行落盘（见 _log_tail_errors）
    capture = _TeeQueue(outq)
    code = Runner(capture).run(_ps("scripts\\setup.ps1", ["-NonInteractive"]), payload_dir())
    if code == 0:
        # 功能区「检查更新」用的安装器副本（可单独撤掉）：放置 / 刷新；任何失败只记一行，不影响安装结果
        try:
            install_installer_copy(outq)
        except Exception as e:  # noqa: BLE001
            outq.put(f"[安装器副本] 出错（不影响安装结果）：{e}\n")
        return ActionResult(
            OK, 0, "加载项已启用",
            "加载项已安装并启用。\n\n"
            "请【完全退出并重新打开 Excel】后使用：顶部功能区会出现「AttachLink」选项卡（排在标签行最后），点「附件链接」或按 Ctrl+Shift+K 即可插入附件链接。\n\n"
            "如需在本机以管理员运行的鼎信诺里编制底稿，还要部署鼎信诺环境：\n"
            "重新运行本安装器，点「一键安装」即可（会覆盖安装加载项并部署鼎信诺环境）。")
    if code == 2:
        # scripts\setup.ps1 -NonInteractive：检测到存活的 Excel / WPS 表格就什么都不做、退出码 2（2026-12-08 oracle T2：
        # 以前笼统写成「加载项安装失败」，其实这一步没有执行；2026-12-08 council A：WPS 一并算。
        # 整合模式的 WPS 里文字 / 演示 / 表格都在 wps.exe 进程里，脚本分不出来、按「有主窗口的 WPS」拦，
        # 所以标题 / 正文 / 原因提示都写「WPS（表格、文字、演示）」，与脚本同口径——
        # 别让开着 WPS 文字的用户只关了表格、反复失败又看不出原因（2026-12-08 修复轮独立复核）
        return ActionResult(
            FAIL, 2, "加载项安装未执行：Excel / WPS（表格、文字、演示）正在运行",
            "检测到 Excel 或 WPS（表格、文字、演示都算）正在运行，本次安装没有执行，已安装的内容未做任何改动。",
            _HINTS[2])
    # 2026-12-08 council A：通用失败（常见退出码 1）时把安装日志末尾的错误行并进正文，别只给一句通用文案
    body = "加载项未能安装。"
    tail = _log_tail_errors(lines=capture.lines)
    if tail:
        body += "\n\n安装日志末尾的错误信息：\n" + tail
    return _failed(code, f"加载项安装失败（退出码 {code}）", body)


def deploy_elevated(outq, label: str = "") -> ActionResult:
    """机器级：Program Files 部署 xlam + 看门狗、HKLM 受信任位置、登录计划任务（弹一次 UAC）"""
    if label:
        outq.put("\n" + label + "\n")
    code = Runner(outq).run_elevated("build\\install-elevated.ps1")
    if code == 0:
        return ActionResult(
            OK, 0, "鼎信诺环境已部署",
            "机器级看门狗已部署并请求启动（15 秒后的健康检查会核对其心跳）。\n\n"
            "请完全退出并重新打开鼎信诺和 Excel：在鼎信诺里打开底稿约 2~4 秒后，功能区「AttachLink」选项卡自动出现（排在标签行最后）。")
    if code == UAC_CANCELLED:
        return ActionResult(FAIL, code, "鼎信诺环境未部署（授权被取消）",
                            "管理员授权被取消，鼎信诺环境未部署。\n需要时请重新运行并允许授权。")
    if code == 12:
        return ActionResult(FAIL, code, "鼎信诺环境未部署（使用了其他管理员账户授权）",
                            "安装时使用了另一个管理员账户授权：看门狗计划任务只能登记在该管理员名下，"
                            "当前登录的用户登录时不会启动，鼎信诺环境对当前用户无效。\n\n"
                            "请用当前登录账户的管理员身份重新授权；如果当前账户不是管理员，请联系维护者。",
                            _HINTS[12])
    if code == TASK_REGISTER_FAILED:
        return ActionResult(FAIL, code, "鼎信诺环境未部署（计划任务没能登记成预期的样子）",
                            "计划任务登记后与预期不符，看门狗没有在运行。\n\n" + _HINTS[13] + "。",
                            _HINTS[13])
    return _failed(code, f"鼎信诺环境部署失败（退出码 {code}）", "机器级看门狗未能部署。")


_STEP2_LABEL = "［2/2］部署鼎信诺环境（将弹出管理员授权，请点「是」）"


def _machine_install_stale() -> bool:
    """一键安装中途状态判定：机器级部署目录里已有加载项（AttachLink.xlam），但与包内不一致——
    xlam 与包内 payload\\dist 的 SHA-256 不同，或看门狗文件缺失 / 不一致（以 postinstall_verify 的比较逻辑为准：
    watchdog.ps1 缺失即不一致；.NET 引擎 AttachLink.Watchdog.exe 缺失属 -LegacyPowerShell 形态，不算不一致）。
    供 install_all 在用户级步骤成功后、机器级部署前提示「上面带 ⚠ 的那段是一键安装的中途状态」。
    判定自身出错按 False 处理（不提示）；全新安装（机器级没有 xlam）与同版本覆盖（全部一致）也返回 False。"""
    try:
        mdir = _machine_dir()
        xlam = os.path.join(mdir, "AttachLink.xlam")
        if not os.path.isfile(xlam):
            return False
        pdir = payload_dir()
        if not _same_file_content(os.path.join(pdir, "dist", "AttachLink.xlam"), xlam):
            return True
        if not _same_file_content(os.path.join(pdir, "scripts", "watchdog.ps1"), os.path.join(mdir, "watchdog.ps1")):
            return True
        pkg_launcher = os.path.join(pdir, "dist", "AttachLink.WatchdogLauncher.exe")
        if os.path.isfile(pkg_launcher) and not _same_file_content(pkg_launcher, os.path.join(mdir, "AttachLink.WatchdogLauncher.exe")):
            return True
        return False
    except Exception:  # noqa: BLE001  判定出错不提示，也不影响安装
        return False


def install_all(outq) -> ActionResult:
    """一键安装：先用户级（失败即停），再机器级（UAC 取消 / 失败 = 部分完成），成功后自动健康检查"""
    # 安装前检查（2.0 第九轮，可单独撤掉）：只在用户权限下检测旧版留下的内容（不读版本号、不比较版本），如实写进日志。
    # 检测自身出错只记一行，不影响安装。动手前先在窗口里写一行：查询计划任务要起一个 PowerShell，可能要几秒。
    pre = None
    try:
        outq.put("\n安装前检查（只读，不改任何东西，可能要几秒）…\n")
        pre = preinstall_check(outq)
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[安装检查] 自身出错（不影响安装结果）：{e}\n")
    first = standard_install(outq, "［1/2］安装加载项（用户级）")
    if first.kind != OK:
        return first
    # 一键安装中途状态说明（2026-12-08）：用户级刚换成新版本时，若机器级还是旧版 / 不完整，上面 build\install.ps1
    # 打印的「⚠ …请再点一次「一键安装」…」提示块在这里会被升级过来的同事误读成「还要再手动操作一次」——紧接着
    # 补一行说明：下一步［2/2］会自动同步。判定出错不提示；全新安装 / 同版本覆盖也不提示。
    if _machine_install_stale():
        outq.put("\n[安装检查] 说明：上面带「⚠」的那段是一键安装中途的状态——用户级刚换成新版本，鼎信诺环境（机器级）"
                 "还是原来的；下一步「" + _STEP2_LABEL + "」会自动同步，不需要另外再点「一键安装」。\n")
    # 清掉旧版残留（2.0 第九轮，可单独撤掉）：用户级已经装好之后才动手——第一步失败（例如 Excel 还开着）时，
    # 原来的测试记录等一概不动；这一步自身出错也只记一行。
    pre_lines = []
    try:
        pre_lines = preinstall_cleanup(outq, pre) or []
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[安装检查] 清理旧版内容时出错（不影响安装结果）：{e}\n")
    second = deploy_elevated(outq, _STEP2_LABEL)
    if second.kind == OK:
        result = ActionResult(
            OK, 0, "一键安装完成",
            "加载项已启用，鼎信诺环境已部署。\n\n"
            "请【完全退出并重新打开 Excel（及鼎信诺）】后使用：\n"
            "· 顶部功能区会出现「AttachLink」选项卡（排在标签行最后），点「附件链接」或按 Ctrl+Shift+K 即可插入附件链接\n"
            "· 在鼎信诺里打开底稿约 2~4 秒后，功能区「AttachLink」选项卡自动出现")
    elif second.code == UAC_CANCELLED:
        result = ActionResult(
            PARTIAL, UAC_CANCELLED, "加载项已安装，鼎信诺环境未部署",
            "管理员授权被取消，鼎信诺环境未部署。\n\n"
            "· 不使用鼎信诺的同事：现在就可以使用，重新打开 Excel 即可。\n"
            "· 需要在鼎信诺里编制底稿的同事：请重新运行并允许授权（或请 IT 用管理员账户协助）。")
    elif second.code == 12:
        result = ActionResult(
            PARTIAL, 12, "加载项已安装，鼎信诺环境未部署（使用了其他管理员账户授权）",
            "安装时使用了另一个管理员账户授权：看门狗计划任务只能登记在该管理员名下，"
            "当前登录的用户登录时不会启动，鼎信诺环境对当前用户无效。\n\n"
            "· 用户级加载项已装在发起安装的账户下；若这次换了另一个管理员账户运行整个安装器，"
            "加载项会装到那个账户的配置里、你当前的账户用不上——请用自己当前的账户直接双击重新运行安装器。\n"
            "· 需要在鼎信诺里编制底稿的同事：请用当前登录账户的管理员身份重新运行「一键安装」；"
            "如果当前账户不是管理员，请联系维护者。")
    elif second.code == TASK_REGISTER_FAILED:
        result = ActionResult(
            PARTIAL, TASK_REGISTER_FAILED, "加载项已安装，鼎信诺环境未部署（计划任务没能登记成预期的样子）",
            "计划任务登记后与预期不符，看门狗没有在运行——多半是安全软件拦截了对计划任务的修改或创建。\n\n"
            "· 日常使用 Excel 里的加载项功能不受影响，重新打开 Excel 即可。\n"
            "· 需要在鼎信诺里编制底稿的同事：" + _HINTS[13] + "。")
    else:
        result = ActionResult(
            PARTIAL, second.code, "加载项已安装，鼎信诺环境部署失败",
            f"机器级看门狗未能部署（退出码 {second.code}）。\n\n"
            "· 日常 Excel 里的加载项功能不受影响，重新打开 Excel 即可使用。\n"
            "· 需要在鼎信诺里编制底稿的同事：请把日志反馈给分发人。")
    # 机器级没换成时的说明（2.0 第九轮，可单独撤掉）：安装前查到过机器级内容、而这一次没有完成机器级部署——
    # 用户级已经是本包的版本。机器级现在是什么状态、接下来怎么办，按退出码如实说（见 _machine_pending_note），
    # 日志和结果正文里各放一份。
    if second.kind != OK and pre is not None and _pre_found_machine(pre):
        note = _machine_pending_note(second.code)
        outq.put("\n[安装检查] " + note + "\n")   # 这句说明同时进日志
        result.body += "\n■ 安装检查：" + note
    # 旧版清理的结果只并入正文（例如「旧的测试记录已停止并打包」），不改变结论与退出码
    for ln in pre_lines:
        result.body += "\n" + ln
    # 安装后自动健康检查：等 15 秒心跳让看门狗完成首轮记录；自身出错只记一行，不影响安装结论与退出码
    try:
        hc = health_check(outq, heartbeat_wait_s=15)
        if hc.kind == FAIL:
            # hc.title 形如「健康检查：N 项异常」→ 取「N 项异常」
            tail = hc.title.split("：", 1)[1] if "：" in hc.title else hc.title
            if result.kind == OK:
                result.kind = PARTIAL
                result.title = f"安装完成，但健康检查发现 {tail}"
            result.body += f"\n■ 健康检查：发现 {tail}（详情见日志，可点「健康检查」重新查看）"
        elif hc.kind == PARTIAL:
            # 只有「需留意」（无异常）：kind 与退出码不变（README：健康检查不改变 /install-all 的退出码），
            # 但结论必须并进正文——README 承诺「有需留意 / 异常项时结果会列出」
            tail = hc.title.split("：", 1)[1] if "：" in hc.title else hc.title
            detail = "\n".join(hc.body.splitlines()[1:])   # hc.body 首行是汇总，其后逐条为「· id 消息（处置：提示）」
            result.body += f"\n■ 健康检查：{tail}" + (f"：\n{detail}" if detail else "（详情见日志）")
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[健康检查] 自身出错（不影响安装结果）：{e}\n")
    # 测试包配套：自动开始测试记录（只带 TESTKIT_ON 标记的测试包才有）；自身出错只记一行，不影响安装结论与退出码
    try:
        note = testkit_start(outq)
        if note:
            result.body += "\n" + note
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[测试记录] 自身出错（不影响安装结果）：{e}\n")
    # 装完核对（2.0 第九轮，可单独撤掉）：安装前查到的每一项，现在都应是本包的版本或已清除。结论并进正文，
    # 同时写进日志（postinstall_verify 里）：全部正常只加一行；核心项仍是旧版 → OK 降为 PARTIAL（退出码不变）；
    # 可选组件（Re-Filing 旧版被占用等）只加说明行。
    vres = {}
    try:
        vres = postinstall_verify(outq, pre, machine_deployed=(second.kind == OK))
        for ln in vres.get("lines", []):
            result.body += "\n" + ln
        if vres.get("core") and result.kind == OK:
            result.kind = PARTIAL
            result.title = f"安装完成，但安装检查发现 {vres['core']} 项旧版内容仍在"
        elif vres.get("core") and result.title.startswith("安装完成，但健康检查发现"):
            # 健康检查已经改过标题：两个结论都留在标题里，不互相覆盖
            result.title += f"；安装检查发现 {vres['core']} 项旧版内容仍在"
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[安装检查] 装完核对自身出错（不影响安装结果）：{e}\n")
    # 测试包：记录工具目录里的安装器日志快照在这里再复制一次（testkit_start 里那一份是在装完核对之前复制的），
    # 好让快照带上装完核对的结论；记录器的启动不推迟。出错只记一行，不影响安装结论与退出码。
    try:
        snap = testkit_resnapshot_log(vres.get("log_last", ""))
        if snap:
            outq.put(f"\n[测试记录] 日志快照已更新（带上装完核对的结论）：{snap}\n")
    except Exception as e:  # noqa: BLE001
        outq.put(f"\n[测试记录] 更新日志快照时出错（不影响安装结果）：{e}\n")
    return result


def uninstall(outq) -> ActionResult:
    """一键卸载：用户级 + 机器级看门狗（setup.ps1 -Uninstall 自动检测并弹一次 UAC）"""
    outq.put("\n一键卸载（用户级加载项 + 鼎信诺看门狗）…\n")
    tee = _TeeQueue(outq)
    code = Runner(tee).run(_ps("scripts\\setup.ps1", ["-Uninstall", "-NonInteractive"]), payload_dir())
    if code == 0:
        _uninstall_cleanup_tmp()
        body = ("用户级加载项与机器级看门狗均已卸载（按事实核验无残留）。\n\n"
                "已打开的 Excel 会话里，AttachLink 的功能区选项卡（旧版为右键菜单）会保留到该会话关闭；重新打开 Excel 后不再出现。")
        # 功能区「检查更新」用的安装器副本（可单独撤掉）：卸载时删除；结果如实并进正文，失败不影响卸载结论。
        # 本来就没有副本（脚本手动安装的机器）时不往正文里加话，只在日志里记一行
        try:
            copy_res = uninstall_installer_copy(outq)
            if (isinstance(copy_res, dict) and copy_res.get("message")
                    and copy_res.get("status") != "absent"):
                body += "\n\n" + copy_res["message"] + "。"
        except Exception as e:  # noqa: BLE001
            outq.put(f"\n[安装器副本] 删除时出错（不影响卸载结果）：{e}\n")
        # 测试包配套：停止后台记录（只带 TESTKIT_ON 标记的测试包才有）；出错只记一行，不影响卸载结论
        try:
            note = testkit_stop(outq)
        except Exception as e:  # noqa: BLE001
            note = ""
            outq.put(f"\n[测试记录] 停止记录时出错（不影响卸载结果）：{e}\n")
        if note:
            body += "\n" + note
        title = "卸载完成"
        # 卸载第 1 步的辅助 Excel 实例超时没退出、由卸载程序结束时，正文里说明一句（不影响卸载结论）
        if any(_FORCED_STOP_MARK in ln for ln in tee.lines):
            body += "\n\n注：卸载时用于注销加载项的 Excel 实例没有按时退出，已由卸载程序结束；不影响卸载结果。"
        return ActionResult(OK, 0, title, body)
    if code == 2:
        return ActionResult(FAIL, 2, "卸载未执行：Excel / WPS 表格正在运行或加载项文件被占用",
                            "检测到 Excel 正在运行，或加载项文件被其它程序（含 WPS 表格）占用——"
                            "为避免「删不掉文件、旧会话退出时又把加载项登记写回注册表」的假卸载，本次卸载没有执行。",
                            _HINTS[2])
    if code == 10:
        residue = _extract_residue_lines(tee.lines)
        detail = ("\n".join("· " + r for r in residue)) if residue else "详见日志里的残留清单。"
        return _failed(code, "卸载未完全成功（有残留）",
                       "以下项目未能清除（用户级加载项与机器级看门狗分别核验，见清单）。"
                       "请关闭所有 Excel / WPS 表格后重新运行卸载；仍失败则按清单手动处理：\n" + detail
                       + _UNINSTALL_LEFTOVER_NOTE)
    if code == 9:
        return _failed(code, "卸载未完全成功（加载项列表清理未完全成功）",
                       "加载项已卸载，但加载项列表（Excel「文件 → 选项 → 加载项」里的那条登记）未能完全清理；"
                       "通常重新打开 Excel 后会自行消失，仍不行请关闭所有 Excel 后重新运行卸载。"
                       + _UNINSTALL_LEFTOVER_NOTE)
    if code == 8:
        residue = _extract_residue_lines(tee.lines)
        detail = ("\n".join("· " + r for r in residue)) if residue else "详见日志里的残留清单（含机器级）。"
        return _failed(code, "卸载未完全成功",
                       "机器级看门狗仍有残留，或管理员授权被取消。按事实核验到的残留如下（用户级如有残留也在其中）：\n"
                       + detail
                       + "\n请关闭所有 Excel / WPS 表格后重新运行卸载并允许管理员授权；"
                         "仍失败则在管理员 PowerShell 里执行 build\\install-elevated.ps1 -Uninstall。"
                       + _UNINSTALL_LEFTOVER_NOTE)
    return _failed(code, f"卸载失败（退出码 {code}）", "卸载未能完成。")


def _uninstall_cleanup_tmp() -> None:
    """卸载收尾（两级都卸干净后）：删除看门狗日志与轮转旧日志（存在才删），并清理更新临时根下超过 24 小时的旧子目录。
    不碰正在运行的子目录——卸载器自身可能正从某个 GUID 子目录里运行（_clean_stale_tmp_dirs 只删超时目录）。
    日志不存在 / 被占用时什么都不影响：绝不改变卸载结论与退出码 8 / 9 / 0 的含义（2026-12-08 council C）。"""
    for name in ("AttachLinkWatchdog.log", "AttachLinkWatchdog.prev.log"):
        try:
            wd_log = os.path.join(os.environ.get("TEMP", "."), name)
            if os.path.isfile(wd_log):
                os.remove(wd_log)
        except OSError:
            pass   # 占用 / 只读 / 权限不足：跳过这一份，继续收尾，不影响卸载结论
    try:
        tmp_root = os.path.join(os.environ.get("TEMP", "."), setup_update._TMP_DIR_NAME)
        if os.path.isdir(tmp_root):
            setup_update._clean_stale_tmp_dirs(tmp_root)
    except OSError:
        pass


def uninstall_elevated_only(outq) -> ActionResult:
    """兼容保留：仅卸载机器级

    参数传递路径（2026-12-08 修复后）：run_elevated 把 "build\\install-elevated.ps1 -Uninstall"
    交给 run-elevated.ps1（按第一个空格拆成脚本与参数行），提权侧 elevated-capture.ps1 再把
    参数行按空白拆成记号、以数组展开传给目标脚本——「-Uninstall」按参数名绑到 [switch]$Uninstall。
    （修复前整串被当成一个位置参数，误绑到 $WatchdogParentFilter 并写进 watchdog.conf。）
    成功结论「按事实核验无残留」的依据：install-elevated.ps1 卸载分支末尾对计划任务 / 部署目录 /
    HKLM 信任位置 / 看门狗进程逐一核对，有残留时 exit 8，不会走到这里。"""
    outq.put("\n仅卸载机器级看门狗…\n")
    code = Runner(outq).run_elevated("build\\install-elevated.ps1 -Uninstall")
    if code == 0:
        return ActionResult(OK, 0, "机器级看门狗已卸载", "机器级看门狗已卸载（按事实核验无残留）。用户级加载项未改动。")
    if code == 8:
        return _failed(code, "机器级卸载未完全成功", "机器级卸载已执行，但仍有残留（计划任务 / 部署目录 / HKLM 信任位置 / 看门狗进程），详见日志里的残留清单。")
    return _failed(code, f"机器级卸载失败（退出码 {code}）", "机器级看门狗未能卸载。")


# ---------------- 健康检查（纯只读） ----------------

# 界面按这五个前缀着色，不要改文案
_HC_PREFIX = {
    "ok": "【通过】", "warn": "【留意】", "fail": "【异常】", "skip": "【跳过】", "info": "【信息】",
}
_HC_STATUSES = frozenset(_HC_PREFIX)


class _ListQueue:
    """健康检查用的捕获队列：子进程原始协议行先进这里，解析后再推人读行进界面日志"""

    def __init__(self) -> None:
        self.lines = []

    def put(self, x) -> None:
        self.lines.append(x)


def _parse_hc_lines(lines):
    """解析 healthcheck.ps1 的协议行 → (items, summary)。
    items：[{'id','status','message','hint'}]（按输出顺序；HCHINT 回填到同 id 条目）；
    summary：{'ok','warn','fail','skip','info'} 计数字典或 None。非协议行忽略。"""
    items = []
    hints = {}
    summary = None
    for raw in lines:
        line = str(raw).lstrip("\ufeff").rstrip("\r\n")
        if not line.strip():
            continue
        parts = line.split("\t")
        if parts[0] == "HC" and len(parts) >= 3 and parts[1] == "SUMMARY":
            summary = {}
            for tok in " ".join(parts[2:]).split():
                key, _, val = tok.partition("=")
                summary[key] = int(val) if val.isdigit() else 0
            continue
        if parts[0] == "HC" and len(parts) == 4 and parts[2] in _HC_STATUSES:
            items.append({"id": parts[1], "status": parts[2], "message": parts[3], "hint": ""})
            continue
        if parts[0] == "HCHINT" and len(parts) == 3:
            hints[parts[1]] = parts[2]
            continue
    for it in items:
        it["hint"] = hints.get(it["id"], "")
    return items, summary


def health_check(outq, heartbeat_wait_s: int = 0) -> ActionResult:
    """健康检查：运行 scripts\\healthcheck.ps1（纯只读，不写注册表 / 不改文件 / 不动计划任务），
    把人读得懂的行逐条推入 outq（前缀固定为【通过】【留意】【异常】【跳过】【信息】，处置提示以
    「↳」跟随同前缀推送）。kind：有 fail → FAIL；只有 warn → PARTIAL；否则 OK；code 透传脚本退出码
    （0 / 10 / 1）。机器级整组为【跳过】（未部署鼎信诺环境）时不计入 warn / fail。"""
    outq.put("\n健康检查（只读：不写注册表、不改文件、不动计划任务；未部署机器级时相关项显示【跳过】属正常）…\n")
    cap = _ListQueue()
    args = _ps("scripts\\healthcheck.ps1",
               ["-PayloadDir", payload_dir(), "-HeartbeatWaitSeconds", str(int(heartbeat_wait_s))])
    code = Runner(cap).run(args, payload_dir())
    items, summary = _parse_hc_lines(cap.lines)
    if not items or summary is None:
        # 脚本没跑起来 / 输出不可解析：原始输出透传进日志便于排查
        outq.put("【异常】健康检查脚本未产生可解析的输出，原始输出如下：")
        for ln in cap.lines:
            outq.put("  " + str(ln).rstrip())
        return ActionResult(FAIL, code if code else 1, "健康检查：未获得结果",
                            "健康检查脚本没有产生可解析的输出。", None)
    for it in items:
        outq.put(f"{_HC_PREFIX[it['status']]}{it['id']} {it['message']}")
        if it["hint"]:
            outq.put(f"{_HC_PREFIX[it['status']]}  ↳ {it['hint']}")
    n_fail = summary.get("fail", 0)
    n_warn = summary.get("warn", 0)
    fails = [it for it in items if it["status"] == "fail"]
    body_lines = [f"通过 {summary.get('ok', 0)} 项，需留意 {n_warn} 项，异常 {n_fail} 项，"
                  f"跳过 {summary.get('skip', 0)} 项（另有信息 {summary.get('info', 0)} 条；"
                  "跳过=未部署机器级看门狗时属正常）"]
    for it in items:
        if it["status"] in ("warn", "fail"):
            msg = f"· {it['id']} {it['message']}"
            if it["hint"]:
                msg += f"（处置：{it['hint']}）"
            body_lines.append(msg)
    if fails:
        kind, title = FAIL, f"健康检查：{n_fail} 项异常"
        hint = fails[0]["hint"] or None
    elif n_warn:
        kind, title = PARTIAL, f"健康检查：{n_warn} 项需留意"
        hint = None
    else:
        kind, title = OK, "健康检查：全部正常"
        hint = None
    outq.put(f"[健康检查] {title}；退出码 {code}")
    return ActionResult(kind, code, title, "\n".join(body_lines), hint)



# ---------------- 检查更新 / 一键更新 ----------------

def _env_manifest_url(outq=None):
    """界面层本地测试钩子：清单地址未显式传入时读环境变量 ATTACHLINK_UPDATE_MANIFEST_URL。
    只接受回环主机（127.0.0.1 / localhost）的 http/https 地址；其余值忽略并写一行日志说明，返回 None。"""
    url = os.environ.get(ENV_MANIFEST_URL, "").strip()
    if not url:
        return None
    parts = urllib.parse.urlsplit(url)
    if parts.scheme in ("http", "https") and (parts.hostname or "").lower() in _LOOPBACK_HOSTS:
        return url
    line = f"已忽略环境变量 {ENV_MANIFEST_URL}（仅允许回环地址 127.0.0.1 / localhost 的 http/https）：{url}"
    if outq is not None:
        outq.put(line + "\n")
    else:
        append_log_file(line)
    return None


def _not_published_note() -> str:
    """【频道分离】清单尚未发布时给用户的一句解释（2.0 线在正式版发布前、只发测试包的阶段点「检查更新」时出现）。"""
    su = setup_update
    where = f"GitHub 的「{su.CHANNEL_TAG}」版本里" if su.CHANNEL_TAG else "GitHub「最新版」里"
    return (f"说明：{su.PRODUCT_LINE} 线的更新清单要等这条产品线的正式版发布后才会出现在 {where}；"
            f"在那之前「检查更新」只能显示失败，不代表安装器有问题。"
            f"现在请到发布页查看和下载：{RELEASES_URL}")


# 已装加载项与本安装器携带的那一份的关系（只比文件内容，不启动 Excel；2026-12-09 council GLM-R1）
_INSTALLED_MATCH = "match"          # 已装的就是本包的这一份
_INSTALLED_DIFFERENT = "different"  # 已装的是别的版本 / 别的构建
_INSTALLED_ABSENT = "absent"        # 用户级与机器级都没有已装的加载项
_INSTALLED_UNKNOWN = "unknown"      # 读不到（安装包不完整、文件读不了）——按旧行为处理

# 两条产品线的名字（就是 setup_update.PRODUCT_LINE 在这两条线里的取值）与「另一条线」的对照
# （2026-12-09 council GLM-R1 + GLM-R3：两条线可以直接换线，但通道分开、不通过「检查更新」互换）
_OTHER_PRODUCT_LINE = {"2.0": "1.x", "1.x": "2.0"}
# 2.0 线加载项的专属标准模块：xl\vbaProject.bin 里的 PROJECT 流（zip 内未压缩）是明文模块清单，
# 2.0 线有 `Module=AttachLinkCellRef` 这一行，1.7.x 没有（类模块出现在 `Class=` 行，别拿它当标记）。
# 局限：将来 2.0 线若重命名这个模块，这里要跟着改，否则会退化成「分不清」。
_LINE_MODULE_MARKER = b"Module=AttachLinkCellRef"


def installed_addin_state() -> str:
    """本机已装的加载项与本安装器携带的是不是同一份：match / different / absent / unknown。

    本机装的版本号没有可靠来源（加载项里没有可读的版本号，安装时也不落版本文件），所以只比内容：
    用户级（%APPDATA%\\Microsoft\\AddIns）与机器级（部署目录）里存在的 AttachLink.xlam 都要与
    payload\\dist\\AttachLink.xlam 逐字节一致才算 match。读不了时返回 unknown，调用方按旧行为处理。"""
    ref = os.path.join(payload_dir(), "dist", "AttachLink.xlam")
    if not os.path.isfile(ref):
        return _INSTALLED_UNKNOWN

    def _digest(path):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    try:
        installed = [p for p in (_user_addin_path(), os.path.join(_machine_dir(), "AttachLink.xlam"))
                     if os.path.isfile(p)]
        if not installed:
            return _INSTALLED_ABSENT
        ref_digest = _digest(ref)
        for path in installed:
            if _digest(path) != ref_digest:
                return _INSTALLED_DIFFERENT
    except OSError:
        return _INSTALLED_UNKNOWN
    return _INSTALLED_MATCH


def installed_addin_line():
    """本机已装的加载项属于哪条产品线：返回 setup_update.PRODUCT_LINE 的取值（"2.0" / "1.x"），分不清时 None。

    只读文件，不启动 Excel。依据：AttachLink.xlam 是 zip，里面的 xl\\vbaProject.bin 是一段 OLE 复合文档，
    其 PROJECT 流是明文模块清单（zip 不压缩它），2.0 线的清单里有 `Module=AttachLinkCellRef`，1.7.x 没有。
    取用户级那份为准，没有再看机器级那份。不是 zip / 没有 vbaProject.bin / 任何异常 → None（调用方按「分不清」处理）。
    局限：这是内容判定，2.0 线将来若重命名 AttachLinkCellRef 模块，这里要跟着改。"""
    for path in (_user_addin_path(), os.path.join(_machine_dir(), "AttachLink.xlam")):
        try:
            if not os.path.isfile(path):
                continue
            with zipfile.ZipFile(path) as zf:
                blob = zf.read("xl/vbaProject.bin")
        except Exception:  # noqa: BLE001  不是 zip / 没有这个成员 / 读不了：一律算「分不清」
            return None
        if _LINE_MODULE_MARKER in blob:
            return "2.0"                      # 有 2.0 线专属模块 → 2.0 线
        return _OTHER_PRODUCT_LINE["2.0"]     # 没有 → 是另一条线（1.7.x）
    return None


def check_update(outq, mirror=None, manifest_url=None) -> ActionResult:
    """检查更新：拉发布清单并与当前版本比较（失败转成失败结果，不抛异常）。
    manifest_url 未显式传入时读环境变量 ATTACHLINK_UPDATE_MANIFEST_URL（仅回环地址，界面层本地演示用）。
    取的是本安装器这条产品线的清单（2.0 线 = 固定标签 latest-2.0 的通道版本）；别的产品线的清单一律不采用。"""
    outq.put("\n检查更新…\n")
    current = read_version()
    if setup_update.parse_version(current) is None:
        # 2026-12-08 oracle S2：读不出当前版本号就无法判断有没有新版本——以前会落到「已是最新版本 v未知版本」。
        # 与 /update 的拒绝一致：如实报失败，不说「已是最新」。
        msg = f"读不出当前安装的版本号（“{current}”），无法判断有没有新版本。"
        outq.put("\n" + msg + "\n")
        return ActionResult(FAIL, 21, "检查更新失败", msg, _HINTS[21])
    if manifest_url is None:
        manifest_url = _env_manifest_url(outq)
    try:
        manifest, worked = setup_update.fetch_manifest(
            mirror=mirror, manifest_url=manifest_url, current_version=current,
            log=lambda s: outq.put(s + "\n"))
    except setup_update.UpdateError as e:
        outq.put(f"\n{e.message}\n")
        body = "未能获取最新版本信息。"
        if getattr(e, "not_published", False):
            # 【频道分离】所有地址都回 404：这条产品线的清单多半还没发布（2.0 线在正式版发布前、
            # 只发测试包的阶段点「检查更新」就是这样）——如实解释并给出发布页，不说「已是最新」
            outq.put(_not_published_note() + "\n")
            body = "未能获取最新版本信息（这条产品线的更新清单还没有发布）。"
        return ActionResult(
            FAIL, 21, "检查更新失败",
            body,
            _HINTS[21])
    latest = manifest.get("version", "?")
    outq.put(f"检查更新：最新 v{latest}（当前 v{current}）\n")
    # 2026-12-09 council DS-R1：先分清「本机装的是不是本安装器这条产品线」，再决定怎么讲新版本。
    # 以前先报「发现新版本…点「一键更新」即可自动下载并安装」，机器上装的是另一条线时点下去其实是
    # 跨线换装，却没人告诉他。动作与退出码不变（PARTIAL / 20），标题仍以「发现新版本」开头——界面靠它
    # 显示提示条里的「一键更新」按钮（setup_gui._finish_check 只对「本机装的是另一条产品线」这类标题隐藏提示条）。
    installed_state = installed_addin_state()
    line = installed_addin_line() if installed_state == _INSTALLED_DIFFERENT else None
    cross_line = (line is not None and line != setup_update.PRODUCT_LINE)
    if setup_update.is_newer(latest, current):
        # 发布说明地址（清单有才带）：界面据 body 里「发布说明：」一行显示链接
        notes = manifest.get("notes_url")
        notes_line = f"\n发布说明：{notes}" if notes else ""
        if notes:
            outq.put(f"发布说明：{notes}\n")
        if cross_line:
            cross_note = (f"换线提示：本机装的是 {line} 线的 AttachLink，本安装器属于 "
                          f"{setup_update.PRODUCT_LINE} 线；点「一键更新」会把本机从 {line} 线换到 "
                          f"{setup_update.PRODUCT_LINE} 线，这是换线而不是原线升级。")
            msg = f"最新版本为 v{latest}（当前 v{current}）。\n{cross_note}{notes_line}"
            outq.put("\n" + msg + "\n")
            return ActionResult(
                PARTIAL, 20, f"发现新版本 v{latest}", msg,
                f"点「一键更新」会把本机从 {line} 线换到 {setup_update.PRODUCT_LINE} 线 v{latest}（换线，不是原线升级）")
        if installed_state == _INSTALLED_DIFFERENT and line is None:
            # 2026-12-09 oracle C-02：有新版本，但本机装的加载项与本安装器携带的不一致、又读不出是哪条产品线。
            # 点「一键更新」会把本机换成本安装器这条线的版本——可能是换线，也可能是换版本，不能只说
            # 「点「一键更新」即可自动下载并安装」。标题仍以「发现新版本」开头（界面据此显示「一键更新」按钮），
            # 说明走单独一行「换线提示：」（界面把它提进提示条；功能区入口写进日志）。
            note = (f"本机安装的 AttachLink 与本安装器（{setup_update.PRODUCT_LINE} 线 v{current}）携带的那一份不一致，"
                    f"且读不出已装的是哪条产品线。点「一键更新」会把本机换成本安装器这条线的 v{latest}："
                    f"如果本机装的是另一条产品线，这是换线而不是原线升级；如果本机装的版本更新，则是换回旧版本。")
            msg = (f"最新版本为 v{latest}（当前 v{current}）。\n换线提示：{note}{notes_line}")
            outq.put("\n" + msg + "\n")
            return ActionResult(
                PARTIAL, 20, f"发现新版本 v{latest}", msg,
                f"点「一键更新」会把本机换成本安装器这条线（{setup_update.PRODUCT_LINE} 线）的 v{latest}；"
                "可能是换线或换版本，请先确认")
        return ActionResult(
            PARTIAL, 20, f"发现新版本 v{latest}",
            f"最新版本为 v{latest}（当前 v{current}）。{notes_line}",
            "点「一键更新」即可自动下载并安装")
    if installed_state == _INSTALLED_DIFFERENT:
        # 2026-12-09 council GLM-R1：清单说没有新版本，但本机装的加载项不是本安装器的这一份——多半是上次的
        # 更新交接后安装没做完（安装器副本已经换成本安装器，加载项还是旧的）。已装的版本号读不到（加载项里
        # 没有可读版本号、安装时也不落版本文件），所以分不出「已装更低」与「已装更高」，只说「不是本安装器的
        # 版本」并两种情形都讲清；同版本号但字节不同的构建（维护者本机重打）也会走到这里，属预期。
        # 退出码与「发现新版本」一致（20），不会被当成降级入口。
        # 2026-12-09 council GLM-R1 + GLM-R3：先分清「已装的是不是本安装器这条产品线」——1.7.1 的机器上跑 2.0.0
        # 安装器（或反过来）本来就字节不同，那是换线场景，不是「上次更新没装完」，不能说成后者。
        line = installed_addin_line()
        if line is not None and line != setup_update.PRODUCT_LINE:
            msg = (f"本机装的是 {line} 线的 AttachLink，本安装器属于 {setup_update.PRODUCT_LINE} 线（v{current}）。"
                   f"两条产品线之间不通过「检查更新」互换；要换到 v{current}，点「一键安装」即可，不必先卸载。")
            outq.put("\n" + msg + "\n")
            return ActionResult(PARTIAL, 20, "本机装的是另一条产品线", msg,
                                f"点「一键安装」即可换到 {setup_update.PRODUCT_LINE} 线 v{current}，不必先卸载")
        if line is None:
            # 分不清已装的是哪条线：两种可能并列，不断言「上次的更新没有安装完成」
            msg = (f"本机安装的 AttachLink 与本安装器（v{current}）携带的那一份不一致，且读不出已装的是哪条产品线。"
                   f"可能是上次的更新没有安装完成，也可能是本机装的是别的版本或别的产品线（1.x / 2.0）。"
                   f"点「一键安装」可把本机换成本安装器的版本。")
            outq.put("\n" + msg + "\n")
            return ActionResult(PARTIAL, 20, "本机装的不是本安装器的版本", msg,
                                "点「一键安装」即可把本机换成本安装器的版本；若本机装的本来就比本安装器新，则不需要更新")
        msg = (f"本机安装的 AttachLink 不是本安装器的版本（本安装器 v{current}）：多半是上次的更新没有安装完成，"
               f"点「一键安装」即可完成；如果本机装的本来就比本安装器新（例如在用旧的安装器），则不需要更新。")
        outq.put("\n" + msg + "\n")
        return ActionResult(PARTIAL, 20, "本机装的不是本安装器的版本", msg,
                            "点「一键安装」即可把本机换成本安装器的版本；若本机装的本来就比本安装器新，则不需要更新")
    mirror_note = ""
    if worked:
        # 经加速镜像取得（直连不可达/未用）且镜像说没有新版：注明可能有缓存延迟（B4 复核只在「说没有新版」时发生）
        mirror_note = ("（据加速镜像，新版本发布后可能有缓存延迟；如刚发布新版，可稍后再查或到 Releases 页面手动下载）")
    return ActionResult(OK, 0, "已是最新版本", f"当前版本 v{current} 已是最新。{mirror_note}")


def apply_update(outq, action="/install-all") -> ActionResult:
    """一键更新：下载并校验新安装器后交接给新安装器安装（界面入口；成功后 hint=EXIT_AFTER，界面据此关闭自己）"""
    return _apply_update(outq, action=action)


def _apply_update(outq, action="/install-all", dry_run=False, mirror=None, manifest_url=None) -> ActionResult:
    """apply_update 的实现体（/update 命令行会额外传 dry_run / mirror / manifest_url）。
    manifest_url 未显式传入时读环境变量 ATTACHLINK_UPDATE_MANIFEST_URL（仅回环地址，界面层本地演示用）。"""
    if manifest_url is None:
        manifest_url = _env_manifest_url(outq)

    def _out(line):
        outq.put(str(line) + "\n")

    def _progress(done, total):
        pct = f"{done * 100 // total}" if total and total > 0 else "-"
        outq.put(f"【进度】{done}\t{total}\t{pct}%\n")

    summary = setup_update.run_update(dry_run=dry_run, mirror=mirror, manifest_url=manifest_url,
                                      action=action, out=_out, progress=_progress)
    outq.put("\n" + summary + "\n")
    if summary.startswith("已启动新版本安装器"):
        return ActionResult(
            OK, 0, "已启动新版本安装器",
            "本窗口即将关闭；新版本会自动开始安装，如弹出管理员授权请点「是」。",
            "EXIT_AFTER")
    if summary.startswith("当前已是最新版本"):
        return ActionResult(OK, 0, "已是最新版本", summary)
    if summary.startswith("试运行完成"):
        return ActionResult(OK, 0, "试运行完成", summary)
    return ActionResult(FAIL, 22, "更新失败", summary, "")


# ---------------- 安装器副本 + 功能区「检查更新」入口（2.0 第八轮，2026-12-08；整段可单独撤掉） ----------------
# 安装成功后把正在运行的安装器（发布版 exe）复制为固定位置的副本；Excel 功能区「检查更新」异步启动这份副本
# （参数 /ribbon-check-update），检查在安装器窗口里进行，不占用 Excel。卸载时删除副本。
# 这一段与加载项本身的安装 / 卸载无关：出任何问题都只记一行日志，不改变安装或卸载的结果与退出码。
# 该目录是用户可写的（与用户级加载项副本 %APPDATA%\Microsoft\AddIns\AttachLink.xlam 同一信任级别）。

INSTALLER_COPY_DIR_PARTS = ("Programs", "AttachLink")     # 相对 %LOCALAPPDATA%
INSTALLER_COPY_EXE_NAME = "AttachLinkSetup.exe"
INSTALLER_COPY_LOG_NAME = "AttachLinkSetup.log"           # 安装器在自身旁边留的日志快照（副本的同目录）
RIBBON_CHECK_MODE = "/ribbon-check-update"
RELEASES_URL = "https://github.com/jasonisbrave/attachlink/releases"
_DELETE_LATER_SECONDS = 1800     # 「本安装器就是副本」时卸载：等本窗口退出后删除改名文件，最多等这么久
_RENAMED_SELF = None             # 卸载时给正在运行的自己改过名的话，记下新名字（之后复制「本安装器」以它为准）


def is_frozen() -> bool:
    """是否发布版安装器（PyInstaller 冻结）；源码运行时为 False"""
    return bool(getattr(sys, "frozen", False))


def installer_copy_path(base_dir: str | None = None) -> str:
    """安装器副本的完整路径：base_dir 缺省取 %LOCALAPPDATA%（纯函数，便于单测）"""
    if base_dir is None:
        base_dir = _local_appdata()
    return os.path.join(base_dir, *INSTALLER_COPY_DIR_PARTS, INSTALLER_COPY_EXE_NAME)


def is_elevated() -> bool:
    """当前进程是否以管理员身份运行（只读判断，无副作用；判断不了按「不是」处理）"""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _running_exe_for_copy() -> str:
    """「本安装器」的磁盘路径：正常是 sys.executable；卸载时给自己改过名的话以改后的名字为准"""
    if _RENAMED_SELF and os.path.exists(_RENAMED_SELF):
        return _RENAMED_SELF
    return os.path.abspath(sys.executable) if sys.executable else ""


def _sweep_copy_dir(folder: str) -> int:
    """清理副本目录里上次留下的东西（尽力而为，返回删掉的文件数）：
    延迟删除没删成的 AttachLinkSetup.exe.remove-me-*、替换旧副本时因文件被占用没删掉的 AttachLinkSetup.exe.bak-*；
    副本本身已经不在时，连它的日志快照和空目录一起清掉。只认这两个固定前缀；目录不在预期位置时什么都不动。"""
    expected = os.path.normcase(os.path.abspath(os.path.join(_local_appdata(), *INSTALLER_COPY_DIR_PARTS)))
    real = os.path.normcase(os.path.abspath(folder))
    if real != expected or not os.path.isdir(folder):
        return 0
    copy_path = os.path.join(folder, INSTALLER_COPY_EXE_NAME)
    log_path = os.path.join(folder, INSTALLER_COPY_LOG_NAME)
    removed = 0
    try:
        for name in os.listdir(folder):
            if name.startswith(INSTALLER_COPY_EXE_NAME + ".remove-me-") or name.startswith(INSTALLER_COPY_EXE_NAME + ".bak-"):
                try:
                    os.remove(os.path.join(folder, name))
                    removed += 1
                except OSError:
                    pass
        if not os.path.exists(copy_path) and os.path.isfile(log_path):
            try:
                os.remove(log_path)
                removed += 1
            except OSError:
                pass
        if not os.path.exists(copy_path):
            try:
                os.rmdir(folder)          # 只在空目录时成功（Re-Filing 的子目录在就不动）
            except OSError:
                pass
    except OSError:
        pass
    return removed


def install_installer_copy(outq, running_exe: str | None = None, target_path: str | None = None) -> dict:
    """安装成功后放置 / 刷新安装器副本（覆盖旧副本；旧副本正开着也没关系——运行中的 exe 可以改名，
    新的就位后旧的改名留待下次清理）。复用更新交接的 replace_old_exe（先复制校验、再换名、失败回滚）。
    只在发布版安装器下进行；任何失败都只记一行日志，不影响安装结果。
    返回 {"ok", "status", "path", "message"}；status ∈ installed（已放置或已更新）/ same（本安装器就是副本，无需复制）/
    not-frozen（源码运行，没有安装器可复制）/ failed。"""
    path = installer_copy_path() if target_path is None else target_path
    res = {"ok": False, "status": "", "path": path, "message": ""}
    if not is_frozen():
        res.update(status="not-frozen", message="源码运行，没有安装器可复制（发布版安装器会在这里留下副本）")
        outq.put(f"[安装器副本] {res['message']}\n")
        return res
    try:
        folder = os.path.dirname(path)
        _sweep_copy_dir(folder)
        os.makedirs(folder, exist_ok=True)
        running = _running_exe_for_copy() if running_exe is None else running_exe
        rep = setup_update.replace_old_exe(path, running_exe=running)
        ok = bool(rep.get("ok"))
        status = rep.get("status")
        if ok:
            res.update(ok=True, status="same" if status == "same" else "installed",
                       message="本安装器就是副本，无需复制" if status == "same" else "已放置 / 更新")
            outq.put(f"[安装器副本] {res['message']}：{path}（功能区「检查更新」用的就是这一份）\n")
        else:
            res.update(status="failed", message=str(rep.get("message", "")))
            outq.put(f"[安装器副本] 未能放置（不影响安装结果）：{res['message']}\n")
        _sweep_copy_dir(folder)
    except Exception as e:  # noqa: BLE001
        res.update(status="failed", message=f"放置安装器副本时出错：{e}")
        outq.put(f"[安装器副本] {res['message']}（不影响安装结果）\n")
    return res


def _delete_later_command(renamed: str, folder: str) -> str:
    """「等它退出后删除改名文件」的 cmd 命令行（纯函数，便于单测）。
    文件还在就每 2 秒试删一次、最多试 _DELETE_LATER_SECONDS // 2 次（删掉以后剩下的轮次空转，立即结束）；
    结束时文件已不在、副本目录里副本本身也不在的话，连日志快照和空目录一起清掉。
    只删那个独一无二的名字，不会碰到之后新放的副本。"""
    copy_path = os.path.join(folder, INSTALLER_COPY_EXE_NAME)
    log_path = os.path.join(folder, INSTALLER_COPY_LOG_NAME)
    tries = max(1, _DELETE_LATER_SECONDS // 2)
    return (f'cmd.exe /d /c for /l %i in (1,1,{tries}) do (if exist "{renamed}" '
            f'(del /f /q "{renamed}" 2>nul & ping -n 3 127.0.0.1 >nul)) '
            f'& if not exist "{renamed}" if not exist "{copy_path}" ((del /f /q "{log_path}" 2>nul) '
            f'& rd "{folder}" 2>nul)')


def _spawn_delete_later(renamed: str, folder: str) -> bool:
    """在后台起一个隐藏的 cmd 执行延迟删除（不等它，也不随本安装器退出而被带走）；启动成功返回 True"""
    cmd = _delete_later_command(renamed, folder)
    base = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    last_error = None
    for extra in (getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), 0):
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, creationflags=base | extra)
            return True
        except OSError as e:
            last_error = e
    if last_error is not None:
        raise last_error
    return False


def _defer_removal(path: str, folder: str, why: str, delete_later=None) -> dict:
    """运行中的 exe 删不掉、但可以改名：把 path 改成独一无二的名字，交给隐藏的小进程在它退出后删除。
    返回 {"ok": 是否已安排上自动删除, "status": "deferred", "path": 改后的名字, "message": 给用户看的一句}。
    delete_later(renamed, folder) -> bool 可注入（单测用），缺省是 _spawn_delete_later。"""
    renamed = os.path.join(folder, f"{INSTALLER_COPY_EXE_NAME}.remove-me-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    os.replace(path, renamed)
    spawn = _spawn_delete_later if delete_later is None else delete_later
    detail = ""
    try:
        spawned = bool(spawn(renamed, folder))
    except Exception as e:  # noqa: BLE001
        spawned = False
        detail = f"（安排自动删除时出错：{e}——请在本窗口关闭后手动删除它）"
    return {"ok": spawned, "status": "deferred", "path": renamed,
            "message": why + ("：已改名，它关闭后自动删除" if spawned else "：已改名") + detail}


def uninstall_installer_copy(outq, target_path: str | None = None, delete_later=None) -> dict:
    """卸载时删除安装器副本（只认预期位置）。返回 {"ok", "status", "path", "message"}：
    status ∈ removed（已删除）/ absent（本来就没有，顺手清理上次留下的文件）/ deferred（副本正运行着、删不掉——
    本安装器就是那份副本，或别的「检查更新」窗口还开着它：已改成独一无二的名字，退出后由隐藏的小进程自动删除）/
    failed（意外异常，不影响卸载结果）。本安装器就是副本时，之后以改后的名字为准（_RENAMED_SELF）。"""
    global _RENAMED_SELF
    path = installer_copy_path() if target_path is None else target_path
    folder = os.path.dirname(path)
    res = {"ok": False, "status": "", "path": path, "message": ""}
    try:
        if not os.path.exists(path):
            cleaned = _sweep_copy_dir(folder)
            res.update(ok=True, status="absent",
                       message="本机没有安装器副本" + ("（上次留下的文件已顺手清理）" if cleaned else ""))
            outq.put(f"[安装器副本] {res['message']}，无需删除\n")
            return res
        if not os.path.isfile(path):
            res.update(status="failed", message=f"{path} 不是文件，未按安装器副本处理（不影响卸载结果）")
            outq.put(f"[安装器副本] {res['message']}\n")
            return res
        running = _running_exe_for_copy()
        if bool(running) and os.path.exists(running) and os.path.samefile(path, running):
            res.update(_defer_removal(path, folder, "本安装器就是那份副本，正在运行、现在删不掉", delete_later))
            _RENAMED_SELF = res["path"]
        else:
            try:
                os.remove(path)
            except PermissionError:
                # 副本正被别的进程运行（例如功能区「检查更新」窗口还开着）：删不掉，但可以改名
                res.update(_defer_removal(path, folder, "安装器副本正在使用（例如「检查更新」窗口还开着），现在删不掉",
                                          delete_later))
            else:
                _sweep_copy_dir(folder)
                res.update(ok=True, status="removed", message="安装器副本已删除")
        outq.put(f"[安装器副本] {res['message']}：{res['path']}\n")
    except Exception as e:  # noqa: BLE001
        res.update(status="failed", message=f"删除安装器副本时出错（不影响卸载结果）：{e}")
        outq.put(f"[安装器副本] {res['message']}\n")
    return res


def elevated_note() -> str:
    """功能区「检查更新」窗口继承管理员权限时的提示（当前进程以管理员身份运行才输出）。
    给出副本的真实路径：从普通桌面（非管理员）双击它即可用普通权限重新运行安装器。"""
    return (
        "提示：当前 Excel 以管理员身份运行（例如由鼎信诺拉起），本窗口也继承了管理员权限。\n"
        "      检查更新不受影响；如需更新，请先保存并关闭 Excel，再从普通桌面（不要以管理员身份）重新运行安装器：\n"
        f"      {installer_copy_path()}\n"
        "      （或下载目录里的 AttachLinkSetup.exe）。\n")


def ribbon_check_update(outq, mirror=None, manifest_url=None) -> ActionResult:
    """功能区「检查更新」入口（/ribbon-check-update）：同 check_update，只在日志里多几行说明——
    这是从功能区打开的窗口；Excel 以管理员身份运行时提醒到普通桌面运行安装器做更新；失败时给出发布页地址。
    退出码约定同 /check-update：0 已是最新 / 20 有新版本 / 21 失败。"""
    outq.put("这是从 Excel 功能区「检查更新」打开的窗口：检查期间 Excel 可以继续使用，关闭本窗口即可回到 Excel。\n")
    if is_elevated():
        outq.put("\n" + elevated_note())
    result = check_update(outq, mirror, manifest_url)
    if result.kind == FAIL:
        outq.put(f"\n可手动到发布页查看和下载：{RELEASES_URL}\n")
    return result


# ---------------- 静默模式 ----------------

# ---------------- 测试包配套：测试记录工具（仅带 TESTKIT_ON 标记的测试包） ----------------

def testkit_enabled() -> bool:
    r"""是否测试包：payload\testkit\TESTKIT_ON 存在。正式发布包没有这个目录。"""
    return os.path.exists(os.path.join(payload_dir(), TESTKIT_DIR, TESTKIT_MARKER))


def testkit_payload_files() -> list:
    """测试包才要求存在的内嵌文件（键即相对 payload_dir() 的路径）；非测试包返回空表"""
    if not testkit_enabled():
        return []
    return list(TESTKIT_FILES)


def _desktop_dir() -> str:
    """当前用户的桌面目录（尊重重定向 / OneDrive 桌面）；读不到时退回 %USERPROFILE%\\Desktop"""
    try:
        import winreg
        for key_name in (r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
                         r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name) as key:
                val, _typ = winreg.QueryValueEx(key, "Desktop")
            if val:
                return os.path.expandvars(val)
    except OSError:
        pass
    return os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")


def testkit_locator() -> str:
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AttachLink", TESTKIT_LOCATOR_FILE)


def testkit_candidates() -> list:
    """记录工具所在（或应放到）的目录，按优先级：定位文件记下的 → 桌面\\AttachLink_test → %LOCALAPPDATA%\\AttachLink\\testkit。
    安装时把工具放到第一个可写的候选目录并写定位文件；安装包根目录的 Stop-and-Pack.cmd 靠它找到工具。"""
    out = []
    try:
        with open(testkit_locator(), encoding="mbcs") as fh:
            first = fh.readline().strip()
        if first:
            out.append(first)
    except OSError:
        pass
    out.append(os.path.join(_desktop_dir(), TESTKIT_FOLDER_NAME))
    out.append(os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AttachLink", "testkit"))
    seen, uniq = set(), []
    for d in out:
        if d and d.lower() not in seen:
            seen.add(d.lower())
            uniq.append(d)
    return uniq


def _run_ps_file(script: str, *extra: str, timeout: int = 90):
    """静默运行一个 PowerShell 脚本文件，返回 (退出码, 输出文本)；不弹窗口"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, *extra],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout or ""
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"[异常] {e}"


def _testkit_where(target: str) -> str:
    if os.path.basename(os.path.dirname(target)).lower() == "desktop":
        return "桌面「" + TESTKIT_FOLDER_NAME + "」文件夹"
    return "「" + target + "」"


def testkit_start(outq) -> str:
    """测试包：安装结束后自动开始记录。返回并入安装正文的一行说明；非测试包返回空串。
    任何失败都只变成一行说明，绝不影响安装结论与退出码。"""
    if not testkit_enabled():
        return ""
    src = payload_dir()
    target = ""
    for cand in testkit_candidates():
        try:
            os.makedirs(cand, exist_ok=True)
            for rel, installed in TESTKIT_FILES.items():
                dest = os.path.join(cand, installed)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(os.path.join(src, rel), dest)
            # 安装器日志的一份快照（安装过程的健康检查结果在里面；安装器所在目录以后可能被删）。
            # 这时装完核对还没做：核对之后 install_all 会调 testkit_resnapshot_log 重新复制一次覆盖它
            try:
                shutil.copyfile(log_file_path(), os.path.join(cand, TESTKIT_LOG_SNAPSHOT))
            except OSError:
                pass
            # 定位文件只写目录本身、不带换行：安装包根目录的 Stop-and-Pack.cmd 用 set /p 读它
            os.makedirs(os.path.dirname(testkit_locator()), exist_ok=True)
            with open(testkit_locator(), "w", encoding="mbcs") as fh:
                fh.write(cand)
        except OSError:
            continue   # 这个目录不可写，换下一个候选
        target = cand
        break
    if not target:
        outq.put("\n[测试记录] 找不到可写目录，未能放置记录工具（不影响安装）\n")
        return "■ 测试记录：未能启动（找不到可写目录；不影响安装）"
    outq.put(f"\n[测试记录] 记录工具已放到：{target}\n")
    code, text = _run_ps_file(os.path.join(target, TESTKIT_SCRIPT), "-Mode", "Start", timeout=60)
    where = _testkit_where(target)
    if code == 0 and TESTKIT_STARTED in text:
        return ("■ 测试记录：已自动开始（最长 12 小时）。测完请双击" + where + "里的「"
                + TESTKIT_FILES["testkit\\stop-and-pack.cmd"] + "」，把生成的 zip 发给维护者。")
    outq.put(f"[测试记录] 启动失败（退出码 {code}，不影响安装）：{text.strip()[-200:]}\n")
    return ("■ 测试记录：启动失败（不影响安装）。需要记录时请双击" + where + "里的「"
            + TESTKIT_FILES["testkit\\start-recording.cmd"] + "」。")


def testkit_stop(outq) -> str:
    """测试包：卸载时停止后台记录——只停不打包；工具文件与已有记录留在原处，仍可手动「停止并打包」。
    非测试包返回空串。"""
    if not testkit_enabled():
        return ""
    for cand in testkit_candidates():
        script = os.path.join(cand, TESTKIT_SCRIPT)
        if not os.path.exists(script):
            continue
        code, text = _run_ps_file(script, "-Mode", "Stop", "-NoPack", timeout=60)
        if TESTKIT_STOPPED in text or TESTKIT_NOT_RUNNING in text:
            outq.put(f"\n[测试记录] 后台记录已停；记录工具与已有记录保留在：{cand}\n")
            return ("■ 测试记录：后台记录已停止。记录工具和已有记录还留在" + _testkit_where(cand)
                    + "，需要交给维护者时双击里面的「" + TESTKIT_FILES["testkit\\stop-and-pack.cmd"] + "」。")
    return ""


def testkit_resnapshot_log(last_line: str, wait_s: float = 3.0) -> str:
    """装完核对之后，把记录工具目录里的安装器日志快照（AttachLinkSetup-install.log）再复制一次，
    好让快照带上装完核对的结论——testkit_start 里那一份是在核对之前复制的。
    日志行从队列落到文件有一小段延迟（界面模式下由界面线程每 0.1 秒写出一次）：先等最后一条结论真正进了日志文件
    （最多 wait_s 秒）再复制。返回快照路径；不是测试包、没有要等的结论行、没放记录工具或复制失败都返回空串，
    不影响安装结论与退出码。"""
    if not last_line or not testkit_enabled():
        return ""
    logf = log_file_path()
    deadline = time.time() + wait_s
    while True:
        tail = [ln for ln in full_log_text().splitlines() if ln.strip()]
        if last_line in tail[-3:] or time.time() >= deadline:
            break
        time.sleep(0.05)
    cands = testkit_candidates()
    if not cands:
        return ""
    try:
        dest = os.path.join(cands[0], "AttachLinkSetup-install.log")
        shutil.copyfile(logf, dest)
        return dest
    except OSError:
        return ""


class _FileQueue:
    """静默模式用的队列替身：日志行直接落盘"""

    def put(self, line: str) -> None:
        append_log_file(line.rstrip("\n"))


# ---------------- 用户级 Local 目录 ----------------
def _local_appdata() -> str:
    """当前用户的 Local 目录；LOCALAPPDATA 读不到时退回 %USERPROFILE%\\AppData\\Local"""
    return (os.environ.get("LOCALAPPDATA")
            or os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "AppData", "Local"))


# ---------------- 安装前检查 + 旧版清理（2.0 第九轮，2026-12-08 加；整段可单独撤掉） ----------------
# 用户要求（2026-12-08）：两条产品线的一键安装前都要触发安装检查；不论机器上原来装的是哪个版本（包括另一条
# 产品线），一律视为旧版——先清掉旧版留下的内容再安装，装完等于全新安装。
# 做法：保留「覆盖安装、只弹一次 UAC」的主体不变（用户级与机器级的同名组件本来就会被本包覆盖），在主体前面加一步
# 只在用户权限下做的检测——不读版本号、不做版本比较，查到就按旧版处理；再清掉覆盖安装清不掉的两样旧版残留
# （正在记录的测试记录、Re-Filing 目录里别的版本的可执行文件）；装完后核对「安装前查到的每一项现在都是本包的
# 版本或已清除」，结论并进结果正文。检测、清理、核对自身出错都只记一行日志，绝不影响安装结论与退出码。
# 对外只有三个入口（install_all 里三处调用）：preinstall_check / preinstall_cleanup / postinstall_verify。
# =====================================================================
PRE_USER_XLAM = "user_xlam"             # 用户级加载项 %APPDATA%\Microsoft\AddIns\AttachLink.xlam
PRE_USER_REG = "user_reg"               # 加载项登记里指向其它路径的 AttachLink.xlam
PRE_USER_TRUST = "user_trust"           # 用户级受信任位置
PRE_MACHINE_DIR = "machine_dir"         # 机器级部署目录 C:\Program Files\AttachLink\
PRE_MACHINE_TASK = "machine_task"       # 计划任务
PRE_MACHINE_TRUST = "machine_trust"     # 机器级受信任位置
PRE_INSTALLER_COPY = "installer_copy"   # 安装器副本
PRE_TESTKIT = "testkit"                 # 测试记录器正在记录
PRE_ORDER = (PRE_USER_XLAM, PRE_USER_REG, PRE_USER_TRUST, PRE_MACHINE_DIR, PRE_MACHINE_TASK, PRE_MACHINE_TRUST,
             PRE_INSTALLER_COPY, PRE_TESTKIT)
PRE_LABELS = {
    PRE_USER_XLAM: "用户级加载项",
    PRE_USER_REG: "指向其它路径的加载项登记",
    PRE_USER_TRUST: "用户级受信任位置",
    PRE_MACHINE_DIR: "机器级部署目录",
    PRE_MACHINE_TASK: "计划任务",
    PRE_MACHINE_TRUST: "机器级受信任位置",
    PRE_INSTALLER_COPY: "安装器副本",
    PRE_TESTKIT: "正在记录的测试记录器",
}
PRE_MACHINE_KEYS = (PRE_MACHINE_DIR, PRE_MACHINE_TASK, PRE_MACHINE_TRUST)
PRE_MACHINE_FILES = ("AttachLink.xlam", "watchdog.ps1", "AttachLink.WatchdogLauncher.exe")   # 两种形态都部署的
PRE_MACHINE_FILES_DEFAULT = ("AttachLink.Watchdog.exe",)                                    # 默认形态才部署的
MACHINE_TASK_NAME = "AttachLink Watchdog"        # 只经环境变量交给 PowerShell 查询，不写进命令行
PRE_PROBE_TASK_ENV = "ATTACHLINK_PREINSTALL_TASK"
PRE_TESTKIT_REINSTALL_PACKS = True   # True：重新安装时把旧的一次测试记录停止并打包成 zip；False：只停不打包（与卸载一致）
_PRE_OFFICE_ROOT = r"Software\Microsoft\Office"
_ADDIN_ENTRY_RE = re.compile(r"(?i)(^|[\\/])AttachLink\.xlam$")
_OPEN_NAME_RE = re.compile(r"(?i)^OPEN\d*$")
_DISABLED_PREFIX_RE = re.compile(r"^(/[Aa]|\\[Aa])\s+")
_OFFICE_VER_RE = re.compile(r"^\d+\.\d+$")


def _roaming_dir() -> str:
    return (os.environ.get("APPDATA")
            or os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "AppData", "Roaming"))


def _user_addin_dir() -> str:
    return os.path.join(_roaming_dir(), "Microsoft", "AddIns")


def _user_addin_path() -> str:
    return os.path.join(_user_addin_dir(), "AttachLink.xlam")


def _machine_dir() -> str:
    """机器级部署目录。取 Windows 的标准变量 ProgramW6432（2026-12-09 oracle D2-05 更正：原先取的 ProgramW6432Node 不是
    系统变量，取不到值）；32 位系统上没有 ProgramW6432，退回 ProgramFiles。
    从 32 位程序（如 32 位 Office）里拉起本安装器时，Windows 会把 64 位子进程的 ProgramFiles 还原成 ProgramW6432 的值
    （2026-12-09 在 Windows 11 上实测：直接调用、Start-Process、cmd、WScript.Shell.Run、ShellExecute 五种启动方式都如此），
    所以新旧两种取法在正常环境下结果相同——取 ProgramW6432 只是不依赖这层还原。
    注意：安装与卸载脚本里这个位置是写死的 C:\\Program Files\\AttachLink——系统盘不是 C: 的机器上两者可能不一致，
    装完核对会误报（已知限制，见 FAQ）；卸载脚本核对的是写死的 C: 位置。"""
    base = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return os.path.join(base, "AttachLink")


def _same_path(a, b) -> bool:
    """路径比较：展开环境变量、去引号、去尾部分隔符、大小写不敏感（与 healthcheck.ps1 的 Test-SameTrustedPath 一致）"""
    def norm(s):
        try:
            return os.path.normcase(os.path.expandvars(str(s)).strip().strip('"').rstrip("\\/"))
        except Exception:  # noqa: BLE001
            return ""
    x, y = norm(a), norm(b)
    return bool(x) and x == y


def _norm_addin_entry(raw) -> str:
    """OPENn 的值 → 加载项条目：去首尾空白与引号，去掉 /A（禁用）前缀（与 healthcheck.ps1 的 ConvertFrom-AddInEntry 一致）"""
    entry = str(raw).strip().strip('"')
    if _DISABLED_PREFIX_RE.match(entry):
        entry = entry[2:].strip().strip('"')
    return entry


def _is_attachlink_entry(entry: str) -> bool:
    return bool(_ADDIN_ENTRY_RE.search(entry))


def _is_library_entry(entry: str) -> bool:
    return entry.strip().lower() == "attachlink.xlam" or _same_path(entry, _user_addin_path())


def _office_versions(p) -> list:
    """本机出现过的 Office 主版本（16.0 / 15.0 / 14.0 …），从高到低。HKCU 与 HKLM 都看——HKLM 只用来识别版本号，
    登记与受信任位置仍读各自 hive 下的路径。"""
    vers = set()
    for hive in ("HKCU", "HKLM"):
        for k in p.reg_subkeys(hive, _PRE_OFFICE_ROOT):
            if _OFFICE_VER_RE.match(str(k)):
                vers.add(str(k))
    return sorted(vers, key=lambda s: tuple(int(x) for x in s.split(".")), reverse=True)


def _foreign_registrations(p) -> list:
    """HKCU 里指向其它路径的 AttachLink.xlam 登记 [(路径, 是否禁用形态)]——Excel「选项 → 加载项」的 OPEN / OPENn 值，
    以及旧式 Add-in Manager 的值名。库目录自身的登记不算。"""
    out = []
    for v in _office_versions(p):
        base = _PRE_OFFICE_ROOT + "\\" + v + "\\Excel"
        for name, val in p.reg_values("HKCU", base + "\\Options"):
            if isinstance(val, str) and _OPEN_NAME_RE.match(str(name)):
                entry = _norm_addin_entry(val)
                if _is_attachlink_entry(entry) and not _is_library_entry(entry):
                    out.append((entry, bool(_DISABLED_PREFIX_RE.match(val.strip()))))
        for name, _val in p.reg_values("HKCU", base + "\\Add-in Manager"):
            entry = _norm_addin_entry(name)
            if _is_attachlink_entry(entry) and not _is_library_entry(entry):
                out.append((entry, False))
    return out


def _trusted_locations(p, hive: str) -> list:
    """受信任位置里属于 AttachLink 的条目 [登记的路径]：名为 AttachLink 的子键，或路径里带 AttachLink 的条目"""
    out = []
    for v in _office_versions(p):
        base = _PRE_OFFICE_ROOT + "\\" + v + "\\Excel\\Security\\Trusted Locations"
        for sub in p.reg_subkeys(hive, base):
            path = ""
            for name, val in p.reg_values(hive, base + "\\" + sub):
                if str(name).lower() == "path" and isinstance(val, str):
                    path = val
            if str(sub).lower() == "attachlink" or "attachlink" in os.path.expandvars(path).lower():
                out.append(path)
    return out


def _recorder_status():
    """测试记录器现在的状态 ("running" | "stopped" | "none", 目录或说明)。以记录器自己的 Status 模式为准
    （它按状态文件里的 pid 再核对进程命令行，状态文件残留时不会误判）；候选目录里没有记录工具时不启动 PowerShell。"""
    for cand in testkit_candidates():
        script = os.path.join(cand, TESTKIT_SCRIPT)
        if not os.path.isfile(script):
            continue
        code, text = _run_ps_file(script, "-Mode", "Status", timeout=30)
        if "RUNNING" in text:
            return "running", cand
        if "STOPPED" in text:
            return "stopped", cand
        return "unknown", f"退出码 {code}：{text.strip()[-120:]}"
    return "none", ""


class _Probe:
    """安装前检查用到的只读探测（不写任何东西、不提权）。测试里换成假对象，不碰真实的文件 / 注册表 / 计划任务。"""
    is_file = staticmethod(os.path.isfile)
    is_dir = staticmethod(os.path.isdir)
    recorder_status = staticmethod(_recorder_status)

    @staticmethod
    def list_dir(path):
        try:
            return os.listdir(path)
        except OSError:
            return []

    @staticmethod
    def _hive(name):
        import winreg
        return {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[name]

    @staticmethod
    def reg_values(hive, path):
        """注册表键下的值 [(名, 值)]；键不存在或读不了返回空表"""
        try:
            import winreg
            out = []
            with winreg.OpenKey(_Probe._hive(hive), path) as key:
                i = 0
                while True:
                    try:
                        n, v, _t = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    out.append((n, v))
                    i += 1
            return out
        except OSError:
            return []

    @staticmethod
    def reg_subkeys(hive, path):
        """注册表键下的子键名；键不存在或读不了返回空表"""
        try:
            import winreg
            out = []
            with winreg.OpenKey(_Probe._hive(hive), path) as key:
                i = 0
                while True:
                    try:
                        out.append(winreg.EnumKey(key, i))
                    except OSError:
                        break
                    i += 1
            return out
        except OSError:
            return []

    @staticmethod
    def task_exists(name):
        """计划任务在不在：True / False；查不了时返回说明文字。任务名经环境变量传给 PowerShell，不出现在命令行里。"""
        script = ("$ProgressPreference = 'SilentlyContinue'; $n = $env:" + PRE_PROBE_TASK_ENV + "; "
                  "try { $null = Get-ScheduledTask -TaskName $n -ErrorAction Stop; 'ALPROBE=FOUND' } "
                  "catch { $q = '' + $_.FullyQualifiedErrorId; "
                  "if ($q -match '^CmdletizationQuery_NotFound' -or ('' + $_.Exception.NativeErrorCode) -match '0x80070002') "
                  "{ 'ALPROBE=NOTFOUND' } else { 'ALPROBE=ERROR' } }")
        try:
            env = dict(os.environ)
            env[PRE_PROBE_TASK_ENV] = name
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"查询出错：{e}"
        # 只认自己打印的标记行（本机实测：任务不存在时是 CIM 的 NotFound 错误，错误文字随系统语言变，不靠文字判断）
        hits = re.findall(r"(?m)^ALPROBE=(FOUND|NOTFOUND|ERROR)\s*$", proc.stdout or "")
        if hits and hits[-1] == "FOUND":
            return True
        if hits and hits[-1] == "NOTFOUND":
            return False
        return f"查询出错（退出码 {proc.returncode}）"


def scan_installed(probe=None) -> dict:
    """只读扫描旧版可能留下的内容。返回 {"found": {检测键: [明细…]}, "notes": [说明行…], "recorder": (状态, 目录或说明)}。
    found 按固定顺序只收录查到的项，不读版本号；notes 收录「想查但查不了」的说明。任何一项出错都只进 notes，不抛异常。"""
    p = _Probe if probe is None else probe
    found, notes, rec = {}, [], ("none", "")

    def add(key, detail):
        found.setdefault(key, []).append(detail)

    def step(what, fn):
        """跑一项检测；这一项自身出错只记一句说明"""
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            notes.append(f"{what}：无法确认（{e}）")

    def user_xlam():
        xlam = _user_addin_path()
        if p.is_file(xlam):
            add(PRE_USER_XLAM, f"用户级加载项：{xlam}")

    def user_reg():
        for path, disabled in _foreign_registrations(p):
            add(PRE_USER_REG, "加载项登记指向其它路径：" + path + ("（已禁用形态）" if disabled else ""))

    def user_trust():
        for path in _trusted_locations(p, "HKCU"):
            add(PRE_USER_TRUST, "用户级受信任位置：" + path)

    def machine_dir():
        mdir = _machine_dir()
        if p.is_dir(mdir):
            have = [n for n in PRE_MACHINE_FILES + PRE_MACHINE_FILES_DEFAULT if p.is_file(os.path.join(mdir, n))]
            add(PRE_MACHINE_DIR, f"机器级部署目录：{mdir}" + ("（" + "、".join(have) + "）" if have else ""))

    def machine_task():
        t = p.task_exists(MACHINE_TASK_NAME)
        if t is True:
            add(PRE_MACHINE_TASK, "计划任务：" + MACHINE_TASK_NAME)
        elif t is not False:
            notes.append("计划任务：无法确认（" + str(t) + "）")

    def machine_trust():
        for path in _trusted_locations(p, "HKLM"):
            add(PRE_MACHINE_TRUST, "机器级受信任位置：" + path)

    def installer_copy():
        cp = installer_copy_path()
        if p.is_file(cp):
            add(PRE_INSTALLER_COPY, f"安装器副本：{cp}")

    def testkit():
        nonlocal rec
        rec = p.recorder_status()
        if rec[0] == "running":
            add(PRE_TESTKIT, "测试记录器正在记录（" + rec[1] + "）")
        elif rec[0] == "unknown":
            # none = 本机没有记录工具（没装过测试包），不是「查不了」
            notes.append("测试记录器：无法确认是否在记录（" + str(rec[1]) + "）")

    for what, fn in (("用户级加载项", user_xlam), ("加载项登记", user_reg), ("用户级受信任位置", user_trust),
                     ("机器级部署目录", machine_dir), ("计划任务", machine_task), ("机器级受信任位置", machine_trust),
                     ("安装器副本", installer_copy), ("测试记录器", testkit)):
        step(what, fn)
    return {"found": {k: found[k] for k in PRE_ORDER if k in found}, "notes": notes, "recorder": rec}


def preinstall_check(outq, probe=None) -> dict:
    """安装前检查：只读扫描 + 写日志（开头一句汇总，其后逐项）。不读版本号、不做版本比较——查到就按旧版处理。
    返回 scan_installed() 的结果，供后面的清理与装完核对使用。"""
    info = scan_installed(probe)
    found = info["found"]
    if found:
        names = "、".join(PRE_LABELS[k] for k in PRE_ORDER if k in found)
        outq.put("\n安装检查：检测到已安装的 AttachLink（" + names + "）——不论版本，一律按旧版处理，先清除旧版留下的内容再安装。\n")
    elif info["notes"]:
        # 一项都没查到、但有几项没能确认：不能说「没有安装过」，如实说没查到、有几项无法确认
        unconfirmed = len(info["notes"])
        outq.put(f"\n安装检查：没有查到已安装的 AttachLink（有 {unconfirmed} 项无法确认，见下），按全新安装处理。\n")
    else:
        outq.put("\n安装检查：本机没有安装过 AttachLink，按全新安装处理。\n")
    for key in PRE_ORDER:
        for d in found.get(key, []):
            outq.put("  · " + d + "\n")
    for n in info["notes"]:
        outq.put("  · " + n + "\n")
    return info


def _newest_records_zip(roots, since: float) -> str:
    """roots 里修改时间不早于 since 的最新 AttachLink-test-records-*.zip；没有返回空串"""
    best, best_m = "", since - 2
    for r in roots:
        if not r:
            continue
        try:
            names = os.listdir(r)
        except OSError:
            continue
        for n in names:
            if n.startswith("AttachLink-test-records-") and n.lower().endswith(".zip"):
                try:
                    m = os.path.getmtime(os.path.join(r, n))
                except OSError:
                    continue
                if m > best_m:
                    best, best_m = os.path.join(r, n), m
    return best


def stop_testkit_recorder(outq, pack: bool = True) -> str:
    """停止正在运行的测试记录——不论本包是不是测试包（正式包装到测试包上面时也要停）。
    pack=True：停止并把已有记录打包成一个 zip（重新安装时用：旧的这次测试从此封存）；
    pack=False：只停不打包（与卸载一致）。不删任何记录文件、不删测试文件夹。
    没有在记录时什么都不做，返回空串；否则返回并入结果正文的一行说明。"""
    state, where = _recorder_status()
    if state != "running":
        return ""
    script = os.path.join(where, TESTKIT_SCRIPT)
    started = time.time()
    args = ("-Mode", "Stop") if pack else ("-Mode", "Stop", "-NoPack")
    # 停止并打包可能要一两分钟：先在窗口里说一声，免得看着像卡住了
    outq.put("\n[测试记录] 原来的测试记录还在进行，先停止" + ("并打包" if pack else "") + "（可能要一两分钟，请稍候）…\n")
    code, text = _run_ps_file(script, *args, timeout=(200 if pack else 60))
    place = _testkit_where(where)
    after, _ = _recorder_status()
    pack_cmd = "，需要交给维护者时双击里面的「" + TESTKIT_FILES["testkit\\stop-and-pack.cmd"] + "」"
    if after == "running":
        outq.put(f"[测试记录] 停止旧记录失败（退出码 {code}，不影响安装）：{text.strip()[-200:]}\n")
        return "■ 测试记录：原来正在进行的记录没能停止（不影响安装），请双击" + place + "里的「" + TESTKIT_FILES["testkit\\stop-and-pack.cmd"] + "」。"
    if not pack:
        outq.put(f"\n[测试记录] 旧的测试记录已停止（没有打包；记录文件都保留在 {where}）\n")
        return "■ 测试记录：原来正在进行的记录已停止（没有打包），记录文件都保留在" + place + "。"
    # 记录包由记录器自己生成，落点与它的 Get-RecordsDir 一致：工具所在目录 → 桌面\AttachLink_test → %TEMP%
    desktop_kit = os.path.join(os.environ.get("USERPROFILE", ""), "Desktop", TESTKIT_FOLDER_NAME)
    zip_path = _newest_records_zip([where, desktop_kit, os.environ.get("TEMP", "")], started)
    if zip_path:
        outq.put(f"\n[测试记录] 旧的测试记录已停止并打包：{zip_path}\n")
        return ("■ 测试记录：原来正在进行的记录已停止，已有记录打包成：\n" + zip_path + "\n（记录文件和测试文件夹都保留）")
    outq.put(f"\n[测试记录] 旧的测试记录已停止，但没有找到新生成的记录包（退出码 {code}；记录文件都保留在 {where}）\n")
    return "■ 测试记录：原来正在进行的记录已停止，但没能自动打包（不影响安装）；记录文件都保留在" + place + pack_cmd + "。"


def preinstall_cleanup(outq, info) -> list:
    """清掉覆盖安装清不掉的旧版残留（用户级加载项装好之后才调用；第一步失败时什么都不会被动）。只处理安装前检查
    查到的项，每一项自身出错只记一行：
    · 正在记录的测试记录 → 停止并打包（不论本包是不是测试包；之后 testkit_start 再重新开始）。
    返回并入结果正文的说明行；info 为空时什么都不做。"""
    if not info:
        return []
    lines = []
    if info.get("recorder", ("none", ""))[0] == "running":
        try:
            note = stop_testkit_recorder(outq, pack=PRE_TESTKIT_REINSTALL_PACKS)
            if note:
                lines.append(note)
        except Exception as e:  # noqa: BLE001
            outq.put(f"\n[安装检查] 停止旧的测试记录时出错（不影响安装结果）：{e}\n")
    return lines



def _same_file_content(a, b) -> bool:
    """两个文件都在且内容相同（SHA-256）；任一读不了返回 False"""
    try:
        if not (os.path.isfile(a) and os.path.isfile(b)):
            return False
        import hashlib
        digests = []
        for f in (a, b):
            h = hashlib.sha256()
            with open(f, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            digests.append(h.hexdigest())
        return digests[0] == digests[1]
    except OSError:
        return False


def postinstall_verify(outq, info, machine_deployed: bool) -> dict:
    """装完核对：安装前查到的每一项，现在都应是本包的版本或已清除。
    返回 {"lines": [并入正文的行], "core": 核心问题数, "soft": 可选问题数, "machine_pending": 机器级这次没换成,
    "log_last": 最后一条写进日志的结论行（调用方拿它等日志落盘后更新快照；没有则为空串）}：
    核心项（用户级加载项 / 加载项登记 / 受信任位置 / 本次已部署时的机器级各项）仍是旧版 → 由调用方把 OK 降为 PARTIAL；
    其余（Re-Filing 旧版没能删除、测试记录器、安装器副本）只加说明行。没有完成机器级部署时机器级各项不核对、也不算问题
    ——机器级现在是什么状态，install_all 已按失败原因在日志和正文里说明，这里不重复下「已全部换成本包的版本」的结论。
    各项明细与结论都同时写进日志（带「[安装检查] 」前缀）。"""
    res = {"lines": [], "core": 0, "soft": 0, "machine_pending": False, "log_last": ""}
    if not info:
        return res
    found = info.get("found") or {}
    if not found:
        if info.get("notes"):
            # 2026-12-08 oracle S3：安装前有「无法确认」的项时，结论要带出来，不能说「本机原先没有安装过」
            body = f"安装前没有查到旧版内容（有 {len(info['notes'])} 项当时无法确认），已按全新安装完成。"
        else:
            body = "本机原先没有安装过 AttachLink，已按全新安装处理。"
        res["lines"].append("■ 安装检查：" + body)
        res["log_last"] = _log_check_concl(outq, body)
        return res
    core, soft = [], []
    pdir = payload_dir()

    def check(what, fn):
        """核对一项；这一项自身出错只记一句说明，不影响安装结果"""
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            soft.append(f"{what}：装完后没能核对（{e}）")

    if PRE_USER_XLAM in found:
        def c_user_xlam():
            x = _user_addin_path()
            ref = os.path.join(pdir, "dist", "AttachLink.xlam")
            if not os.path.isfile(ref):
                soft.append("用户级加载项：装完后没能核对（本包里找不到对照文件 " + ref + "）")
            elif not os.path.isfile(x):
                core.append(f"用户级加载项不在预期位置：{x}")
            elif not _same_file_content(x, ref):
                core.append(f"用户级加载项还不是本包的版本：{x}")
        check("用户级加载项", c_user_xlam)
    if PRE_USER_REG in found:
        def c_user_reg():
            left = [e for e, _d in _foreign_registrations(_Probe)]
            if left:
                core.append("仍有指向其它路径的加载项登记：" + "；".join(left))
        check("加载项登记", c_user_reg)
    if PRE_USER_TRUST in found:
        def c_user_trust():
            paths = [x for x in _trusted_locations(_Probe, "HKCU") if x]   # 只剩下登记项、没有路径的，按「没有登记」说
            if not any(_same_path(x, _user_addin_dir()) for x in paths):
                core.append("用户级受信任位置不是预期的路径：" + ("；".join(paths) if paths else "没有登记"))
        check("用户级受信任位置", c_user_trust)
    if machine_deployed:
        # 本次完成了机器级部署：安装前查到的机器级各项，现在都应是本包的版本
        if PRE_MACHINE_DIR in found:
            def c_machine_dir():
                mdir = _machine_dir()
                pairs = [(os.path.join(pdir, "dist", n), os.path.join(mdir, n)) for n in PRE_MACHINE_FILES_DEFAULT]
                pairs += [(os.path.join(pdir, "dist", n), os.path.join(mdir, n)) for n in PRE_MACHINE_FILES
                          if n != "watchdog.ps1"]
                pairs.append((os.path.join(pdir, "scripts", "watchdog.ps1"), os.path.join(mdir, "watchdog.ps1")))
                bad = []
                for a, b in pairs:
                    if not os.path.isfile(a):
                        continue
                    if os.path.basename(b) in PRE_MACHINE_FILES_DEFAULT and not os.path.isfile(b):
                        continue   # -LegacyPowerShell 形态不部署 .NET 看门狗，属正常
                    if not _same_file_content(a, b):
                        bad.append(os.path.basename(b))
                if bad:
                    core.append("机器级部署目录里还不是本包的版本：" + "、".join(sorted(bad)))
            check("机器级部署目录", c_machine_dir)
        if PRE_MACHINE_TASK in found:
            def c_machine_task():
                t = _Probe.task_exists(MACHINE_TASK_NAME)
                if t is False:
                    core.append("计划任务 " + MACHINE_TASK_NAME + " 不在了")
                elif t is not True:
                    # 查询自身出错 ≠ 任务不在了：不能凭「没查成」就下「不在了」的结论
                    soft.append("计划任务：装完后没能核对（" + str(t) + "）")
            check("计划任务", c_machine_task)
        if PRE_MACHINE_TRUST in found:
            def c_machine_trust():
                paths = [x for x in _trusted_locations(_Probe, "HKLM") if x]
                if not any(_same_path(x, _machine_dir()) for x in paths):
                    core.append("机器级受信任位置不是预期的路径：" + ("；".join(paths) if paths else "没有登记"))
            check("机器级受信任位置", c_machine_trust)
    elif any(k in found for k in PRE_MACHINE_KEYS):
        # 没有完成机器级部署（UAC 被取消等）：机器级这次没有换成本包的版本——install_all 已按原因在日志和正文里说明，
        # 这里不核对机器级各项，只在结论里带一句「机器级的几项这次没有核对」
        res["machine_pending"] = True
    if PRE_INSTALLER_COPY in found and is_frozen():
        def c_copy():
            cp = installer_copy_path()
            if not _same_file_content(cp, _running_exe_for_copy()):
                soft.append("安装器副本没有刷新成本包的版本：" + cp)
        check("安装器副本", c_copy)
    if PRE_TESTKIT in found and not testkit_enabled():
        def c_testkit():
            if _recorder_status()[0] == "running":
                soft.append("测试记录器仍在记录（本包不是测试包）")
        check("测试记录器", c_testkit)
    res["core"], res["soft"] = len(core), len(soft)
    for x in core + soft:
        outq.put("\n[安装检查] " + x + "\n")
    # 结论（concl）：正文里带「■ 安装检查：」前缀，同时以「[安装检查] 」前缀写进日志
    if core or soft:
        concl = (f"安装前查到的旧版内容还有 {len(core) + len(soft)} 项没有清除或换成本包的版本"
                 "（明细见日志里带 [安装检查] 的行）")
        if res["machine_pending"]:
            concl += "；机器级的几项这次没有核对。"
        res["lines"].append("■ 安装检查：" + concl)
        res["lines"] += ["· " + x for x in core + soft]
    elif res["machine_pending"]:
        concl = "用户级的旧版内容已换成本包的版本；机器级的几项这次没有核对（这次没有完成机器级部署，原因见上面的说明）。"
        res["lines"].append("■ 安装检查：" + concl)
    else:
        concl = "安装前查到的旧版内容已全部清除，现在都是本包的版本。"
        res["lines"].append("■ 安装检查：" + concl)
    res["log_last"] = _log_check_concl(outq, concl)
    return res



def _pre_found_machine(info) -> bool:
    """安装前是否查到过机器级内容（部署目录 / 计划任务 / 机器级受信任位置）"""
    found = (info or {}).get("found") or {}
    return any(k in found for k in PRE_MACHINE_KEYS)


def _machine_not_deployed_reason(code) -> str:
    if code == UAC_CANCELLED:
        return "管理员授权被取消"
    if code == 12:
        return "使用了其他管理员账户授权"
    if code == TASK_REGISTER_FAILED:
        return "计划任务没能登记成预期的样子"
    return f"部署失败，退出码 {code}"




def _machine_pending_note(code) -> str:
    """没有完成机器级部署、而安装前查到过机器级内容时，并进日志与正文的一句说明（不带前缀：日志里由 install_all 加
    「[安装检查] 」、正文里加「■ 安装检查：」）。按失败原因区分措辞，如实反映机器级现在的状态：
    · 管理员授权被取消 / 用了别的管理员账户：机器级什么都还没动，仍是原来装的版本；
    · 计划任务没能登记成预期的样子：部署目录里的文件已经换成本包的版本，只是任务不对、看门狗没有在运行；
    · 其它失败：部署一开始就停了旧看门狗（任务与进程），文件可能还是原来装的版本、看门狗则可能已经停了。"""
    reason = _machine_not_deployed_reason(code)
    again = "重新运行「一键安装」并允许管理员授权后，才会换成本包的版本。"
    if code == TASK_REGISTER_FAILED:
        return ("这次没有完成机器级部署（" + reason + "）——部署目录里的文件已换成本包的版本，"
                "但计划任务不对、看门狗没有在运行；重新运行「一键安装」并允许管理员授权后才会恢复正常。")
    if code in (UAC_CANCELLED, 12):
        return ("这次没有完成机器级部署（" + reason + "），C:\\Program Files\\AttachLink 和计划任务里"
                "仍是原来装的版本；" + again)
    return ("这次没有完成机器级部署（" + reason + "）：部署一开始就停了旧的看门狗（计划任务与进程），"
            "C:\\Program Files\\AttachLink 里的文件和计划任务可能还是原来装的版本，看门狗则可能已经停了；"
            + again)


def _log_check_concl(outq, concl: str) -> str:
    """装完核对的结论同时写进日志（用户回传的 AttachLinkSetup.log / AttachLinkSetup-install.log 是维护者核对的凭据），
    每行带「[安装检查] 」前缀。返回写进日志的这一行——调用方拿它等日志落盘后再更新记录工具目录里的快照。"""
    line = "[安装检查] " + concl
    outq.put("\n" + line + "\n")
    return line


def selfcheck() -> int:
    pdir = payload_dir()
    need = ["VERSION.txt", "dist\\AttachLink.xlam", "scripts\\setup.ps1", "scripts\\watchdog.ps1",
            "dist\\AttachLink.WatchdogLauncher.exe", "dist\\AttachLink.Watchdog.exe", "scripts\\healthcheck.ps1", "build\\install.ps1",
            "build\\install-elevated.ps1", "run-elevated.ps1", "elevated-capture.ps1"]
    if testkit_enabled():
        # 测试包：带测试记录工具（安装后自动开始记录），这几个文件缺了同样算安装包不完整
        need = need + testkit_payload_files()
        print("  （测试包：带测试记录工具，安装后自动开始记录）")
    missing = [n for n in need if not os.path.exists(os.path.join(pdir, n))]
    ver = read_version()
    print(f"AttachLink v{ver}  payload={pdir}")
    for n in need:
        print(("  OK  " if n not in missing else "  缺失 ") + n)
    # 版本号读不到（文件在但内容为空 / 路径拼接错误）同样算自检失败——安装器标题、GUI 标题都依赖它
    if not ver or ver == "未知版本":
        print("  失败  版本号不可读（VERSION.txt 存在但读不到内容）")
        return 3
    return 0 if not missing else 3


CLI_ACTIONS = {
    "/install-all": install_all,
    "/install": standard_install,
    "/deploy-elevated": deploy_elevated,
    "/uninstall": uninstall,
    "/uninstall-elevated": uninstall_elevated_only,
    "/healthcheck": health_check,
}


def handle_update_handoff() -> dict:
    """（公开入口，界面图形模式同样调用）更新交接自检：命令行带 --updated-from <旧exe> [--wait-pid <pid>] 时，
    先等旧进程退出并尝试把旧安装器文件替换为本安装器的副本，结果写进日志，再继续原本的动作。
    返回结构化结果 {"attempted", "ok", "message", "old_exe", "status", "backup"}：未尝试交接
    attempted=False、ok=None；尝试后 ok 取替换结果（异常视同失败）——调用方必须据 ok / status
    如实呈现「旧安装器文件是否已更新」，替换失败 / 旧文件缺失时旧 exe 仍是旧版或不存在，
    不得无条件告知用户已更新；status ∈ replaced / recreated / same / missing / failed，
    backup 为回滚失败时保留的备份路径（其余情况为 None）。
    run_cli 已自动调用；界面侧在创建窗口前调用一次即可。"""
    hand = {"attempted": False, "ok": None, "message": "", "old_exe": "", "status": None, "backup": None}
    argv = sys.argv
    old_exe = None
    wait_pid = None
    for i, token in enumerate(argv):
        low = token.lower()
        if low == "--updated-from" and i + 1 < len(argv):
            old_exe = argv[i + 1]
        elif low == "--wait-pid" and i + 1 < len(argv):
            wait_pid = argv[i + 1]
    if not old_exe:
        return hand
    hand["attempted"] = True
    hand["old_exe"] = old_exe
    append_log_file(f"[交接] 检测到 --updated-from：旧安装器={old_exe} 等待进程={wait_pid or '无'}")
    try:
        res = setup_update.replace_old_exe(old_exe, wait_pid=wait_pid)
        ok = bool(res.get("ok"))
        message = str(res.get("message", ""))
        hand["status"] = res.get("status")
        hand["backup"] = res.get("backup")
    except Exception as e:  # noqa: BLE001  交接失败不阻断本行动作
        ok, message = False, f"替换旧安装器时出现异常：{e}"
    hand["ok"] = ok
    hand["message"] = message
    append_log_file(f"[交接] {'完成' if ok else '失败'}：{message}")
    return hand


def handoff_summary_line(hand: dict | None, new_exe_dir: str) -> str:
    """交接结果给用户看的一行说明（纯函数，便于单测）。
    未尝试 → 空串；按 status 区分措辞：replaced →「旧安装器文件已更新」；recreated → 原位置此前
    已不存在、已按新版本重建；same → 旧安装器即本安装器；missing → 旧文件不存在且原位置不可写，
    如实说明并给出本安装器位置；failed → 如实说明未能替换并给出手动复制建议（等待旧进程超时 /
    杀毒锁定 / 目录不可写时旧 exe 仍是旧版），回滚失败保留备份时追加备份路径与改回提示。"""
    if not hand or not hand.get("attempted"):
        return ""
    status = hand.get("status")
    if hand.get("ok"):
        if status == "recreated":
            return "已由旧版本安装器交接启动；原位置的安装器此前已不存在，已按新版本重建"
        if status == "same":
            return "已由旧版本安装器交接启动（旧安装器即本安装器）"
        # replaced（或旧调用方未提供 status 的兼容回退）
        return "已由旧版本安装器交接启动，旧安装器文件已更新"
    if status == "missing":
        return (f"已由旧版本安装器交接启动；{hand.get('message', '')}"
                f"——本安装器位于 {new_exe_dir}，请把它放到固定位置")
    line = (f"已由旧版本安装器交接启动；旧安装器文件未能替换（{hand.get('message', '')}）"
            f"——本安装器位于 {new_exe_dir}，建议把它复制到原来的安装器位置")
    if hand.get("backup"):
        line += f"；旧文件的备份保留在：{hand['backup']}——原位置目前没有安装器，请把该备份改回原名"
    return line


# 兼容别名：上一轮实现名为 _handle_updated_from，run_cli 与既有测试两者都可用
_handle_updated_from = handle_update_handoff


def _log_beside_dir(argv=None):
    """交接模式下的日志快照目录：命令行带 --updated-from <旧exe> 时返回旧安装器所在目录
    （新安装器运行在 %TEMP% 更新临时目录里，快照写在那里用户看不到）；无交接参数、
    或旧目录不存在时返回 None（维持现状：写到 exe 所在目录）。纯函数，便于单测。"""
    argv = sys.argv if argv is None else argv
    for i, token in enumerate(argv):
        if token.lower() == "--updated-from" and i + 1 < len(argv):
            d = os.path.dirname(os.path.abspath(argv[i + 1]))
            return d if os.path.isdir(d) else None
    return None


def _cli_extras() -> dict:
    """解析 /check-update 与 /update 的附加参数（--update-dry-run / --mirror / --manifest-url）"""
    extras = {"mirror": None, "manifest_url": None, "dry_run": False, "action": "/install-all"}
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        low = argv[i].lower()
        if low == "--mirror" and i + 1 < len(argv):
            extras["mirror"] = argv[i + 1]
            i += 2
        elif low == "--manifest-url" and i + 1 < len(argv):
            extras["manifest_url"] = argv[i + 1]
            i += 2
        elif low == "--update-dry-run":
            extras["dry_run"] = True
            i += 1
        else:
            i += 1
    return extras


def run_cli(mode: str) -> int:
    logf = log_file_path()
    append_log_file(f"===== AttachLinkSetup {mode} @ {time.strftime('%Y-%m-%d %H:%M:%S')} =====")
    hand = handle_update_handoff()
    if mode == "/selfcheck":
        return selfcheck()
    extras = _cli_extras()
    if mode == "/check-update":
        result = safe(lambda q: check_update(q, extras["mirror"], extras["manifest_url"]), _FileQueue())
    elif mode == RIBBON_CHECK_MODE:
        # 功能区入口的静默形态（/ribbon-check-update --silent）：不开窗口，退出码同 /check-update
        result = safe(lambda q: ribbon_check_update(q, extras["mirror"], extras["manifest_url"]), _FileQueue())
    elif mode == "/update":
        result = safe(lambda q: _apply_update(q, action=extras["action"], dry_run=extras["dry_run"],
                                              mirror=extras["mirror"], manifest_url=extras["manifest_url"]),
                      _FileQueue())
    else:
        action = CLI_ACTIONS.get(mode)
        if action is None:
            print(f"未知参数：{mode}")
            return 1
        result = safe(action, _FileQueue())
    # 交接失败不改变退出码（安装动作本身可能已成功），但结果行必须如实带提示：
    # 此时旧 exe 仍是旧版，用户需要知道更新并未落到原安装器位置
    note = ""
    if hand.get("attempted") and hand.get("ok") is False:
        note = f"；注意：旧安装器文件未替换：{hand['message']}"
    append_log_file(f"[结果] {result.title}（退出码 {result.code}）{note}")
    print(f"[AttachLinkSetup] {result.title}；退出码 {result.code}；完整日志：{logf}{note}")
    # 日志快照另存（交接模式写到旧安装器所在目录——新安装器运行在 %TEMP% 更新临时目录里，
    # 快照写在那里用户看不到；无交接参数或目录不可用则维持现状写 exe 所在目录）
    beside = save_log_beside_exe(full_log_text(), f"[silent {mode} exit={result.code}] {result.title}",
                                 target_dir=_log_beside_dir())
    if beside:
        print(f"[AttachLinkSetup] 日志快照已另存：{beside}")
    return result.code
