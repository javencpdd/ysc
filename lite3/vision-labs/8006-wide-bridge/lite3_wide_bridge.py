#!/usr/bin/env python3
"""RTSP wide camera to localhost JPEG: latest frame only, Python 3.8+.
Run alongside lite3_yolo_web.py --source http://127.0.0.1:8006/frame.jpg
No ROS, motion commands, video recording, or camera configuration changes.
"""
import argparse
import json
import os
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PAGE = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lite3 广角原图</title><style>
body{background:#101820;color:#edf3f8;font:17px system-ui;margin:24px auto;max-width:1280px;padding:0 16px}
canvas{width:100%;height:auto;background:black}p{line-height:1.7}
</style><h1>Lite3 · 广角原图</h1><p id="state">连接中…</p>
<canvas id="view" width="1280" height="720"></canvas>
<p>保留原始宽高比。帧龄仅表示本机解码读取之后的时间，不包含相机编码和 RTSP 上游缓冲延迟。</p>
<script>
const c=document.getElementById('view'),ctx=c.getContext('2d'),s=document.getElementById('state');
let last=null,good=performance.now();
function blank(msg){ctx.clearRect(0,0,c.width,c.height);s.textContent=msg;}
setInterval(()=>{if(performance.now()-good>2500)blank('画面已过期 / 等待视频恢复');},250);
async function update(){const a=new AbortController(),t=setTimeout(()=>a.abort(),2000),start=performance.now();
try{const r=await fetch('/frame.jpg?t='+Date.now(),{cache:'no-store',signal:a.signal});
if(!r.ok)throw Error(await r.text());
const seq=r.headers.get('X-Sequence'),age=Number(r.headers.get('X-Frame-Age')),blob=await r.blob();
if(seq!==last){const im=await createImageBitmap(blob);try{
if(age+(performance.now()-start)/1000>=2)throw Error('图像已过期');
c.width=im.width;c.height=im.height;ctx.drawImage(im,0,0);last=seq;good=performance.now();
s.textContent='广角 '+im.width+' × '+im.height+' | 解码 '+r.headers.get('X-Capture-FPS')+' FPS | 本机帧龄 '+age.toFixed(3)+'秒 | 帧号 '+seq;
}finally{im.close();}}}catch(e){blank('等待视频：'+e.message);}finally{clearTimeout(t);setTimeout(update,100);}}
update();</script></html>'''


class WideCamera:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.frame = None
        self.last = 0.0
        self.seq = 0
        self.fps = 0.0
        self.width = self.height = 0
        self.error = '正在连接广角相机'
        self.jpeg = None
        self.jpeg_seq = 0
        self.jpeg_time = 0.0
        self.workers = [threading.Thread(target=self.capture, daemon=True),
                        threading.Thread(target=self.encode, daemon=True)]

    def invalidate(self, message):
        with self.lock:
            self.error = message
            self.frame = self.jpeg = None

    def snapshot(self):
        with self.lock:
            age = time.monotonic()-self.jpeg_time if self.jpeg_time else None
            ok = bool(self.jpeg is not None and not self.error and age is not None and age < 2)
            return self.jpeg if ok else None, dict(
                ok=ok, sequence=self.jpeg_seq, capture_fps=round(self.fps, 2),
                frame_age_s=round(age, 3) if age is not None else None,
                width=self.width, height=self.height, source_type='wide_rtsp',
                age_basis='host_decode_read_completion',
                error=self.error or ('' if ok else '图像已过期，等待新帧'))

    def capture(self):
        os.environ['OPENCV_FFMPEG_CAPTURE_OPTIONS'] = 'rtsp_transport;tcp'
        try:
            import cv2
        except Exception as exc:
            self.invalidate('OpenCV 导入失败：'+str(exc))
            return
        while not self.stop.is_set():
            cap = None
            try:
                print('正在连接广角 RTSP 视频…', flush=True)
                cap = cv2.VideoCapture(self.args.rtsp, cv2.CAP_FFMPEG, [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000])
                if not cap.isOpened():
                    raise RuntimeError('无法打开 RTSP 视频')
                stamps = deque(maxlen=90)
                report = time.monotonic()
                first = True
                while not self.stop.is_set():
                    ok, frame = cap.read()
                    now = time.monotonic()
                    if not ok or frame is None:
                        raise RuntimeError('RTSP 读取失败或超时')
                    if frame.ndim != 3 or frame.shape[2] != 3:
                        raise RuntimeError('非预期的图像形状：'+str(frame.shape))
                    stamps.append(now)
                    fps = (len(stamps)-1)/(stamps[-1]-stamps[0]) if len(stamps)>1 else 0.0
                    with self.lock:
                        # Replaces the old frame; there is no application frame queue.
                        self.frame, self.last, self.fps = frame, now, fps
                        self.height, self.width = frame.shape[:2]
                        self.seq += 1
                        self.error = ''
                        sequence = self.seq
                    if first:
                        print('广角已连接：{}x{}；持续解码，JPEG 上限 {} FPS'.format(
                            frame.shape[1], frame.shape[0], self.args.jpeg_fps), flush=True)
                        first = False
                    if now-report >= 5:
                        print('WIDE {:.2f} FPS | frames={} | {}x{}'.format(
                            fps, sequence, frame.shape[1], frame.shape[0]), flush=True)
                        report = now
            except Exception as exc:
                self.invalidate(str(exc))
                print('WIDE ERROR: {}；2秒后重连'.format(exc), flush=True)
            finally:
                if cap is not None:
                    cap.release()
            self.stop.wait(2)

    def encode(self):
        try:
            import cv2
            previous = -1
            while not self.stop.is_set():
                start = time.monotonic()
                with self.lock:
                    frame, seq, stamp = self.frame, self.seq, self.last
                if frame is None or seq == previous or start-stamp >= 2:
                    self.stop.wait(0.02)
                    continue
                ok, encoded = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if not ok:
                    raise RuntimeError('JPEG 编码失败')
                with self.lock:
                    # A disconnect may occur while JPEG encoding is in progress.
                    if not self.error and time.monotonic()-stamp < 2:
                        self.jpeg = encoded.tobytes()
                        self.jpeg_seq, self.jpeg_time = seq, stamp
                previous = seq
                self.stop.wait(max(0, 1/self.args.jpeg_fps-(time.monotonic()-start)))
        except Exception as exc:
            self.invalidate('编码线程停止：'+str(exc))
            print('ENCODER ERROR: '+str(exc), flush=True)
            self.stop.set()


def make_handler(camera):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            data, status = camera.snapshot()
            headers = {}
            if path == '/':
                body, kind, code = PAGE.encode('utf-8'), 'text/html; charset=utf-8', 200
            elif path == '/status':
                body, kind, code = json.dumps(status, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', 200
            elif path == '/frame.jpg' and data is not None:
                body, kind, code = data, 'image/jpeg', 200
                headers = {'X-Sequence': str(status['sequence']),
                           'X-Capture-FPS': str(status['capture_fps']),
                           'X-Frame-Age': str(status['frame_age_s'])}
            elif path == '/frame.jpg':
                body, kind, code = status['error'].encode('utf-8'), 'text/plain; charset=utf-8', 503
            else:
                body, kind, code = b'Not found', 'text/plain', 404
            try:
                self.connection.settimeout(3)
                self.send_response(code)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rtsp', default='rtsp://192.168.1.120:8554/test')
    parser.add_argument('--port', type=int, default=8006)
    parser.add_argument('--jpeg-fps', type=float, default=15)
    args = parser.parse_args()
    if not 0 < args.jpeg_fps <= 30:
        parser.error('jpeg-fps 必须在 (0,30] 范围内')
    camera = WideCamera(args)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(camera))
    server.daemon_threads = True
    for worker in camera.workers:
        worker.start()
    print('广角图像接口：http://127.0.0.1:{}/frame.jpg'.format(args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        camera.stop.set()
        server.server_close()
        for worker in camera.workers:
            worker.join(timeout=6)


if __name__ == '__main__':
    main()
