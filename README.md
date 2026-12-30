# Forza Motorsport DualSense v2

为 **Forza Motorsport (2023)** 打造的 **立体声双频段 VCM 音频触觉 + 防反弹自适应扳机 + 全车型自动学习最佳升档 + 后台静默托管 + 遥测自动录制** 桌面伴侣（支持 `awalol/DS5Dongle` Pico 2W 与 USB 有线 DualSense）。

## 核心特性

1. **索尼原生级立体声双频段 VCM 音频触觉（48 kHz / 4 声道 WASAPI）**
   - 直接驱动 DualSense Ch3（左握把）/ Ch4（右握把）音圈马达，优先 WASAPI 独占 `int16`，忙碌时自动回退共享 `float32`，无音频设备时自动回退 HID 震动。
   - **大震层（38–82 Hz）**：左右轮独立路肩冲击、悬架压缩砸底、车身碰撞、换挡机械顿挫。
   - **小震层（135–300 Hz）**：带限颗粒路面纹理、左右前轮抱死前搓胎预警、左右后轮打滑/甩尾摩擦、克制引擎微谐波。
   - **最佳升档提示**：清脆 215 Hz 双脉冲“叮-哒”（~65 ms），与路面和路肩彻底区分。
   - 跨块连续相位 + 8 ms 淡入淡出 + `tanh` 软限幅，无爆音、无破音。

2. **面向 ABS 关 + TC 关 的防反弹自适应扳机**
   - 彻底移除反人类固定死墙与旧版 2 字节残缺 `M_VIBRATE (0x06)`，改为精确 `M_VIBRATE_ZONES (0x26)`（允许 `wall_zones=0` 均匀微震，不顶手）。
   - 三种 L2 策略：
     - **微触高频防反弹（默认）**：32–56 Hz 高频、硬上限 `<= 3/8` 振幅，指尖清晰感知抱死崖壁而不弹跳干扰刹车输入。
     - **纯握把零干预 (`Pure VCM`)**：L2 恒为 `M_OFF`，100% 通过立体声前轮搓胎 VCM 预警。
     - **传统脉冲 ABS**：适合开启 ABS 的玩家。
   - 阈值依据真实 FM8 遥测数据标定（前轮峰值制动减速度约在 `|TireSlipRatio| ∈ [0.50, 0.80]`，`[0.80, 1.10]` 为预抱死崖壁，`> 1.10` 抱死；后轮分离纵向打滑与侧向甩尾）。

3. **全车型自动学习最佳升档顾问**
   - 根据 FM8 Dash UDP 实时广播的 `Power / Torque / RPM / Speed / Gear`，自动按 `(CarOrdinal, PI)` 学习真实功率曲线 $P(\text{RPM})$、各挡落转比与真实断油转速（忽略虚高 `EngineMaxRpm`）。
   - 实时求解最佳功率交点 $P(\text{RPM}) \le P(\rho_g \cdot \text{RPM})$ 并叠加人手反应提前量（默认 `140 ms`），支持导入历史 CSV 预学习并持久化至 `data/car_dyno_cache.json`。

4. **无黑框静默后台托管 + 全局快捷键**
   - 通过 `start_silent.vbs` 无控制台窗口静默启动并最小化到系统托盘，关闭主窗口自动隐藏回托盘（隐藏后 UI 轮询降频至 `500 ms`，CPU 近乎零占用）。
   - Win32 `RegisterHotKey` 全局快捷键（默认 **`F9`**，可在界面自定义）随时一键启用 / 待机，免管理员权限、无底层键盘钩子。
   - 待机、菜单暂停或断包 > 0.5 s 自动归零扳机并静音 VCM；不会因菜单停留 60 s 自动退出。

5. **自动遥测录制 + 离线 CSV 回放试车**
   - 进入赛道（`IsRaceOn == 1`）自动开始录制，默认保存在 `data/recordings/`（可在界面自定义），输出与 `telemetry_analyzer.py` 100% 兼容的 **90 列 `utf-8-sig` CSV**（`Speed` 单位为 `m/s`）。
   - 内置 **离线 CSV 回放器**：不开游戏也能用真实遥测文件在桌面上回放试手感、调参数。
   - 内置可选 **UDP 转发器**（默认目标 `127.0.0.1:8000`），可与 `ForzaTelemetryMonitorV2` 并行共存。

## 重要提示（`awalol/DS5Dongle` + Steam Input）

- `DS5Dongle`（Pico 2W）会把无线 DualSense 在 Windows 端模拟为标准有线 USB DualSense 复合设备（含 HID `0x02` 与 4 声道 USB Audio）。
- 正版 Steam Input 无需再使用 `vgamepad` / `HidHide` 虚拟 Xbox 360 手柄。
- **为避免传统 ERM 震动与本工具的 VCM 音频触觉打架，建议在 FM8 游戏设置或 Steam Input 中关闭游戏原生震动。**

## 游戏内 UDP 设置

打开 Forza Motorsport → **设置 > 游戏玩法与 HUD > UDP 比赛遥测**：
- **Data Out**: `ON`
- **IP Address**: `127.0.0.1`
- **Port**: `5300`（与界面“UDP 监听端口”一致）
- **Packet Format**: `Dash`（331 字节，已修正 FM2023 `WheelOnRumbleStrip` 为 `float32` 解包）

## 安装与启动

```powershell
# 安装依赖（使用 uv 管理单一依赖源 pyproject.toml + uv.lock）
uv sync --extra dev
```

- **静默后台启动（推荐日常使用）**：双击 `start_silent.vbs`（无黑框，直接进系统托盘，按 `F9` 启停）。
- **正常启动 GUI**：双击 `start.bat` 或运行 `.venv\Scripts\pythonw.exe main.py`。
- **CLI / 调试 / 离线回放**：
  ```powershell
  .\.venv\Scripts\python.exe main.py --debug
  .\.venv\Scripts\python.exe main.py --no-gui --replay "D:\Downloads\Forza_Telemetry_20260530_221007.csv"
  ```

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## 目录结构

```
forzamotorsport-dualsense/
├── main.py                      # v2 入口（单实例互斥、GUI / --minimized / --no-gui / --replay）
├── start_silent.vbs             # 无黑框静默托盘启动脚本
├── start.bat                    # Windows 启动脚本
├── pyproject.toml / uv.lock     # 唯一依赖清单
├── lang/                        # 中英文语言包
├── modules/
│   ├── config/                  # Settings、预设、v1->v2 迁移持久化、路径单一源
│   ├── telemetry/               # FM8 Sled/Dash 解析、UDP 接收转发、CSV 录制与回放、进程监测
│   ├── physics/                 # 最佳升档自学习、立体声双频段触觉映射、防反弹扳机映射
│   ├── dualsense/               # 分区扳机原语、USB/BT HID 传输、4ch WASAPI VCM DSP 合成
│   ├── engine/                  # RuntimeEngine 实时编排、待机/启用状态机、快照与回放
│   └── gui/                     # PySide6 仪表盘、托盘、Win32 全局热键
└── tests/                       # 单元与端到端回归测试
```
