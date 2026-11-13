# Source, rights and authorship

## Topic source

The topic comes from a Java Web textbook archive named
`JavaWeb编程技术(3)程序源码(1).zip`. Its chapter05 entry names
(`addProduct.jsp`, `displayAllProduct.jsp`, `ProductDeleteServlet.java`,
`ProductQueryServlet.java`, `Product.java`) describe a JSP/Servlet/JDBC
product-management example. Chapter13 (SSH member management) was not adapted.

The textbook author, publisher, edition and redistribution license have not been
established. No textbook source contents were copied into this project.
No original archive, JAR, JSP, database configuration, password or membership
data is included. Only the general product-management topic was selected.
Repository MIT terms apply to the new implementation, not to the external
textbook materials.

## Authorship and evidence

- **Author:** 闫佳玉 / Jiayu Yan. AI tools were used for coding support and
  English editing; the author reviewed and verified all code, results and conclusions.
- **Not claimed:** original research, real customer use or production business impact.

All sample inputs in tests and documentation were created for this exercise.
They do not represent collected users, sales or inventory records. Test evidence
and its limits are recorded in README.md, separately from hosting status.

The 2026-11-12 upgrade (checksummed CATALOG-2 snapshots, crash-recovery and
process-kill tests, lock-free reads, rate limiting, JSON endpoint, randomized model
tests and the local benchmark) is also new code written for this project; it was
developed with AI coding support and reviewed by the author. Benchmark figures in
`results/benchmark.json` were measured on the author's machine, not taken from any
external source.

## 技术与署名边界

教材提供的是选题背景，不是可任意转载的源码授权。当前采用新写的 JDK HTTP
服务和文件快照，不宣称复刻 JSP/Servlet/JDBC 或 SSH 技术栈。
2026-11-12 的升级（校验和快照、崩溃恢复与并发测试、限流、JSON 接口和本机基准）同样为新写代码，基准数据为本机实测。
作者：闫佳玉。AI 工具用于编程辅助与英文润色；全部代码、结果与结论均经作者本人审核与验证。
