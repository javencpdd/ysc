#!/usr/bin/env python3
"""Read the existing RGB HTTP service; serve matched YOLO images on localhost.
Python 3.8+. No ROS imports, robot control, camera access, or recording.
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PAGE = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lite3 实时检测</title><style>
body{background:#101820;color:#edf3f8;font:17px system-ui;max-width:960px;margin:24px auto;padding:0 16px}
.card{background:#1c2935;border-radius:14px;padding:18px}canvas{width:100%;height:auto;background:#000}
p{color:#b9c9d7;line-height:1.7}#state{padding:12px 0;color:#ffd37c}
</style><h1>Lite3 · 实时物体检测</h1>
<p>二维检测 · 框与图像来自同一帧；尚未接入三维定位。</p>
<div class="card"><div id="state">模型启动中，请稍候…</div>
<canvas id="view" width="640" height="480"></canvas><p id="objects"></p></div>
<p>分数是模型置信分数，不代表分类一定正确。画面过期或连接中断时隐藏旧图。<br>
帧龄从相机服务读取图像后估算，不是传感器曝光到屏幕的端到端延迟。</p>
<script>
const c=document.getElementById('view'),ctx=c.getContext('2d'),s=document.getElementById('state'),o=document.getElementById('objects');
let last=-1,good=performance.now();
function blank(msg){ctx.clearRect(0,0,c.width,c.height);s.textContent=msg;s.style.color='#ffd37c';o.textContent='';}
setInterval(()=>{if(performance.now()-good>2500)blank('等待新结果 / 检测或连接已中断');},250);
async function update(){
 const ac=new AbortController(),timer=setTimeout(()=>ac.abort(),2000),started=performance.now();
 try{
  const r=await fetch('/frame.jpg?t='+Date.now(),{cache:'no-store',signal:ac.signal});
  if(!r.ok)throw Error(await r.text());
  const seq=r.headers.get('X-Sequence'),age=Number(r.headers.get('X-Frame-Age'));
  const blob=await r.blob();
  if(seq!==last){
   const im=await createImageBitmap(blob);
   try{
    if(age+(performance.now()-started)/1000>=2)throw Error('传输中的画面已过期');
    c.width=im.width;c.height=im.height;ctx.drawImage(im,0,0);
    last=seq;good=performance.now();s.style.color='#8ce1b1';
    s.textContent='检测 '+r.headers.get('X-Detect-FPS')+' FPS | 推理 '+r.headers.get('X-Infer-MS')+' ms | 帧龄 '+age.toFixed(3)+' 秒 | 帧号 '+seq;
    o.textContent='目标数 '+r.headers.get('X-Count')+' | 阈值 '+r.headers.get('X-Confidence');
   }finally{im.close();}
  }
 }catch(e){blank('等待新结果：'+e.message);}
 finally{clearTimeout(timer);setTimeout(update,100);}
}update();
</script></html>'''


class Detector:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.jpeg = None
        self.origin = 0.0
        self.meta = {}
        self.error = '正在加载模型并预热，首次启动需要一些时间'
        self.worker = threading.Thread(target=self.run, daemon=True)

    def snapshot(self):
        with self.lock:
            age = time.monotonic() - self.origin if self.origin else None
            valid = bool(self.jpeg is not None and not self.error and age is not None and age < 2)
            status = dict(self.meta)
            status.update(ok=valid, frame_age_s=round(age, 3) if age is not None else None,
                          error=self.error or ('' if valid else '检测图像已过期'))
            return self.jpeg if valid else None, status

    def fail(self, message):
        with self.lock:
            self.error = message
            self.jpeg = None

    def run(self):
        try:
            os.environ['YOLO_AUTOINSTALL'] = 'false'
            sys.path.insert(0, self.args.yolo_src)
            import cv2
            import numpy as np
            import torch
            from ultralytics import YOLO
            if not os.path.isfile(self.args.model):
                raise RuntimeError('找不到模型：' + self.args.model)
            model = YOLO(self.args.model, task='detect')

            def predict(frame):
                return model.predict(source=frame, imgsz=640, rect=False, device=0,
                                     conf=self.args.conf, iou=0.45, max_det=100,
                                     save=False, show=False, verbose=False)[0]

            # Warm up before fetching a real frame, avoiding an old startup image.
            predict(np.zeros((480, 640, 3), dtype=np.uint8))
            torch.cuda.synchronize()
            print('模型预热完成，开始读取实时图像', flush=True)
            stamps = deque(maxlen=60)
            previous = None
            report = time.monotonic()
            while not self.stop.is_set():
                cycle = time.monotonic()
                try:
                    with urllib.request.urlopen(self.args.source, timeout=3) as response:
                        seq = int(response.headers['X-Sequence'])
                        source_age = float(response.headers['X-Frame-Age'])
                        data = response.read()
                    if seq == previous:
                        self.stop.wait(0.03)
                        continue
                    # Request start minus source age is a conservative estimate.
                    origin = cycle - source_age
                    if source_age < 0 or time.monotonic() - origin >= 2:
                        raise RuntimeError('相机图像已过期')
                    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                    if frame is None:
                        raise RuntimeError('JPEG 图像解码失败')
                except Exception as exc:
                    self.fail('取图失败：' + str(exc))
                    self.stop.wait(1)
                    continue

                torch.cuda.synchronize()
                start = time.perf_counter()
                result = predict(frame)
                torch.cuda.synchronize()
                infer_ms = (time.perf_counter() - start) * 1000
                detections = [dict(class_id=int(b.cls.item()),
                                   name=result.names[int(b.cls.item())],
                                   confidence=float(b.conf.item()),
                                   xyxy=b.xyxy[0].cpu().tolist()) for b in result.boxes]
                # Draw only on the image that produced these detections.
                ok, encoded = cv2.imencode('.jpg', result.plot(), [cv2.IMWRITE_JPEG_QUALITY, 80])
                if not ok:
                    raise RuntimeError('检测图像 JPEG 编码失败')
                now = time.monotonic()
                previous = seq
                if now - origin >= 2:
                    self.fail('推理结果已过期，等待下一帧')
                    continue
                stamps.append(now)
                fps = (len(stamps)-1)/(stamps[-1]-stamps[0]) if len(stamps)>1 else 0.0
                with self.lock:
                    self.jpeg = encoded.tobytes()
                    self.origin = origin
                    self.error = ''
                    self.meta = dict(sequence=seq, detect_fps=round(fps, 2),
                                     inference_ms=round(infer_ms, 1), confidence=self.args.conf,
                                     count=len(detections), detections=detections)
                if now - report >= 5:
                    print('YOLO {:.2f} FPS | {:.1f} ms | frame={} | {}'.format(
                        fps, infer_ms, seq, ', '.join('{} {:.2f}'.format(d['name'], d['confidence'])
                                                   for d in detections) or '无目标'), flush=True)
                    report = now
                self.stop.wait(max(0, 1/self.args.max_fps - (time.monotonic()-cycle)))
        except Exception as exc:
            self.fail('检测已停止：' + str(exc))
            import traceback
            traceback.print_exc()


def make_handler(detector):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            data, status = detector.snapshot()
            headers = {}
            if path == '/':
                body, kind, code = PAGE.encode('utf-8'), 'text/html; charset=utf-8', 200
            elif path == '/status':
                body, kind, code = json.dumps(status, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', 200
            elif path == '/frame.jpg' and data is not None:
                body, kind, code = data, 'image/jpeg', 200
                headers = dict(zip(
                    ['X-Sequence', 'X-Frame-Age', 'X-Detect-FPS', 'X-Infer-MS', 'X-Count', 'X-Confidence'],
                    [str(status[k]) for k in ['sequence', 'frame_age_s', 'detect_fps', 'inference_ms', 'count', 'confidence']]))
            elif path == '/frame.jpg':
                body, kind, code = status['error'].encode('utf-8'), 'text/plain; charset=utf-8', 503
            else:
                body, kind, code = b'Not found', 'text/plain', 404
            try:
                self.connection.settimeout(3)
                self.send_response(code)
                for key, value in dict(headers, **{'Content-Type': kind, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store'}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='http://127.0.0.1:8004/frame.jpg')
    parser.add_argument('--port', type=int, default=8005)
    parser.add_argument('--model', default='/home/test/yolo8/model/yolov8n_arm.engine')
    parser.add_argument('--yolo-src', default='/home/test/yolo8/src')
    parser.add_argument('--conf', type=float, default=0.35)
    parser.add_argument('--max-fps', type=float, default=10)
    args = parser.parse_args()
    if not 0 < args.conf <= 1 or not 0 < args.max_fps <= 30:
        parser.error('conf 必须在 (0,1]，max-fps 必须在 (0,30]')
    detector = Detector(args)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(detector))
    server.daemon_threads = True
    detector.worker.start()
    print('检测网页：http://127.0.0.1:{}；Ctrl+C 退出'.format(args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        detector.stop.set()
        server.server_close()
        detector.worker.join(timeout=4)


if __name__ == '__main__':
    main()
