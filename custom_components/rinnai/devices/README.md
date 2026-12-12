# 设备配置文件说明

每个 JSON 文件对应一种设备型号，文件名为设备的 `deviceType`（即 `classID`）字段值。

## 只读型号

| 型号 | classID | 可读取的状态 |
|---|---|---|
| G68 采暖炉 | `0F060017` | 采暖设定温度、生活热水设定温度 |
| C35 采暖炉 | `0F060028` | 采暖设定温度、生活热水设定温度、燃烧状态、水流状态 |
| OT-629 控制器 | `0F090009` | 生活热水设定温度 |

这三个型号不提供控制或预约。所列温度均为设定值，不是实测出水温度。尚未完成实机验证。

## 已知设备型号映射（来源：APK 逆向 Product.kt v3.8.1）

### 采暖炉系列（productType=0）

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `0F06000C`   | G56              | RBS-**G56系列 ✅已配置 |
| `0F06001B`   | G56_ZR           | RBS-**G56-G系列（中燃联名） |
| `0F060G55`   | G55              | RBS-**G55系列      |
| `0F060B0B`   | GBoiler          | REB-A**FF-CH 系列（只读：运行模式、采暖及热水燃烧状态；实机待验证） |
| `0F060016`   | G58              | RBS_**G58系列      |
| `0F060023`   | G53              | RBS_**G53系列      |
| `0F060017`   | G68              | RBS_**G68系列      |

### 热水器系列（productType=1）

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `02720E86`   | E86              | RUS-R**E86系列     |
| `0272000E`   | E88              | RUS-UR**E88系列    |
| `02720E76`   | E76              | RUS-**E76系列      |
| `02720E66`   | E66              | RUS-R**E66系列     |
| `02720E32`   | E32              | RUS-R**E32系列     |
| `02720E73`   | E73              | RUS-M**E73 系列（只读：运行模式、热水设定温度、浴缸设定水量；实机待验证） |
| `0272000a`   | S71W             | RUS-**QS71W系列    |
| `0272000D`   | E51              | RUS-R**E51系列     |
| `02720013`   | E51_CRQ2         | RUS-R**E51G-CRQ2系列（百尊联名）|
| `02720012`   | U53              | RUS-R**U53G系列    |
| `0272001A`   | E42              | RUS-R**E42G系列    |
| `02720010`   | E65              | RUS-**E65G系列     |
| `0272001D`   | E66G             | RUS-**E66G-GZ系列  |
| `0272001C`   | E75              | RUS-**E75G-CY系列  |
| `02720024`   | GS87r            | RUS-**GS87R系列    |
| `02720025`   | GC67r            | RUS-**GC67R 系列（只读：热水设定温度、临时循环保温开关状态和设定时长；实机待验证） |
| `02720022`   | E89              | RUS-**E89G-GH系列  |
| `02720026`   | R66G             | RUS-**R66G-PB 系列（只读：热水设定温度、临时循环保温开关状态和设定时长；实机待验证） |
| `02720019`   | E16              | DSG60-E16PN系列    |
| `02720018`   | E17              | DSG60-E17P系列     |
| `02720029`   | GD77r            | RUS-**GD77R 系列（只读：热水设定温度、临时循环保温开关状态和设定时长；实机待验证） |
| `0272001E`   | E20              | DSG60-E20PN系列    |
| `0272001F`   | E23              | DSG60-E23P系列     |

### 快热系列（productType=1）

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `0F060001`   | Q85              | RBS-**Q85系列      |
| `0F060008`   | Q55              | RBS-**Q55系列      |
| `0F06000F`   | Q86              | RBS-**Q86系列      |
| `0F060002`   | C66L             | RBS-**C66系列      |
| `0F060014`   | C66L_CRL1        | RBS-**C66L(L)-CRL1系列（百尊联名）|

### 温控器/热泵系列（productType=4/12）

| classID      | 型号名               | 产品系列           |
|--------------|----------------------|--------------------|
| `0F090004`   | Thermostat           | RTC-626系列        |
| `0F090015`   | Thermostat_whrf      | RTC-626-WF-HR系列  |
| `0F090011`   | HeatPumperThermostat | 室内温控器（空气源热泵）|
| `0F090011A`  | HeatPumperHp         | 空气源热泵主机     |
| `0F090009`   | OT                   | OT-629系列         |

### 净水器系列（productType=2/11）

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `0F07RWTS`   | WRO              | RWTS-**厨下系列    |
| `0F070006`   | WSoft            | RWTS-**软水系列    |

### 其他

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `0F070005`   | WDispenser       | RWTS-**商用饮水机  |
| `0F0B0007`   | TFT              | 商用TFT屏          |
| `0F0B0003`   | TFT_SUB          | 商用热水器         |
| `0F050020`   | ZJ               | RB-2RLH1L/(B)系列  |

## 配置文件结构说明

参考 `0F06000C.json`（G56 采暖炉）了解完整结构。
新设备配置文件需包含：
- `name`: 设备名称
- `features`: 设备特性（heat_type、energy_data_keys 等）
- `processors`: 数据字段转换器
- `state_mapping`: HA 属性名 → API 字段名映射
- `entities`: 各平台实体配置（water_heater/climate/sensor/switch/select/text）
- `supported_requests`: 支持的 HTTP 请求类型
- `schedule_config`: HTTP 预约时间表字节布局；E86/E88 不使用此配置
- `schedule_channels`: 多预约设备的查询/保存类型、响应字段、状态字段和独立字节布局

## E86/E88 protocol corrections (App 3.12.0)

E88's `shadowClassId` is E86. A physical E88 may therefore report both cloud identifiers
as `02720E86`, with its display identity supplied by `userSelectedType`.
Keep the two profiles equivalent; do not force a different cloud identifier.

| State | Encoding |
|---|---|
| `hotWaterTempSetting` | 1-byte hex (`"29"` → 41°C, `"2A"` → 42°C) decoded with `hex_to_int` |
| `operationMode` | Power `80`, normal `20`, shower `10`, massage `08`, bathtub `04`, low `02`, kitchen `01`; `40` is an independent circulation flag |
| `burningState` | `0`/`00` idle; `1`/`01` burning |
| `errorCode` | Fault code; do not read the absent `faultCode` field |
| `temporaryCycleInsulationSetting` | `0`/`1`; commands are padded `00`/`01` |
| `cycleReservationSetting` | Direct reservation enable flag |
| `cycleReservationTimeSetting` | Three space-separated or compact bytes; each byte's least-significant bit starts its eight-hour group |

`state_mask` on switches/selects is a hexadecimal string. It extracts packed flags
without changing the stored raw report. Relative temperature configuration can use
`mode_mask` to ignore independent flags when choosing allowed setpoints.

The `schedule_bitmap` sensor normalizes the 3-byte `cycleReservationTimeSetting` report
before decoding hours. For example, `C0 C0 0F` means 06:00–08:00 and 14:00–20:00.
Missing or malformed data remains unknown; it must not become an invented all-off schedule.
E86/E88 reservation reads require no HTTP request. The five-preset layout belongs
to other device families and must not be reused here.

Daily/monthly/yearly `airConsumption` HTTP series already use m³; do not divide them
by 10000. The scaling of the separate raw MQTT `gasConsumption` counter is independent.

## 家用设备的 MQTT 累计计数

设置 → 设备与服务 → Rinnai → 配置 → 启用实验性传感器。此选项默认关闭，控制 HA 实体的启用状态。集成仍会接收设备推送并缓存已识别的字段。打开选项时，已有读数可直接使用。尚未上报且没有历史值的实体显示未知。

| 机型 | 实验性实体 | 依据与范围 |
|---|---|---|
| E88 | 热水点火次数、累计通电时间、热水累计燃烧时间、累计用气 | PR #26 提供两条脱敏实机报文，见下表 |
| E86 | 与 E88 相同 | App 将 E88 的设置页映射到 E86，E86 独立上报情况待实机确认 |
| G56 | 采暖和热水各自的点火次数、燃烧时间，累计通电时间、实际使用时间、累计用气 | 已有 G56 实机样例和解码测试 |
| G55、G58 | 采暖和热水各自的点火次数、燃烧时间，累计通电时间、实际使用时间、累计用气 | 已有型号字段表、单位换算与 G56 一致。仅在设备提供相应字段时更新，尚缺这两个型号的独立样例 |
| Q85 | 采暖和热水各自的点火次数、燃烧时间、累计用气 | 两项原有燃烧时长也受实验选项控制。已识别的通电和实际使用原始字段缺少独立的单位证据，暂不公开为时长实体 |
| E32 | 热水点火次数、累计用气 | 沿用现有字段映射。其他 E 系没有套用 E88 的累计字段 |

升级后，G58 和 Q85 原有的 MQTT 用气实体、Q85 原有的两项燃烧时长都跟随实验开关。使用这些实体的自动化需要打开此选项。HTTP 日、月、年用量实体独立于此选项。

### E88 实机报文回放

| MQTT 主题 | J05 的字段 | 报文原值 | 按 PR #26 的单位换算 |
|---|---|---|---|
| `inf/` | `hotWaterBurningTimes` | `00000650` | 热水点火 1616 次 |
| `inf/` | `gasConsumption` | `00000000000ACD8B` | 70.7979 m³ |
| `stg/` | `totalPowerSupplyTime` | `06F2` | 1778 小时，HA 显示约 74.08 天 |
| `stg/` | `totalHotWaterBurningTime` | `0049` | 73 小时 |

E86/E88 的童锁、水流和供热水标志是独立诊断实体。累计值直接取设备计数器，两次推送之间维持最近一次有效读数。集成不通过燃烧状态跳变推算点火次数。

### App 对照

核对版本为林内智家 Android 3.12.0（4033），APK SHA-256 为 `8345424d02d15ca503528393e998f27a2abbb78f68cb32dc9364607e5441f589`。

- `ControlRepo.getDeviceListV2` 的家用设备订阅路径包含 `sys/`、`inf/` 和 `res/`，QoS 为 1。此次查到的三个 `get/` 发送位置分别用于设备版本、热泵主机状态和浴缸提醒。未在已核对的家用原生路径找到点火、通电或燃烧累计值的主动查询。集成对 `stg/` 的处理依据设备报文。
- 家用设置页中，`CostFormNotDayActivity → CostModel.find` 读取 `GET V1/device/airConsumption`。`CostActivityV2` 读取 `POST V1/device/gasWaterConsumption`。它们提供分时段的用气或用水统计，不能据此确定某型号支持哪种 MQTT 计数器。
- `commercial.entity.HeaterDeviceData` 有热水点火、热水燃烧时长和通电时长字段。该商用数据类不足以确认家用各型号的字段支持或计量单位。

[PR #26 的 E88 脱敏实机样例](https://github.com/palafin02back/rinnai_integration/pull/26) · [引入默认关闭选项的提交](https://github.com/palafin02back/rinnai_integration/commit/586eaa3)
