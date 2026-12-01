# 设备配置文件说明

每个 JSON 文件对应一种设备型号，文件名为设备的 `deviceType`（即 `classID`）字段值。

## 已知设备型号映射（来源：APK 逆向 Product.kt v3.8.1）

### 采暖炉系列（productType=0）

| classID      | 型号名           | 产品系列           |
|--------------|------------------|--------------------|
| `0F06000C`   | G56              | RBS-**G56系列 ✅已配置 |
| `0F06001B`   | G56_ZR           | RBS-**G56-G系列（中燃联名） |
| `0F060G55`   | G55              | RBS-**G55系列      |
| `0F060B0B`   | GBoiler          | REB-A**FF-CH系列   |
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
| `02720E73`   | E73              | RUS-M**E73系列     |
| `0272000a`   | S71W             | RUS-**QS71W系列    |
| `0272000D`   | E51              | RUS-R**E51系列     |
| `02720013`   | E51_CRQ2         | RUS-R**E51G-CRQ2系列（百尊联名）|
| `02720012`   | U53              | RUS-R**U53G系列    |
| `0272001A`   | E42              | RUS-R**E42G系列    |
| `02720010`   | E65              | RUS-**E65G系列     |
| `0272001D`   | E66G             | RUS-**E66G-GZ系列  |
| `0272001C`   | E75              | RUS-**E75G-CY系列  |
| `02720024`   | GS87r            | RUS-**GS87R系列    |
| `02720022`   | E89              | RUS-**E89G-GH系列  |
| `02720019`   | E16              | DSG60-E16PN系列    |
| `02720018`   | E17              | DSG60-E17P系列     |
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

## E86/E88 energy frames and diagnostics

E86/E88 push `ptn=J05` (`egy`) energy frames on both `inf/` and `stg/`:

| Topic | Field | Encoding |
|---|---|---|
| `inf/` | `hotWaterBurningTimes` | 4-byte hex counter, cumulative ignition times |
| `inf/` | `gasConsumption` | 8-byte hex counter; divide by 10000 for m³ |
| `stg/` | `totalPowerSupplyTime` | 2-byte hex counter in hours; displayed in days (÷24) |
| `stg/` | `totalHotWaterBurningTime` | 2-byte hex counter; displayed in hours |

The client now accepts these frames on both topics. Previously only `stg/` was handled,
so the E86/E88 counters pushed on `inf/` never updated. Boilers keep using `stg/`.

`childLock`, `faucetNotCloseSign`, and `hotWaterUseableSign` are exposed as diagnostic
entities. `totalPowerSupplyTime` is displayed in days (÷24), while
`totalHotWaterBurningTime` stays in hours. These energy/cumulative sensors are
experimental and only appear when the `experimental_sensors` option is enabled.

