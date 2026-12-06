"""安全头中间件 CSP 分档测试。

背景（2026-09-28 CDP 实测定案）：/play/* 是 Godot Web 导出页，引擎需要
WebAssembly 编译许可；旧实现按 content-type 一律套 CSP_HTML（无
'wasm-unsafe-eval'），浏览器直接拒绝 wasm 实例化：

    CompileError: WebAssembly.instantiateStreaming(): ... violates the
    following Content Security policy directive ... 'unsafe-eval' is not
    an allowed source of script

页面因此永远卡在 Godot 启动屏。修复：/play/* 走专用 CSP_PLAY
（'wasm-unsafe-eval' + worker-src blob:），其余 HTML/JSON 档位不变。
"""


async def _headers_for(path: str, content_type: str) -> dict:
    """跑一遍 SecurityHeadersMiddleware，返回响应头（小写键）。"""
    from src.api.security import SecurityHeadersMiddleware

    sent = []

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", content_type.encode())],
            }
        )
        await send({"type": "http.response.body", "body": b"x"})

    middleware = SecurityHeadersMiddleware(app)

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    await middleware({"type": "http", "path": path, "headers": []}, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    return {k.decode().lower(): v.decode() for k, v in start["headers"]}


async def test_play_page_allows_wasm_compilation():
    """/play/* 的 CSP 必须允许 WASM 编译，否则 Godot Web 永远起不来。"""
    headers = await _headers_for("/play/gf_x/index.html", "text/html; charset=utf-8")
    csp = headers["content-security-policy"]
    assert "'wasm-unsafe-eval'" in csp
    assert "worker-src 'self' blob:" in csp


async def test_play_page_without_html_content_type_still_play_csp():
    """/play/* 按路径分档，不依赖 content-type（pck/wasm 也走同一页面 CSP）。"""
    headers = await _headers_for("/play/gf_x/index.pck", "application/octet-stream")
    assert "'wasm-unsafe-eval'" in headers["content-security-policy"]


async def test_non_play_html_keeps_strict_script_src():
    """后端自渲染 HTML UI 不放宽 wasm——注入面保持最小。"""
    headers = await _headers_for("/dashboard", "text/html; charset=utf-8")
    csp = headers["content-security-policy"]
    assert "'wasm-unsafe-eval'" not in csp
    assert "script-src 'self' 'unsafe-inline';" in csp


async def test_json_response_uses_strict_csp():
    headers = await _headers_for("/health", "application/json")
    csp = headers["content-security-policy"]
    assert csp.startswith("default-src 'self'; script-src 'self';")
    assert "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]


async def test_common_security_headers_present():
    headers = await _headers_for("/health", "application/json")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "server" not in headers  # 指纹已移除


async def test_demo_page_allows_same_origin_embed():
    """试玩面板用同源 iframe 嵌 /demo，不能再 DENY / frame-ancestors none。"""
    headers = await _headers_for("/demo", "text/html; charset=utf-8")
    csp = headers["content-security-policy"]
    assert "frame-ancestors 'self'" in csp
    assert "frame-ancestors 'none'" not in csp
    assert headers["x-frame-options"] == "SAMEORIGIN"
