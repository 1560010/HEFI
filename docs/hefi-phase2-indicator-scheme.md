# HEFI 第二阶段指标计算方案（待用户确认）
# HEFI Phase 2 — Indicator Calculation Scheme (for user confirmation)

**日期 / Date:** 2026-12-07（Asia/Shanghai）  
**状态 / Status:** 草案 · 等待确认 · **不计算综合指数 · 不建网站 · 不发明统计值**  
**依据 / Based on:** Phase 1 `docs/data_availability_report.md`、`docs/project-context.md`、`docs/data_sources.csv`、`data/manifests/hefi_variable_classification.csv`、`internal/source-survey/indicator_candidates.csv`

---

## 0. 本阶段做什么 / What this phase is

| 做 / Do | 不做 / Do not |
|---------|----------------|
| 定义五维指标口径与候选公式 | 计算/发布 HEFI 综合指数或排名 |
| 区分 Basic HEFI vs Full HEFI 变量集 | 开发网站或个人计算器 |
| 标明 direct / proxy / 缺失 | 用 GDP 当可支配收入、填零、AI 造数 |
| 列出需用户确认的开放决策 | 把债务余额当偿付额、把消费当必要生活成本 |

**建议推进顺序：** 确认本方案 → 按确认清单采集 P1 → 先算分维指标（可审计）→ 再另议综合指数（若需要）。

---

## 1. 五维定义 / Dimension definitions

| ID | 中文 | English | 核心问题 |
|----|------|---------|----------|
| D1 | 劳动购买力 | Labor purchasing power | 单位劳动时间能买到多少实际消费能力？ |
| D2 | 经济剩余率 | Economic surplus rate | 收入在覆盖必要/常规消费后还剩多少？ |
| D3 | 经济韧性 | Economic resilience | 家庭缓冲冲击的能力（就业缓冲 + 负债压力 + 保护网）？ |
| D4 | 时间自由度 | Time freedom | 劳动时间占用多少；是否还有无偿照料负担？ |
| D5 | 增长共享 | Shared growth | 增长与收入是否被更广群体分享？ |

**原则：** 各维先独立成可复核的指标/指标组；综合加权另案确认，不在本文件默认。

---

## 2. 分维候选公式与变量 / Formulas & variables by dimension

图例：**D** = direct_input_with_caveats（可用但须尊重口径）；**P** = proxy_only；**🚫** = 禁止当目标概念；**P1** = 待入库。

### 2.1 D1 劳动购买力 / Labor purchasing power

**概念：** 实际劳动报酬的购买力（优先小时，其次月/年）。

| 候选公式 | 所需变量 | Phase 1 角色 |
|----------|----------|--------------|
| **A（首选，子集）** `RealHourlyEarnings = EAR_EHRA / CPI`（同币种；跨国再 `/ PPP`） | ILO `EAR_EHRA_SEX_NB`；WB `FP.CPI.TOTL`；可选 `PA.NUS.PPP` | 薪酬 **D**；CPI **D**；覆盖约 107 个 ref_area |
| **B（扩展）** `RealMonthlyEarnings = EAR_EMTA / CPI` | ILO `EAR_EMTA_SEX_NB`（~158） | **D** |
| **C（OECD 富集）** `RealOECDWage = AV_AN_WAGE`（已有 PPP 常数口径时勿再混用另一套 CPI） | OECD `DSD_EARNINGS@AV_AN_WAGE` | **D**，非全球 |
| **D（兜底对比，非主指标）** `RealConsumptionPC = NE.CON.PRVT.PC.KD` | WB 消费 PC | **D** 但含 NPISH；≠ 工资购买力 |
| 辅助 | 最低工资 `EAR_INEE`；中位数小时/月薪 | **D** |

**不可用主替代：** `SL.GDP.PCAP.EM.KD`（GDP/就业）→ **🚫** 不得当作劳动购买力或可支配收入。

---

### 2.2 D2 经济剩余率 / Economic surplus rate

**概念：** （可支配收入 − 必要/常规生活成本）/ 可支配收入。  
**Phase 1 现实：** 全球统一的税后可支配收入与“必要生活成本”均未在 P0 齐备 → Basic 只能用明确标注的代理。

| 候选公式 | 所需变量 | Phase 1 角色 |
|----------|----------|--------------|
| **A（Full 目标）** `Surplus = (Y_d − C_nec) / Y_d` | WID `adiinc992j`（税后可支配人均/均值）；必要成本：待定（见开放决策）；可选 FAOSTAT CoAHD 作食品必要成本子集 | Y_d：**P1**；C_nec：大多缺失 |
| **B（Basic 代理）** `SurplusProxy = 1 − CON_PC / ANNTY_PC` | `NE.CON.PRVT.PC.KD`；`NY.ADJ.NNTY.PC.KD` | 二者皆 **P**（国民账户，非家庭可支配；消费含 NPISH） |
| **C（区域富集）** Eurostat `ilc_di03` 均值/中位收入 − 区域物价 | EU/EFTA | **P1** |
| **D（中国补充）** NBS 居民人均可支配收入 | 仅中国；API 脆弱 | **P2** |

**禁止：** 用 GDP PC 当 Y_d；用 `NY.GNS.ICTR.ZS`（储蓄/GDP）当家庭剩余；用房价当资产缓冲冒充剩余。

---

### 2.3 D3 经济韧性 / Economic resilience

**概念：** 冲击吸收能力 = 就业缓冲 − 负债偿付压力 + 保护网（多指标面板，先不强制合成）。

| 子块 | 候选 | 变量 | 角色 |
|------|------|------|------|
| 就业缓冲 | `1 − u` 或就业人口比 | 优先 ILO `UNE_DEAP_SEX_AGE_RT`；WDI `SL.UEM.TOTL.ZS` 仅作 **P** 且须标 modeled | ILO 失业 **D**（有 caveats）；WDI **P** |
| 就业质量 | 脆弱就业、受薪占比 | WDI `SL.EMP.VULN.ZS`、`SL.EMP.WORK.ZS` | **P** |
| 偿债压力（Full 关键） | 家庭部门 DSR | BIS `WS_DSR` | **P1** 负债代理；**不得**用债务存量 `WS_TC` 替代偿付额 |
| 信用过热（辅助） | Credit-to-GDP gap | BIS `WS_CREDIT_GAP` | **P1** |
| 保护网 | 社会保护覆盖 | ILO SDG `SDG_0131_*` | **P** |
| 工作贫困 | 工作贫困率 | ILO `SDG_0111_*` | **P** |

**资产侧（Full）：** WID 财富份额/水平 `shweal*` 等 → **P1**；P0 无家庭资产存量。房价、储蓄率 **≠** 资产。

---

### 2.4 D4 时间自由度 / Time freedom

**概念：** 标准工时占用越低、可自由支配时间越高；无偿照料单独披露。

| 候选公式 | 变量 | 角色 |
|----------|------|------|
| **A（首选）** `TimeFreedom = 1 − H_avg / H_ref`（建议 `H_ref=48` 或 `40`，须确认） | ILO `HOW_TEMP_SEX_NB` 实际周工时 | **D**（~248 ref_area） |
| **B** 工时分布：长工时就业占比（自 `EMP_TEMP_SEX_HOW` 频段） | ILO 工时频段 | **D** |
| **C（代理）** 非全日制占比 | WDI `SL.TLF.PART.ZS` | **P**，覆盖有限 |
| **D（Full/扩展）** 无偿照料时间 | UNSDG `SL_DOM_TSPDCW` | **P1**，稀疏 |

**注意：** `HOW_2TOT` 为总工时（千小时）模型序列 → **P**，不宜单独作人均自由度。

---

### 2.5 D5 增长共享 / Shared growth

**概念：** 底层/中位群体是否分享增长；不平等与贫困作并列指标。

| 候选 | 变量 | 角色 |
|------|------|------|
| **A** 收入份额：底层 20% / 顶层 10% | WDI `SI.DST.FRST.20`、`SI.DST.10TH.10` | **D**（调查稀疏） |
| **B** Gini | WDI `SI.POV.GINI`；优先 PIP 观测行 | WDI **D**；PIP **P1**（`is_interpolated=false`） |
| **C** 共享繁荣增速 | `SI.SPR.PCAP.ZG` | **P**，极稀疏（~123 obs） |
| **D（Full）** WID 税前/税后收入份额与均值 | `sptinc*` / `sdiinc*` / `aptinc*` / `adiinc*` | **P1** |
| **E** 低薪率 | ILO `EAR_XTLP_SEX_RT` | **P** |
| 贫困（并列，非“共享”本身） | WDI/PIP/UNSDG 贫困率 | **P** |

**禁止：** 用 `NY.GDP.PCAP.PP.KD` 或 GDP PC 增速冒充居民收入增长或可支配收入水平。

---

## 3. Basic HEFI vs Full HEFI 变量集

### 3.1 Basic HEFI（P0 可启动原型口径 — 仍不算综合指数）

与 Phase 1 §7.2 一致的国家入选条件：

> 非聚合 WB ISO3 ∧（≥1 收入主序列）∧ `NE.CON.PRVT.PC.KD` ∧（≥1 工时主序列）∧ `FP.CPI.TOTL` ∧ `SP.POP.TOTL`

| 维 | Basic 建议主序列（标明代理处） |
|----|--------------------------------|
| D1 | ILO 收入 + WB CPI（优先）；缺则 OECD 工资（子集）；消费 PC 仅作对照 |
| D2 | **仅代理：** ANNTY_PC 与 CON_PC 的缺口率；输出必须带 `proxy` 旗标 |
| D3 | ILO/WDI 失业与就业结构；**无** DSR/财富 |
| D4 | ILO 平均实际周工时 |
| D5 | Gini + 收入份额（有则披露；缺则该维对该国-年缺失，不填零） |
| 分母 | `SP.POP.TOTL` |

**国家数（Phase 1 实测）：161**；人口约占 WDI 国家人口加总 **~93.1%**。名单：`data/manifests/priority_ready_countries.csv`。

### 3.2 Full HEFI（当前阻塞）

| 缺失块 | 为何阻塞 | 解锁来源（P1） |
|--------|----------|----------------|
| 家庭资产/财富 | P0 无财富存量；房价≠财富 | WID `shweal*` 等 |
| 家庭负债/偿债 | P0 无 DSR；信用存量≠偿付 | BIS `WS_DSR`（主）、`WS_TC`/`WS_CREDIT_GAP`（辅且标注） |
| 税后可支配收入 | ANNTY/GDP/工资 ≠ 税后可支配 | WID `adiinc*`；Eurostat `ilc_di03`；PIP 均值/中位（观测） |
| 必要生活成本 | 消费 PC ≠ 必要成本 | 待确认篮子；FAOSTAT CoAHD 最多作食品子集 |

**结论：** Full HEFI 就绪国家 = **0**（Phase 1）。在 WID+BIS（及可支配/必要成本口径）入库并过质量门之前，不得宣称 Full。

---

## 4. 明确禁止项（继承 Phase 1 质量红线）

| 禁令 | 说明 | 问题 ID / 出处 |
|------|------|----------------|
| 禁止 GDP（及 GDP/就业）充当可支配收入或劳动购买力主指标 | `NY.GDP.PCAP.*`、`SL.GDP.PCAP.EM.KD` | `q-gdp-not-disposable` |
| 禁止用消费 PC 充当必要生活成本 | `NE.CON.PRVT.PC.KD` 含 NPISH，且是支出总量代理 | `q-consumption-npish` |
| 禁止用债务**余额/信贷存量**充当债务**偿付** | BIS `WS_TC` ≠ `WS_DSR` | 项目红线；`q-no-hh-balance-sheet` |
| 禁止用储蓄率或房价充当家庭资产 | `NY.GNS.ICTR.ZS`、OECD 房价 | Phase 1 §4.2 |
| 禁止静默混用不同 CPI 基期 | WB 2010=100 vs ILO 2017=100 | `q-cpi-base-conflict` |
| 禁止把 WDI 模型失业率与 ILOSTAT 观测失业率无旗标混用 | 双轨 | `q-unemp-dual-source` / `q-wdi-ilo-modeled` |
| 禁止缺失填零、插补冒充观测、大模型生成统计 | 含 PIP `is_interpolated=true` 不得当观测 | 项目上下文 |
| 禁止用 OECD 子集定义全球覆盖 | OECD ~40–58 经济体 | `q-oecd-not-global` |

---

## 5. 国家优先级与下一步数据（P1）

### 5.1 161 Basic-ready 逻辑

1. 国家宇宙 = WDI 非聚合 ISO3（Phase 1：217）。  
2. Basic 交集过滤（§3.1）→ **161**。  
3. 排序建议：先按最新 `SP.POP.TOTL`（名单已按人口降序），再按数据深度（ILO 薪酬+工时同时具备者优先试算）。  
4. Full 冲刺第二波（Phase 1 建议，仍属 Basic 集内）：USA, DEU, JPN, GBR, FRA, ITA, KOR, AUS, CAN, MEX, BRA, CHN, IND, IDN, ZAF — 仅当 WID/BIS 等可衔接时。

### 5.2 建议下一步入库（确认方案后，按优先级）

| 优先级 | 来源 | 用途 |
|--------|------|------|
| 1 | **WID** bulk：`adiinc*` / `sdiinc*` / `aptinc*` / `sptinc*` / `shweal*` | Full 收入与财富；D2/D5/D3 |
| 2 | **BIS** `WS_DSR`（主），`WS_CREDIT_GAP` / `WS_TC`（辅） | Full 韧性负债块 |
| 3 | **PIP** survey 行（`is_interpolated=false`）：gini/mean/median/deciles | D5 强化；校验 WDI |
| 4 | **Eurostat** `ilc_di03`、HICP、SES 小时收入 | EU 富集层 |
| 5 | **UNSDG** `SL_DOM_TSPDCW` | D4 无偿照料（稀疏须保留缺失） |
| 6（可选） | FAOSTAT CoAHD | D2 食品成本子集，不得假装完整必要篮子 |
| 延后 | 中国 NBS / PBOC | 单国补充；不阻塞全球 Basic |

**地理连接：** 一律映射到 WB ISO3；丢弃区域聚合；ILO `ref_area` / WID alpha-2 / OECD 码需显式对照表。

---

## 6. 开放决策（计算代码前必须确认）

请用户逐条拍板（建议回复：采纳 / 修改 / 搁置）：

1. **先 Basic 分维试算，还是等 Full 变量入库再算？**（推荐：先 Basic 分维 + 全量 `proxy` 旗标，不算综合指数。）  
2. **D1 主序列：** 小时薪（覆盖窄）vs 月薪（更宽）vs 按国选择“最佳可用”并记录层级？  
3. **D1/D4 性别：** 合计 / 分性别并列 / 以合计为主指标？  
4. **D2 Basic 代理是否允许发布？** 若允许，标题必须含“国民账户代理，非家庭可支配剩余”。  
5. **D2 Full 的 Y_d：** WID 税后人均 vs PIP 调查均值/中位 vs 分国混合？  
6. **D2 必要成本 C_nec：** 暂缺整篮时 — (a) 只公布收入侧、(b) CoAHD 食品子集、(c) 搁置 D2 Full？  
7. **D3 是否合成单一韧性分，或保持就业/债务/保护网三面板？**（推荐三面板至 DSR 入库。）  
8. **D4 参考工时 H_ref：** 40 还是 48（或 ILO 标准表述）？  
9. **D4 是否纳入无偿照料**（稀疏）还是 Basic 仅付酬工时？  
10. **D5 主指标：** Gini vs 底层 20% 份额 vs WID 税后份额？贫困率是否进入主指标还是卫星指标？  
11. **综合指数：** 本阶段明确不做；若未来做，权重是等权、专家权，还是另开方案？  
12. **时间窗展示：** 2000–最新全序列 vs 滚动 10 年 vs 仅最新年？  
13. **CPI 权威源：** 全球主用 WDI；ILO/Eurostat 仅同体系内比较？  
14. **缺失政策：** 维内缺失 → 该维 NA（推荐）还是国家退出当年 Basic 集？  
15. **中国特殊路径：** NBS 可支配收入是否进入 CHN 的 D2，或全球方法一刀切？

---

## 7. 发布任何指数数字前的校验 / Validation gates

在输出任何国家-年指标值（即使非综合指数）前，建议全部通过：

1. **血缘：** 每条观测含 `source, indicator_code, unit, definition, year, download_time, url`。  
2. **口径旗标：** `direct|proxy|forbidden_blocked`；proxy 不得在对外文案中写成“精确家庭剩余/精确偿债”。  
3. **禁令扫描：** 自动断言未使用 GDP 当 Y_d、未用债务存量当 DSR、未混 CPI 基期、未填零。  
4. **地理：** 仅非聚合 ISO3；聚合码不进国家排行。  
5. **观测 vs 估算：** WDI modeled、PIP interpolated、ILO modelled 总工时必须可过滤。  
6. **覆盖快照：** 复算 Basic 国数与人口占比，与 Phase 1 清单差分并解释。  
7. **交叉校验样例：** 对 USA/DEU/JPN 等，对比 ILO 实际工资走势 vs OECD 工资 vs（若有）WID 税后收入 — 差异须可解释，不强制对齐。  
8. **符号与区间：** 失业率 ∈[0,100]；Gini 按源口径；工时 >0；比率类异常值人工复核。  
9. **可复现：** 锁定下载清单哈希 + 脚本版本；同一脚本重跑差分≈0（源站修订除外并记日志）。  
10. **对外披露模板：** 每个数字旁注明公式 ID、变量层级（Basic/Full）、proxy 警告。  
11. **综合指数门闩：** 未经用户确认权重与缺失规则，拒绝生成合成总分/排名文件。

---

## 8. 确认后交付物（本方案通过后，不在本次）

- 分维指标代码与方法附录（仍可不含综合指数）  
- P1 采集任务清单（WID / BIS / PIP / …）  
- 更新后的 readiness 国家表（Basic / Full）

---

## 9. 一页结论 / One-page verdict

- **可以设计、不可假装算完：** Basic 161 国具备分维原型数据骨架；Full 被资产与负债（及真实可支配/必要成本）卡住。  
- **请先确认 §6 开放决策**，尤其是 D2 代理是否对外、D1 薪酬层级、D4 参考工时、是否推迟综合指数。  
- **确认前停止编写计算代码与发布任何 HEFI 数值。**

---

*文档角色：决策稿。数值覆盖率均引自 Phase 1 已下载/已调查证据，无新增估算。*
