# 弯管轨迹与管路网络规划工作台

本仓库从 BendingDemo 3.24.1 工作区独立导出，保留 Python 后端、浏览器工作台、C++ 原生求解器与碰撞库源码、模型资源、依赖锁定文件和回归测试。支持气口与已装接头点云输入、单管及多管规划、接头布局、几何复核、候选比较和 YBC 导出。

**测试范围为离线几何规划。** 结果中的 `machine_ready=false` 表示仍需根据实际弯管机验证夹持、送料、回弹和装配条件。

## Windows x64 快速开始

使用 CPython 3.12 x64、Git、CMake 和 Visual Studio 2022 C++ Build Tools（含 MSVC 和 Windows SDK）。建议在路径较短、空间充足的本地目录中构建。首次安装需要联网获取锁定的 Python 包和原生依赖源码。

在仓库根目录打开 PowerShell，依次运行以下命令。

```powershell
$python = py -3.12 -c "import sys; print(sys.executable)"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\bending_demo\setup_algorithms.ps1 -PythonPath $python
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\BUILD_NATIVE.ps1
.\START_DEMO.cmd
```

未安装 Python 启动器时，直接将 `$python` 设为本机 Python 3.12 的绝对路径。工作台默认使用 [本地 8775 端口](http://127.0.0.1:8775/)。停止服务可运行 `STOP_DEMO.cmd`。同一台计算机已有工作台时，可使用下列命令在另一端口启动和停止本副本。

```powershell
.\START_DEMO.cmd -Port 8875
.\STOP_DEMO.cmd -Port 8875
```

### 原生依赖

`BUILD_NATIVE.ps1` 调用仓库中的原生构建工具，校验下载的源码包和补丁，编译 OMPL、FCL、libccd 等依赖。默认使用用户本地应用数据目录及项目下的 `.build` 作为构建缓存，输出在 `bending_demo/native/bin/`。以下文件均为本机生成，未提交到仓库。

| 文件 | 用途 |
| --- | --- |
| `planner_worker.exe` | 空间路径搜索 |
| `solid_collision.dll` | 实体、点云占用与距离计算 |
| `graph_collision.dll` | 图搜索中的碰撞加速 |

已有同版本、经过验证的 Windows x64 三个原生文件时，也可将它们放入上述目录，跳过编译步骤。重新编译产生的二进制哈希可能变化，请以当前进程的构建标识为准。可选的 STEP 重新网格化与装配导出脚本另需提供 OCP。已打包的工作台模型无需重新网格化。

## 使用与目录

- `bending_demo/server.py` 提供本机 HTTP 服务。前端源文件和本地 Three.js 资源位于 `bending_demo/web/`。
- `network_planner.py` 编排管路网络，`planner.py` 执行共用的弯曲、几何与制造参数复核。
- `point_cloud.py` 与 `point_cloud_contact.py` 负责点云、气口和接头接触区。已装接头以识别中心为端点，沿局部 +Z 出管。
- `endpoint_geometry.py` 与 `installed_routes.py` 根据接头方向和点云尝试构造自动连接。已装接头的受限出口候选适用于空间自动或 EIT* 模式，且全局及两端最小净直段均设为 0 的任务。
- `assets/` 包含运行所需的执行机构和接头模型。材料来源、版本及第三方许可见各资源目录、`sources.lock.json` 和 `third_party/`。
- `experiment_fixtures/`、`test_fixtures/` 与根目录 `benchmark/` 保存工作台预设和必要的内置测试样例。

本仓库不含现场采集点云、历史任务、人工编辑档案、评测报告、论文、虚拟环境、编译产物或原仓库历史。启动后可先加载内置示例。现场任务需另行导入相应点云和气口。历史报告入口已从导出副本的导航中移除，历史批量研究脚本仍需由使用者提供对应输入。

## 测试

完成依赖准备后，在仓库根目录运行 Python 回归测试。

```powershell
.\bending_demo\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s .\bending_demo -v
```

若已安装 Node.js，可单独运行前端测试。三维视图测试需要启用 VM 模块。

```powershell
node --experimental-vm-modules .\bending_demo\test_scene_view_controls.mjs
node .\bending_demo\test_workbench_state.mjs
node .\bending_demo\test_point_cloud_groups.mjs
node .\bending_demo\test_point_cloud_restore.mjs
node .\bending_demo\test_scene_view_frame.mjs
node .\bending_demo\test_fitting_snap.mjs
```

`test_job_flow.mjs` 是独立浏览器集成测试。它在本机 8791 端口提供模拟任务，要求本机 9222 端口有专门用于测试的 Chromium 实例，使用临时用户目录并只监听本机。运行 `node .\bending_demo\test_job_flow.mjs` 时不要使用个人浏览器会话。
