# Open3D Hub

**一站式开源 3D 资产聚合索引库、按需下载器与 MCP Server（覆盖 119.5 万+ 资产）**  
*Unified open-source 3D asset catalog, on-demand fetcher, CLI, and zero-dependency MCP server.*

仓库里**不存放任何庞大的 3D 模型二进制文件**（整个 Git 代码库不到 300 KB），而是把主流开源 3D 模型库与学术数据集统一编目到本地 SQLite + FTS5 索引中；**需要哪个模型，再用一条命令或 MCP 工具直接按需从官方源拉取 `.glb` / `.zip`**，并自动维护 `CREDITS.md` 版权记录。

同时本仓库在 **GitHub Releases** 提供预构建好的全量元数据压缩包（`open3d-hub-data-*.zip`），新机器只需一条 `open3d-hub build --from-release` 即可秒装 **~119.5 万**全量索引。

---

## 收录的数据源（22 个内置索引源 + 3 个实时源，全量 **1,195,238** 资产）

### 实测全量索引统计（`data-v0.2.0`）
- **总资产数**：`1,195,238`（其中 **3D 模型 `1,176,682` 个**，另含 PBR 材质 13,965、贴花 2,358、HDRI 1,432、笔刷 524、Substance 211、图集 61、地形 5）
- **免登录一键直下 3D 模型**：**`1,137,788`** 个
- **已验证可商用 3D 模型（CC0 / CC-BY / CC-BY-SA / NASA）**：**`759,182`** 个

| 来源 | 索引数量 | 内容特点 | 协议 | 获取方式 |
|---|---:|---|---|---|
| **objaverse**（Objaverse 1.0 全量） | 798,759 | 全量 Sketchfab 3D 模型（其中 **723,710** 已核实 CC0/CC-BY 可商用；**168,307** 条已融合 TRELLIS-500K 美学评分与详细英文描述，含面数/动画/缩略图） | CC0 / CC-BY / CC-BY-SA / CC-BY-NC（逐条精确标注） | 免登录直下 HF `.glb` |
| **objaverse_github**（TRELLIS-500K GitHub） | 311,843 | 精选开源 GitHub 仓库 3D 模型（带 TRELLIS 美学分与描述） | 随原仓库协议 | 自动转 `raw.githubusercontent.com` 直下 |
| **megascans** | 22,696 | Quixel 写实扫描资产目录 | Fab Standard License | 链接跳 Fab 免费领用 |
| **3dfuture**（阿里 3D-FUTURE） | 9,472 | 高精室内家具 CAD 模型（配套 3D-FRONT 可拆分房间） | 学术/非商用 | 官网下载后 `--local-dir` 提取 |
| **mint** | 8,529 | AI 生成模型与微缩场景 | **CC0 1.0** | 免登录直下 `.glb` |
| **abo**（Amazon Berkeley Objects） | 7,953 | 写实 PBR 家具/商品（真实米制尺寸 + TRELLIS 美学分与描述） | **CC-BY 4.0** | 免登录直下 AWS S3 `.glb` |
| **hssd**（HSSD-200） | 6,670 | 高真实感室内家具/物体（带 TRELLIS 美学分与描述） | 学术/非商用（HF 门控） | 设置 `HF_TOKEN` 直下 `.glb` |
| **kenney** | 4,756 | 低多边形游戏套件 | **CC0 1.0** | 下载官方 zip 后 `--local-dir` 提取 |
| **opengameart** | 3,787 | OpenGameArt 社区 3D 资产包（武器/角色/场景/道具） | **CC0 / CC-BY 3.0 / 4.0** | 免登录直下文件/压缩包 |
| **quaternius** | 3,530 | 低模角色/建筑/自然（多带骨骼动画） | **CC0 1.0** | 下载官方 zip 后 `--local-dir` 提取 |
| **toys4k** | 3,229 | 物体与玩具网格数据集 | 学术/CC-BY | 下载官方归档后 `--local-dir` 提取 |
| **ambientcg** | 2,918 | PBR 材质、HDRI、写实扫描模型、地形 | **CC0 1.0** | 免登录直下 `.zip` 解压 |
| **smithsonian**（史密森尼 3D） | 2,407 | 博物馆文物、化石、雕塑、航天器高精度扫描 | **CC0 1.0** | 免登录直下官方 CDN `.glb` |
| **polyhaven** | 2,387 | 高精度写实 PBR 模型、材质与 HDRI（模型自动打包单文件 `.glb`） | **CC0 1.0** | 免登录直下 |
| **partnet_mobility** | 2,347 | **带可活动关节**（可开关门/抽屉/旋钮）的 URDF+OBJ 交互物体 | 学术/非商用（HF 门控） | 设置 `HF_TOKEN` 直下 `.zip` 解压 |
| **gso**（Google Scanned Objects） | 1,033 | 真实世界扫描日用品，物理尺寸精准 | **CC-BY 4.0** | 免登录直下 `.zip` 解压 |
| **polygonalmind** | 991 | 18 个低模元宇宙场景世界拆件 | **CC0 1.0** | 免登录直下 GitHub `.glb` |
| **kaykit** | 903 | 地牢/城市/餐厅/家具/角色模块化游戏套件 | **CC0 1.0** | 免登录直下 GitHub `.glb` |
| **opensourceavatars** | 512 | 带骨骼人形 VRM 虚拟角色 | **CC0 1.0** | 免登录直下 Arweave `.vrm` |
| **nasa** | 250 | 航天器、火星车、望远镜与宇航装备 | NASA Media Guidelines | 免登录直下 GitHub `.glb` |
| **khronos** | 139 | Khronos 官方 glTF 2.0 PBR 标杆样本模型 | **CC0 / CC-BY 4.0** | 免登录直下 GitHub `.glb` |
| **threedscans** | 127 | 高精度艺术雕塑与博物馆雕像扫描 | **CC0 1.0** | 免登录直下 `.stl.zip` 解压 |
| **live: BlenderKit Free** | ~22,900+ | 搜索加 `--live` 实时合并的免费写实/低模模型 | CC0 / Royalty-Free | **免 Key** 直下 `.glb` / `.blend` |
| **live: Sketchfab Free** | 实时全站免费区 | 搜索加 `--live` 实时检索最新 Sketchfab 免费可下载模型（早期 79.8 万已在 `objaverse` 免登录直下） | CC0 / CC-BY / CC-BY-NC | 免账号搜；历史 UID 自动走 Objaverse 免登录直下，最新模型配 `SKETCHFAB_API_TOKEN` 直下 `.glb` |
| **live: Poly Pizza** | ~10,600+ | 搜索加 `--live` 实时合并的低模（含原 Google Poly 归档） | **CC0 / CC-BY 3.0** | 配免费 `POLYPIZZA_API_KEY` 直下 `.glb` |

---

## 快速开始

### 1. 秒装全量 ~120 万索引（推荐，直接从 GitHub Releases 拉预构建索引包）

```bash
git clone https://github.com/runningg0301-prog/open3d-hub
cd open3d-hub
uv sync

# 方式 A（推荐）：从本仓库 GitHub Releases 下载预构建全量元数据包（~119.5 万资产，几十秒装完）
uv run open3d-hub build --from-release

# 方式 B：快速从上游直建轻量默认库（~13 万资产，约 35 秒）
uv run open3d-hub build

# 方式 C：从上游全部源重头重建完整 ~119.5 万索引（约 4–5 分钟）
uv run open3d-hub build --all
```

> 注：如果仓库处于 Private 状态，`--from-release` 会自动复用本机 `gh auth token` 或环境变量 `GITHUB_TOKEN` / `GH_TOKEN`。

### 2. 跨库检索与按需拉取模型

```bash
# 搜索高美学分、可商用、免登录直下的跑车模型，并同时合并 BlenderKit 实时结果
uv run open3d-hub search "sports car" --commercial-only --direct-only --min-aesthetic 5.5 --live

# 按需拉取任意模型（自动打包单文件 .glb 并追加 CREDITS.md）
uv run open3d-hub fetch polyhaven:Camera_01 ./my_assets --quality game
uv run open3d-hub fetch abo:B07TYTRH3B ./my_assets
uv run open3d-hub fetch smithsonian:ab7548109bfa506a ./my_assets
uv run open3d-hub fetch khronos:DamagedHelmet ./my_assets
uv run open3d-hub fetch objaverse:<uid> ./my_assets

# 批量拉取多个模型
uv run open3d-hub batch-fetch "wooden chair" ./chairs --source abo --commercial-only --limit 5

# 一键生成并打开本地交互式 3D 预览页
uv run open3d-hub preview ./my_assets/DamagedHelmet.glb --open

# 查看全量索引统计
uv run open3d-hub stats
```

### 3. 打包并发布新的索引快照（维护者命令）

```bash
uv run open3d-hub build --all
uv run open3d-hub pack ./open3d-hub-data-v0.2.0.zip --tag data-v0.2.0
gh release create data-v0.2.0 ./open3d-hub-data-v0.2.0.zip --title "Data Index v0.2.0"
```

---

## 接入 MCP（Claude Code / Codex / Cursor / Antigravity）

纯 Python 标准库实现，零额外运行时依赖，冷启动毫秒级：

```json
{
  "mcpServers": {
    "open3d-hub": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/open3d-hub",
        "open3d-hub",
        "mcp"
      ]
    }
  }
}
```

提供以下 MCP 工具：`search_assets`、`get_asset`、`fetch_asset`、`batch_fetch_assets`、`library_stats`、`build_index`（支持 `from_release=true` 或 `all=true`）。

---

## 环境变量（全部可选）

| 环境变量 | 用途 |
|---|---|
| `OPEN3D_HUB_HOME` | 自定义本地 SQLite 索引与元数据缓存目录（默认 macOS: `~/Library/Application Support/open3d-hub`，Linux: `~/.local/share/open3d-hub`） |
| `GITHUB_TOKEN` / `GH_TOKEN` | 私有仓库模式下供 `--from-release` 下载 GitHub Releases 索引包（未设置时自动尝试 `gh auth token`） |
| `HF_TOKEN` | 用于拉取 Hugging Face 门控数据集（如 `hssd/hssd-models`、`sapien-sim/PartNetMobility`） |
| `SKETCHFAB_API_TOKEN` | 用于在 `fetch sketchfab:<uid>` 下载 2023 年后新上传的 Sketchfab 免费模型（在 Sketchfab Settings → Password & API 免费获取；搜索无需 Token，已在 Objaverse 中的模型也自动免 Token 直下） |
| `POLYPIZZA_API_KEY` | 用于在 `--live` 搜索和 `fetch polypizza:*` 中访问 Poly Pizza（官网免费申请） |

---

## 协议与致谢

- 本项目代码采用 [MIT License](LICENSE)。
- 所有上游 3D 资产均保留各自原始协议，详细来源与致谢见 [NOTICE.md](NOTICE.md)。
