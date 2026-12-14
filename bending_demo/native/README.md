# OMPL Windows 原生求解器

`bin/planner_worker.exe` 是本机编译的 Windows x64 Release 程序。OMPL 2.0.1 提供 RRTConnect、RRTstar、InformedRRTstar、BITstar、PRMstar、LazyPRMstar，以及 v2.3 新增的 **AORRTC**。前六种算法的上游求解器源码未修改；AORRTC 的两项补丁单列如下。

Python 通过标准输入/输出 JSON 调用；每次采样尝试使用独立进程与随机种子。程序处理三维几何路径，不向机床下发动作。

v2.4 在同一入口增加 **EIT***（`eit_star`），当时复用 OMPL 2.0.1 原实现；该历史版本与固定官方压缩包逐文件核对的证据在 `benchmark_runs/reliability_20260923/eit-source-verification.json`。v3.8.0增加本地 `patches/eitstar-continuous-motion.patch`，在全分辨率边校验处调用已有连续MotionValidator，稀疏启发式检查保留。当前标识为 **OMPL 2.0.1 + continuous1**，不能再称未修改的上游EIT*。补丁前后源码摘要记录于sources.lock.json，build_worker.py会在干净压缩包上依次应用所列补丁。

EIT* 原论文发表于 2022 年；2026 年重规划论文是重新测试它的依据，不应称为 2026 年新算法。它与其他算法一样只提出几何路径，最终仍须通过本项目的圆弧化和制造检查。

## 来源与补丁

| 项目 | 固定来源与用途 |
|---|---|
| OMPL 2.0.1 | 提交 `c509861210a63ec962bbec72c52823abc16b102e`，BSD-3-Clause |
| Boost 1.85.0 | 静态 serialization / program_options，Boost Software License |
| Eigen 3.4.0 | MPL-2.0 |
| nlohmann/json 3.12.0 | MIT |
| AORRTC 上游补丁 | [PR1471](https://github.com/ompl/ompl/pull/1471)，固定 head `0a0cf8dabbaaafbba964ca0ebc34a950f81f1d7e`，接入时尚未合并 |
| AORRTC 本地边界补丁 | `patches/aorrtc-numerical-guards.patch`，修补毫米量纲下近邻查询浮点边界及空结果处理 |

AORRTC 的算法依据见 [作者论文页](https://robotic-esp.com/papers/wilson_ral25)。本项目复用了开源实现，不是从论文自行重写。实测版本标识为 **OMPL 2.0.1 + PR1471 + guards1**，不能将它标为未经修改的上游二进制。

接入验证发现两类问题，均保留回归用例：

1. 上游 PR1471 修正直接连接时的路径起点、连接扩展循环的终止和部分空指针处理。
2. Windows/MSVC 的毫米量纲用例曾在 `AOXRRTConnect::findNeighbour` 发生访问冲突。查询半径向外取浮点边界、限定候选访问范围，并处理空邻居，避免越界。修改只涉及 `AOXRRTConnect.cpp`，不改变公共碰撞和 YBC 接受标准。

补丁文件 SHA-256、应用前后目标源码哈希、原始源文件及许可证记录在 `../sources.lock.json` 和 `../third_party/`。干净压缩包重放证据在项目根目录 `benchmark_runs/layout_upgrade_20260923/source-verification.json`；故障栈在同目录 `native_crash_stack.txt`。这些验证覆盖本项目用例，不是对上游所有规划空间的证明。

## 构建

已验证工具链：Visual Studio 2022 / MSVC 14.44.35207、CMake、Git、C++17、Windows x64。安装这些工具后，在本目录执行：

```powershell
..\.venv\Scripts\python.exe build_worker.py
```

默认构建缓存位于 E 盘本项目 `.build/ompl-2.0.1/`。脚本验证固定压缩包、补丁及目标文件哈希，执行 `git apply --check` 后应用补丁，再编译。已有 Boost CMake 兼容改动继续保留：父工程提供 `Boost::serialization` 时跳过系统查找，静态编译官方 Boost 源码。

`-DBENDING_NATIVE_DIAGNOSTICS=ON` 可用于 CMake 诊断构建，生成 worker/AOXRRTConnect 调试信息。正式二进制使用 Release，诊断选项关闭。

## 协议、碰撞与计时

`worker.cpp` 为本项目适配器：三维点空间、端点锚点、膨胀 AABB 和管路胶囊体、预算、随机种子、原始路径与计数。状态和运动检查共用碰撞函数。端点轴线、固定半径、最小直段、自干涉、装配接触及 YBC 由 Python 公共校验器检查。

通常从 stdin 读取 JSON；调试也可执行 `planner_worker.exe request.json`。输入 `diagnostic: true` 时把阶段标记输出到 stderr，stdout 仍为 JSON。任务取消会终止属于该任务的子进程。

- `backend_elapsed_s`：原生请求处理时间；`search_elapsed_s`：求解时间；`collision_elapsed_s`：原生碰撞累计时间。它们存在包含关系，不能相加。
- Python 的原生进程阶段包含启动、IPC、搜索和回收；减去原生报告时长得到的是启动/传输/调度的**合计估计**，不是精确进程启动耗时。
- AORRTC 的首几何解观察值来自终止条件轮询，记录为 `termination_poll_upper_bound`。整网首解时间另以通过完整检查的时刻记录。
- AORRTC 上游未提供相同的 planner-data 顶点统计，返回的 0 不能解释为没有搜索。

原生后端优化折线路径长度；圆弧化、制造约束与网络多指标评价在公共层执行。因此结果属于“指定开源后端 + 本项目弯管适配”的成绩，不继承整网多目标全局最优保证。`machine_ready=false`。


PRM final exact-path extraction is a local patch listed in `sources.lock.json`. After the solution-checking thread joins, it checks the existing roadmap once if no exact path has been obtained. This may add a short extraction tail after the native termination condition, without adding geometry queries, vertices or edges. Native elapsed time includes this tail; the existing outer deadline and shared tube geometry validation still apply. Patch application pins Git line-ending settings per patch and verifies before/after SHA-256 independently of user Git configuration.
