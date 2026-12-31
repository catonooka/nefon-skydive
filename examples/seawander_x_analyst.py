#!/usr/bin/env python3
"""Phase 3 Showcase: Continuous X (Twitter) Profile Scroll, Deduplicated EpisodicReadingNotebook & Full 552B System-2 Deep Analysis!

Supports TWO modes:
  1) --live-app "X" (or "Google Chrome"):
     Focuses your already-logged-in X window on macOS (ZERO credentials touched!), enforces Read-Only Safe Mode,
     continuously scrolls down while streaming visual frames via [0x06] SVB-24 + harvesting visible AX post blocks
     into Nefon's O(1) server-side EpisodicReadingNotebook, then runs Full Lossless 552B System-2 (`vram_only=0`)
     to write a deep, cited Vietnamese analysis of your posts!
  2) --demo-virtual-x:
     Launches a realistic virtualized-DOM X.com profile timeline (18 Vietnamese/AI engineering posts whose DOM nodes
     unmount off-screen just like real x.com!) via Playwright, scrolls continuously, clicks "Show more", feeds
     SVB-24 + EpisodicReadingNotebook, records MP4, and runs Full 552B System-2 deep analysis!
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from seawander.desktop_session import create_default_backend
from seawander.dsh_config import resolve_connection
from seawander.ws_client import SeaWanderStreamClient


def _post_json(url: str, api_key: str, body: dict[str, Any], timeout_s: float = 180.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "seawander-x-analyst/1.2",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


_DEMO_X_HTML = r"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><title>X Profile — @catonooka (Virtualized Timeline)</title>
<style>
  body{margin:0;background:#000;color:#e7e9ea;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;display:flex;justify-content:center}
  .col{width:620px;border-left:1px solid #2f3336;border-right:1px solid #2f3336;min-height:100vh}
  .hdr{position:sticky;top:0;background:rgba(0,0,0,0.85);backdrop-filter:blur(8px);padding:12px 16px;border-bottom:1px solid #2f3336;z-index:10}
  .hdr h1{margin:0;font-size:19px} .hdr .sub{color:#71767b;font-size:13px}
  .bio{padding:16px;border-bottom:1px solid #2f3336}
  .post{padding:14px 16px;border-bottom:1px solid #2f3336}
  .meta{color:#71767b;font-size:13px;margin-bottom:6px} .meta b{color:#e7e9ea}
  .body{font-size:15px;line-height:1.45;white-space:pre-line}
  .stats{display:flex;gap:28px;color:#71767b;font-size:13px;margin-top:10px}
  .more{color:#1d9bf0;cursor:pointer;background:none;border:none;padding:4px 0;font-size:14px}
</style></head>
<body><div class="col">
  <div class="hdr"><h1>Cato (@catonooka)</h1><div class="sub">16 bài viết · AI Systems & Local 4x3090 Engineering</div></div>
  <div class="bio"><b>Cato</b> <span style="color:#71767b">@catonooka</span><br/>Xây dựng Nefon EXL3 552B MoE trên 4× RTX 3090 tại nhà & SeaWander Continuous Skydive CUA. Đam mê tối ưu CUDA kernel, MLA KV cache và AI chạy thực chiến local.</div>
  <div id="feed"></div>
</div>
<script>
const POSTS = [
  {t:"2 giờ", likes:184, rts:31, views:"14.2K", txt:"Vừa phá được nút cổ chai 450ms prefill trên cụm 4× RTX 3090: thêm cờ RAII MOE_VRAM_ONLY lọc thẳng router vào 5,526 static hot experts sẵn trong VRAM, prefill delta tụt từ 246ms xuống 74ms (nhanh hơn 3.3x) mà tốn đúng 0 MiB VRAM thêm và không đụng 1% nào tới chat thường!"},
  {t:"6 giờ", likes:242, rts:48, views:"21.8K", txt:"Tại sao làm Computer-Use Agent (CUA) kiểu truyền thống Think <-> Call luôn bị khựng? Vì mỗi vòng chụp ảnh -> gọi API -> chờ suy nghĩ -> bấm 1 cái mất 3-5 giây. Chuyển sang kiến trúc 100% Server-Centric Binary WebSocket + AAPT (server biên dịch luật phản xạ về client chạy 60Hz), thời gian bấm popup thoáng tụt xuống còn 8 mili-giây!"},
  {t:"1 ngày", likes:95, rts:12, views:"6.4K", txt:"Thử cho DeepSeek-V4.1-Flash 552B tự đánh Cờ Tướng với máy Trung Bình (alpha-beta depth=3): ván đầu thua ngược vì max_tokens=900 làm cắt ngang <think> rồi parser nhặt nhầm nước đang bị loại bỏ! Bài học xương máu về agent harness: ĐỪNG BAO GIỜ regex bừa vào đoạn suy nghĩ bị cắt ngang.", more:" Sau khi nâng max_tokens + đánh số nước hợp lệ [M1..M32] + thêm cơ chế tự kiểm chứng 1 lượt, model thắng chiếu bí sạch sẽ sau 39 nước với 0 retry!"},
  {t:"2 ngày", likes:310, rts:67, views:"29.5K", txt:"Sự thật vật lý khi chạy model 552B MoE trên 4× RTX 3090 (96 GiB VRAM): 4-GPU Resident BF16 Delta-ViT chỉ tốn 8-22ms/frame (đủ sức 24-45 FPS toàn màn hình không crop!), nhưng đẩy 377 visual tokens qua đủ 42 tầng MoE vẫn chạm sàn ~444ms ngay cả khi 0 PCIe miss. Vì vậy streaming video 24 FPS BẮT BUỘC phải tách pha bất đồng bộ + cộng dồn vector trạng thái cố định O(1)!"},
  {t:"3 ngày", likes:64, rts:7, views:"4.1K", txt:"Một bug cực dị trên macOS 25.4 khi viết desktop automation: CGEventPost quên bắn sự kiện keyUp cho phím Shift làm gõ '1024*7058=' biến thành '0%+', cộng thêm bộ gõ Telex tiếng Việt tự biến 'Test' thành 'Tét'. Giải pháp sạch nhất: tách phím ảo cho biểu thức toán và dùng clipboard-safe Cmd+V cho văn bản tiếng Việt."},
  {t:"4 ngày", likes:158, rts:29, views:"11.9K", txt:"So sánh Cloudflare Tunnel vs Local LAN cho Real-Time CUA: qua Cloudflare ping nhảy 95-350ms và thỉnh thoảng 502; chuyển sang Local LAN 192.168.1.105 ping rớt còn 14ms phẳng lỳ. Ai làm agent điều khiển màn hình thực chiến nhớ đo network jitter trước khi đổ lỗi cho model!"},
  {t:"5 ngày", likes:19, rts:2, views:"1.8K", txt:"Cà phê sáng thứ 7, đang ngồi đọc lại log CUDA Graph của EXL3. Nhìn GPU 2 giữ vững power cap 135W mà vẫn cân mượt TP4 thấy sướng thật."},
  {t:"6 ngày", likes:276, rts:54, views:"24.3K", txt:"Đọc paper SceneAnything (NVIDIA) thấy một ý cực kỳ thấm cho anh em làm Vision Agent: ngay cả các model mạnh nhất khi nhìn frame thô đều đoán lệch tọa độ và tỷ lệ. Phải neo model bằng các công cụ đo hình học nhẹ (centroid, vận tốc, cắt cảnh, Level-of-Detail L0/L1/L2) thay vì bắt LLM mò mẫm từ pixel thô!"},
  {t:"1 tuần", likes:128, rts:19, views:"9.7K", txt:"Kiến trúc MLA (Multi-Head Latent Attention) của DeepSeek thực sự là mỏ vàng cho streaming đa phương thức: mỗi token chỉ nén còn 512+64 chiều nên toàn bộ 384 slot cảm giác Video+Audio trên cả 42 tầng chỉ ngốn ~4.7 MiB (FP4) đến ~18.6 MiB (BF16) cố định mãi mãi!"},
  {t:"1 tuần", likes:41, rts:4, views:"2.9K", txt:"Nhắc nhẹ cho ai dùng uv quản lý venv Python trên Mac Apple Silicon: venv tạo bằng uv không kèm bin/pip, cứ dùng `uv pip install --python ...` nhanh gấp 20 lần và không bao giờ rác môi trường hệ thống."},
  {t:"2 tuần", likes:205, rts:38, views:"18.4K", txt:"Thiết kế hệ thống Zero-Regression khi tối ưu tốc độ suy luận: mọi thủ thuật tăng tốc reflex (tail_skip, vram_only) PHẢI nằm trong RAII guard theo từng request, tự trả về trạng thái nguyên bản 100% lossless trước khi nhả mutex. Chat/toán/code thường tuyệt đối không được giảm 0.1% chất lượng!"},
  {t:"2 tuần", likes:88, rts:11, views:"7.2K", txt:"Thử tích hợp InfiniPot-V (TaR + VaN) vào vòng đệm sự kiện 32 slot cho video 24 FPS: dù có cắt cảnh ở giây 2.5, model vẫn nhớ rành mạch từng vật thể chuyển động hướng nào trước vết cắt cảnh mà không hề tăng thêm 1 byte RAM nào!"},
  {t:"3 tuần", likes:33, rts:3, views:"2.1K", txt:"Hôm nay tự dưng thấy thích cảm giác code C++20 thuần không kéo thêm 50 dependency. Một file WebSocket RFC 6455 tự viết chạy 25 FPS mượt như bơ."}
];
const feed = document.getElementById("feed");
// Virtualized rendering: only render posts near current viewport (just like real X.com!)
const expanded = new Set();
function renderVirtual() {
  const sy = window.scrollY;
  const vh = window.innerHeight;
  feed.innerHTML = "";
  let yCursor = 160;
  POSTS.forEach((p, idx) => {
    const hEst = 175;
    const div = document.createElement("div");
    div.className = "post";
    div.style.minHeight = (hEst - 28) + "px";
    const inView = (yCursor + hEst >= sy - 250) && (yCursor <= sy + vh + 250);
    if (inView) {
      const fullTxt = (p.more && expanded.has(idx)) ? (p.txt + p.more) : p.txt;
      div.setAttribute("data-testid", "tweet");
      div.innerHTML =
        `<div class="meta"><b>Cato</b> @catonooka · ${p.t}</div>` +
        `<div class="body">${fullTxt}</div>` +
        (p.more && !expanded.has(idx) ? `<button class="more" onclick="window._exp(${idx})">Show more</button>` : "") +
        `<div class="stats"><span>💬 ${Math.round(p.likes*0.12)}</span><span>🔁 ${p.rts}</span><span>❤️ ${p.likes}</span><span>👁️ ${p.views}</span></div>`;
    } else {
      div.innerHTML = `<div style="height:${hEst - 28}px"></div>`;
    }
    feed.appendChild(div);
    yCursor += hEst;
  });
}
window._exp = (i) => { expanded.add(i); renderVirtual(); };
window.addEventListener("scroll", renderVirtual);
renderVirtual();
</script></body></html>"""


def run_demo_virtual_x(args: argparse.Namespace) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    conn = resolve_connection()
    sid = f"x_analyst_{uuid.uuid4().hex[:8]}"
    ws = SeaWanderStreamClient(conn.base_url, conn.api_key, timeout_s=20.0)
    assert ws.connect(), "Binary WS connect failed"

    html_path = Path("/tmp/seawander_demo_x_profile.html")
    html_path.write_text(_DEMO_X_HTML, encoding="utf-8")

    frames_rgb: list[bytes] = []
    scroll_steps = 0
    nb_count = 0
    svb_ingests = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 720, "height": 840})
        page = ctx.new_page()
        page.goto(f"file://{html_path}", wait_until="domcontentloaded")
        page.wait_for_timeout(200)

        for step in range(1, args.max_scrolls + 1):
            scroll_steps = step
            # Click any visible "Show more" safely (Read-Only Safe Mode: ONLY expands text, never posts/likes!)
            more_btns = page.locator("button.more")
            for bi in range(more_btns.count()):
                try:
                    more_btns.nth(bi).click(timeout=500)
                    page.wait_for_timeout(80)
                except Exception:
                    pass

            # 1. Stream current screen continuously via [0x06] SVB-24 (0 extra VRAM, ~22ms!)
            jpg = page.screenshot(type="jpeg", quality=80)
            ws.ingest_frame({"session_id": sid, "seq": step, "detail": "low", "dt_ms": 250.0}, jpg)
            svb_ingests += 1

            if args.record_mp4:
                from PIL import Image
                im = Image.open(io.BytesIO(jpg)).convert("RGB")
                for _ in range(10):  # ~0.4s per scroll step at 24 FPS
                    frames_rgb.append(im.tobytes())

            # 2. Harvest visible posts from virtualized DOM (mirrors macOS AX harvest_reading_blocks!)
            blocks = page.evaluate("""() => {
                const out = [];
                document.querySelectorAll('[data-testid="tweet"]').forEach(el => {
                    const txt = (el.innerText || "").trim();
                    if (txt.length >= 24) out.push(txt);
                });
                return out;
            }""")
            nb_res = _post_json(
                f"{conn.base_url}/v1/seawander/notebook/ingest",
                conn.api_key,
                {"session_id": sid, "url": "https://x.com/catonooka", "step": step, "blocks": blocks, "max_items": 30},
            )
            nb_count = int(nb_res.get("count", 0))
            streak = int(nb_res.get("no_new_streak", 0))
            print(f"  [Scroll {step:02d}] visible={len(blocks)} | added={nb_res.get('added')} | notebook_total={nb_count} | no_new_streak={streak}", flush=True)
            if nb_count >= args.target_posts or streak >= 3:
                break

            # Smooth scroll down
            page.mouse.wheel(0, 420)
            page.wait_for_timeout(160)

        browser.close()
    ws.close()

    if args.record_mp4 and frames_rgb:
        ff = subprocess.Popen(
            ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "720x840", "-r", "24", "-i", "-",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", args.record_mp4],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if ff.stdin:
            for fr in frames_rgb:
                ff.stdin.write(fr)
            ff.stdin.close()
        ff.wait(timeout=20)

    # 3. Phase Switch -> Full Lossless 552B System-2 Deep Synthesis!
    print("\n=== Phase Switch: Full 552B Lossless System-2 Deep Analysis (/v1/seawander/notebook/synthesize) ===", flush=True)
    syn = _post_json(
        f"{conn.base_url}/v1/seawander/notebook/synthesize",
        conn.api_key,
        {
            "session_id": sid,
            "question": args.question,
            "max_tokens": 2200,
            "thinking": True,
            "include_live_vision": True,
        },
        timeout_s=180.0,
    )
    return {
        "mode": "demo_virtual_x",
        "session_id": sid,
        "scroll_steps": scroll_steps,
        "svb_ingests": svb_ingests,
        "posts_collected": nb_count,
        "items_analyzed": syn.get("items_analyzed", 0),
        "has_live_vision": syn.get("has_live_vision", False),
        "timings": syn.get("timings", {}),
        "analysis": syn.get("analysis", ""),
        "mp4_path": args.record_mp4,
    }


def run_live_macos_x(args: argparse.Namespace) -> dict[str, Any]:
    conn = resolve_connection()
    backend = create_default_backend()
    sid = f"x_live_{uuid.uuid4().hex[:8]}"
    ws = SeaWanderStreamClient(conn.base_url, conn.api_key, timeout_s=20.0)
    ws.connect()

    backend.open_or_focus_app(args.live_app)
    time.sleep(0.6)
    cur_url = backend.get_web_area_url(args.live_app) if hasattr(backend, "get_web_area_url") else ""
    if args.goto_profile and hasattr(backend, "ax_press_web_element"):
        # Clicking left-nav "Profile" ALWAYS navigates to your own X Profile (from /home, /explore, /status, etc.)
        # AND smoothly scrolls back to top if already on your profile!
        if backend.ax_press_web_element(args.live_app, "Profile", roles=("AXLink",)):
            time.sleep(1.8)
            cur_url = backend.get_web_area_url(args.live_app)

    cx, cy = (
        backend.get_window_center(args.live_app)
        if hasattr(backend, "get_window_center")
        else (backend.get_logical_screen_size()[0] // 2, backend.get_logical_screen_size()[1] // 2)
    )

    nb_count = 0
    scroll_steps = 0
    svb_ingests = 0
    for step in range(1, args.max_scrolls + 1):
        scroll_steps = step
        try:
            img, _, _ = backend.capture_screen(args.live_app)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=78)
            if ws.connected:
                ws.ingest_frame({"session_id": sid, "seq": step, "detail": "low", "dt_ms": 400.0}, buf.getvalue())
                svb_ingests += 1
        except Exception:
            pass

        blocks = backend.harvest_reading_blocks(target_app=args.live_app, max_blocks=40, timeout_s=1.2)
        nb_res = _post_json(
            f"{conn.base_url}/v1/seawander/notebook/ingest",
            conn.api_key,
            {"session_id": sid, "url": cur_url or f"macos://{args.live_app}", "step": step, "blocks": blocks, "max_items": 30},
        )
        nb_count = int(nb_res.get("count", 0))
        streak = int(nb_res.get("no_new_streak", 0))
        print(
            f"  [Live Scroll {step:02d}] url={cur_url[:48]} | ax_articles={len(blocks)} | added={nb_res.get('added')} | notebook={nb_count} | streak={streak}",
            flush=True,
        )
        if nb_count >= args.target_posts or streak >= 4:
            break
        backend.mouse_scroll("down", 18, x=cx, y=cy)
        time.sleep(0.95)

    ws.close()
    syn = _post_json(
        f"{conn.base_url}/v1/seawander/notebook/synthesize",
        conn.api_key,
        {
            "session_id": sid,
            "question": args.question,
            "max_tokens": 2400,
            "thinking": True,
            "include_live_vision": (svb_ingests > 0),
        },
        timeout_s=180.0,
    )
    return {
        "mode": f"live_macos:{args.live_app}",
        "url": cur_url,
        "session_id": sid,
        "scroll_steps": scroll_steps,
        "svb_ingests": svb_ingests,
        "posts_collected": nb_count,
        "items_analyzed": syn.get("items_analyzed", 0),
        "has_live_vision": syn.get("has_live_vision", False),
        "timings": syn.get("timings", {}),
        "analysis": syn.get("analysis", ""),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Phase 3: SeaWander Continuous X Profile Reader & Full 552B Analyst")
    ap.add_argument("--live-app", default="", help="Live macOS app to read (e.g. 'X' or 'Google Chrome')")
    ap.add_argument("--goto-profile", action="store_true", default=True, help="Click left-nav 'Profile' link if X is not on a profile page")
    ap.add_argument("--no-goto-profile", dest="goto_profile", action="store_false")
    ap.add_argument("--demo-virtual-x", action="store_true", help="Run self-contained virtualized-DOM X.com profile test")
    ap.add_argument("--target-posts", type=int, default=15)
    ap.add_argument("--max-scrolls", type=int, default=12)
    ap.add_argument("--record-mp4", default="")
    ap.add_argument("--question", default="Hãy phân tích chuyên sâu toàn bộ các bài viết trên trang cá nhân X này: (1) Chủ đề & định vị cốt lõi, (2) Phong cách viết & công thức giúp các bài đạt tương tác cao nhất (trích dẫn cụ thể [ITEM #]), (3) So sánh nhóm bài tương tác cao vs thấp, và (4) 3 đề xuất chiến lược nội dung sắc bén để tăng trưởng tiếp.")
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    res = run_live_macos_x(args) if args.live_app else run_demo_virtual_x(args)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n" + "=" * 72)
    print(res.get("analysis", ""))
    print("=" * 72)
    print(json.dumps({k: v for k, v in res.items() if k != "analysis"}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
