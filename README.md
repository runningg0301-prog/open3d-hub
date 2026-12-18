# Open3D Hub

**一站式开源 3D 资产聚合索引库、按需下载器与 MCP Server**  
*Unified open-source 3D asset catalog, on-demand fetcher, CLI, and zero-dependency MCP server.*

仓库里**不存放任何庞大的 3D 模型二进制文件**（整个 Git 仓库不到 300 KB），而是把主流开源 3D 模型库与学术数据集统一编目到本地 SQLite + FTS5 索引中；**需要哪个模型，再用一条命令或 MCP 工具直接按需从官方源拉取 `.glb` / `.zip`**，并自动维护 `CREDITS.md` 版权记录。

---

## 收录的数据源（18+ 开源 3D 库，默认 ~13 万 / 全量 ~60 万+ 资产）

### 1. 默认快速索引（`open3d-hub build`，约 30 秒建库，124,443 资产 / 105,887 模型）

| 分组 / 来源 | 约量级 | 内容特点 | 协议 | 获取方式 |
|---|---:|---|---|---|
| **sozai**（10 个子源） | ~47,472 | Poly Haven 写实精模/材质/HDRI、ambientCG、Mint AI 模型与微缩场景、KayKit / Polygonal Mind / Kenney / Quaternius 低模、Open Source Avatars (VRM)、NASA 航天器、Megascans 索引 | 多为 CC0（Megascans 为 Fab 标准协议） | 大部分一键直下 `.glb`（Poly Haven 自动打包单文件 `.glb`）；Kenney/Quaternius 走 `--local-dir` |
| **objaverse_lvis** | ~46,207 | Objaverse 1.0 LVIS 1,156 类带标签模型 | 混合 CC（商用前查原页） | 免登录直下 Hugging Face `.glb` |
| **abo**（Amazon Berkeley Objects） | ~7,953 | 写实 PBR 家具/商品，带真实米制尺寸 + TRELLIS 详细描述与美学评分 | **CC-BY 4.0**（可商用） | 免登录直下 AWS S3 `.glb` |
| **smithsonian**（史密森尼 3D） | 2,407 | 博物馆文物、化石、雕塑、航天器高精度扫描 | **CC0 1.0**（可商用） | 免登录直下官方 CDN `.glb` |
| **gso**（Google Scanned Objects） | 1,033 | 真实世界扫描日用品，物理尺寸精准 | **CC-BY 4.0**（可商用） | 免登录直下 Gazebo Fuel `.zip` 并自动解压 |
| **hssd**（HSSD-200） | 6,670 | 高真实感室内家具/物体，带 TRELLIS 描述与美学评分 | 学术/非商用（HF 门控） | 同意 HF 协议并设置 `HF_TOKEN` 后直下 `.glb` |
| **3dfuture**（阿里 3D-FUTURE） | 9,472 | 高精室内家具 CAD 模型（配套 3D-FRONT 可拆分房间） | 学术/非商用 | 官网同意协议下载后 `--local-dir` 提取 |
| **toys4k** | 3,229 | 物体/玩具网格数据集，带 TRELLIS 描述 | 学术/CC-BY | 下载官方归档后 `--local-dir` 提取 |

### 2. 超大规模扩展包（`open3d-hub build --all`，扩展到 ~600,000+ 带详细英文描述和美学评分的模型）

| 分组 | 约量级 | 说明 | 获取方式 |
|---|---:|---|---|
| **trellis_sketchfab** | ~168,000+ | TRELLIS-500K 精选高美学分 Sketchfab 模型（自动关联 Objaverse 1.0 路径） | 匹配 Objaverse 1.0 的免登录直下 HF `.glb` |
| **trellis_github** | ~300,000+ | TRELLIS-500K 精选 GitHub 开源 3D 文件（`.glb`/`.obj`/`.fbx`/`.blend`） | 自动转换 `raw.githubusercontent.com` 直下 |

### 3. 实时在线查询源（无需建库，搜索时加 `--live` 即刻合并）

| 来源 | 约量级 | 协议 | 认证要求 |
|---|---:|---|---|
| **BlenderKit Free** | ~22,900+ 免费模型 | CC0 / Royalty-Free | **免账号、免 Key**，直下 `.glb` / `.blend` |
| **Poly Pizza** | ~10,600+ 低模 | CC0 / CC-BY 3.0 | 免费注册设置 `POLYPIZZA_API_KEY`，直下 `.glb` |

---

## 快速开始

### 无需克隆，直接用 `uvx` 运行

```bash
# 1. 构建默认本地元数据索引（124,443 资产，不下载任何 3D 模型原文件）
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub build

# 如需同时索引 TRELLIS-500K 全部 ~60 万模型（会额外缓存约 500MB 元数据 CSV）：
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub build --all

# 2. 跨库搜索（支持商用过滤、直下过滤、美学评分、尺寸过滤、实时源合并）
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub search "wooden chair" --commercial-only --direct-only --live

# 3. 按需拉取任意一个模型（自动打包单文件 .glb + 追加 CREDITS.md）
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub fetch polyhaven:Camera_01 ./my_assets --quality game
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub fetch abo:B01N2PLWIL ./my_assets
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub fetch smithsonian:ab7548109bfa506a ./my_assets

# 4. 按关键词批量拉取多个模型
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub batch-fetch "office chair" ./chairs --source abo --limit 5

# 5. 一键生成并打开本地交互式 3D 预览页
uvx --from git+https://github.com/runningg0301-prog/open3d-hub open3d-hub preview ./my_assets/Camera_01_2k.glb --open
```

### 本地开发安装

```bash
git clone https://github.com/runningg0301-prog/open3d-hub
cd open3d-hub
uv sync --extra dev
uv run pytest
uv run open3d-hub build
uv run open3d-hub stats
```

---

## 接入 MCP（Claude Code / Codex / Cursor / Antigravity）

纯 Python 标准库实现，零额外运行时依赖，冷启动毫秒级：

```json
{
  "mcpServers": {
    "open3d-hub": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/runningg0301-prog/open3d-hub",
        "open3d-hub",
        "mcp"
      ]
    }
  }
}
```

提供以下 MCP 工具：
- `search_assets`：跨库全文检索 + 协议/尺寸/面数/美学评分过滤 + `include_live` 合并 BlenderKit/Poly Pizza
- `get_asset`：查看单资产完整元信息与下载地址
- `fetch_asset`：按需下载单个资产到指定目录并写 `CREDITS.md`
- `batch_fetch_assets`：按关键词批量下载多个模型
- `library_stats`：查看各来源资产统计
- `build_index`：构建或刷新本地索引（支持 `all=true` 开启 60 万级索引）

---

## 环境变量（全部可选）

| 环境变量 | 用途 |
|---|---|
| `OPEN3D_HUB_HOME` | 自定义本地 SQLite 索引与元数据缓存目录（默认 macOS: `~/Library/Application Support/open3d-hub`，Linux: `~/.local/share/open3d-hub`） |
| `HF_TOKEN` | 用于拉取 Hugging Face 门控数据集（如 `hssd/hssd-models`） |
| `POLYPIZZA_API_KEY` | 用于在 `--live` 搜索和 `fetch polypizza:*` 中访问 Poly Pizza（官网免费申请） |

---

## 协议与致谢

- 本项目代码采用 [MIT License](LICENSE)。
- 所有上游 3D 资产均保留各自原始协议，详细来源与致谢见 [NOTICE.md](NOTICE.md)。
