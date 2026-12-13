# 测试工作台

## 快速开始

```powershell
python -m app.backend.main --open
```

## 内置算法

- [Cycle](alg/cycle/) 采用循环调度思路，构造可重复执行的单片调度周期。
- [Exact](alg/Exact/) 采用混合整数线性规划（MILP）建模，使用 Gurobi 求解排程。运行时需要安装 `gurobipy` 并具备可用的 Gurobi 许可。仓库随附 Windows 版状态图生成程序 `labels.exe` 及其 C++ 源码。

## 部署算法

在仓库根目录的 `alg/` 下，每个一级文件夹放一个算法。将算法源码、配置和模型放在同一目录中。

```
alg/<算法名>/CT/infer/scheduler.py
alg/<算法名>/src/infer/scheduler.py
alg/<算法名>/src/api.py
```

所有入口都需要提供两个函数。

- `init(topo_data: str) -> None` 接收设备信息
- `update(tool_json: str) -> str` 接收加工任务信息
