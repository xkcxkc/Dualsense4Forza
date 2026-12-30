# 使用说明

## 快速开始

### 1. 安装依赖

```bash
# 使用 pip
pip install hidapi psutil

# 或使用 uv（推荐）
uv sync
```

### 2. 游戏内设置

1. 启动 **Forza Motorsport (2023)**
2. 进入 **SETTINGS** > **GAMEPLAY & HUD**
3. 找到 **UDP RACE TELEMETRY** 部分
4. 配置以下设置：
   - **Data Out**: `ON`
   - **Data Out IP Address**: `127.0.0.1`
   - **Data Out IP Port**: `5300`
   - **Data Out Packet Format**: `Dash`（推荐）

### 3. 启动程序

```bash
# 方法 1: 直接运行
python main.py

# 方法 2: 使用启动脚本
start.bat

# 方法 3: 指定参数
python main.py --port 5300 --format dash --debug
```

## 命令行参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--host` | UDP 绑定地址 | `127.0.0.1` |
| `--port` | UDP 端口 | `5300` |
| `--format` | 数据包格式 (`sled` 或 `dash`) | `dash` |
| `--debug` | 启用详细日志 | 关闭 |

## 数据包格式选择

### Dash 格式（推荐）
- 包含完整的遥测数据
- 有油门/刹车输入值
- 有圈速信息
- 有轮胎温度和磨损数据
- 数据包大小：331 字节

### Sled 格式
- 基础遥测数据
- 适用于动态平台
- 数据包大小：232 字节

**重要**：程序的 `--format` 参数必须与游戏中的 Data Out Packet Format 设置一致！

## 自适应扳机效果

### 刹车 (L2)
1. **换挡震动** - 换挡时的短暂震动
2. **ABS 脉冲** - 轮胎锁死时的防抱死震动
3. **末端墙** - 接近完全踩下时的硬阻力
4. **静态刹车墙** - 可选的中间位置固定阻力
5. **刹车阻力** - 渐进式阻力曲线

### 油门 (R2)
1. **换挡震动** - 换挡时的短暂震动
2. **怠速震动** - 停车时的引擎怠速感
3. **转速限制器** - 接近红线时的震动
4. **轮胎打滑** - 轮胎失去抓地力时的震动
5. **末端墙** - 接近完全踩下时的硬阻力
6. **油门阻力** - 渐进式阻力曲线

## 配置文件

程序会在 `data/` 目录下创建 `user_preferences.json` 配置文件。

### 主要配置项

```json
{
  "globals": {
    "udp_port": 5300,
    "packet_format": "dash"
  },
  "profiles": {
    "Default": {
      "enable_abs": true,
      "enable_wheelspin_buzz": true,
      "enable_rev_limiter": true,
      "brake_max_force": 80,
      "throttle_max_force": 8
    }
  }
}
```

## 故障排除

### 问题：没有收到 UDP 数据包

1. 检查游戏中的 Data Out 是否设置为 ON
2. 确认 IP 地址为 `127.0.0.1`
3. 确认端口号与程序一致
4. 检查 Windows 防火墙是否阻止了程序

### 问题：自适应扳机没有反应

1. 确认 DualSense 控制器已通过 USB 连接
2. 检查程序是否显示 "Connected" 消息
3. 尝试使用 `--debug` 参数查看详细日志

### 问题：扳机效果不正确

1. 确认 `--format` 参数与游戏设置一致
2. 尝试切换 Dash/Sled 格式
3. 检查配置文件中的参数设置

## 与原版 Forza Horizon 版本的主要区别

| 特性 | Forza Horizon 版 | Forza Motorsport 版 |
|------|------------------|---------------------|
| 数据包大小 | 324 字节 | Sled: 232, Dash: 331 |
| 数据格式 | FH6 专用 | FM 2023 标准 |
| 进程名 | forza | forzamotorsport |
| 额外字段 | car_group, smashable | position, tire_wear, track |

## 开发说明

### 项目结构

```
forzamotorsport-dualsense/
├── main.py                 # 主程序入口
├── modules/
│   ├── __init__.py
│   ├── loop.py            # 主循环逻辑
│   ├── dualsense/         # DualSense 控制器模块
│   │   ├── main.py
│   │   ├── adaptive_trigger.py
│   │   └── _hidraw.py
│   ├── forzamotorsport/   # Forza Motorsport 遥测模块
│   │   ├── __init__.py
│   │   ├── udp_listener.py
│   │   ├── effects.py
│   │   └── process_watch.py
│   └── config/            # 配置模块
│       ├── __init__.py
│       ├── settings.py
│       ├── preferences.py
│       ├── profiles.py
│       └── paths.py
├── pyproject.toml
├── requirements.txt
├── README.md
└── USAGE.md
```

### 添加新效果

1. 在 `modules/forzamotorsport/effects.py` 中添加新的动画方法
2. 在 `TriggerAnimations` 类中实现效果逻辑
3. 在 `Controller.L2()` 或 `Controller.R2()` 方法中添加优先级判断
4. 在 `modules/config/settings.py` 中添加相关配置项
