#!/usr/bin/env python3
"""GPU geometric obstacle clustering for Jetson Xavier NX / CUDA 11.4.
Run --benchmark before live use. No neural object classification is performed.
"""
import ctypes
from collections import deque
from pathlib import Path
import sys
import time
import numpy as np
import obstacle_backend_step1 as backend


class CudaClusters:
    def __init__(self):
        self.lib = ctypes.CDLL(str(Path(__file__).resolve().with_name('libobstacle_clusters.so')))
        fp = np.ctypeslib.ndpointer(dtype=np.float32, ndim=2, flags='C_CONTIGUOUS')
        ip = np.ctypeslib.ndpointer(dtype=np.int32, ndim=1, flags='C_CONTIGUOUS')
        self.lib.cluster_labels.argtypes = [fp, ctypes.c_int, ctypes.c_float, ip]
        self.lib.cluster_labels.restype = ctypes.c_int
        self.lib.cluster_error.restype = ctypes.c_char_p
        self.times = deque(maxlen=50)
        self.last_log = 0.
        self.labels(np.zeros((1,3),dtype=np.float32), .4)

    def labels(self, points, radius):
        points = np.ascontiguousarray(points, dtype=np.float32).reshape(-1,3)
        if not np.isfinite(points).all():
            raise RuntimeError('Non-finite input')
        labels = np.empty(len(points), dtype=np.int32)
        if self.lib.cluster_labels(points,len(points),radius,labels):
            raise RuntimeError('CUDA: '+self.lib.cluster_error().decode())
        return labels

    def boxes(self, points, radius=.4, minimum=5):
        start = time.perf_counter()
        points = np.asarray(points).reshape(-1,3)
        labels = self.labels(points, radius)
        result = []
        # Group by label once, avoiding a complete scan per component.
        if len(labels):
            order = np.argsort(labels)
            boundaries = np.flatnonzero(np.diff(labels[order]))+1
            for indices in np.split(order,boundaries):
                if len(indices) < minimum:
                    continue
                group = points[indices]
                lo,hi = group.min(axis=0),group.max(axis=0)
                result.append(dict(min=lo.tolist(),max=hi.tolist(),
                                   center=((lo+hi)/2).tolist(),point_count=len(group)))
        self.times.append((time.perf_counter()-start)*1000)
        if time.monotonic()-self.last_log >= 5:
            print('CUDA ACTIVE | points=%d | boxes=%d | clustering mean=%.2f ms (includes transfers and CPU boxes)' %
                  (len(points),len(result),np.mean(self.times)),flush=True)
            self.last_log=time.monotonic()
        return result


def benchmark(gpu):
    rng=np.random.default_rng(42)
    samples=[np.empty((0,3)), np.zeros((8,3)),
             np.column_stack((np.arange(20)*.3,np.zeros(20),np.zeros(20))),
             np.vstack([rng.normal(0,.03,(20,3)),rng.normal(0,.03,(20,3))+[2,0,0],[[9,9,9]]]),
             rng.uniform(-3,3,(1200,3))]
    def normalized(boxes):
        return sorted(tuple(np.round(b['min']+b['max'],4))+(b['point_count'],) for b in boxes)
    for p in samples:
        a=backend.cluster_boxes(p)
        for _ in range(3):
            b=gpu.boxes(p)
            if normalized(a)!=normalized(b):
                raise RuntimeError('GPU/CPU component mismatch')
    p=rng.uniform(-3,3,(1200,3))
    gpu.boxes(p)
    values={}
    for label,fn in [('CPU',backend.cluster_boxes),('CUDA',gpu.boxes)]:
        timings=[]
        for _ in range(8):
            t=time.perf_counter();fn(p);timings.append((time.perf_counter()-t)*1000)
        values[label]=float(np.median(timings))
    print('PASS GPU/CPU components: empty, duplicates, chain, separated groups and random cloud')
    print('1200-point synthetic median milliseconds:',values)
    print('Synthetic performance is not live mapping latency. Check CUDA ACTIVE during real box detection.')


if __name__=='__main__':
    gpu=CudaClusters()
    if '--benchmark' in sys.argv:
        benchmark(gpu)
    else:
        backend.cluster_boxes=gpu.boxes
        backend.PAGE=backend.PAGE.replace('仅感知验证','CUDA障碍分组 · 仅感知验证')
        print('CUDA initialized. Clustering runs on GPU; ROS, ground split, boxes and IDs use CPU.',flush=True)
        backend.main()
