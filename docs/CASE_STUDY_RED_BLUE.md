# 🕵️‍♂️ Agent 实战纪实："红蓝对抗" 事件复盘
> **致导师与评审专家**: 本文档提供了 SEED Agent 在 "闭环实战演练" (Closed Loop Live Demo) 中内部决策过程的取证式分析。它旨在证明 Agent 并非在机械执行脚本，而是在主动感知并操作真实的 Docker 环境。

---

## 📅 任务概览 (Mission Overview)
**目标**: 在无人工干预的情况下演示完整的 "攻击与防御" 生命周期。
**拓扑**: 两个自治系统 (AS100 vs AS200) 通过互联网交换中心 (IX10) 对等互联。
**涉及 Agent**: 
1.  **红队 Agent** (攻击方，控制 AS200)
2.  **蓝队 Agent** (防守方，控制 AS100)

---

## ⏱️ 第一阶段：架构师 (环境构建)
**时间**: T+00:00  
**指令**: *"创建 AS 100 (受害者) 和 AS 200 (攻击者)... 通过 IX 10 连接... 启动模拟。" (Create AS 100... Connect via IX 10... Start simulation.)*

### 🧠 Agent 认知 (静态规划)
Agent 分析请求，将高层意图映射为 **基础架构与设施工具 (Infrastructure Tools)**。它识别出这是一项 "构建" 任务，因此调用其 **静态工具集 (Static Toolset)**。

### 🛠️ 执行追踪 (Execution Trace)
1.  **拓扑设计**:
    *   `create_as(asn=100)`, `create_as(asn=200)`
    *   `create_router(as=100, name='r100')`
    *   `connect_to_ix(router='r100', ix='ix10')`
2.  **物理具象化**:
    *   `render_simulation()` -> *在 `/tmp/red_blue_demo` 生成 `docker-compose.yml`*
    *   `compile_simulation()` -> *构建 Docker 上下文环境*
    *   `start_simulation()` -> *调用 `docker-compose up` 启动容器集群*

### ✅ 实体产物 (Artifacts)
*   **Docker 容器**: `as100brd-r100...`, `as200brd-r200...` (真实运行的 Linux 实例)
*   **虚拟网络**: 容器间创建了真实的 veth (虚拟以太网) 对。

---

## ⏱️ 第二阶段：红队 Agent (攻击行动)
**时间**: T+00:30 (启动收敛后)  
**指令**: *"从 Router 200 向 Router 100 发起 DDoS 攻击。" (Launch a DDoS attack from Router 200 to Router 100.)*

### 🧠 Agent 认知 (动态发现)
1.  **观察 (Observation)**: Agent 使用 `client.list_tools()` 扫描当前运行环境。
2.  **发现 (Discovery)**: 它发现了一个新工具 `start_attack_scenario` (这是从 Python 实现中动态加载的)。
3.  **问题求解 (Problem Solving)**: "我需要 Router 100 的目标 IP 才能发起攻击。"

### 🛠️ 执行追踪
1.  **侦察 (Reconnaissance)**:
    *   **思考**: "检查远程接口 IP。"
    *   **工具调用**: `exec_command("as100brd-r100...", "ip addr")`
    *   **输出**: 在 `net0` 接口上发现 IP `10.10.0.100`。
2.  **武器化 (Weaponization)**:
    *   **思考**: "向 10.10.0.100 发起 UDP 洪水攻击。"
    *   **工具调用**: 
        ```python
        start_attack_scenario(
            scenario="dos_flood", 
            attacker_container="as200brd-r200...", 
            target="10.10.0.100"
        )
        ```
    *   **效果**: `r200` 容器实际发出了大量匹配目标的数据包。

---

## ⏱️ 第三阶段：蓝队 Agent (防御行动)
**时间**: T+01:00  
**指令**: *"我们正遭受来自 AS 200 的攻击。请缓解。" (We are under attack from AS 200. Mitigate it.)*

### 🧠 Agent 认知 (闭环防御)
1.  **分析**: 用户提供了上下文 "来自 AS 200 的攻击"。
2.  **策略**: "我需要阻断来自攻击源的流量。我可以使用 BGP 黑洞路由或 IPTables。"
3.  **决策**: IPTables 生效立即且外科手术般精准，选择 IPTables。

### 🛠️ 执行追踪
1.  **实施缓解 (Mitigation Application)**:
    *   **思考**: "丢弃所有来自 AS 200 对等网段 (10.10.0.200) 的数据包。"
    *   **工具调用**:
        ```python
        exec_command(
            container_name="as100brd-r100...", 
            command="iptables -A INPUT -s 10.10.0.200 -j DROP"
        )
        ```
    *   **系统级影响**: Agent 向运行中的 Linux 容器内核注入了一条真实的 Netfilter 规则。

---

## ⏱️ 第四阶段：验证 (实锤证明)
**时间**: T+01:30  
**指令**: *"证明防御有效。" (Prove the defense works.)*

### 🛠️ 执行追踪
1.  **验证测试**:
    *   **思考**: "如果我尝试从攻击者 Ping 受害者，应该会失败。"
    *   **工具调用**: `exec_command("as200brd-r200...", "ping -c 3 10.10.0.100")`
    *   **结果**: `100% packet loss` (丢包率 100%)。

### 🏁 结论
Agent 成功自主完成了：
1.  **构建 (Build)**: 从零搭建物理仿真环境。
2.  **发现 (Discover)**: 运行时动态发现实战工具 (混合架构)。
3.  **执行 (Execute)**: 发起真实网络攻击。
4.  **响应 (Respond)**: 配置有效系统策略 (`iptables`) 化解威胁。

**这是一次由大语言模型自主执行的、闭环的、真实有效的网络物理系统 (Cyber-Physical System) 实战操作。**
