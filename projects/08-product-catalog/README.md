# 08 · Product Catalog: Protecting Small Data Changes

An engineering project by Jiayu Yan / 闫佳玉, built around the
**product-management topic** of a Java Web textbook example; no textbook code is copied.
No research results, production deployment, real users or measured business impact are claimed.

[Architecture brief / 双语简报](PROJECT.html) · [Source statement](PROVENANCE.md) ·
[Benchmark record](results/benchmark.json)

## Question and scope

Can a small catalog reject invalid money, stale edits, failed saves, damaged files
and abusive requests without silently changing its records? The implementation
provides create, search, edit and delete through a local browser interface and a
read-only JSON endpoint. SKU is unique and immutable during editing; names support
Unicode; prices use integer CNY cents; stock is a nonnegative integer. The initial
catalog is empty. Any example products entered for demonstration are synthetic.

The project covers HTTP input boundaries, rate limiting, checksummed file
persistence, crash recovery, optimistic concurrency and paginated search. It
deliberately uses **JDK HttpServer and a versioned TSV snapshot**, not JSP,
Servlet, JDBC or SSH. Avoiding downloaded dependencies (no Maven or Gradle) keeps
the exercise reproducible with only a JDK. There is no database/SQL claim.

## Run locally

Requires a full JDK 17 or newer (`java` and `javac` on PATH). No Maven, Python,
external server, database password or network download is needed.

From this project directory on Windows:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 test    # 23 test groups, about 8 s
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 bench   # rewrites results/benchmark.json, about 1 min
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 serve
```

The execution policy applies only to that PowerShell process. Alternatively,
compile directly; these commands also work in a POSIX shell:

```sh
mkdir build
javac --release 17 -encoding UTF-8 -d build src/Catalog.java src/CatalogServer.java test/CatalogTest.java bench/CatalogBench.java
java -cp build CatalogTest
java -cp build CatalogBench "<cpu name>" results/benchmark.json
java -cp build CatalogServer
```

If `build` already exists, skip `mkdir`. Open **http://127.0.0.1:8080** (use this
literal host, not `localhost`). Stop with Ctrl+C. Restarting restores
`data/catalog.tsv`; the entire local data directory is Git-ignored. An alternative
file and port can be passed as `java -cp build CatalogServer data/demo.tsv 8081`.
Use only one server per data file. Do not delete the lock file while running.

Try creating SKU `NOTE-1`, name `Notebook`, price `19.90`, stock `8`. Open the
catalog in two tabs. Save an edit in one tab, then submit the old form in the
other: the latter returns **409**, requiring a reload. Search matches name or SKU
case-insensitively. Delete is immediate and has no undo. The same search is
available as JSON, for example
`http://127.0.0.1:8080/api/products?q=note&sort=price&limit=20`.

**GitHub Pages hosts PROJECT.html only; it cannot run this Java backend.**
There is no browser simulation disguised as a running server.

## Design and boundaries

`CatalogServer` handles rate limiting, exact routes, form parsing and escaped
HTML/JSON. `Catalog` validates immutable records, checks versions and commits
snapshots. Each successful mutation increments a persistent global revision, so
deleting and recreating a SKU cannot make an old form valid again.

### Concurrency: serialized writers, lock-free readers

Writers are serialized by one monitor. The committed catalog is an immutable
`State` (sorted rows plus revision) held in a `volatile` field. A writer copies
the map, writes the snapshot and replaces the reference only after the rename
succeeds. A query reads the reference once, so rows, total and revision always
come from one committed state, and readers never wait for a writer's `fsync`.
Edits use optimistic concurrency: the client sends the version it read, and a
mismatch returns `Conflict` / HTTP 409 instead of overwriting. A file lock
excludes a second opener of the same file.

### Storage: checksummed snapshots and crash recovery

New snapshots use format `CATALOG-2`:

```text
CATALOG-2<TAB>revision<TAB>row count<TAB>SHA-256 of "revision<TAB>count\n" + rows
SKU<TAB>name<TAB>cents<TAB>stock<TAB>version
```

A write builds the candidate snapshot, writes and `fsync`s a temporary file named
`.<file>.<random>.tmp` in the same directory, then requests an atomic rename over
the catalog file. On POSIX systems the directory is also `fsync`ed; Windows does
not allow opening a directory this way, so that step is skipped there. Memory
changes only after the rename succeeds. Unsupported atomic moves fail rather than
silently use a weaker fallback.

On open, the catalog takes the lock, deletes only its own orphaned temporaries
(left by a killed writer), and verifies the header, row count, checksum, strict
UTF-8 and every row. Any mismatch fails startup and the file bytes are retained
for inspection. Legacy `CATALOG-1` files without a checksum still load; the next
successful write upgrades them to `CATALOG-2`.

This is a small file store, not an ACID database. Power-loss durability depends
on the OS and disk honoring `fsync`, and was not tested. Backup/restore and
multi-host coordination are not implemented. Do not manually edit storage while
the process is running.

### HTTP boundary

The server binds to IPv4 loopback, checks the Host header, uses an unpredictable
per-process form token, rejects foreign Origin headers and escapes stored text.
A token bucket shared by all clients allows bursts of 200 requests refilled at
100 per second; an empty bucket returns **429** with `Retry-After`. Form bodies
are limited to 8,192 bytes: a declared larger `Content-Length` is rejected with
413 before the body is read, and other bodies are capped while reading. Queries
are limited to 2,048 characters (414) and catalogs to 1,000 rows.

| Status | Meaning | State changed? |
|---|---|---|
| 303 | Save or delete committed | Yes |
| 400 | Invalid field, query bound, duplicate or (JSON only) unknown parameter | No |
| 403 | Wrong Host, foreign Origin or missing form token | No |
| 405 | Wrong method (`Allow` header set) | No |
| 409 | Stale form version or stale page revision | No |
| 413 / 414 / 415 | Body too large, query too long, not form-encoded | No |
| 429 | Rate limit; `Retry-After` in seconds | No |
| 503 | Snapshot could not be written | No |

`GET /api/products` accepts `q`, `sort`, `offset`, `limit` and `revision` and
returns `{"revision","total","offset","limit","items":[...]}`; strings escape
quotes, backslashes, control characters, `<`, `>` and `&`. Errors are returned as
`{"error":...,"status":...}`. No authentication, authorization, TLS, audit trail
or per-client limiting is provided. Do not expose the server through a proxy or
use it for sensitive records.
### Revision-checked pagination

Search accepts `q` (at most 200 Java characters), `sort=sku|price`,
`limit=1..100` (default 20), and `offset=0..1000`. Price order uses SKU as a
unique tie-breaker. Rows, total count and revision come from one snapshot;
returned page records are immutable. Previous/Next links preserve the filter,
sort, limit and revision. For example, start with `/?q=book&sort=price&limit=2`,
then follow the generated Next link.

A positive offset requires a nonnegative `revision`. Any committed create,
edit or delete invalidates old links with HTTP 409; a fresh search starts over.
Invalid query parameters return 400. An offset beyond the result count returns
an empty page. Rejected writes do not advance the revision. This detects change
instead of retaining historical snapshots; frequent writes may force restarts.
Revision is a consistency marker, not an authentication token.

Queries scan O(n) records and sort m matches in O(m log m); only up to `limit`
records are rendered. There is no index. Each write rewrites the whole snapshot
(O(n) bytes); the 1,000-product limit makes that tradeoff explicit.

## Actual verification

On 2026-11-12, Windows 10 / Temurin **21.0.12.1**, compilation with
`--release 17` and the dependency-free test runner produced (one full run; the
suite was run four times in total and passed each time):

```text
PASS exact money and invalid numeric formats
PASS CRUD, Unicode search, validation and restart
PASS stale edit, duplicate create and delete/recreate ABA
PASS two competing edits: exactly one commits
PASS second opener lock exclusion and lock release
PASS corrupt snapshots fail closed and retain bytes
PASS failed storage commit does not publish memory
PASS HTTP CRUD, escaping, conflict and method semantics
PASS HTTP CSRF, cross-origin, malformed and oversized requests
PASS pagination matches independent ordering oracle and survives restart
PASS query bounds and successful mutations invalidate traversal
PASS HTTP page links preserve filters and reject stale or invalid continuations
PASS strict form parsing
  info: rejected 228 damaged variants of a 114-byte snapshot
PASS snapshot v2 checksum rejects every truncation and bit flip; legacy v1 loads and upgrades
PASS interrupted commit before rename keeps disk, memory and directory unchanged
PASS orphaned temporaries from a killed writer are removed on open; other files kept
  info: 8 forced kills; in-flight write durable in 0; orphaned temporaries removed: 1
PASS separate JVM killed during writes recovers the acknowledged prefix
  info: 200 committed increments, 127 conflicts retried, 7342515 reader snapshots checked
PASS 8 writers with optimistic retry lose no update; readers see atomic snapshots
  info: 500 ops: 201 commits, 83 conflicts, 27 invalid inputs, 172 paged queries, 17 restarts
PASS randomized model test against a TreeMap oracle with restarts (seed 20261112)
PASS JSON API matches core query, escapes untrusted text and returns JSON errors
PASS token bucket refill on a fake clock; HTTP 429 with Retry-After and no state change
PASS form size boundary: 8192 bytes parsed, declared 8193+ rejected before reading
PASS 8 concurrent HTTP submissions of one stale form: exactly one 303, seven 409
RESULT: 23 tests passed, 0 failed
```

What the new groups do:

- **Corruption:** every prefix and every single-bit flip of a committed snapshot
  is written back and must fail to open with its bytes unchanged.
- **Process kill:** a child JVM commits one write per loop and prints `ACK n`
  after each commit. The parent force-kills it (`destroyForcibly`, which is
  TerminateProcess on Windows) after a seeded random target, then reopens the
  file. The recovered revision must equal the last acknowledgement or exceed it
  by one (a commit that finished before its ACK was printed), and the row must
  match the revision. In these runs the second case was never observed, and one
  of the four runs found and removed an orphaned temporary file.
- **Fault injection:** a package-private hook fails between `fsync` and rename.
- **Stress:** the count of retried conflicts (115 to 127 across runs) and reader
  snapshots (7.3 to 48.5 million) varies with scheduling; the invariants do not.
- **Model test:** the seeded random sequence is deterministic, so the outcome
  counts are identical on every run.

Tests use temporary directories and actual loopback HTTP requests, not mocked
responses. A forced process kill is not a power failure: data already handed to
the OS survives a process kill even without `fsync`, so these tests do not prove
power-loss durability. JDK 17 runtime, Linux/macOS and production load were not
tested. The brief was checked in headless Edge at 320, 375, 768 and 1280 px
widths for horizontal overflow. No workflow was added, modified or invoked.

## Local benchmark

`run.ps1 bench` runs `bench/CatalogBench.java` and writes
[results/benchmark.json](results/benchmark.json). Recorded run: 2026-11-12,
Intel Core i5-9400 (6 logical processors), Windows 10, Temurin 21.0.12.1,
temporary directory on the system drive, other applications running.

| Operation | n | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| Durable create, catalog growing 0 to 1,000 rows | 1,000 | 3.18 ms | 12.13 ms | 41.87 ms |
| Durable update at 1,000 rows (36,795-byte file) | 200 | 4.24 ms | 21.37 ms | 37.49 ms |
| Query all 1,000 rows, price sort, page of 20 | 5,000 | 0.154 ms | 0.258 ms | 0.953 ms |
| Same query during continuous commits (219 commits) | 5,000 | 0.157 ms | 0.251 ms | 0.700 ms |
| HTTP `GET /api/products`, sequential keep-alive | 2,000 | 1.39 ms | 3.35 ms | 8.31 ms |

Full-scan query throughput was 7,530/s with 1 thread, 13,912/s with 2, 25,199/s
with 4 and 28,762/s with 6. Saves are dominated by `fsync` and the whole-file
rewrite. These figures describe one run on one machine; they are not capacity
claims, and a rerun overwrites the JSON with new measurements.

## 中文说明

本项目由闫佳玉完成，主题来自教材第 5 章商品管理示例。
教材源代码、数据库配置及压缩包均未转载；不宣称有真实用户、实习业务数据
或研究成果。第 13 章会员管理未采用。AI 工具用于编程辅助与英文润色；全部代码、结果与结论均经作者本人审核与验证。

实现覆盖商品增删改查、金额与库存校验、文件持久化、乐观锁并发冲突、分页及
HTTP 边界。本轮升级：

- 快照格式升级为 `CATALOG-2`，头部记录行数和 SHA-256；旧格式可读取并在下次写入时升级。
  启动时清理本文件遗留的临时文件，校验失败则拒绝启动并保留原文件。
- 读路径改为不可变快照加 `volatile` 引用，读取无需加锁，不等待写入的 fsync。
- 新增令牌桶限流（429 + Retry-After）、声明体积超限时提前返回 413，以及只读 JSON 接口。
- 新增 10 组测试，共 23 组在本机运行四次均全部通过：228 个截断或单比特翻转的快照全部被拒绝；
  子 JVM 写入中被强制结束 8 次，均恢复到已确认版本；8 线程乐观锁自增无丢失更新；
  固定种子 500 步随机操作与 TreeMap 模型一致；8 个并发 HTTP 旧表单提交恰好 1 个成功。
- 本机基准（i5-9400，Windows 10，Temurin 21）：持久化保存中位数 3.18 ms，1000 行查询中位数
  0.154 ms，持续写入时查询延迟基本不变。仅为单机单次测量，不代表生产容量。

强制结束进程不等同于断电；未验证断电持久性、JDK 17 运行时、Linux/macOS 或生产负载。
静态简报不能执行 Java 服务。详细来源说明见 [PROVENANCE.md](PROVENANCE.md)。