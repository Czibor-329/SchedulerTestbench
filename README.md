# 测试工作台

本仓库不实现、训练或发布调度算法。

## 快速开始

```powershell
python -m app.backend.main --open
```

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
