> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 标准砝码询单词典

计量站库管处理计量站标准砝码询单，服务给出经量值与等级核验的可替换砝码清单。适用记录、词典及运营事件存放在本地 SQLite 文件中。查询响应包含对象修订号与处置原因。

## 运行与核对

```bash
PYTHONPATH=src python3 -m massmatch demo
python3 -m unittest
```

`demo` 使用临时台账，输出 `normal`、`degraded`、`updated` 与 `restored` 四个阶段。`initial_import.quarantine` 给出异常行号。`versions` 对应本次使用的词典、索引和业务裁决版号。`business_result` 是计量站库管需要读取的结果。

## 常用命令

```bash
PYTHONPATH=src python3 -m massmatch bootstrap
PYTHONPATH=src python3 -m massmatch status
```

`bootstrap` 把随附数据写入空台账。`match-weights --input 文件` 读取一条 JSON 查询，`import`、`publish`、`rollback`、`signal` 接受同样的输入方式。`--input -` 从标准输入读取。请求结构见 [接口与数据说明](docs/SPEC.md)。

## 批量配码推荐

`POST /api/match-weights/batch` 在原检索与业务裁决之上做配码：每单从合规候选（证书有效、合成误差不超该单容限）中签发一枚首选砝码。查询可带布尔字段 `rush`，加急单优先、候选稀缺单其次、批次位置兜底；同一砝码一批内只签发给一单，落败订单回退后排合规候选。候选召回不受 `limit` 截断，后排合规件也参与配码。响应的 `allocation` 与各回执 `allocation` 字段、以及 `status` 的 `traffic.allocation` 都按实际配成结果记账，未配成订单显式给出 `NO_COMPLIANT_WEIGHT_AVAILABLE`。规则与边界情形见 [DEPTH](docs/DEPTH.md) 的 M8、TRAP-55 至 TRAP-57。

## 启动服务

```bash
docker compose up -d --build
docker compose exec -T app python3 -m massmatch bootstrap
curl -fsS http://127.0.0.1:18200/healthz
curl -fsS http://127.0.0.1:18200/routes
```

本机可执行 `PYTHONPATH=src python3 -m massmatch serve`。HTTP 维护端点使用环境变量 `SERVICE_OPERATOR_TOKEN`，其他已配置身份使用各自的令牌。示例查询存于 `sample_data/certificate-feed.json` 的 `normal` 字段。测试可用 Python 3.11 自带的 `unittest`，已有 pytest 的环境也可直接执行 `pytest -q`。
