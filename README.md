# Forza Motorsport DualSense Adaptive Triggers

为 Forza Motorsport (2023) 设计的 PlayStation DualSense 自适应扳机控制器。

## 功能特性

- 支持 Forza Motorsport 的 Sled 和 Dash 两种数据包格式
- 自适应扳机震动效果：
  - ABS 防抱死刹车脉冲
  - 换挡震动反馈
  - 转速限制器震动
  - 轮胎打滑震动（支持不同路面类型）
  - 怠速引擎震动
  - 刹车和油门阻力模拟
- 自动重连 DualSense 控制器
- 游戏进程监视和自动退出

## 安装

1. 确保已安装 Python 3.10+
2. 安装依赖：

```bash
pip install -r requirements.txt
```

或使用 uv：

```bash
uv sync
```

## 使用方法

### 基本启动

```bash
python main.py
```

### 命令行参数

```bash
python main.py --host 127.0.0.1 --port 5300 --format dash --debug
```

- `--host`: UDP 绑定地址（默认 127.0.0.1）
- `--port`: UDP 端口（默认 5300）
- `--format`: 数据包格式，sled 或 dash（必须与游戏设置匹配）
- `--debug`: 启用详细日志

### 游戏内设置

1. 打开 Forza Motorsport
2. 进入 **SETTINGS > GAMEPLAY & HUD**
3. 找到 **UDP RACE TELEMETRY** 部分
4. 设置：
   - **Data Out**: ON
   - **Data Out IP Address**: 127.0.0.1
   - **Data Out IP Port**: 5300（与程序端口匹配）
   - **Data Out Packet Format**: Dash（推荐）或 Sled

## 数据包格式说明

### Sled 格式（232 字节）
基础遥测数据，包含车辆动态信息，适用于动态平台。

### Dash 格式（311 字节）
包含所有 Sled 数据加上额外信息：
- 位置坐标
- 速度、功率、扭矩
- 轮胎温度
- 圈速信息
- 油门/刹车输入
- 轮胎磨损

**推荐使用 Dash 格式**，因为它提供更完整的遥测数据。

## 配置

程序会自动在 `data/` 目录下创建 `user_preferences.json` 配置文件。可以修改以下设置：

- 扳机力度和曲线
- 各种震动效果的开关和参数
- 自动退出和重连设置

## 与原版 Forza Horizon 版本的区别

1. **数据包格式**：Forza Motorsport 使用与 Forza Horizon 不同的 UDP 数据包结构
2. **数据包大小**：Sled=232 字节，Dash=311 字节（FH6 为 324 字节）
3. **进程监视**：默认监视 `forzamotorsport` 进程名
4. **偏移量调整**：所有数据字段的字节偏移量已根据 Forza Motorsport 文档重新计算

## 许可证

MIT License
