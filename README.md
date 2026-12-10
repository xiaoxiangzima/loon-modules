# loon-sync

把自己的 GitHub 仓库变成「Surge 模块 → Loon 插件」的自动流水线：定时拉上游 `.sgmodule`、转换成 `.plugin`、静态校验、自动提交。你在 Loon 里只需要填一次远程 URL，之后上游更新，Loon 里的插件跟着更新。

## 一次性搭建（约 5 分钟）

1. 在 GitHub 新建一个仓库（public 或 private 都行，private 要用带 token 的 raw 方式导入，麻烦，建议 public）。
2. 把本目录所有文件推到仓库根目录，保留 `.github/workflows/sync.yml`。
3. 打开仓库 **Settings → Actions → General**，把 *Workflow permissions* 设为 **Read and write permissions**（否则提交会失败）。
4. 打开 **Actions** 标签，左侧选「同步上游 Surge 模块并转 Loon」，点 **Run workflow** 手动跑一次。
5. 跑完后仓库里会多出 `loon/` 目录，`INDEX.md` 里列着所有已转换插件。

## 加模块

编辑 `modules.txt`，一行一个：

```
输出名|上游地址
中国电信|https://son.zhiaon.top/m/chinatelecom.sgmodule
```

第二列必须是能直接下载到源码的地址。加完提交，等第二天定时任务，或者手动 Run 一次。

**优先找作者的 Loon 原生文件**（`.lpx` 或含 `request if ... then reject(...)` 新语法的文件）。这类文件转换器会原样透传，只把 `raw.githubusercontent.com` 换成镜像，不做任何语法改写——比从 Surge 模块转出来的更可靠。比如奶思（fmz200）的仓库：

```
ChinaTelecom|https://raw.githubusercontent.com/fmz200/wool_scripts/main/Loon/plugin/split/partZ/ChinaTelecom.lpx
```

只有找不到 Loon 原生版时，才退回转 `.sgmodule`。

## 在 Loon 里导入

拿到仓库地址后，插件 URL 是：

```
https://raw.githubusercontent.com/<你的用户名>/<仓库名>/main/loon/<输出名>.plugin
```

如果是新仓库，默认分支可能是 `master`，按实际情况改。

国内的网络直连 `raw.githubusercontent.com` 基本不通，两种更稳的写法：

```
https://gh-proxy.com/https://raw.githubusercontent.com/<用户名>/<仓库>/main/loon/中国电信.plugin
https://fastly.jsdelivr.net/gh/<用户名>/<仓库>@main/loon/中国电信.plugin
```

在 Loon「配置 → 插件 → 添加插件」，URL 栏粘贴上面的地址即可。也可以做成快捷链接：

```
loon://import?plugin=https%3A%2F%2Fgh-proxy.com%2Fhttps%3A%2F%2Fraw.githubusercontent.com%2F...
```

（把整条 URL 做 URL 编码后拼在后面。）

## 脚本和图标

很多 Surge 模块的 `script-path`、`#!icon` 指向 `raw.githubusercontent.com`，在国内装上也跑不起来。转换器默认自动加 `gh-proxy.com` 前缀。想保留原样：

```bash
MIRROR=off python3 convert.py modules.txt loon
```

## 转换能力与边界

遇到 `.lpx` 或含新语法的文件：原样透传，只替换镜像域名。

从 Surge `.sgmodule` 转换时，能自动处理：

- `[URL Rewrite]` → `[Rewrite]`，去掉 Surge 的 `- ` 连接符
- `[Map Local]`：`tiny-gif` → `reject-img`，JSON → `reject-dict`，数组 → `reject-array`，其他 → `reject-200`
- `[Script]`：`type=` → `http-response/http-request`，`requires-body` / `binary-body-mode` / `timeout` 保留，`engine`、`script-update-interval`、`max-size` 去掉
- `#!arguments` → `[Argument]`：0/1 变 switch，`jsc/webview` 等变 input
- `{{{参数}}}` 形式的脚本参数 → `argument=[{参数}]`
- `[MITM]` 去掉 `%APPEND%`，多行合并
- 规则里的 `pre-matching` 去掉、`REJECT-NO-DROP` → `REJECT`、`REJECT-TINYGIF` → `REJECT-IMG`

会退化、必须人工看的（每个插件旁边都会生成 `*.conversion.md` 逐条列出）：

- **Map Local 里的自定义内容**：Loon 没有本地文件映射，只能返回空 body，个别接口可能因此白屏
- **Surge 专有的 `[Body Rewrite]`、`[Header Rewrite]`**：直接丢弃
- **脚本里用了 Surge 专有 API**（`$httpClient` 之外的 `$utils`、`$persistentStore` 写法差异小，但 `$done({response:{...}})` 的 Surge 字段名不同）：脚本能加载，但可能不生效
- **`pattern` 里带 `{{{参数}}}`**：Loon 不支持，转换器会原样保留并在报告里标红，需要手工改死
- **`max-size`**：Loon 脚本语法里没有这个参数，大 body 的接口可能不触发

## 本地跑（不依赖 GitHub）

macOS / Linux / Windows（Git Bash）都行，只要装了 Python 3.8+：

```bash
python3 convert.py modules.txt loon
python3 verify.py loon
```

`verify.py` 会检查：段落合法性、Surge 残留、每条正则能否编译（新旧两种 Rewrite 语法都认）、新语法动作是否合法（`reject(404)` / `reject_img(200)` 等）、脚本参数是否都在 `[Argument]` 里声明、MITM 是否为空。有任何错误返回非 0，所以它能直接当 CI 门禁。
