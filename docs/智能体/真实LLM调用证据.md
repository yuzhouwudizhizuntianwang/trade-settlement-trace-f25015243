# 真实 LLM 调用证据（本地 Ollama）

| 项 | 内容 |
|---|---|
| 模型 | `qwen3.5:4b`（Q4_K_M，3.3 GB，本机 `ollama list` 可见） |
| 服务地址 | `http://127.0.0.1:11434`（原生 `/api/chat`） |
| 调用方式 | `think: false`，`temperature 0.2`，`num_predict 512` |
| 验证时间 | 2026-12-03 16:20（UTC+8） |
| 结论 | **真实推理可用，Agent 第 7 步由模型生成，耗时 1.6 秒** |

---

## 一、为什么要专门记录这一个坑

本机装的是 **qwen3.5**，属于"思考型"模型。第一版代码走 OpenAI 兼容端点（`/v1/chat/completions`），结果：

- `content` 永远是空字符串
- 输出全在 `reasoning` / `thinking` 字段里
- `/v1` 这个兼容层**不认 `think` 参数**，写进去也被忽略
- `max_tokens` 一旦设小，token 全被思考过程吃掉，正文一个字都没有

实测三条对照：

| 调用方式 | 结果 |
|---|---|
| `/v1/chat/completions`，`max_tokens=120` | `content` 为空，`completion_tokens=120`（全烧在思考上） |
| `/v1/chat/completions`，`max_tokens=600` | 仍为空，`reasoning` 长度为 3125 字符 |
| `/api/chat`（原生）+ `think:false` | 立即返回 `content: "收到"`，0.12 秒 |
| `/api/chat` 原生，`num_predict=800` 不关思考 | `content` 仍为空，思考 3125 字 |

**结论**：思考型模型必须走原生接口并显式关闭思考，否则前端拿到的永远是空字符串。

---

## 二、改造了什么

`app/core/llm.py` 的 `chat()` 按 provider 分派：

```
provider=rules  → 本地规则渲染（无模型）
provider=mock   → 单测哑桩
provider=ollama → 原生 /api/chat，think=false，解析 message.content
provider=vllm   → OpenAI 兼容 /chat/completions
```

关键点：

1. `_native_root()` 把 `http://127.0.0.1:11434/v1` 归一成 `http://127.0.0.1:11434`，避免写两个配置项；
2. 正文为空时**先回退到 thinking 的末段**，仍为空才抛 `LLMError`——不把空字符串当答案；
3. `/llm/ping` 改为查 `/api/tags`，**校验配置的模型是否真的装了**（未装会明确报"已安装：xxx"）；
4. 模型不可达时按 `fallback=rules` 降级，输出末尾标注"本地规则生成"，不冒充模型输出。

---

## 三、真实调用记录

### 3.1 探活

```bash
$ curl -s http://127.0.0.1:8000/llm/ping
{"ok":true,"data":{
  "provider":"ollama","model":"qwen3.5:4b","reachable":true,
  "mode":"ollama","fallback":"rules",
  "detail":"Ollama 连接正常，全部推理在本机完成"}}
```

### 3.2 单次生成（`POST /llm/demo`，耗时 4.06 s）

输入是一票差异数据（LSS 缺 1,180），模型输出（节选）：

> 根据您提供的数据，这票业务存在 **1 项应收差异**……
> **费用代码**：`LSS`；**金额**：¥1,180.00 CNY
> 该笔费用属于**缺项**……根据证据文件 **HC-FIN-2024-07 §5.2** 的规定，低硫附加费是应当收取的费用。

### 3.3 Agent 全链（`POST /api/agent/run`，总耗时 1.73 s）

```
answer_mode: llm  |  degraded: False
 1. query_shipment   ok   11ms   SO2610-0187 应收 6 行，费率卡 V4
 2. get_rate_card    ok    1ms   V4（7 个费用项）
 3. diff_charges     ok    9ms   差异 4 条，缺口 {'CNY': '2,610.00 CNY'}
 4. trace_charge     ok    7ms   LSS 断链级别 [4]
 5. search_kb        ok    1ms   3 条，来源 harness(no-endpoint)
 6. graph_why        ok    1ms   3 跳
 7. compose_answer   ok 1626ms   133 字（ollama）
```

模型生成的答复（原文）：

> 漏收因费率卡 V4 缺 LSS(1,180)、PSS(980)；实报实销缺 REB(450)；OTH(260)未匹配。
> 依据：HC-FIN-2024-07 §5.2、HC-TST-2026-001 §3.1、HC-BL-2610-0187。
> 草稿，需人工确认，系统不发送

**这段能说明三件事**：

1. 模型不是凭空生成——三个金额与工具结果完全一致；
2. 每条结论都带条款号/单据号（系统提示词强制要求）；
3. 结尾自动带上"草稿，需人工确认，系统不发送"（红线 5 的语义约束）。

---

## 四、线上实例为什么仍是降级态

公网部署在平台沙箱里，**沙箱没有 GPU、也没有装 Ollama**，所以线上的 `/llm/ping` 会如实返回：

```json
{"provider":"ollama","model":"qwen3.5:4b","reachable":false,
 "mode":"rules","detail":"Ollama 不可达：…；已按 fallback=rules 处理"}
```

这不是故障，是设计：**模型不可用时结论照样出（规则渲染），但界面必须显示"这是降级结果"**。

客户内网部署时，`start.sh` 起的服务会连本机 Ollama，`reachable` 变 true，第 7 步自动切换为模型生成——代码一行不用改，只改 `config.yaml` 的 `llm.model`。

---

## 五、复现步骤

```bash
# 1) 确认模型在
ollama list                       # 应看到 qwen3.5:4b

# 2) 起服务
cd src/copilot
cp .env.example .env && set -a && source .env && set +a
python -m uvicorn app.main:app --port 8000

# 3) 探活 + 生成
curl -s http://127.0.0.1:8000/llm/ping
curl -s -X POST http://127.0.0.1:8000/llm/demo
curl -s -X POST http://127.0.0.1:8000/api/agent/run \
  -H "X-Copilot-Token: <登录拿到的 token>" -H "Content-Type: application/json" \
  -d '{"key_value":"BK2610-0187","question":"这票为什么漏收"}'
```

若换更小的模型，改 `config.yaml`：`llm.model: "qwen3.5:1.7b"`；换 vLLM 则把 `provider` 改成 `vllm`、`base_url` 指向 vLLM 的 `/v1`——`chat()` 会自动走兼容分支。
