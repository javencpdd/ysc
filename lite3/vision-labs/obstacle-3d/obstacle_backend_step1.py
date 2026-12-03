#!/usr/bin/env python3
"""Lite3 step 1: manually confirmed fixed-frame plane and ROS cloud split.

Run in the robot's sourced ROS2 Foxy terminal. No motion publishers.
Requires numpy, rclpy, sensor_msgs. No external web assets.
Restart/recalibrate whenever Faster-LIO restarts or its reference frame resets.
The plane band is NOT certified free space; do not wire this stage to navigation.
"""
import argparse
import json
import math
import threading
import time
import uuid
from itertools import product
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np


def decode_xyz(msg):
    """Honor field offsets, endianness and organized-cloud row padding."""
    if not msg.width or not msg.height:
        return np.empty((0, 3), dtype=np.float64)
    cols = []
    for name in ('x', 'y', 'z'):
        f = next((f for f in msg.fields if f.name == name), None)
        if f is None or f.count != 1 or f.datatype not in (7, 8):
            raise ValueError('Unsupported XYZ fields')
        dt = np.dtype(('>' if msg.is_bigendian else '<') +
                      ('f4' if f.datatype == 7 else 'f8'))
        if f.offset < 0 or f.offset + dt.itemsize > msg.point_step:
            raise ValueError('Invalid field offset')
        if msg.row_step < msg.width * msg.point_step:
            raise ValueError('Invalid row_step')
        a = np.ndarray((msg.height, msg.width), dtype=dt, buffer=msg.data,
                       offset=f.offset, strides=(msg.row_step, msg.point_step))
        cols.append(a.reshape(-1))
    xyz = np.column_stack(cols).astype(np.float64)
    return xyz[np.isfinite(xyz).all(axis=1)]


def fit_three(points):
    p = np.asarray(points, dtype=float)
    if p.shape != (3, 3) or not np.isfinite(p).all():
        raise ValueError('Need three finite XYZ points')
    distances = [np.linalg.norm(p[i] - p[j]) for i, j in ((0,1),(0,2),(1,2))]
    if min(distances) < 0.30:
        raise ValueError('Three points must be at least 0.30 m apart')
    normal = np.cross(p[1] - p[0], p[2] - p[0])
    length = np.linalg.norm(normal)
    if length < 0.10 or length / (distances[0] * distances[1]) < 0.15:
        raise ValueError('Points too close to a straight line; choose a wider triangle')
    normal /= length
    if normal[2] < 0:
        normal = -normal
    angle = math.degrees(math.acos(float(np.clip(normal[2], -1, 1))))
    if angle > 30:
        raise ValueError('Plane tilt exceeds 30 degrees from camera_init Z; check selection/frame')
    return normal, -float(normal @ p[0]), angle


def split_mask(xyz, plane, tolerance):
    return np.abs(xyz @ plane[0] + plane[1]) <= tolerance


def timestamp_valid(age):
    return math.isfinite(age) and 0 <= age <= 1.0


def cluster_boxes(points, radius=0.4, minimum=5):
    """Connected components by 3D Euclidean distance; sparse spatial hash."""
    bins = {}
    keys = np.floor(points / radius).astype(np.int64)
    for i, key in enumerate(keys):
        bins.setdefault(tuple(key), []).append(i)
    visited = set()
    result = []
    offsets = list(product((-1, 0, 1), repeat=3))
    for start in range(len(points)):
        if start in visited:
            continue
        visited.add(start)
        queue = [start]
        members = []
        while queue:
            i = queue.pop()
            members.append(i)
            key = keys[i]
            for off in offsets:
                for j in bins.get(tuple(key + off), ()):
                    if j not in visited and float(np.sum((points[i]-points[j])**2)) <= radius**2:
                        visited.add(j)
                        queue.append(j)
        if len(members) >= minimum:
            group = points[members]
            lo, hi = group.min(axis=0), group.max(axis=0)
            result.append(dict(min=lo.tolist(), max=hi.tolist(),
                               center=((lo+hi)/2).tolist(), point_count=len(group)))
    return result


class BackgroundModel:
    """User-recorded static voxel reference; display aid, never freespace."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.started = None
        self.reference = None
        self.counts = {}
        self.frames = 0

    def start(self, now):
        self.reset()
        self.started = now

    @staticmethod
    def keys(points):
        return np.floor(np.asarray(points).reshape(-1,3)/.20).astype(np.int64)

    def update(self, points, now):
        keys = self.keys(points)
        if self.started is not None:
            self.frames += 1
            for key in set(map(tuple, keys)):
                self.counts[key] = self.counts.get(key,0)+1
            if now-self.started >= 3 and self.frames >= 5:
                seeds = [k for k,v in self.counts.items() if v >= 2]
                if seeds:
                    self.reference = {tuple(np.array(k)+off) for k in seeds
                                      for off in product((-1,0,1),repeat=3)}
                    self.started = None
                    self.counts.clear()
        if self.reference is None:
            return np.zeros(len(points),dtype=bool)
        return np.array([tuple(k) not in self.reference for k in keys],dtype=bool)

    def status(self):
        if self.started is not None:
            return '正在记录背景：请保持场景静止约3秒'
        return '背景已记录：品红框为几何新增候选' if self.reference is not None else '尚未记录背景'


def object_points(xyz, plane, settings):
    heights = xyz @ np.array(plane['n']) + plane['d']
    keep = (heights >= settings['min_height']) & (heights <= settings['max_height'])
    for j, name in enumerate(('x','y')):
        if settings[name+'_min'] is not None:
            keep &= xyz[:,j] >= settings[name+'_min']
        if settings[name+'_max'] is not None:
            keep &= xyz[:,j] <= settings[name+'_max']
    return xyz[keep]


def main_object_boxes(boxes, max_span):
    return [b for b in boxes if
            max(b['max'][0]-b['min'][0],b['max'][1]-b['min'][1]) <= max_span
            and b['max'][2]-b['min'][2] >= .12]


class ObjectTracker:
    """Short-term geometric associations only; not semantic identities."""
    def __init__(self):
        self.tracks = {}
        self.next_id = 1
        self.frame = 0

    def update(self, boxes, now):
        self.frame += 1
        self.tracks = {k:v for k,v in self.tracks.items() if now-v['seen'] <= 2.0}
        pairs = []
        for i, box in enumerate(boxes):
            for key, track in self.tracks.items():
                distance = np.linalg.norm(np.array(box['center'])-track['box']['center'])
                old_size = np.array(track['box']['max'])-track['box']['min']
                new_size = np.array(box['max'])-box['min']
                if distance <= .55 and np.max(np.abs(old_size-new_size)) <= .65:
                    pairs.append((distance, i, key))
        used_boxes, used_ids, assigned = set(), set(), {}
        for _, i, key in sorted(pairs):
            if i not in used_boxes and key not in used_ids:
                assigned[i] = key
                used_boxes.add(i)
                used_ids.add(key)
        for i, box in enumerate(boxes):
            key = assigned.get(i)
            if key is None:
                key = self.next_id
                self.next_id += 1
            previous = self.tracks.get(key)
            hits = previous['hits']+1 if previous and previous['frame']==self.frame-1 else 1
            self.tracks[key] = dict(box=box, seen=now, hits=hits, frame=self.frame)
        return [dict(v['box'], id=k, label='unknown', observed=now==v['seen'],
                     unseen_seconds=round(now-v['seen'], 2)) for k,v in self.tracks.items()
                if v['hits'] >= 3 and v['frame'] == self.frame]


PAGE = r'''<!doctype html><meta charset="utf-8">
<title>Lite3 房间物体框 · v2</title>
<style>body{margin:0;background:#111923;color:#e1eaf6;font:15px sans-serif}
header{padding:12px;line-height:1.9}button{margin:3px;padding:6px}canvas{width:100%;height:70vh;display:block;touch-action:none}
#note{color:#ffcf7d}pre{white-space:pre-wrap;margin:10px}</style>
<header>输入：/cloud_registered · 坐标：camera_init · 仅感知验证<br>
① 机器人静止，冻结点云 → ② 点击三个分散的真实地面点 → ③ 确认平面<br>
<button id="freeze">冻结选点</button><button id="clear">清除三个选点</button>
<button id="apply">确认平面并恢复实时</button><button id="live">恢复实时（取消本次选点）</button>
<button id="reset">清除后端平面</button><button id="fit">适配视图</button>
<button id="side">侧视</button><button id="top">俯视</button><br>
拖动旋转、滚轮缩放；冻结时单击选点。选点前按Z着色：低处蓝 → 青 → 黄 → 高处红；颜色不代表物体类别。确认后绿色=平面带，橙色=候选障碍。<br>
显示Z范围（米）：<input id="zmin" type="number" step="0.1" placeholder="下限" style="width:90px"> 至
<input id="zmax" type="number" step="0.1" placeholder="上限" style="width:90px">
<button id="slice">应用高度筛选</button><button id="allheight">显示全部高度</button>
<span id="legend"></span><br>
<span id="note">地面带不是已验证空闲区。重启 Faster-LIO 后必须重新启动本程序并标定。</span>
<div>物体框筛选（不改变避障点云）：距地面 <input id="obj_min" type="number" value="0.08" step="0.05" style="width:65px"> 至
<input id="obj_max" type="number" value="2" step="0.1" style="width:65px"> m；最少点数
<input id="obj_count" type="number" value="12" style="width:55px">；最大XY跨度
<input id="obj_span" type="number" value="2.5" step="0.1" style="width:65px"> m<br>
房间范围（camera_init，米；留空不限）：X <input id="room_xmin" type="number" style="width:65px"> 至 <input id="room_xmax" type="number" style="width:65px">；Y <input id="room_ymin" type="number" style="width:65px"> 至 <input id="room_ymax" type="number" style="width:65px">
<button id="settings">应用物体筛选（需重录背景）</button><br>
<button id="baseline">记录当前背景（3秒）</button><button id="clearbaseline">清除背景</button>
<label><input id="newonly" type="checkbox">仅看新增框</label>
<label><input id="showlabels" type="checkbox">显示ID文字</label>
<span id="background_status"></span></div>
<div id="status"></div><div>青框=稳定物体候选；品红框=相对已录背景的新增候选。仅显示本帧连续观测目标，不画丢失残影。几何分组仍可能合并或拆分。</div></header><canvas id="view"></canvas><pre id="selected"></pre>
<script>
const c=document.querySelector('#view'),g=c.getContext('2d'),status=document.querySelector('#status');
let data={points:[],plane:null,tolerance:.04}, frozen=null, selected=[],screen=[],yaw=.6,pitch=.6,scale=70,center=[0,0,0],drag=null;
let lowerZ=-Infinity,upperZ=Infinity,colorMin=null,colorMax=null;
function visible(p){return p[2]>=lowerZ&&p[2]<=upperZ;}
function project(p){let x=p[0]-center[0],y=p[1]-center[1],z=p[2]-center[2];
let u=Math.cos(yaw)*x-Math.sin(yaw)*y,v=Math.sin(yaw)*x+Math.cos(yaw)*y;
return [c.width/2+u*scale,c.height/2-(Math.cos(pitch)*z-Math.sin(pitch)*v)*scale,Math.cos(pitch)*v+Math.sin(pitch)*z];}
function fit(){let pts=(frozen||data).points.filter(visible);if(!pts.length)return;
center=[0,1,2].map(j=>{let a=pts.map(p=>p[j]).sort((a,b)=>a-b);return a[Math.floor(a.length/2)]});
scale=1;let a=pts.map(project),x=a.map(p=>p[0]-c.width/2).sort((a,b)=>a-b),y=a.map(p=>p[1]-c.height/2).sort((a,b)=>a-b);
let n=x.length-1,span=Math.max(Math.abs(x[Math.floor(n*.02)]),Math.abs(x[Math.floor(n*.98)]),Math.abs(y[Math.floor(n*.02)]),Math.abs(y[Math.floor(n*.98)]),1);
scale=Math.min(c.width,c.height)*.42/span;draw();}
function draw(){c.width=c.clientWidth;c.height=c.clientHeight;
g.fillStyle='#111923';g.fillRect(0,0,c.width,c.height);let d=frozen||data;
if(colorMin===null&&d.points.length){let zs=d.points.map(p=>p[2]).sort((a,b)=>a-b);colorMin=zs[Math.floor((zs.length-1)*.02)];colorMax=Math.max(colorMin+.1,zs[Math.floor((zs.length-1)*.98)]);}
screen=d.points.map((p,i)=>{let q=project(p);return {q,p,i}}).filter(s=>visible(s.p)).sort((a,b)=>a.q[2]-b.q[2]);
document.querySelector('#legend').textContent=colorMin===null?'等待点云':`色标：蓝 ${colorMin.toFixed(2)}m → 红 ${colorMax.toFixed(2)}m；显示 ${screen.length}/${d.points.length} 点（仅显示筛选）`;
for(let {q,p,i} of screen){let plane=data.plane,ground=plane&&Math.abs(p.reduce((s,v,j)=>s+v*plane.n[j],plane.d))<=data.tolerance;
let t=Math.max(0,Math.min(1,(p[2]-colorMin)/(colorMax-colorMin)));
g.fillStyle=plane?(ground?'#64d990':'#ffb86b'):`hsl(${240*(1-t)},95%,65%)`;g.fillRect(q[0]-2,q[1]-2,4,4);}
if(!frozen)for(let b of data.objects||[]){if(b.max[2]<lowerZ||b.min[2]>upperZ)continue;
if(document.querySelector('#newonly').checked&&!b.is_new)continue;
let corners=Array.from({length:8},(_,i)=>project([0,1,2].map(j=>(i&(1<<j))?b.max[j]:b.min[j])));
g.strokeStyle=b.is_new?'#ff56d9':'#67dfeb';g.fillStyle=g.strokeStyle;g.lineWidth=b.is_new?3:1.5;
for(let i=0;i<8;i++)for(let j=0;j<3;j++)if(!(i&(1<<j))){let a=corners[i],z=corners[i|(1<<j)];g.beginPath();g.moveTo(a[0],a[1]);g.lineTo(z[0],z[1]);g.stroke()}
let q=project(b.center);if(b.is_new||document.querySelector('#showlabels').checked)g.fillText(`${b.is_new?'新增 ':''}ID ${b.id}`,q[0],q[1]);}
for(let i=0;i<selected.length;i++){let q=project(d.points[selected[i]]);g.strokeStyle='#fff';g.lineWidth=2;g.beginPath();g.arc(q[0],q[1],8,0,Math.PI*2);g.stroke();g.fillStyle='#fff';g.fillText(String(i+1),q[0]+10,q[1]);}
document.querySelector('#selected').textContent=selected.map((idx,j)=>`${j+1}: XYZ = ${d.points[idx].map(v=>v.toFixed(3)).join(', ')} m`).join('\n');}
async function request(path,body){let r=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});let d=await r.json();if(!r.ok)throw Error(d.error||r.status);return d;}
function action(id,fn){document.querySelector(id).onclick=async()=>{try{await fn()}catch(e){alert(e.message)}};}
action('#baseline',()=>request('/baseline',{}));action('#clearbaseline',()=>request('/clearbaseline',{}));
document.querySelector('#newonly').onchange=draw;document.querySelector('#showlabels').onchange=draw;
action('#settings',async()=>{let v=id=>document.querySelector(id).value;
await request('/object_settings',{min_height:Number(v('#obj_min')),max_height:Number(v('#obj_max')),min_points:Number(v('#obj_count')),max_span:Number(v('#obj_span')),
x_min:v('#room_xmin')===''?null:Number(v('#room_xmin')),x_max:v('#room_xmax')===''?null:Number(v('#room_xmax')),
y_min:v('#room_ymin')===''?null:Number(v('#room_ymin')),y_max:v('#room_ymax')===''?null:Number(v('#room_ymax'))})});
action('#slice',()=>{let a=document.querySelector('#zmin').value,b=document.querySelector('#zmax').value;
let lo=a===''?-Infinity:Number(a),hi=b===''?Infinity:Number(b);if(Number.isNaN(lo)||Number.isNaN(hi)||lo>=hi)throw Error('高度下限必须小于上限');
lowerZ=lo;upperZ=hi;selected=[];fit();draw()});
action('#allheight',()=>{lowerZ=-Infinity;upperZ=Infinity;document.querySelector('#zmin').value='';document.querySelector('#zmax').value='';selected=[];fit();draw()});
action('#freeze',async()=>{frozen=await request('/freeze',{});selected=[];fit()});
action('#clear',()=>{selected=[];draw()});
action('#live',()=>{frozen=null;selected=[];draw()});
action('#apply',async()=>{if(!frozen||selected.length!==3)throw Error('请先冻结并选择三个地面点');
let result=await request('/plane',{token:frozen.token,indices:selected});data.plane=result.plane;frozen=null;selected=[];draw()});
action('#reset',async()=>{await request('/reset',{});data.plane=null;draw()});
action('#fit',fit);action('#side',()=>{pitch=0;draw()});action('#top',()=>{pitch=Math.PI/2;draw()});
c.onpointerdown=e=>{drag={x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY,moved:false};c.setPointerCapture(e.pointerId)};
c.onpointermove=e=>{if(!drag)return;if(Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)>5)drag.moved=true;
if(drag.moved){yaw+=(e.clientX-drag.x)*.008;pitch=Math.max(-1.57,Math.min(1.57,pitch+(e.clientY-drag.y)*.008));draw()}drag.x=e.clientX;drag.y=e.clientY};
c.onpointerup=e=>{if(drag&&!drag.moved&&frozen&&selected.length<3){let box=c.getBoundingClientRect(),x=e.clientX-box.left,y=e.clientY-box.top;
let best=null,dist=100;for(let s of screen){let d=(s.q[0]-x)**2+(s.q[1]-y)**2;if(d<dist){best=s.i;dist=d}}if(best!==null&&!selected.includes(best))selected.push(best);draw()}drag=null};
c.onpointercancel=()=>drag=null;c.onwheel=e=>{e.preventDefault();scale=Math.max(.2,Math.min(2000,scale*Math.exp(-e.deltaY*.001)));draw()};window.onresize=draw;
let fitted=false;async function update(){try{data=await request('/state');status.textContent=`${frozen?'冻结选点中':'实时'} | ${data.status} | 收到 ${data.received_count} 帧 | 本帧 ${data.total} 点 | 平面带 ${data.ground_count} / 候选障碍 ${data.obstacle_count} | 接收龄期 ${data.receive_age_s}s | 消息时间差 ${data.stamp_age_s}s`+(data.plane?` | n=${data.plane.n.map(x=>x.toFixed(3))}, d=${data.plane.d.toFixed(3)}`:'');
document.querySelector('#background_status').textContent=(data.background_status||'')+` | 稳定框 ${(data.objects||[]).length} / 新增 ${(data.objects||[]).filter(b=>b.is_new).length}`;
if(!fitted&&data.points.length){fit();fitted=true}draw()}catch(e){status.textContent='连接失败：'+e.message}setTimeout(update,400)}draw();update();
</script>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8003)
    parser.add_argument('--tolerance', type=float, default=0.04)
    args = parser.parse_args()
    if not 0.005 <= args.tolerance <= 0.10:
        parser.error('tolerance must be between 0.005 and 0.10 metres')

    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import PointCloud2, PointField
    from std_msgs.msg import String

    rclpy.init()
    node = Node('research_obstacle_step1')
    mutex = threading.RLock()
    state = dict(points=[], plane=None, tolerance=args.tolerance, status='等待点云',
                 total=0, ground_count=0, obstacle_count=0, received_count=0, objects=[])
    tracker = ObjectTracker()
    background = BackgroundModel()
    settings = dict(min_height=.08, max_height=2., min_points=12, max_span=2.5,
                    x_min=None,x_max=None,y_min=None,y_max=None)
    object_pub = node.create_publisher(String, '/research/objects', 5)
    private = dict(received=None, stamp=None, frozen=None, last_processed=0.)
    pubs = [node.create_publisher(PointCloud2, t, 5) for t in
            ('/research/ground_points', '/research/obstacle_points')]

    def cloud(header, xyz):
        msg = PointCloud2()
        msg.header = header
        msg.height, msg.width = 1, len(xyz)
        msg.fields = [PointField(name=n, offset=i*4, datatype=7, count=1)
                      for i, n in enumerate(('x','y','z'))]
        msg.is_bigendian, msg.is_dense = False, True
        msg.point_step, msg.row_step = 12, 12*len(xyz)
        msg.data = np.asarray(xyz, dtype='<f4').tobytes()
        return msg

    def callback(msg):
        now = time.monotonic()
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec*1e-9
        age = node.get_clock().now().nanoseconds*1e-9 - stamp
        with mutex:
            state['received_count'] += 1
            private.update(received=now, stamp=stamp)
            if msg.header.frame_id != 'camera_init':
                state.update(status='输入坐标异常：停止发布并清除参考', plane=None, points=[],
                             total=0, ground_count=0, obstacle_count=0)
                private['frozen'] = None
                state['objects'] = []
                tracker.tracks.clear()
                background.reset()
                return
            if now-private['last_processed'] < 0.19:
                return
            private['last_processed'] = now
        try:
            xyz = decode_xyz(msg)
        except (ValueError, TypeError, BufferError) as exc:
            with mutex:
                state.update(status='解析失败：'+str(exc), plane=None, points=[])
                private['frozen'] = None
            return
        with mutex:
            # Serialize classification and plane updates, so no old-plane cloud
            # can be published after a user resets the reference.
            plane = state['plane']
            if plane:
                mask = split_mask(xyz, (np.array(plane['n']), plane['d']), args.tolerance)
                state.update(ground_count=int(mask.sum()), obstacle_count=int((~mask).sum()))
                if timestamp_valid(age):
                    selected_xyz = object_points(xyz,plane,settings)
                    novelty = background.update(selected_xyz,now)
                    boxes = main_object_boxes(cluster_boxes(selected_xyz,radius=.35,
                        minimum=settings['min_points']),settings['max_span'])
                    for b in boxes:
                        inside = ((selected_xyz >= b['min']) & (selected_xyz <= b['max'])).all(axis=1)
                        count = int((novelty & inside).sum())
                        b['new_point_count'] = count
                        b['is_new'] = bool(count >= 8 and count/max(1,int(inside.sum())) >= .35)
                    state['objects'] = tracker.update(boxes, now)
                    state['object_input_count'] = len(selected_xyz)
                    pubs[0].publish(cloud(msg.header, xyz[mask]))
                    pubs[1].publish(cloud(msg.header, xyz[~mask]))
                    objects_msg = String()
                    objects_msg.data = json.dumps(dict(frame_id=msg.header.frame_id,
                        stamp_sec=stamp, objects=state['objects']), allow_nan=False)
                    object_pub.publish(objects_msg)
            else:
                state.update(ground_count=0, obstacle_count=0, objects=[])
            stride = max(1, math.ceil(len(xyz)/6000))
            state.update(points=xyz[::stride].tolist(), total=len(xyz),
                         status='平面固定；仅候选障碍验证' if plane else '待冻结并确认地面；未发布分类点云')
            if not timestamp_valid(age):
                state['status'] = '消息时间异常或延迟：保留显示与参考，本帧不发布ROS分类点云'

    def snapshot():
        age = None if private['received'] is None else time.monotonic()-private['received']
        stamp_age = None if private['stamp'] is None else node.get_clock().now().nanoseconds*1e-9-private['stamp']
        result = dict(state, receive_age_s=None if age is None else round(age,2),
                      stamp_age_s=None if stamp_age is None else round(stamp_age,2))
        result.update(background_status=background.status(),object_settings=dict(settings))
        if age is not None and age > 1.0:
            result['status'] = '数据已过期；当前没有新的有效输出'
        return result

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *unused):
            pass

        def send(self, value, code=200, html=False):
            body = value.encode('utf-8') if html else json.dumps(value, allow_nan=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if html else 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if self.path == '/':
                return self.send(PAGE, html=True)
            if self.path == '/state':
                with mutex:
                    return self.send(snapshot())
            self.send({'error':'Not found'}, 404)

        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4096:
                    raise ValueError('Invalid request size')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('Expected JSON object')
                with mutex:
                    if self.path == '/object_settings':
                        candidate = dict(settings)
                        for key in candidate:
                            val = payload.get(key,candidate[key])
                            if key in ('x_min','x_max','y_min','y_max') and val is None:
                                candidate[key] = None
                                continue
                            if isinstance(val,bool) or not isinstance(val,(int,float)) or not math.isfinite(val):
                                raise ValueError('参数必须是有限数值')
                            candidate[key] = float(val)
                        if not 0 <= candidate['min_height'] < candidate['max_height'] <= 5:
                            raise ValueError('距地面范围应在0至5米内，下限小于上限')
                        if not 3 <= candidate['min_points'] <= 500 or candidate['min_points']%1:
                            raise ValueError('最少点数应为3至500的整数')
                        candidate['min_points'] = int(candidate['min_points'])
                        if not .2 <= candidate['max_span'] <= 10:
                            raise ValueError('最大XY跨度应为0.2至10米')
                        for axis in ('x','y'):
                            lo,hi=candidate[axis+'_min'],candidate[axis+'_max']
                            if lo is not None and hi is not None and lo>=hi:
                                raise ValueError('房间范围下限必须小于上限')
                        settings.update(candidate)
                        state['objects']=[]
                        tracker.tracks.clear()
                        background.reset()
                        return self.send({'ok':True})
                    if self.path in ('/baseline','/clearbaseline'):
                        if self.path == '/baseline':
                            if not state['plane'] or private['received'] is None or time.monotonic()-private['received'] > 1:
                                raise ValueError('请先确认地面并恢复实时数据')
                            background.start(time.monotonic())
                        else:
                            background.reset()
                        return self.send({'ok':True})
                    if self.path == '/reset':
                        state.update(plane=None, ground_count=0, obstacle_count=0)
                        state['objects'] = []
                        tracker.tracks.clear()
                        background.reset()
                        private['frozen'] = None
                        return self.send({'ok': True})
                    if self.path == '/freeze':
                        if not state['points'] or time.monotonic()-private['received'] > 1:
                            raise ValueError('No fresh cloud')
                        if not timestamp_valid(node.get_clock().now().nanoseconds*1e-9-private['stamp']):
                            raise ValueError('消息延迟超过1秒或时钟异常；点云仍可查看，请待延迟恢复再冻结')
                        private['frozen'] = dict(token=uuid.uuid4().hex, points=state['points'],
                                                 created=time.monotonic())
                        return self.send(private['frozen'])
                    if self.path == '/plane':
                        frozen = private['frozen']
                        if not frozen or payload.get('token') != frozen['token']:
                            raise ValueError('Snapshot expired: freeze again')
                        if time.monotonic()-frozen['created'] > 180:
                            raise ValueError('Calibration expired after 180s: freeze again')
                        if private['received'] is None or time.monotonic()-private['received'] > 1:
                            raise ValueError('Live data is stale')
                        if not timestamp_valid(node.get_clock().now().nanoseconds*1e-9-private['stamp']):
                            raise ValueError('当前消息时间异常，请等延迟恢复后再确认')
                        indices = payload.get('indices')
                        if not isinstance(indices, list) or len(indices) != 3 or any(
                                type(i) is not int or not 0 <= i < len(frozen['points']) for i in indices):
                            raise ValueError('Need three valid point indices')
                        normal, d, angle = fit_three([frozen['points'][i] for i in indices])
                        plane = dict(n=normal.tolist(), d=d, tilt_deg=angle)
                        state['plane'] = plane
                        state['objects'] = []
                        tracker.tracks.clear()
                        background.reset()
                        private['frozen'] = None
                        node.get_logger().info('Confirmed fixed plane: '+json.dumps(plane))
                        return self.send({'plane': plane})
                    return self.send({'error': 'Not found'}, 404)
            except (ValueError, TypeError, KeyError) as exc:
                self.send({'error':str(exc)}, 400)

    sub = node.create_subscription(PointCloud2, '/cloud_registered', callback, qos_profile_sensor_data)
    server = None
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print('Open http://127.0.0.1:%d via SSH forwarding. Ctrl+C exits.' % args.port, flush=True)
        print('No motion output. Outputs start only after manual plane confirmation.', flush=True)
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
