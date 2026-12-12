# MLLPBench 医院 HL7/MLLP 接口机母仓

**所属领域**：系统与存储 · 畸形字节流对抗编解码  
**场景**：住院系统集成 · HL7 v2 文本经 MLLP 帧界（`0x0B` … `0x1C 0x0D`）进出；消息**落地册**与**拒收廊**分轨。

与 `50-walseg`（WAL 页式段卷）、`pulsegrid` / `ribwave` / `drumcan` 线**架构正交**：本仓不使用 WAL 页或槽本，切口通过 **段型目录**（`seg_catalog/segments/<段型>/`）发现登记。

## 一键起栈

```bash
docker compose up -d --build
```

浏览器打开：`http://127.0.0.1:15437/`  
默认值班账号：`mllp01` / `mllp01`

## 本地开发（秒级 pytest）

```powershell
cd projects/51-mllpbench
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:PYTHONPATH="backend"
$env:MLLPBENCH_DB="data/mllpbench.sqlite"
$env:MLLPBENCH_FIXTURES="fixtures"
uvicorn mllpbench.app:app --host 127.0.0.1 --port 15426
```

另开终端：

```powershell
pytest -q
python scripts/count_loc.py
```

## 目录要点

| 路径 | 说明 |
| --- | --- |
| `backend/mllpbench/framing/` | MLLP 编解码与字节流扫描 |
| `backend/mllpbench/hl7/` | 段扫描、转义、校验 |
| `backend/mllpbench/router/` | 院内路由档案与环检测 |
| `backend/mllpbench/ledger/` | 落地册 / 拒收廊 / 归档读 |
| `backend/mllpbench/seg_catalog/` | **段型目录**切口登记（15 空桩） |
| `static/` | Vue3 控制台：入站大厅、落地册、拒收廊、段型目录 |
| `fixtures/` | 患者名册、归档 HL7 样本 |

## 环境变量

- `MLLPBENCH_DB`：SQLite 路径（默认 `data/mllpbench.sqlite`）
- `MLLPBENCH_FIXTURES`：种子目录（默认 `fixtures`）

## 切口空桩（段型目录）

共 15 个 slug，见 `ops/plans/50-52_系统存储_畸形字节流_三仓切口规划.md` 中 `51-mllpbench` 表；`wired()` 均为 `false`，供后续功能题埋雷。
## 切口 12 · BAT · batch_half_flush（已接线 · 甲路径回滚批）

主链路「MLLP 半截批流禁提前升落地册」，落账口径全院唯一、半途不换口：

- 同一批 MLLP 多帧封包流，只要末帧缺失结束定界 `0x1C 0x0D`（含仅有 `0x1C` 缺 `0x0D`）形成半截批流，**整批连坐作废**，正式落地册零增、绝不提前落槽。
- 半截残帧由 `framing/batch_gate.py` 判定后剥离，持久化进**拒收廊**留证，批控账本 `batch_ledger` 记红灯。
- 齐套批（定界完备且条数达申报值）才放行，逐帧正常落正式落地册，双册各自记账。
- 批聚凑齐面、落地主表、入站状态栏三处同源：`GET /api/batches` 的 `false_green` 与 `GET /api/queue/stats` 的 `batch_green` 同取批控账本，任一处假绿即失败。
- 并发两路半截批流经进程内闸门串行化，双方均零净增；连续半截批解码压测内存尖峰不越线、进程零崩溃。
- 样本：`fixtures/bytes/ml_bat_12_half.b64`（半截）、`ml_bat_12_full.b64`（齐套）；测试：`tests/test_batch_half_flush.py`。
