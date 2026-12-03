#include <cuda_runtime.h>
#include <cmath>
#include <cstdio>

static float *device_points = nullptr;
static int *parents = nullptr, *device_labels = nullptr;
static int capacity = 0;
static char last_error[512] = "";

extern "C" const char* cluster_error() { return last_error; }
static int fail(cudaError_t error, const char* where) {
    if (error == cudaSuccess) return 0;
    snprintf(last_error, sizeof(last_error), "%s: %s", where, cudaGetErrorString(error));
    return -1;
}
__global__ void initialize(int *parent, int n) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) parent[i] = i;
}
__device__ int root_atomic(int *parent, int i) {
    int next = atomicAdd(parent+i, 0);
    while (next != i) { i = next; next = atomicAdd(parent+i, 0); }
    return i;
}
__global__ void connect(const float *xyz, int *parent, int n, float radius2) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    int j = blockIdx.y * blockDim.y + threadIdx.y;
    if (i >= n || j >= n || j <= i) return;
    float x=xyz[3*i]-xyz[3*j], y=xyz[3*i+1]-xyz[3*j+1], z=xyz[3*i+2]-xyz[3*j+2];
    if (x*x+y*y+z*z > radius2) return;
    while (true) {
        int a=root_atomic(parent,i), b=root_atomic(parent,j);
        if (a == b) return;
        int hi = a>b ? a:b, lo = a<b ? a:b;
        // Only replace a root, always link a larger ID to a smaller one.
        // This avoids cycles even when many edges are processed concurrently.
        if (atomicCAS(parent+hi,hi,lo) == hi) return;
    }
}
__global__ void finish(const int *parent, int *labels, int n) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    int r=i;
    while (parent[r] != r) r=parent[r];
    labels[i]=r;
}
extern "C" int cluster_labels(const float *host_xyz, int n, float radius, int *host_labels) {
    last_error[0]=0;
    if (n < 0 || n > 12000 || !std::isfinite(radius) || radius <= 0) {
        snprintf(last_error,sizeof(last_error),"Expected 0..12000 points and a positive radius");
        return -1;
    }
    if (!n) return 0;
    if (fail(cudaSetDevice(0),"cudaSetDevice")) return -1;
    if (n > capacity) {
        cudaFree(device_points); cudaFree(parents); cudaFree(device_labels);
        device_points=nullptr; parents=nullptr; device_labels=nullptr; capacity=0;
        if (fail(cudaMalloc((void**)&device_points,3*n*sizeof(float)),"points allocation") ||
            fail(cudaMalloc((void**)&parents,n*sizeof(int)),"parents allocation") ||
            fail(cudaMalloc((void**)&device_labels,n*sizeof(int)),"labels allocation")) return -1;
        capacity=n;
    }
    if (fail(cudaMemcpy(device_points,host_xyz,3*n*sizeof(float),cudaMemcpyHostToDevice),"upload")) return -1;
    initialize<<<(n+255)/256,256>>>(parents,n);
    if (fail(cudaGetLastError(),"initialize launch")) return -1;
    dim3 block(16,16), grid((n+15)/16,(n+15)/16);
    connect<<<grid,block>>>(device_points,parents,n,radius*radius);
    if (fail(cudaGetLastError(),"connect launch")) return -1;
    finish<<<(n+255)/256,256>>>(parents,device_labels,n);
    if (fail(cudaGetLastError(),"finish launch")) return -1;
    // Synchronous copy also checks completion of all preceding kernels.
    return fail(cudaMemcpy(host_labels,device_labels,n*sizeof(int),cudaMemcpyDeviceToHost),"download/kernel completion");
}
