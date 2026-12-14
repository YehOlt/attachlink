# setup_refiling_fetch.py 无头单测：清单校验、地址闸、下载与位置记录；下载走本地回环 HTTP，不联网
# 用法：python packaging\test_setup_refiling_fetch.py   期望末行 RESULT: PASS
import hashlib
import http.server
import importlib.util
import os
import tempfile
import threading

spec = importlib.util.spec_from_file_location(
    "setup_refiling_fetch", os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup_refiling_fetch.py"))
rf = importlib.util.module_from_spec(spec); spec.loader.exec_module(rf)

ok = True

def check(cond, label):
    global ok
    if not cond:
        ok = False
        print("FAIL:", label)
    else:
        print("  ok:", label)

def expect_error(fn, code, label):
    try:
        fn()
    except rf.RFFetchError as e:
        check(e.code == code, label + f"（实际 {e.code}：{e.message}）")
    else:
        check(False, label + "（没有抛异常）")

REAL_URL = ("https://github.com/YehOlt/Re-Filing/releases/download/v0.9.1/"
            "Re-Filing_v0.9.1.exe")
GOOD = {"version": "0.9.1", "exe": "Re-Filing_v0.9.1.exe",
        "sha256": "a" * 64, "size": 14867456, "url": REAL_URL}

# ---------------- 清单校验 ----------------
m = rf.validate_manifest(GOOD)
check(m["version"] == "0.9.1" and m["size"] == 14867456, "validate_manifest：合法清单原样收敛")
check(rf.validate_manifest(dict(GOOD, sha256="A" * 64))["sha256"] == "a" * 64, "validate_manifest：sha256 归一为小写")

expect_error(lambda: rf.validate_manifest([]), "manifest", "validate_manifest：非对象 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, version="v0.9")), "manifest", "validate_manifest：version 非法 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, exe="..\\evil.exe")), "manifest", "validate_manifest：exe 带路径 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, exe="Re-Filing_v0.9.1.zip")), "manifest", "validate_manifest：exe 不是 .exe → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, sha256="xyz")), "manifest", "validate_manifest：sha256 非 64 位 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, size=0)), "manifest", "validate_manifest：size=0 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, size=rf.RF_MAX_EXE + 1)), "manifest", "validate_manifest：size 超上限 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, url="https://example.com/a.exe")), "manifest",
             "validate_manifest：url 不是本仓库资产 → manifest")
expect_error(lambda: rf.validate_manifest(dict(GOOD, url="https://github.com/YehOlt/Re-Filing/releases/tag/v0.9.1")),
             "manifest", "validate_manifest：url 是 Release 页而非资产 → manifest")

# ---------------- 地址闸 ----------------
check(rf._request_allowed(rf.RF_MANIFEST_URL, False), "地址闸：直连清单放行")
check(rf._request_allowed(rf.MIRROR_PREFIXES[0] + rf.RF_MANIFEST_URL, False), "地址闸：镜像 + 清单放行")
check(rf._request_allowed(rf.MIRROR_PREFIXES[0] + REAL_URL, False), "地址闸：镜像 + 资产放行")
check(not rf._request_allowed(rf.MIRROR_PREFIXES[0] + "https://evil.example/x.exe", False),
      "地址闸：镜像代理其它地址 → 拒绝")
check(not rf._request_allowed("https://raw.githubusercontent.com/other/repo/main/update.json", False),
      "地址闸：别的仓库清单 → 拒绝")
check(not rf._request_allowed("http://github.com/YehOlt/Re-Filing/releases/download/v1/a.exe", False),
      "地址闸：http → 拒绝")
check(not rf._final_allowed("https://evil.example/a.exe", REAL_URL, False), "最终地址闸：白名单外主机 → 拒绝")
check(rf._final_allowed("https://release-assets.githubusercontent.com/x", REAL_URL, False),
      "最终地址闸：资产重定向主机放行")
check(not rf._final_allowed("https://release-assets.githubusercontent.com/x", rf.RF_MANIFEST_URL, False),
      "最终地址闸：请求目标是清单时，资产主机不放行")

# ---------------- 下载（本地回环 HTTP） ----------------
class Handler(http.server.SimpleHTTPRequestHandler):
    body = b"MZ" + b"\x00" * 1023
    send_body = True
    def do_GET(self):
        if not self.send_body:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)
    def log_message(self, *a):
        pass

server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    body = Handler.body
    local_url = f"http://127.0.0.1:{port}/Re-Filing_v9.9.9.exe"
    man = {"version": "9.9.9", "exe": "Re-Filing_v9.9.9.exe",
           "sha256": hashlib.sha256(body).hexdigest(), "size": len(body), "url": local_url}
    man = rf.validate_manifest(man, relax_url_gate=True)

    with tempfile.TemporaryDirectory() as d:
        seen = []
        path = rf.download(man, d, on_progress=lambda done, total: seen.append((done, total)),
                           allow_loopback_http=True, relax_url_gate=True)
        check(path == os.path.join(d, "Re-Filing_v9.9.9.exe"), "download：落到 <目录>/<exe 名>")
        check(open(path, "rb").read() == body, "download：字节与源一致")
        check(not os.path.exists(path + ".part"), "download：.part 已清掉")
        check(seen and seen[-1][0] == len(body), "download：进度回调收到已下载字节")

        # 哈希不符：报 verify，且不留下文件
        bad = rf.validate_manifest(dict(man, sha256="b" * 64), relax_url_gate=True)
        expect_error(lambda: rf.download(bad, d, allow_loopback_http=True, relax_url_gate=True),
                     "verify", "download：哈希不符 → verify")
        check(not os.path.exists(os.path.join(d, "Re-Filing_v9.9.9.exe.part")), "download：失败后不留 .part")

        # 大小不符：服务器 Content-Length 与清单不一致 → 直接中止
        small = rf.validate_manifest(dict(man, size=len(body) + 10), relax_url_gate=True)
        expect_error(lambda: rf.download(small, d, allow_loopback_http=True, relax_url_gate=True),
                     "verify", "download：大小与清单不符 → verify")

        # 目标目录不存在 → save
        expect_error(lambda: rf.download(man, os.path.join(d, "nope"), allow_loopback_http=True,
                                         relax_url_gate=True), "save", "download：目标目录不可用 → save")

    # 404：所有通道都失败
    Handler.send_body = False
    expect_error(lambda: rf.fetch_manifest(timeout=3, allow_loopback_http=True,
                                           manifest_url=f"http://127.0.0.1:{port}/update.json"),
                 "network", "fetch_manifest：404 → network")
finally:
    server.shutdown()

# ---------------- 位置记录 ----------------
with tempfile.TemporaryDirectory() as d:
    saved = os.environ.get("LOCALAPPDATA")
    os.environ["LOCALAPPDATA"] = d
    try:
        exe = os.path.join(d, "tools", "Re-Filing_v0.9.1.exe")
        os.makedirs(os.path.dirname(exe))
        open(exe, "wb").close()
        check(rf.record_path(exe, "0.9.1") is True, "record_path：写入成功")
        check(rf.recorded_exe() == exe, "recorded_exe：读回同一条路径")
        check(rf.default_dir() == os.path.dirname(exe), "default_dir：起始目录 = 记录所在文件夹")
        check(os.path.isfile(rf.record_file()), "record_path：落到 %LOCALAPPDATA%\\Programs\\AttachLink\\refiling.json")
        os.remove(exe)
        check(rf.recorded_exe() == "", "recorded_exe：文件被挪走 → 返回空串")
        check(rf.default_dir().endswith("Documents") or "Documents" in rf.default_dir(),
              "default_dir：没有记录时回落到文档目录")
        open(rf.record_file(), "w", encoding="utf-8").write("{不是 json")
        check(rf.recorded_exe() == "", "recorded_exe：记录损坏 → 返回空串")
    finally:
        if saved is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = saved

print("RESULT:", "PASS" if ok else "FAIL")
