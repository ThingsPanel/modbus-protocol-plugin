# Victron GX 电池与 DC 光伏数据模板（复用 Modbus TCP，免费）

无需新建独立驱动。来源：[厂家 GX Modbus-TCP Manual](https://www.victronenergy.com/live/ccgx%3Amodbustcp_faq) 和 [3.50 寄存器表](https://www.victronenergy.com/upload/documents/CCGX-Modbus-TCP-register-list-3.50.xlsx) Field list `com.victronenergy.system`。以官网实际 Community Modbus 1.0.2 Direct Device 只读 FC03 模式接入，Unit ID 100，port 502，零基地址、BIG，各点单独读取。电池充电正/放电负。

`register-profile.json` 是已知现有 Modbus `CommandRaw` 字段的数据点清单与合成 fixture，不是平台直接导入包。创建 Direct Device → Modbus TCP 模板，按 command 对应功能码、起始地址、数量、类型、标识符、公式与小数位填写，配置采集间隔30秒；新增设备指定获准 GX 私网 IPv4:502 和 Unit ID 100。管理员按现有文档设置 `TP_MODBUS_DIRECT_ALLOWED_TENANTS`、`TP_MODBUS_DIRECT_ALLOWED_TARGETS`、`MODBUS_DIRECT_ALLOWED_TARGETS`，不得公网开放，使用与现场隔离的网络出口。

|点位|地址|类型|倍率|单位|
|---|---:|---|---:|---|
|battery_voltage_v|840|uint16|0.1|V|
|battery_current_a|841|int16|0.1|A|
|battery_power_w|842|int16|1|W|
|battery_soc_pct|843|uint16|1|%|
|pv_dc_power_w|850|uint16|1|W|
|pv_dc_current_a|851|int16|0.1|A|

只选现场存在的组件；不接入 AC-PV、逆变器写控制或充电调度。需要保留原始异常语义，若设备返回特殊无效值或缺数据、SOC 超出 0–100 等，禁止当作正常数据。现有通用 Modbus 模板未证明能过滤厂家所有特殊值，生产前必须用设备实测核查有效性和单位；不能用模板完成声称真机兼容。配置接入后核对 GX 本机读数、时间及断网恢复。该模板不改变平台或设备配置。

拟免费模板，规模化站点集成、项目验收与运维收费。暂无实机验收及平台安装证据。
