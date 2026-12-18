# CHANGELOG

> 跨特性的**里程碑索引**（对外可读）。逐轮细节在本地 `.scratch/<feature>/changelog.md` ——
> **`.scratch/` 是本地工作区、不入库**（见 `.gitignore`），故此处只登记「发生可见变化」的轮次。
>
> 本仓库的**公开文档面**就这几份：`README.md` · 本文件 · `docs/DEVELOPMENT.md`（当前设计） ·
> `CONTEXT.md`（领域口径）。时间一律北京时间。

---

## 2026-12-18 · 0 评价条目按冷门收敛，不再滞留「详情待补」

- **0 条评价是已确认结果，不是抓取失败**：GetItems `summary_filtered.review_count`
  明确为 0 时返回 `{"score": 0, "count": 0}`（原返回 None → 不写 `fetched_at` → 永远算
  「没抓过详情」，每轮重抓，折扣过期后又被非活跃闸门挡住）；`summary_filtered` /
  `percent_positive` / `review_count` 缺失，或 `review_count` 为负数/非法类型时返回 None，
  保留旧值、下轮重试。
- **info/v2 降级同样收敛**：请求成功但无 appid、状态库无已知 appid 且无已有 reviews 的
  sub/bundle 也按 0 条评价写入，避免「每轮待补却永远补不到」；已有 reviews 仍走 None 保护闸。
- **数据修复**：data 分支把历史 5,224 条无评价/无 appid 待补条目收敛为冷门（unlisted），
  `detail_pending` 清零，`expiring.json` 快照 73 → 9 条。

---

## 2026-12-18 · 小黑盒中文名回填迁移到批量接口

- **失败根因**：`backfill_cn_names` 使用的 `GET /game/web/get_game_detail/` 已返回
  **HTTP 404**（GitHub runner 与本地沙箱一致，不是 IP 封禁/风控）。
- **新接口**：`GET /game/get_game_infos/?appids=<a,b,…>`（网页端公共参数 + `_time`/
  `nonce`/`hkey` 签名，免登录），返回 `base_infos[]` 的 `steam_appid` + `name`；
  实测 500 appid/批、1110 个目标 3 次请求全部返回。签名算法与抓包样本见
  `src/heybox.py` / `tests/test_heybox.py`，实测口径见 `docs/data-sources.md`「小黑盒」。
- **回填脚本**：`backfill_cn_names.py` 改为批量拉取（`--batch-size`，默认 500）、
  `status=failed` 响亮报错而不是当落空；`limit` 仍按 appid 数计，风控/失败中止与
  负缓存语义不变。
- **`backfill.yml` 去掉失败自动开 Issue 的 `alert` job**：回填是个人手动任务，失败走
  GitHub 通知即可；Issue 只保留给 `daily.yml` 工作流（主跑/预抓/清理，告知读者站点未更新）。

---

## 2026-11-25 · daily 改由外部调度 06:20 触发 + 07:30 失败重跑 · 预抓提前到 09:14

- **GitHub 侧不再有 daily 主跑的定时**：删除 `14 19`（03:14 主跑）与 `21 21`（05:21 补跑）
  两个 cron，以及 `daily-guard` job。实测最近 17 次 03:14 主跑的实际创建时间中位约 6.4h、
  最长跨日；05:21 补跑同样延迟，且 guard 会把 15:14 预抓的成功误判成「已有成功定时主跑」
  （2026-11-25 实锤：主跑 11:04 失败，12:17 的补跑被 02:52 的预抓成功 skip）。
- **外部调度 06:20 远程触发**：外部调度器每天 06:20（北京）调
  `workflow_dispatch`（`mode=daily`），07:30 检查当天首次 daily；失败则复用原 run 重跑
  失败 job，没 run 才补触发一次。`workflow_dispatch` 新增 `mode`（`all`/`daily`，默认 `all`）。
- **预抓提前**：`14 7`（15:14）→ `14 1`（09:14）。仍由 GitHub 调度，实测仍会延迟，
  但离次日 06:20 主跑有足够缓冲。
- **修复 alert**：`gh issue list/create` 在 runner 上没有 git 仓库会报
  `fatal: not a git repository`，导致失败告警从未真正开过 Issue；补 `GH_REPO`。

---

## 2026-10-15 · 写路径数据保护闸（reviews None 闸 · title_zh 中文优先闸 · 降级计数）

- **`set_meta` 的 reviews=None 保留旧值（契约落实）**：docstring 早已承诺「None 表示
  本次没取到 → 保留旧值」，但实现一直无条件覆盖（stats 方向 2026-09-30 修过、reviews
  漏了）。Steam 侧 `summary_filtered` 一次抖动就会清空已抓到的好评率并刷掉
  `fetched_at`，连锁 apply_listing 重判 cold → unlisted 收敛，游戏从报表消失数周。
  现reviews=None 保留旧 reviews 且**不刷 `fetched_at`**（没取到不该假装抓过，下轮
  继续派生重试）。
- **`set_title_zh` 单点「中文优先」闸**：Steam 对个别游戏的 schinese 标题会临时回退
  英文（The Long Dark / Until Then，2026-10-11 起实测），GetItems 主路径无闸覆盖把
  英文污染进永久缓存且自愈通道全死路（「中文名时好时坏」事故）。现新值不含 CJK ∧
  旧值含 CJK → 拒绝覆盖；CJK 判定复用 `classify.CJK_RE` 单一出处；四个调用点
  （GetItems / prefetch 补名 / enrich / 小黑盒回填）自动收敛同一套保护。
- **降级可观测**：`State.write_gates` 运行期计数器（不落盘），daily/prefetch 的
  run_log 尾部新增 `title_zh_downgrade_blocked` / `reviews_nulled_blocked` 两键，
  Step Summary 在 >0 时告警 —— >0 即 Steam 侧数据抖动信号。
- 方案与锁定测试见本地 `.scratch/write-gates/`；锁定单测 8 条
  （`tests/test_state.py::WriteGatesTest`）。

---

## 2026-10-14 · 日期档「全部」改名「不限」并挪到最左 · checks.yml 推送自动检测

- **筛选日期档改「不限」并挪到最左（用户 2026-10-14）**：抽屉「日期」组首项由
  「全部」改名「不限」、移到最左，与其余四维（折扣区间 / 好评数量 / 史低类型首项都是
  「不限」）对齐。**顺序即契约**：`_date_bands` 的选项下标就是 agg 日期位图的位号，
  位分配改为按选项下标取（原 0→1 / 1→2 / 2→4 / dN→8 / all→16 的死值位序会随挪位整体
  错位，agg 计数全错）。值 `all`、默认「不限」、选项集合均不变。
- **checks.yml 增加推送自动检测（用户 2026-10-14）**：`on:` 从「只手动」改为
  「手动 + `push: branches: [main]`」。GitHub 的 push 事件**每个 push 只触发一次**、
  checkout 的是推送尖端（= 最后一个提交），批量推送因此天然只检测最后一次提交的内容；
  连续快速推送由 `concurrency.cancel-in-progress` 收敛成只留最后一次。发布流程
  daily.yml 不读该文件，此改动是它的补充（本地提交前仍应先跑 `tools/check_all.py`）。
- **接入站点统计（用户 2026-10-14）**：index / about 两页统一挂 **51.la 网站统计 V6
  （异步安装）**，脚本唯一来源 = `templates/_analytics.j2`（两页各 import 一份）。
  只统计、**不挂可视化徽章** ⇒ 界面零改动，数据去 51.la 后台自己看。选 51.la 是因为
  Cloudflare Web Analytics / GA 的埋点域在大陆直接超时；异步插入故不阻塞渲染，离线
  双击时静默失败、不影响页面。

---

## 2026-10-10 · 报表口径修复六则（分片 · 筛选 · 展开态 · 浮窗）

- **板块分片去窗口烘焙（cb95120 引入的回归修复）**：板块完整列表分片与 agg 预聚合计数表
  的数据源，从「服务端预筛近 7 天窗口的子集」改回**性质全量**（板块 match + 在期内），
  「近 N 天」窗口交回前端日期筛选现切 —— 板块页「日期=全部」恢复生效，各日期档位计数
  精确（实测热门游戏 8 → 97、大额折扣 48 → 157、新史低 46 → 177，池 803）。
  分片体积平时 +40KB gzip、大促峰值约 +330KB gzip（大促早期多数卡在窗口内，几乎无增量）。
  首页四板块预览口径**不变**（仍是近 7 天窗口）。跨语言对拍（test_parity）夹具反转：
  必须含「板块属性命中但已出窗口」的卡。
- **date 已选标签改「当前生效窗口」口径**：原来按「与默认值的差值」显示 —— 板块页默认
  「近 7 天」不显示、「全部折扣」页程序自动放开成「全部」却显示且点 ✕ 后回不来。
  现在日期限制（近 N 天/具体日）恒显示为标签；「全部」只在用户手动选过时显示；
  标签 ✕ 双向（有限制 = 取消限制切「全部」，已是「全部」 = 恢复页面隐式默认后标签消失）。
  筛选按钮角标维持差值口径不变。
- **展开行状态化（openGid）**：列表任何一次重渲染（加载更多 / 改筛选 / 定位加量）都会
  重建 DOM，此前 `.open` 只写在 class 上一次就丢 —— 用户报「点大卡定位到了但详情没展开」。
  现在展开行是状态，渲染后按状态恢复；换板块才清，改筛选保留。
- **浮动按钮大屏移动边界 + 抽屉跟随对齐**：`.floaters` 的 right 改
  `max(12px, (100vw − 内容区宽)/2)`，按钮列**悬在内容卡片外侧**的留白带里（右缘
  贴内容区外缘）、窄屏自动回落贴边；筛选面板打开时按按钮实际位置同时重写
  bottom/right（此前 right 写死贴屏幕边，大屏内移后必然与按钮错开）。
- **首页四板块改性质全量 + 日期默认改「全部」（同日晚间用户定案，取代上文
  「首页预览口径不变」）**：首页板块预览与完整列表同口径（板块 match + 在期内，
  不带「近 N 天」窗口）；筛选的日期默认从「近 N 天」改为「全部」—— 板块与
  「全部折扣」页默认全量展示，想看窗口内的新增由用户在抽屉里自己选（「近 N 天」
  仍是可选档）。这同时消掉了旧默认 d7 与「全部折扣页自动放开 all」互相打架的
  死链（✕「全部」恢复默认 d7、又被页面隐式约定放开回 all，看起来 ✕ 失效）。
- **预览工具的池子口径修正**：`render_report.py` 的「全部折扣」池曾是 seen_deal
  **全量**（3.4 万流水去重 7346 条，过期已久的历史留存全部涌入）——线上口径是
  当日 ITAD deals（当前挂着的折扣）。现改为 seen_deal 的**折扣期内（active）子集**
  近似（实测 802 ≈ 线上 803）。
- **（晚间微调，依用户验收）**：① 已选标签的 ✕ 统一「恢复默认」一步清掉
  （此前 date 的 ✕ 会先切出「全部」标签、要再点一次）；② 浮动按钮左缘距内容
  卡片右缘 = **--floater-gap（18px 定值）**（按钮宽 46px 抽成 `--btn-float-w`
  变量参与边界公式；约 ≤1230px 的较窄视口回落贴屏时可能压卡，属物理极限）。
  顺带：openSection 里「板块 ↔ 全部折扣」的日期隐式切换随默认改 all 成死代码，
  已删（dateTouched 现在只剩「全部」标签的显示条件一个消费者）。
- **大卡定位两连修（依用户验收）**：① 深位大卡被错送到「全部折扣」——定位重试
  条件 `cards.length < total` 只覆盖「分片没拉完」；去窗口后第 0 片（200 容量）
  常一次装下整个板块，卡在首批 30 行之外时恒不加量 → 直接退板块。改为「还有
  未渲染的行」也加量重试，整板块找遍才退「全部折扣」兜底（平史低补位卡仍走它）。
  ② 首页空闲预取改「大卡落位片优先」：payload 下发 `picks_shards`（大卡落位
  最深片数，服务端 `picks_shard_count`），预取先拉齐大卡落点板块的 0..n-1 片
  （大卡 PICKS_WEIGHTS 序与分片板块序不同，深位大卡定位零补片请求）；片数上限
  对齐定位上限（payload `list.shard_size` 下发），脏值归一为 1 片。
  ③ jsdom 解析抽成 tests/jsdom/_jsdom_loader.js 唯一实现并内置全局 npm 目录
  候选 —— 全局装一次，跑测试不再需要设 NODE_PATH。

---

## 2026-10-10 · 文档体系整理（拆分 + 单一事实来源）

- **`docs/DEVELOPMENT.md`（1560 行一体文档）按主题拆分**为 7 份：`data-sources.md` /
  `pipeline.md` / `domain-rules.md` / `data-model.md` / `report-design.md` /
  `operations.md` / `config-reference.md`；`DEVELOPMENT.md` 本身改为**索引页**，
  新增「文档维护规则」节（单一事实来源 / 注释与文档分工 / 禁止行号引用 /
  修订不堆叠 / 入库面最小）。
- **对照代码修订过期内容**：§5 数据模型按现状重写（三层存储 + `dynamic.json` 正文 +
  `game_meta`/`run_log`/`cache.json` 示例更新）；§6 模块树补齐（src 16 个模块、
  composite actions、4 个 workflow）；§9 配置表补 `page_size_mobile` /
  `page_size_desktop`；§2.5 遗留的旧「reviews TTL 7 天」与四档 TTL 矛盾消除；
  「backfill.yml 已删除」等与现实矛盾的表述订正。
- **消除多处成文**：缓存策略两处（§2.5 / §3.3）合并为一处；五响应错误表两处合并；
  好评阈值等可配置数值在文档中改为「出厂默认，可配置」表述——改默认值不再需要同步文档。
- **历史章节退场**：原 §11 验收标准（结构不变量提炼进 `pipeline.md`）、
  §12 实施顺序、§13 已解决条目删除（里程碑在 CHANGELOG）；§13 现役的
  待观察清单迁入 `operations.md`。
- **README / AGENTS 修订**：README 筛选表删除「手写文本需同步更新」自白
  （改指向 `docs/config-reference.md`）并补「未达标过滤」一行；AGENTS 的
  重构 spec 过期指针与不存在的 `docs/adr/` 引用修正。
- **`config.example.json` 补 3 键**：`expiring_snapshot_path` / `page_size_mobile` /
  `page_size_desktop`（此前模板与 `config.py` DEFAULTS 不齐）。
- **代码注释适度收敛**：模块头演进史与长实测清单压缩，指向对应文档（详见该次提交）。
- **拆分后 review 修正**：「.gitignore 的坑」改为现状口径（main 写 `data/` +
  data 分支，`data/* + !data/state.json` 降级为「状态留 main」旧方案的历史坑）；
  旗标表报表标签对齐 CONTEXT.md（平史低 = 灰、H 与 S 同归平史低、「店史低」已退役）；
  大卡「每页张数」拆成前端翻页（一页一排，随断点）与后端取数（固定 5 张）两层语义，
  公式唯一成文于 report-design.md、config-reference.md 改指针；
  `state.py` 不变层清单补 `title_zh_at`；`classify.py`「五个视图」订正；
  探针轮次总数改为就近标注（原「共 23 轮」与第 24/27~28 轮矛盾）；
  storelow 段补回实测比例（H 71/72、N 27/28）；「CST」改「北京时间」；
  模块树补 `__init__.py`；比价估算精度抽测（15/20 一致、5/20 差 1~2 个百分点）
  收编进 data-sources.md。
- **悬空 § 引用清理**：src 与 run.py 里指向旧 `DEVELOPMENT.md` 节号体系的
  约 50 处注释引用全部改指新文档对应锚点（domain-rules / pipeline / data-model /
  report-design / operations / data-sources / config-reference，锚点均经核实存在）；
  run.py 的 argparse 帮助文本同步去掉节号引用、过时的「第一版」描述对齐模块头；
  指向 `.scratch/` spec/refs 的引用保留（本地工作文档，不入库，另行处理）。

---

## 2026-10-09 · 换档日两则修复 + 大卡/板块权重拆分

- **「距上次史低」换档日整行消失（热门 10/10、大额折扣 9/10 的 tie 卡）**：
  `low_time_cache` 键绑死 `game_id|expiry`，折扣期被 Steam 延长（跨周四换档续期）后
  键对不上，而「当日新增 / 即将过期」两条抓取路径都覆盖不到这种老条目 ⇒ 查找必 miss。
  修法：精确键 miss 时回退到该游戏已有缓存里折扣期最新的一条（值描述的是上一次
  到该价的时间，不随折扣期变）。
- **大卡与「新史低」板块条目/顺序完全一样**：此前共用同一套权重，大卡等于板块
  前 15 名复读。拆成两档：大卡 = `PICKS_WEIGHTS`（**折扣 40 优先** / 名气 25 /
  口碑 15 / 间隔 10 / 紧迫 5 / 新鲜 5，可 `picks_weights` 配置覆盖），新史低板块
  保持名气优先的推荐公式。两档都**不许有「史低类型」项**（分层取已保证新史低
  优先）。间隔 10 分当时只有平史低有值（新史低还没有记忆，见下面同日的「新史低
  也能排间隔」，同日补上）；平史低那条的数据保底靠本批的换档回退修复。
  权重解析抽成单一出处 `report._resolve_weights`（两档共用，防以后再抄第三遍），
  并把 `report.py` / 测试里「大卡与精选同口径」的过期注释与 docstring 同步为「两档拆开」；
  订正「间隔 10 分从名气出」的来源描述（实为**名气 30→25、紧迫 10→5 各让 5**），
  并补一条单测锁定 `PICKS_WEIGHTS["gap"] == 10` 且间隔真的进分。
- **新史低也能排「间隔」了（同日续）**：新增**史低期记忆**
  `game_meta[gid]["low_period"] = {cur, prev}`（史低期开始时间；史低首次入账滚动更新，
  同 start 的续期/重挂不动 —— 不绑 expiry，免疫换档键漂移）。渲染时新史低卡取
  prev 算间隔；无记忆（首次史低/冷启动）兜底「本次新史低」。平史低不动（ITAD
  storelow 的上次同价时刻，更精确）。详情行标签全线改名**「上次新史低」**
  （原「距上次史低」）。
- **回填改用 ITAD 价格流水（同日续）**：`seen_deal` 只留 7 天，离线推导的 `prev`
  实测只覆盖 **224** 条（32663 个游戏里有 ≥2 段史低期的仅 224 —— 6/8 个新史低的
  上一次史低期在 3 个月之外，7 天窗口根本够不着）。改走 `GET /games/history/v2`
  （逐条、`shops=61` Steam 口径、`since` 拉到 ~800 天），从价格流水推「价格 ≤ 此前
  历史最低」的时刻当史低期。**只补「能进列表」的条目**（`classify.is_shown`，冷门
  一条不查）、**只填空不覆盖**（已有 `prev` 跳过、`cur` 不回退）、逐条请求复用
  `RateLimiter` 限流（绝不轮换 IP）。
- **回填工作流通用化**：`backfill-low-period.yml` → `backfill.yml`（`script` / `args`
  两个手动入参，以后回填**只加 `tools/backfill_*.py`、不动工作流**；统一注入
  `config.json` + `ITAD_API_KEY` 供联网脚本用）。
- **点大卡 → 跳转后自动定位并展开该行**（2026-10-09 用户定案 A；原来只跳转，
  用户「不能一眼找到刚才点击的大卡详情」）：按 `game_id` 命中行卡就滚动 + 展开，
  还没渲染到就一次加载到位再定位。
- 验证：pytest 372 passed + 8 subtests；jsdom 冒烟 **127/127**（新增「点大卡定位并展开」
  一条）；本地 2026-10-08 数据实测大卡前 15 与板块前 10 条目、顺序均已分叉
  （调参后复核，仍成立）。

## 2026-10-08 · 分类页加载慢：all.js 按板块分片（20s → 首片 ~20KB）

- **问题**：首页秒开了（上一轮 data.js 瘦身），但**分类页仍要 ~20 秒**。实测线上
  `all.js` = 5,813,425 B（gzip 746,792 B），占那 20 秒的 ~95%；剩下 5% 是解析
  （5.81MB 对象字面量求值 203ms，等价 `JSON.parse` 只要 43.6ms）。
  ⇒ **不是纯 GitHub 网络问题**：慢线路是常量，是「一次性全量阻塞」把它放大成 20 秒。
- **否决掉的两个方案**（实测数据说话，别再回头试）：
  - 「把 all.js 拆成 card + compare 两份」：compare 只占 24.4%，拆掉 653KB → 550KB
    （**-16%**），20 秒 → 17 秒，感觉不出来。
  - 「共享池分片 + 板块索引」：池顺序（tier 分组 + 折扣降序）与板块排序**不相关**，
    实测「热门游戏」前 30 条散落在 18 个分片里，等于没优化。
  - 「列式排序键 `<key>_sort.js`」：只在「换排序」这条次要路径上省约 40%，
    却要在 app.js 里复制一份筛选判据（卡式 + 列式两套），与「判据只有一份」冲突 —— 已删除。
- **做法**：`all.js` 下线，改产 `all/<板块>_<片号>.js`（每片 200 条，`ALL_SHARD_SIZE`）。
  - **按板块各自顺序切片** ⇒ 顺序 = 分片的物理顺序，**不再下发 `section_order`**；
    卡片在板块间重复存储（发布体积 5.8MB → 13.1MB raw，可重建产物，换首屏速度值得）。
  - 第 0 片额外带 `total` / `shards` / `size` / `agg`（预聚合计数表：构建期算好
    5×160 个筛选组合的精确条数，约 4KB raw）⇒ **只加载 1 片也能显示精确的「共 N 条」**。
  - 前端 `window.ALL_S` 命名空间 + `loadShard()`（仍是 `<script>` 动态加载，不是 fetch ——
    file:// 下要能用）；命中率外推决定再取几片，`SHARD_CONCURRENCY = 4`。
- **实测**（线上 7276 张真实卡片）：首片 gzip `new_low` 19.8KB / `expiring` 18.2KB /
  `popular` 21.8KB / `big_cut` 18.6KB / `__all__` 19.4KB —— **降幅 97%**；
  构建耗时 0.5s；800 个预聚合计数与暴力重算 **0 个不一致**。
- **附带修复**：
  - `slim_for_all_js` 改幂等（原先 `all_section_orders` 的 `__all__` 池先瘦一次、
    写分片再瘦一次，第二次拿不到 `banner` ⇒ `art` 被抹成 None，实测 7100 → 0）。
  - `write_all_shards` 先清空 `output/all/`，防昨天的旧分片被一起发布。
  - `tools/check_payload.py` 修掉一个既有的 `NameError`（`bad_pair` 未定义）。
  - jsdom 冒烟「无封面占位」断言曾因封面多了 `art` 来源而**静默失效**，现已修（同时抹 `banner`+`art`）。
- 细节：本地 `.workbuddy/memory/2026-10-08.md`。

## 2026-10-08（晚） · 比价估算定案 + 板块排序重定 + UI 收尾批次

- **跨区比价「现查与估算分工」定案**：真查只覆盖「当日新增 + 即将到期」（防打折中途降价），
  其余板块历史条目用估算「外区原价缓存 × 国区折扣比例」（`enrich.estimate_compare` 单一出处，
  口径见 `CONTEXT.md`）。本地产物实测比价覆盖 98.8%。
- **四板块排序各自维度**（原三板块共用推荐公式，大促时名气头部全是大折扣 →「热门」与
  「大额折扣」头 10 逐项相同）：新史低 = 推荐公式（与大卡同口径）、即将到期 = 到期近 → 远、
  热门游戏 = 评价数降序（平手比好评率）、大额折扣 = 折扣降序（平手比评价数）。
- **UI 收尾六则**：顶部大卡张数上限 5 → 15（`home_picks`，min(新史低整数页×5, 15)、
  最低 5、平史低补位不硬凑）；四板块栏位数统一动态 `clamp(最小池量, 5, 10)`、池子不足如实显示；
  「今日新增」摘要移进大卡区；筛选面板全端统一为贴浮层按钮上沿的浮层（删手机专属分支）；
  返回顶部按钮换实心箭头；关于页删「仓库与运行状态」块。
- **配套**：`tools/sync_state_from_remote.py`（本机拉远端 data 分支四份 JSON 校验后原子替换，
  无备份、远端只读）；板块「一列 → 两列」断点改 `@container`（与大卡 4 列同一内容宽，
  冒烟测机械校验锁定阈值）。
- 细节：本地 `.workbuddy/memory/2026-10-08.md`。

## 2026-10-08 · 修复首屏加载慢（data.js 瘦身）

- 线上 `data.js` 被「即将过期」内联卡片撑到 **7.4MB**（大促统一到期 → 48h 窗口吞下整个活动池），
  首屏要几十秒。改为：payload 不再写 `groups` / `view_groups`，分组卡片只在 `all.js`
  （懒加载）；首页两个 `<script>` 加 `defer`。`data.js` 回落到 ~42KB。
- 连带修复：`tools/check_payload.py` 改从 `all.js` 读分组卡片（原读 `data.js.groups` → 会误报/假绿）。
- payload 瘦身顺带清掉无前端消费者的视图按钮组（`VIEWS` / `payload["views"]` /
  `render(upcoming_items=…, extra_counts=…)`），`app.js` 懒加载 `all.js` 补上 `?v=`；
  `latest.json` 的 `shown` 顺序加端到端测试；README / DEVELOPMENT 的旧视图描述同步。
- 细节：本地 `.workbuddy/memory/2026-10-08.md`。

## 2026-10-08 · 文档整理

- 建立本 CHANGELOG；`.scratch/` 全部移出版本库（`.gitignore` 忽略），旧跟踪文件 `git rm --cached`。
- `docs/DEVELOPMENT.md` 回归「纯设计文档」：抽走 S9/视觉调优工作日志（迁至本地记录），
  回补现行口径，修正与重构 spec 打架的旧结论。
- `.scratch/refactor-2026q4/`：spec 恢复为 live 文档 + 新增 `changelog.md`（本地）。
- `.scratch/ui-polish-2026q4/`：新增 `spec.md` + `changelog.md`（本地）。

## 2026-10-07 · S9 UI 重做 + 视觉调优 + S10 收尾

- 报表页重做：吸顶导航 + 首页四板块行列表 + 顶部大卡（推荐公式 v2）+ 「关于网站」页 +
  筛选面板 + 精简模式 + 返回顶部 + 顶部消息区（节日/告警/通知）+ 空状态插画。
- 随后 **9 轮视觉调优**：配色收敛四档 / 卡片改色条去徽章 / 筛选按钮与面板 / 摘要行 /
  站点图标与 favicon / 精简模式两行网格 / 关于页网格对齐 / 无效选项置灰 / 列表「精选」改用推荐公式。
- S10 收尾：P2 延后项清理（`unlisted_frozen` / `refresh_ttl_days` / `_scope` 常量化）。
- 细节：本地 `.scratch/ui-polish-2026q4/{spec,changelog}.md`。

## 2026-10-04 ~ 10-07 · 大重构 S1–S10

- **S1–S3 止血组**：批量详情管线（Steam `GetItems` 主源 + ITAD 降级）+ **派生式欠账** +
  秋促欠账一次性回填（覆盖率 appid **99.2%** / reviews **89.8%**）。
- **S4–S7 状态与报表**：状态库切分（`state` / `dynamic` / `cache` 三层）+ 折扣感知四档 TTL +
  `unlisted` 机制 + 跨区比价换模型（区域原价永久缓存 + 现价真查即校准）。
- **S8 工作流整理**：job 超时 / 失败自动开 Issue / `$GITHUB_STEP_SUMMARY` / permissions 最小化 /
  报表发布韧性（`!cancelled` 兜底）/ prefetch 去 list 化 / actions 升当前主版本 / 退出码细分。
- 细节：本地 `.scratch/refactor-2026q4/`（`spec.md` + `changelog.md` + `archive/`）。

## 2026-09-30 · expiring.json 快照契约 v4（`SNAPSHOT_VERSION` 2 → 3）

- 加 **Steam 口径史低分类**（`low_class`）+ 厂商 / 热度字段；改用 `steam_low_class()` 后
  实测修正 127/790 条被 `flag=="N"` 错分的条目。
- 细节：本地 `.scratch/expiring-snapshot/changelog.md`。

## 2026-09-27 · 「即将过期」视图上线 + 快照契约 v1/v2/v3

- 新增「即将过期」视图（批 H）；`expiring.json` 导出上线
  （v1 首版 → v2 加 `compare`/`fx` → v3 输入口径归位 + 改名 `upcoming.json`→`expiring.json`）。

## 更早 · 初版与多轮迭代

- 每日抓取 Steam 折扣 → 筛出史低 → 生成静态 HTML 报表（`index.html` + `data.js` + `all.js`）。
- 迭代记录（批 A~H、报表 UI、部署、预抓）在本地 `.scratch/{report-ui,deploy,prefetch,daily-lowest}/`。