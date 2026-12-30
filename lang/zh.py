# -*- coding: utf-8 -*-
"""中文 (Chinese, Simplified) catalog. Keys are the English source strings."""

NAME = "中文"

STRINGS = {
    # --- chrome / tabs ---
    "Controls": "控制",
    "Profiles": "配置文件",
    "Settings": "设置",
    "System": "系统",
    "Language": "语言",
    "Logs": "日志",
    "Quit": "退出",
    "connected": "已连接",
    "waiting": "等待中",
    "active": "当前",
    "(none)": "（无）",
    "Backend failed: {error}": "后端启动失败：{error}",
    "Profile: {name}": "配置文件：{name}",
    "Active: {name}": "当前：{name}",

    # --- controls tab (per-trigger effect switches) ---
    "ABS rumble": "ABS 震动",
    "Static brake wall": "刹车静态防护墙",
    "Redline buzz": "红线震动",
    "Grip limit warning": "抓地力极限警告",
    "Wheelspin buzz": "车轮打滑震动",

    # --- settings tab sections ---
    "Packet format": "数据包格式",
    "Pedal dead zones": "踏板死区",
    "Left trigger - Static wall (optional)": "左扳机 - 静态防护墙（可选）",
    "ABS (anti-lock brake) rumble": "ABS（防抱死刹车）震动",
    "Redline (rev limiter) buzz": "红线（转速限制器）震动",
    "Grip limit warning": "抓地力极限警告",
    "Wheelspin buzz": "车轮打滑震动",

    # --- settings tab fields ---
    "Data Out format (sled/dash)": "数据输出格式 (sled/dash)",
    "Throttle trigger dead zone": "油门扳机死区",
    "Brake trigger dead zone": "刹车扳机死区",
    "Wall position on the trigger": "扳机上的防护墙位置",
    "Wall hardness": "防护墙硬度",
    "Only when braking harder than": "仅在刹车力大于以下时",
    "Only when faster than (km/h)": "仅在车速大于以下时 (km/h)",
    "Wheel slip sensitivity": "车轮打滑灵敏度",
    "Tire grip sensitivity": "轮胎抓地灵敏度",
    "Rumble speed (Hz)": "震动速度 (Hz)",
    "Rumble strength": "震动强度",
    "Fire near redline at": "接近红线时触发",
    "Buzz speed (Hz)": "震动速度 (Hz)",
    "Buzz strength": "震动强度",
    "Buzz hold time (ms)": "震动保持时间 (ms)",
    "Grip limit (combined slip)": "抓地力极限（综合滑移率）",
    "Warning vibration speed (Hz)": "警告震动速度 (Hz)",
    "Warning vibration strength": "警告震动强度",

    # --- settings tab buttons / hints ---
    "Reset to defaults": "恢复默认",
    "Click again to confirm reset": "再次点击以确认重置",
    "Must match Forza Data Out Packet Format setting.":
        "必须与 Forza 数据输出格式设置匹配。",
    "In Forza Motorsport: SETTINGS > GAMEPLAY & HUD > UDP RACE TELEMETRY.":
        "在 Forza Motorsport 中: 设置 > 游戏玩法与 HUD > UDP 比赛遥测。",
    "UDP port {port} is in use. Close the other listener or change the port in the System tab.":
        "UDP 端口 {port} 已被占用。请关闭其他监听程序，或在系统选项卡中更改端口。",

    # --- system tab sections / fields ---
    "Telemetry (applies on next launch)": "遥测（下次启动生效）",
    "Startup pulse": "启动震动",
    "Reconnect": "重新连接",
    "Game detection": "游戏检测",
    "UDP port": "UDP 端口",
    "Startup buzz strength": "启动震动强度",
    "Auto-reconnect when controller drops": "手柄断开时自动重连",
    "Reconnect check interval (s)": "重连检查间隔 (秒)",
    "Auto-exit when the game closes": "游戏关闭时自动退出",
    "Game-watch check interval (s)": "游戏监视间隔 (秒)",

    # --- system tab controller block ---
    "Controller": "手柄",
    "Lock to controller": "锁定到手柄",
    "Rescan": "重新扫描",
    "Auto (first found)": "自动（首个发现）",
    "attached now": "当前已连接",
    "(no serial - not selectable)": "（无序列号 - 无法选择）",

    # --- system tab updates block ---
    "Updates": "更新",
    "Check for updates at launch": "启动时检查更新",
    "When off, ZUV will not prompt for updates on startup. Toggle on and restart the app to check for a new release.":
        "关闭时，ZUV 不会在启动时提示更新。开启并重启应用以检查新版本。",
    "ZUV not found: this build is not running inside a ZUV bundle (ZUV_CACHE_ROOT env var is missing), so the update toggle has nothing to control. Run the bundled .zuv.py to manage updates.":
        "未找到 ZUV：此版本未在 ZUV 包内运行（缺少 ZUV_CACHE_ROOT 环境变量），因此更新开关无可控制对象。请运行打包的 .zuv.py 来管理更新。",

    # --- profiles tab ---
    "Load": "加载",
    "Rename": "重命名",
    "Delete": "删除",
    "Save": "保存",
    "New profile name": "新配置文件名",
    "File: {path}": "文件：{path}",
    "Note: the [b]Default[/] profile is reset to built-in values every time the app launches so new features and tuning come through. System settings (System tab) are preserved. To keep your own tuning across launches, save it as a named profile here.":
        "注意：[b]Default[/] 配置文件会在每次启动时重置为内置值，以便引入新功能和调校。系统设置（系统选项卡）会被保留。要在多次启动间保留您自己的调校，请在此另存为命名配置文件。",

    # --- logs tab ---
    "level": "级别",
    "pause": "暂停",
    "resume": "继续",
    "clear": "清除",

    # --- language tab ---
    "Pick a language, then restart the app to apply it.":
        "选择一种语言，然后重启应用以应用更改。",
    "Restart the app to apply the new language.":
        "重启应用以应用新语言。",
}
