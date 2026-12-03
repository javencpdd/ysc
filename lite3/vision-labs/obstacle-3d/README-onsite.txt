Lite3 GPU obstacle clustering prototype / CUDA 11.4 / Xavier NX

ROOM DISPLAY UPDATE v2:
CUDA source and ABI are unchanged: the existing libobstacle_clusters.so can be
kept when extracting this update into the same directory. Stop the old process
first, extract, restart gpu_obstacle_backend.py and reload the browser.

Object boxes now use a separate height/room ROI filter and 12-point minimum.
Default object point heights: 0.08 to 2.0 metres above the selected plane;
max XY box span: 2.5 metres. These are adjustable display/object-layer settings.
Tall furniture, small objects or sparsely observed objects may be missed.
The complete non-ground point cloud is still published for future navigation;
object display filters must never be used to certify free space.

Only targets observed on at least 3 consecutive valid processed frames are
shown; missing tracks are kept internally for association but not drawn.
ID text is off by default. Box merges/splits and ID changes remain possible.

After selecting the ground, remove the test object and click Record Background.
Keep the existing furniture and robot stationary for about 3 seconds of valid
updates. Wait for Background Recorded, then introduce the test object.
Magenta boxes denote geometric novelty against a 20cm static voxel baseline,
with a 1-voxel neighborhood allowance. Enable New Only to hide baseline objects.
This is not learned object recognition; occlusion, robot motion, map drift and
nearby objects can cause novelty errors. Re-record the background if needed.
Changing ROI or object filters clears the baseline and track confirmation.
Room bounds use fixed camera_init XY coordinates; empty fields mean unbounded.

1. Unzip into /home/ysc/lite3_gpu_obstacles and cd there.
2. Build on the robot (not on Windows):
/usr/local/cuda/bin/nvcc -O3 -std=c++14 -shared -Xcompiler -fPIC -gencode arch=compute_72,code=sm_72 obstacle_clusters.cu -o libobstacle_clusters.so
3. In the existing sourced ROS2 Foxy environment:
python3 gpu_obstacle_backend.py --benchmark
4. Stop the previous 8003 viewer, then:
python3 gpu_obstacle_backend.py
5. Keep the existing SSH 18003->8003 forward, reload the page with Ctrl+F5.
6. Confirm the ground again; place an isolated box in the stationary robot's view.
7. Look for CUDA ACTIVE logs and ID boxes. Send logs and /state JSON for validation.

Only 3D geometric clustering is moved to CUDA. This is not TensorRT object
classification and does not GPU-accelerate Faster-LIO. Labels remain unknown.
The browser still displays the current registered cloud, not a persistent fused
occupancy map. Full navigation and semantic mapping remain later integration steps.

This prototype uses pairwise GPU comparisons (quadratic work, no NxN matrix).
It is intended for current ~1200-point frames, with an explicit 12000-point cap.
Exceeding the cap or CUDA failures stops the process; there is no silent CPU
fallback or point truncation. Measure real latency before raising point density.
CPU still handles ROS, decoding, ground split, box bounds, tracking and HTTP.
Short-term geometric IDs can change on merges/splits or occlusion.
Sensor callbacks are serial and CUDA execution is synchronized for correctness.

The GPU code cannot be compiled or executed on the Windows authoring host.
The included --benchmark performs real-device CPU/GPU component comparisons,
then prints synthetic timings. A performance improvement is not guaranteed.
The actual processing rate remains capped by the included backend (~5 Hz).
No motion-control outputs. Do not interpret missing tracks as cleared free space.
