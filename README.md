# 脑电科研平台

本地单用户 EEG 科研工作站，包含 WPF 桌面端和 Python/FastAPI 后端。桌面端负责设备采集、原始记录、阅图和交互。后端负责数据校验、导联投影、分析预处理及科学计算。支持 EDF/BDF、受支持的 MAT 文件和已完成的 WPF 采集记录。

**[系统架构图与代码导航](docs/architecture/system-overview.md)** 涵盖采集、导入、存储、读取、时间协调、预处理、计算、结果与故障追溯。

当前后端注册 13 个内置算法 ID。静态、全段动态和按需分析共享运行契约，公式与质量规则由各算法维护。实时入口、专项科研服务和桌面面板单独登记，具体覆盖范围见[接入检查](backend/tests/test_algorithm_admission.py)和[验收记录](openspec/changes/govern-platform-architecture-traceability/verification.md)。

## 启动

在 Windows 双击 `backend\start_backend.bat` 启动源码后端。它只运行后端，不构建或启动 WPF。

后端启动后，可通过 IDE 或在仓库根目录运行以下命令单独启动桌面端；需要 .NET 10 SDK：

```powershell
dotnet run --project desktop-client\BrainPlatform.Desktop\BrainPlatform.Desktop.csproj
```

API 文档：<http://127.0.0.1:8000/docs>。

## 阅读入口

- [文档导航](docs/README.md)：当前说明和验证证据入口。
- [交接说明](HANDOFE.md)：当前基线、边界和排查顺序。
- [工程开发契约](docs/工程开发契约.md)：修改和审查要求。
- [算法接入指南](docs/algorithms/official-algorithm-development.md)：新增算法流程。
- [采集与阅图架构](docs/architecture/desktop-acquisition-review.md)：设备、存储、滤波和播放边界。

原始记录只读；导联和分析处理产生派生输入。官方算法仅维护当前科学版本及结果格式。工程验证不等同于临床验证。构建产物、运行缓存、数据库和真实 EEG 不纳入 Git。
