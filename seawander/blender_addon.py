"""SeaWander Live Blender GUI Bridge Add-on (Blender 4.0+ / macOS & Linux).

Install once in Blender (Edit -> Preferences -> Add-ons -> Install from Disk) or launch Blender with:
    blender --python /path/to/seawander/blender_addon.py

Exposes a safe localhost-only (`127.0.0.1:9876`) non-blocking JSON bridge via `bpy.app.timers` so
`SeaWander` can execute `bpy` modeling/rigging/animation scripts and capture live viewport renders
directly inside your open Blender GUI window!
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading
import traceback
from typing import Any

bl_info = {
    "name": "SeaWander Live Bridge",
    "author": "catonooka",
    "version": (0, 6, 0),
    "blender": (4, 0, 0),
    "location": "System",
    "description": "Localhost TCP bridge enabling SeaWander CUA to model, rig, and animate live inside Blender GUI.",
    "category": "Development",
}

_PORT = int(os.environ.get("SEAWANDER_BLENDER_BRIDGE_PORT", "9876"))
_REQ_Q: queue.Queue[tuple[dict[str, Any], queue.Queue[dict[str, Any]]]] = queue.Queue()
_SERVER_SOCK: socket.socket | None = None
_RUNNING = False


def _collect_scene_summary() -> dict[str, Any]:
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore

    scene = bpy.context.scene
    objs = []
    for obj in scene.objects:
        entry: dict[str, Any] = {
            "name": obj.name,
            "type": obj.type,
            "parent": obj.parent.name if obj.parent else None,
        }
        if obj.type == "MESH" and obj.data:
            entry["verts"] = len(obj.data.vertices)
            entry["faces"] = len(obj.data.polygons)
            entry["materials"] = [m.name for m in obj.data.materials if m]
            if obj.bound_box:
                corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
                mn = [round(min(v[i] for v in corners), 3) for i in range(3)]
                mx = [round(max(v[i] for v in corners), 3) for i in range(3)]
                entry["bbox_min"] = mn
                entry["bbox_max"] = mx
        elif obj.type == "ARMATURE" and obj.data:
            entry["bones"] = [b.name for b in obj.data.bones]
        objs.append(entry)

    return {
        "blender_version": bpy.app.version_string,
        "engine": scene.render.engine,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "frame_current": scene.frame_current,
        "fps": scene.render.fps,
        "object_count": len(objs),
        "objects": objs,
    }


def _handle_command(cmd: dict[str, Any]) -> dict[str, Any]:
    import bpy  # type: ignore

    action = cmd.get("action", "summary")
    try:
        if action == "ping":
            return {"ok": True, "version": bpy.app.version_string}
        if action == "summary":
            return {"ok": True, "summary": _collect_scene_summary()}
        if action == "gui_screenshot":
            out_path = str(cmd.get("path") or "/tmp/seawander_blender_gui.png")
            win = bpy.context.window_manager.windows[0]
            with bpy.context.temp_override(window=win, screen=win.screen):
                bpy.ops.screen.screenshot(filepath=out_path)
            return {"ok": True, "path": out_path, "width": win.width, "height": win.height}
        if action == "open_and_frame":
            blend_path = str(cmd.get("blend_path") or "")
            shading = str(cmd.get("shading") or "MATERIAL").upper()
            if blend_path and os.path.exists(blend_path):
                bpy.ops.wm.open_mainfile(filepath=blend_path, load_ui=False)
            # Re-register timer cleanly just in case open_mainfile cleared non-persistent hooks
            if not bpy.app.timers.is_registered(_pump_queue):
                bpy.app.timers.register(_pump_queue, first_interval=0.05, persistent=True)
            win = bpy.context.window_manager.windows[0]
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    for sp in area.spaces:
                        if sp.type == "VIEW_3D":
                            sp.shading.type = shading
                            sp.overlay.show_floor = True
                    reg = next((r for r in area.regions if r.type == "WINDOW"), None)
                    if reg is not None:
                        with bpy.context.temp_override(window=win, area=area, region=reg):
                            try:
                                bpy.ops.object.select_all(action="SELECT")
                                bpy.ops.view3d.view_selected(use_all_regions=False)
                                bpy.ops.object.select_all(action="DESELECT")
                            except Exception:
                                pass
                    area.tag_redraw()
            return {"ok": True, "summary": _collect_scene_summary()}
        if action == "exec":
            code = str(cmd.get("code", ""))
            ns: dict[str, Any] = {"bpy": bpy, "__name__": "__main__"}
            exec(compile(code, "<seawander_blender>", "exec"), ns, ns)
            save_path = cmd.get("save_blend")
            if save_path:
                bpy.ops.wm.save_as_mainfile(filepath=str(save_path))
            for win in bpy.context.window_manager.windows:
                for area in win.screen.areas:
                    area.tag_redraw()
            return {"ok": True, "summary": _collect_scene_summary()}
        return {"ok": False, "error": f"Unknown action: {action}"}
    except Exception as e:
        return {"ok": False, "error": str(e), "traceback": traceback.format_exc()}


def _pump_queue() -> float | None:
    if not _RUNNING:
        return None
    try:
        while True:
            req, resp_q = _REQ_Q.get_nowait()
            resp_q.put(_handle_command(req))
    except queue.Empty:
        pass
    return 0.05


def _accept_loop(sock: socket.socket) -> None:
    while _RUNNING:
        try:
            conn, _ = sock.accept()
        except OSError:
            break
        try:
            data = b""
            conn.settimeout(5.0)
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            if not data:
                continue
            req = json.loads(data.decode("utf-8"))
            resp_q: queue.Queue[dict[str, Any]] = queue.Queue()
            _REQ_Q.put((req, resp_q))
            resp = resp_q.get(timeout=180.0)
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception as e:
            try:
                conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode("utf-8"))
            except Exception:
                pass
        finally:
            conn.close()


def register() -> None:
    global _SERVER_SOCK, _RUNNING
    import bpy  # type: ignore

    if _RUNNING:
        return
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", _PORT))
    sock.listen(4)
    _SERVER_SOCK = sock
    _RUNNING = True
    threading.Thread(target=_accept_loop, args=(sock,), daemon=True).start()
    bpy.app.timers.register(_pump_queue, first_interval=0.05, persistent=True)
    print(f"[SeaWander] Blender Live Bridge listening on 127.0.0.1:{_PORT}")


def unregister() -> None:
    global _SERVER_SOCK, _RUNNING
    _RUNNING = False
    if _SERVER_SOCK is not None:
        try:
            _SERVER_SOCK.close()
        except Exception:
            pass
        _SERVER_SOCK = None


if __name__ == "__main__":
    register()
