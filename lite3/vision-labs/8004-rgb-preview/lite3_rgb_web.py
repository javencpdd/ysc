#!/usr/bin/env python3
"""Lite3 RGB preview: V4L2 only. No ROS, motion commands, or recording."""
import argparse
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lite3 彩色相机</title>
<style>
body{background:#101820;color:#edf3f8;font:17px system-ui;margin:24px auto;max-width:960px;padding:0 16px}
h1{font-size:26px} .card{background:#1c2935;border-radius:14px;padding:18px}
canvas{width:100%;height:auto;background:#000;border-radius:8px}
#state{padding:12px 0;color:#ffd37c}p{line-height:1.7;color:#b9c9d7}
</style><h1>Lite3 · 实时彩色画面</h1>
<p>阶段 1 / 视频接入 · 尚未加入物体检测与三维定位</p>
<div class="card"><div id="state">正在连接相机…</div>
<canvas id="view" width="640" height="480"></canvas></div>
<p>采集 640 × 480 / 目标 15 FPS；网页最多约 10 次刷新/秒。<br>
帧龄指服务器读取图像后经过的时间，并非端到端延迟。断流时隐藏旧画面。</p>
<script>
const canvas=document.getElementById('view'), ctx=canvas.getContext('2d');
const label=document.getElementById('state');
let lastGood=0, lastSeq=-1, url=null;
function blank(msg){ctx.clearRect(0,0,640,480); label.textContent=msg; label.style.color='#ffd37c';}
setInterval(()=>{if(performance.now()-lastGood>3000)blank('等待新画面 / 连接或采集已中断');},500);
async function update(){
 const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),2500);
 try{
  const response=await fetch('/frame.jpg?t='+Date.now(),{cache:'no-store',signal:controller.signal});
  if(!response.ok)throw Error(await response.text());
  const seq=Number(response.headers.get('X-Sequence'));
  const fps=response.headers.get('X-Capture-FPS'), age=response.headers.get('X-Frame-Age');
  const blob=await response.blob();
  if(seq!==lastSeq){
   const next=URL.createObjectURL(blob), im=new Image();
   try{await new Promise((resolve,reject)=>{im.onload=resolve;im.onerror=reject;im.src=next;});
    ctx.drawImage(im,0,0,640,480);lastSeq=seq;lastGood=performance.now();
    label.textContent='实时画面 | 采集 '+fps+' FPS | 帧龄 '+age+' 秒 | 帧号 '+seq;
    label.style.color='#8ce1b1';
   }finally{URL.revokeObjectURL(next);}
  }
 }catch(error){blank('等待新画面：'+error.message);}
 finally{clearTimeout(timer);setTimeout(update,100);}
}
update();
</script></html>"""

class Camera:
    def __init__(self, device):
        self.device = device
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.jpeg = None
        self.last = 0.0
        self.seq = 0
        self.fps = 0.0
        self.error = "相机正在启动"
        self.worker = threading.Thread(target=self.run, daemon=True)

    def snapshot(self):
        with self.lock:
            age = time.monotonic() - self.last if self.last else None
            valid = self.jpeg is not None and age is not None and age < 2 and not self.error
            return self.jpeg if valid else None, {
                "ok": valid, "sequence": self.seq, "capture_fps": round(self.fps, 2),
                "frame_age_s": round(age, 3) if age is not None else None,
                "error": self.error if self.error else ("" if valid else "图像已过期"),
            }

    def run(self):
        cap = None
        try:
            import cv2
            cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
            if not cap.isOpened():
                raise RuntimeError("无法打开 " + self.device + "；检查设备编号、权限和占用")
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"YUYV"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 15)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
            cap.set(cv2.CAP_PROP_CONVERT_RGB, 1)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            rate = cap.get(cv2.CAP_PROP_FPS)
            fourcc = int(cap.get(cv2.CAP_PROP_FOURCC))
            pixel = "".join(chr((fourcc >> (8*i)) & 255) for i in range(4))
            print("Negotiated: {}x{} {} {:.2f} FPS".format(width, height, pixel, rate), flush=True)
            if (width, height) != (640, 480) or pixel != "YUYV" or abs(rate-15) > 0.5:
                raise RuntimeError("相机未接受 640x480 YUYV 15 FPS 配置")
            stamps = deque(maxlen=60)
            report = time.monotonic()
            while not self.stop.is_set():
                ok, frame = cap.read()
                now = time.monotonic()
                if not ok or frame is None:
                    raise RuntimeError("相机读取失败；已停止采集，请检查 USB 日志")
                if frame.shape != (480, 640, 3):
                    raise RuntimeError("非预期的彩色图像形状: " + str(frame.shape))
                stamps.append(now)
                fps = (len(stamps)-1)/(stamps[-1]-stamps[0]) if len(stamps)>1 else 0.0
                ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if not ok:
                    raise RuntimeError("JPEG 编码失败")
                with self.lock:
                    self.jpeg = encoded.tobytes()
                    self.last = now
                    self.seq += 1
                    self.fps = fps
                    self.error = ""
                if now-report >= 5:
                    print("RGB {:.2f} FPS | frames={}".format(fps, self.seq), flush=True)
                    report = now
        except Exception as exc:
            with self.lock:
                self.error = str(exc)
                self.jpeg = None
            print("CAMERA ERROR: " + str(exc), flush=True)
        finally:
            if cap is not None:
                cap.release()

def make_handler(camera):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            data, status = camera.snapshot()
            headers = {}
            if path == "/":
                body, content_type, code = PAGE.encode("utf-8"), "text/html; charset=utf-8", 200
            elif path == "/status":
                body, content_type, code = json.dumps(status, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", 200
            elif path == "/frame.jpg" and data:
                body, content_type, code = data, "image/jpeg", 200
                headers = {"X-Sequence": str(status["sequence"]), "X-Capture-FPS": str(status["capture_fps"]),
                           "X-Frame-Age": str(status["frame_age_s"])}
            elif path == "/frame.jpg":
                body, content_type, code = status["error"].encode("utf-8"), "text/plain; charset=utf-8", 503
            else:
                body, content_type, code = b"Not found", "text/plain", 404
            try:
                self.connection.settimeout(3)
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)
            except (OSError, TimeoutError):
                pass
    return Handler

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/video4")
    parser.add_argument("--port", type=int, default=8004)
    args = parser.parse_args()
    camera = Camera(args.device)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(camera))
    server.daemon_threads = True
    camera.worker.start()
    print("Open http://127.0.0.1:{} through SSH forwarding. Ctrl+C exits.".format(args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        camera.stop.set()
        server.server_close()
        camera.worker.join(timeout=2)

if __name__ == "__main__":
    main()
