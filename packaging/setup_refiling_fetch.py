# -*- coding: utf-8 -*-
"""Re-Filing 最新版的清单获取、下载与位置记录（独立于 setup_update 的更新线路）。"""
import base64
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from setup_update import parse_version

RF_REPO = "YehOlt/Re-Filing"
RF_BRANCH = "main"
RF_MANIFEST_PATH = f"/{RF_REPO}/{RF_BRANCH}/update.json"
RF_MANIFEST_URL = "https://raw.githubusercontent.com" + RF_MANIFEST_PATH
# api.github.com 的 contents 接口在国内最稳（raw 常被 RST），内容以 base64 放在 content 字段
RF_MANIFEST_API_URL = (f"https://api.github.com/repos/{RF_REPO}/contents/update.json"
                       f"?ref={RF_BRANCH}")
RF_MANIFEST_API_PATH = f"/repos/{RF_REPO}/contents/update.json"
RF_API_HOST = "api.github.com"
RF_ASSET_HOST = "github.com"
RF_ASSET_PATH_PREFIX = f"/{RF_REPO}/releases/download/"
# GitHub 把 Release 资产 302 到这些主机；只有请求目标确实是本仓库资产时才认
RF_ASSET_REDIRECT_HOSTS = {
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
}
RF_RAW_HOST = "raw.githubusercontent.com"
# 清单通道：api → raw → 代理拼 raw，与 Re-Filing 自己的候选顺序一致
RF_MANIFEST_URLS = (RF_MANIFEST_API_URL, RF_MANIFEST_URL)
# 代理通道单独列一份，不跟随 setup_update 的镜像表：两边的可达性各自变化，
# 合表会让一边的镜像停用波及另一边。顺序按实测快慢排；谁活谁死一直在翻，
# ghfast.top 2026-12-14 实测可用（Re-Filing 里旧的注释判它连不上，已过时），
# ghproxy.net 慢但能回字节，放最后。
RF_MIRRORS = ("https://gh-proxy.com/", "https://ghfast.top/", "https://ghproxy.net/")
RF_TIMEOUT = 8                    # 清单等单个请求（秒）
RF_DOWNLOAD_TIMEOUT = 30          # 下载：慢通道（如 ghproxy.net 约 10 s 才回头）也得给它跑完
RF_MANIFEST_MAX = 64 * 1024       # 清单上限；api 的 base64 外壳再放宽一倍
RF_MAX_EXE = 64 * 1024 * 1024     # 单文件上限：当前正式版约 14 MB，留足余量
_RECORD_NAME = "refiling.json"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


class RFFetchError(Exception):
    """code ∈ network / manifest / verify / save"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------- 地址闸 ----------------

def _split(url):
    try:
        return urllib.parse.urlsplit(url)
    except ValueError:
        return None


def _strip_mirror(url):
    """去掉内置镜像前缀"""
    for prefix in RF_MIRRORS:
        if url.startswith(prefix):
            return url[len(prefix):]
    return url


def _is_manifest_url(url):
    """本仓库的清单地址：api contents（?ref=main）或 raw 直链"""
    parts = _split(url)
    if parts is None or (parts.scheme or "").lower() != "https":
        return False
    host = (parts.hostname or "").lower()
    if host == RF_API_HOST:
        return parts.path == RF_MANIFEST_API_PATH and parts.query == f"ref={RF_BRANCH}"
    return host == RF_RAW_HOST and parts.path == RF_MANIFEST_PATH


def _is_loopback_url(url):
    parts = _split(url)
    return (parts is not None and (parts.scheme or "").lower() == "http"
            and (parts.hostname or "").lower() in _LOOPBACK_HOSTS)


def _is_asset_url(url):
    """是否本仓库的 Release 资产地址（https://github.com/YehOlt/Re-Filing/releases/download/…）"""
    parts = _split(url)
    return (parts is not None
            and (parts.scheme or "").lower() == "https"
            and (parts.hostname or "").lower() == RF_ASSET_HOST
            and parts.path.startswith(RF_ASSET_PATH_PREFIX))


def _request_allowed(url, allow_loopback_http):
    """直连或「镜像 + 本仓库地址」才放行；allow_loopback_http 仅供本地测试"""
    parts = _split(url)
    if parts is None:
        return False
    host = (parts.hostname or "").lower()
    scheme = (parts.scheme or "").lower()
    if allow_loopback_http and scheme == "http" and host in _LOOPBACK_HOSTS:
        return True
    if scheme != "https":
        return False
    inner = _strip_mirror(url)
    if inner != url:
        # 镜像地址：只认「镜像 + 本仓库清单 / 资产」，不让镜像代理任意地址
        return _is_manifest_url(inner) or _is_asset_url(inner)
    return _is_manifest_url(url) or _is_asset_url(url)


def _final_allowed(final, requested, allow_loopback_http):
    """重定向后的最终主机校验；资产重定向主机只在请求目标是资产时放行"""
    parts = _split(final)
    if parts is None:
        return False
    host = (parts.hostname or "").lower()
    scheme = (parts.scheme or "").lower()
    if allow_loopback_http and scheme == "http" and host in _LOOPBACK_HOSTS:
        return True
    if scheme != "https":
        return False
    hosts = {RF_RAW_HOST, RF_ASSET_HOST, RF_API_HOST}
    hosts |= {(urllib.parse.urlsplit(p).hostname or "").lower() for p in RF_MIRRORS}
    if _is_asset_url(_strip_mirror(requested)):
        hosts |= RF_ASSET_REDIRECT_HOSTS
    if allow_loopback_http:
        hosts |= _LOOPBACK_HOSTS
    return host in hosts


def _open(url, timeout, allow_loopback_http):
    if not _request_allowed(url, allow_loopback_http):
        raise RFFetchError("network", f"地址不在允许范围：{url}")
    request = urllib.request.Request(url, headers={"User-Agent": "AttachLinkSetup/Re-Filing"})
    try:
        resp = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise RFFetchError("network", f"HTTP {e.code}：{url}") from e
    except Exception as e:  # noqa: BLE001  超时 / DNS / 代理 / SSL 一律按网络失败
        raise RFFetchError("network", f"请求失败：{url}（{e}）") from e
    final = getattr(resp, "geturl", lambda: url)() or url
    if not _final_allowed(final, url, allow_loopback_http):
        resp.close()
        raise RFFetchError("network", f"最终地址未通过校验（疑似跳到不可信地址）：{final}")
    return resp


# ---------------- 清单 ----------------

def validate_manifest(m, relax_url_gate=False):
    """字段校验；exe 拒绝路径分隔符（防写到目标目录以外）"""
    if not isinstance(m, dict):
        raise RFFetchError("manifest", "清单不是 JSON 对象")
    version = m.get("version")
    if parse_version(version) is None:
        raise RFFetchError("manifest", f"清单 version 非法：{version!r}")
    exe = m.get("exe")
    if not isinstance(exe, str) or not exe.lower().endswith(".exe"):
        raise RFFetchError("manifest", f"清单 exe 非法：{exe!r}")
    if exe != os.path.basename(exe) or ":" in exe or "\\" in exe or "/" in exe:
        raise RFFetchError("manifest", f"清单 exe 不能带路径：{exe!r}")
    sha = m.get("sha256")
    if not isinstance(sha, str) or not _HEX64.match(sha):
        raise RFFetchError("manifest", "清单 sha256 非法（需 64 位十六进制）")
    size = m.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= RF_MAX_EXE:
        raise RFFetchError("manifest", f"清单 size 非法：{size!r}")
    url = m.get("url")
    if not isinstance(url, str) or not (_is_asset_url(url) or (relax_url_gate and _is_loopback_url(url))):
        raise RFFetchError("manifest", f"清单 url 不是本仓库的 Release 资产地址：{url!r}")
    return {"version": version, "exe": exe, "sha256": sha.lower(), "size": size, "url": url}


def _channel_report(tried, head):
    """全部通道都没成时逐条列出：只报最后一条会把「代理回了张网页」说成
    「缺少 MZ 魔数」，看着像杀毒软件吃掉了文件，人才会走错方向。"""
    lines = [head]
    for i, (url, message) in enumerate(tried, 1):
        host = (urllib.parse.urlsplit(url).hostname or url) if "://" in url else url
        lines.append(f"{i}. {host}：{message}")
    return "\n".join(lines)


def _is_tls_error(text):
    """证书类失败：换通道能绕开，要单独说清楚，别混进「重试一下」"""
    low = str(text).lower()
    return "certificate" in low and ("ssl" in low or "verify" in low)


def _parse_manifest(body, is_api):
    data = json.loads(body.decode("utf-8-sig"))
    if is_api:
        # contents 接口：{"content": "<base64>", ...}；字段本身不是清单
        if not (isinstance(data, dict) and data.get("content")):
            raise RFFetchError("manifest", "api 返回里没有 content 字段")
        data = json.loads(base64.b64decode(data["content"]))
    return validate_manifest(data)


def fetch_manifest(timeout=RF_TIMEOUT, allow_loopback_http=False, manifest_url=None):
    """api → raw → 代理拼 raw，先到先用；显式 manifest_url 时只打该地址"""
    urls = [manifest_url] if manifest_url else (
        list(RF_MANIFEST_URLS) + [p + RF_MANIFEST_URL for p in RF_MIRRORS])
    tried = []
    for url in urls:
        is_api = url.startswith(RF_MANIFEST_API_URL.split("?")[0])
        cap = RF_MANIFEST_MAX * (2 if is_api else 1)
        try:
            resp = _open(url, timeout, allow_loopback_http)
            with resp:
                body = resp.read(cap + 1)
            if len(body) > cap:
                raise RFFetchError("manifest", "清单异常大，已拒绝")
            return _parse_manifest(body, is_api)
        except RFFetchError as e:
            tried.append((url, e.message))
        except Exception as e:  # noqa: BLE001  JSON 解析失败、编码异常等
            tried.append((url, f"清单解析失败：{e}"))
    messages = [msg for _, msg in tried]
    tls = [msg for msg in messages if _is_tls_error(msg)]
    if tls:
        raise RFFetchError("network", tls[0])
    if len(tried) == 1:
        raise RFFetchError("network", tried[0][1])
    raise RFFetchError("network", _channel_report(tried, f"已试 {len(tried)} 条通道，都没取到清单："))


# ---------------- 下载 ----------------

def download(manifest, dest_dir, on_progress=None, timeout=RF_DOWNLOAD_TIMEOUT, allow_loopback_http=False,
             relax_url_gate=False):
    """先写 .part，核大小 / SHA-256 / MZ 后原子改名；on_progress(已收, 总长)"""
    man = validate_manifest(manifest, relax_url_gate)
    if not os.path.isdir(dest_dir):
        raise RFFetchError("save", f"保存目录不可用：{dest_dir}")
    final = os.path.join(dest_dir, man["exe"])
    part = final + ".part"
    inner = _strip_mirror(man["url"])
    urls = [man["url"]] + ([p + inner for p in RF_MIRRORS] if _is_asset_url(inner) else [])
    tried = []
    for url in urls:
        try:
            _download_to(url, part, man, on_progress, timeout, allow_loopback_http)
        except RFFetchError as e:
            tried.append((url, e))
            _silent_remove(part)
            continue
        try:
            os.replace(part, final)
        except OSError as e:
            _silent_remove(part)
            if getattr(e, "winerror", None) in (5, 32, 33):
                raise RFFetchError("save", f"文件被占用，写不进去：{final}\n"
                                           "可能 Re-Filing 正在运行，请先关掉它再重试。") from e
            raise RFFetchError("save", f"保存失败（{final}）：{e}") from e
        return final
    tls = [err.message for _, err in tried if _is_tls_error(err.message)]
    if tls:
        raise RFFetchError("network", tls[0])
    if len(tried) == 1:
        raise tried[0][1]
    raise RFFetchError("network",
                       _channel_report([(url, err.message) for url, err in tried],
                                       f"已试 {len(tried)} 条通道，都没下到 exe："))


def _download_to(url, part, man, on_progress, timeout, allow_loopback_http):
    resp = _open(url, timeout, allow_loopback_http)
    with resp:
        length = (resp.headers.get("Content-Length") or "").strip()
        total = int(length) if length.isdigit() else -1
        if total > 0 and total != man["size"]:
            raise RFFetchError("verify", f"服务器返回 {total} 字节，清单写 {man['size']} 字节，已中止")
        digest = hashlib.sha256()
        done = 0
        with open(part, "wb") as fh:
            while True:
                block = resp.read(256 * 1024)
                if not block:
                    break
                done += len(block)
                if done > man["size"]:
                    raise RFFetchError("verify", "下载内容超过清单大小，已中止")
                fh.write(block)
                digest.update(block)
                if on_progress:
                    on_progress(done, man["size"] if man["size"] else total)
        if done != man["size"]:
            raise RFFetchError("verify", f"只收到 {done} 字节，清单写 {man['size']} 字节")
        if digest.hexdigest() != man["sha256"]:
            raise RFFetchError("verify", "SHA-256 与清单不一致，文件已丢弃")
        with open(part, "rb") as fh:
            if fh.read(2) != b"MZ":
                raise RFFetchError("verify", "下载到的不是 exe（缺少 MZ 头），文件已丢弃")


def _silent_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------- 记住位置 ----------------

def programs_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "AttachLink")


def record_file():
    return os.path.join(programs_dir(), _RECORD_NAME)


def record_path(exe_path, version=""):
    """记下这份 exe 的位置；写 .part 再 os.replace，失败返回 False"""
    path = record_file()
    data = {"exe": os.path.abspath(exe_path), "version": version}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def recorded_exe():
    """记录里的 exe；读不到或文件已不在时返回空串"""
    try:
        with open(record_file(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        exe = data.get("exe")
        if isinstance(exe, str) and os.path.isfile(exe):
            return exe
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def default_dir():
    """下载对话框的起始目录"""
    exe = recorded_exe()
    if exe:
        return os.path.dirname(exe)
    return os.path.join(os.path.expanduser("~"), "Documents")


if __name__ == "__main__":  # 手工排查：python packaging\setup_refiling_fetch.py
    try:
        man = fetch_manifest()
        print(f"最新版 v{man['version']}  {man['exe']}  {man['size']} 字节")
        print("sha256", man["sha256"])
    except RFFetchError as err:
        print("失败：", err.message)
