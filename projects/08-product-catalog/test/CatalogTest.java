import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.regex.Pattern;

/** Dependency-free failure-oriented tests; checks run without Java -ea. */
public final class CatalogTest {
    private static int passed;
    private static void check(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }
    interface Action { void run() throws Exception; }
    private static void rejects(Class<? extends Throwable> type, Action action) throws Exception {
        try { action.run(); } catch (Throwable e) {
            if (type.isInstance(e)) return;
            throw new AssertionError("Expected " + type + ", got " + e, e);
        }
        throw new AssertionError("Expected " + type);
    }
    private static void test(String name, Action action) throws Exception {
        action.run(); passed++; System.out.println("PASS " + name);
    }
    private static HttpResponse<String> request(HttpClient client, String base, String path,
                                               String method, String body, String origin) throws Exception {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(base + path));
        if (origin != null) b.header("Origin", origin);
        if (method.equals("POST")) b.header("Content-Type", "application/x-www-form-urlencoded");
        return client.send(b.method(method, HttpRequest.BodyPublishers.ofString(body)).build(),
                HttpResponse.BodyHandlers.ofString());
    }
    private static void info(String message) { System.out.println("  info: " + message); }
    /** Child process for the kill test: commits one write per loop and acknowledges it on stdout. */
    private static void crashChild(Path file) throws Exception {
        try (Catalog c = new Catalog(file)) {
            for (long version = 0; ; version = c.revision()) {
                c.save("K", "Write " + (version + 1), "1", (int) (version + 1), version);
                System.out.println("ACK " + c.revision());
                System.out.flush();
            }
        }
    }
    public static void main(String[] args) throws Exception {
        if (args.length == 2 && args[0].equals("crash-child")) { crashChild(Path.of(args[1])); return; }        Path dir = Files.createTempDirectory("catalog-test-");
        try {
            test("exact money and invalid numeric formats", () -> {
                check(Catalog.price("0.29") == 29 && Catalog.price("1000000.00") == 100000000, "exact cents");
                for (String bad : List.of("-1", "NaN", "1e2", "0.001", "1000000.01", "", " 1"))
                    rejects(IllegalArgumentException.class, () -> Catalog.price(bad));
            });
            test("CRUD, Unicode search, validation and restart", () -> {
                Path file = dir.resolve("crud.tsv");
                try (Catalog c = new Catalog(file)) {
                    c.save("BOOK-1", "教材 <sample>", "19.90", 8, 0);
                    check(c.list("教材").size() == 1 && c.list("book").size() == 1, "search");
                    c.save("BOOK-1", "Notebook", "20.01", 9, 1);
                    rejects(IllegalArgumentException.class, () -> c.save("BAD", "x\ty", "1", 0, 0));
                    rejects(IllegalArgumentException.class, () -> c.save("BAD", "x", "1", -1, 0));
                    check(c.list("").size() == 1, "invalid inputs changed state");
                }
                try (Catalog c = new Catalog(file)) {
                    check(c.list("").get(0).cents() == 2001, "restart money");
                    c.delete("BOOK-1", 2);
                }
                try (Catalog c = new Catalog(file)) { check(c.list("").isEmpty(), "delete restart"); }
            });
            test("stale edit, duplicate create and delete/recreate ABA", () -> {
                try (Catalog c = new Catalog(dir.resolve("version.tsv"))) {
                    c.save("A", "First", "1", 0, 0);
                    rejects(Catalog.Conflict.class, () -> c.save("A", "Duplicate", "1", 0, 0));
                    c.save("A", "Second", "2", 0, 1);
                    rejects(Catalog.Conflict.class, () -> c.delete("A", 1));
                    c.delete("A", 2);
                    c.save("A", "Recreated", "3", 0, 0);
                    rejects(Catalog.Conflict.class, () -> c.save("A", "Stale", "1", 0, 1));
                    check(c.list("").get(0).name().equals("Recreated"), "stale overwrite");
                }
            });
            test("two competing edits: exactly one commits", () -> {
                try (Catalog c = new Catalog(dir.resolve("race.tsv"))) {
                    c.save("A", "Before", "1", 0, 0);
                    ExecutorService pool = Executors.newFixedThreadPool(2);
                    CountDownLatch gate = new CountDownLatch(1);
                    Callable<Boolean> edit = () -> {
                        gate.await();
                        try { c.save("A", "After", "2", 1, 1); return true; }
                        catch (Catalog.Conflict e) { return false; }
                    };
                    try {
                        Future<Boolean> a = pool.submit(edit), b = pool.submit(edit);
                        gate.countDown();
                        check(a.get() ^ b.get(), "lost update");
                    } finally { pool.shutdownNow(); }
                }
            });
            test("second opener lock exclusion and lock release", () -> {
                Path file = dir.resolve("lock.tsv");
                try (Catalog c = new Catalog(file)) {
                    rejects(java.nio.channels.OverlappingFileLockException.class, () -> new Catalog(file));
                }
                try (Catalog c = new Catalog(file)) { check(c.list("").isEmpty(), "lock release"); }
            });
            test("corrupt snapshots fail closed and retain bytes", () -> {
                Path file = dir.resolve("corrupt.tsv");
                for (String bad : List.of("", "CATALOG-1\t1\nA\tName\t-1\t0\t1\n",
                        "CATALOG-1\t1\nA\tName\t1\t0\t1\nA\tName\t1\t0\t1\n")) {
                    Files.writeString(file, bad);
                    rejects(IOException.class, () -> new Catalog(file));
                    check(Files.readString(file).equals(bad), "corrupt file overwritten");
                }
            });
            test("failed storage commit does not publish memory", () -> {
                Path file = dir.resolve("failure.tsv");
                try (Catalog c = new Catalog(file)) {
                    Files.createDirectory(file);
                    Files.writeString(file.resolve("blocker"), "force move failure");
                    rejects(IOException.class, () -> c.save("A", "Not committed", "1", 0, 0));
                    check(c.list("").isEmpty(), "memory published before disk");
                }
            });
            test("HTTP CRUD, escaping, conflict and method semantics", () -> {
                try (Catalog c = new Catalog(dir.resolve("http.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    var page = request(client, base, "/", "GET", "", null);
                    var matcher = Pattern.compile("name='token' value='([^']+)'").matcher(page.body());
                    check(page.statusCode() == 200 && matcher.find(), "render/token");
                    String fields = "token=" + matcher.group(1) + "&sku=A&name=%3Cscript%3E&price=0.29&stock=2&version=0";
                    check(request(client, base, "/save", "POST", "token=" + matcher.group(1) + "&version=0", base)
                            .statusCode() == 400, "missing SKU");
                    var wrongType = client.send(HttpRequest.newBuilder(URI.create(base + "/save"))
                            .POST(HttpRequest.BodyPublishers.ofString(fields)).build(), HttpResponse.BodyHandlers.ofString());
                    check(wrongType.statusCode() == 415, "content type");
                    check(page.headers().firstValue("Content-Security-Policy").orElse("").contains("frame-ancestors 'none'"),
                            "CSP");
                    check(request(client, base, "/save", "POST", fields, base).statusCode() == 303, "create");
                    check(request(client, base, "/save", "POST", fields, base).statusCode() == 409, "conflict");
                    String html = request(client, base, "/?q=A", "GET", "", null).body();
                    check(html.contains("&lt;script&gt;") && !html.contains("<script>"), "stored XSS");
                    check(request(client, base, "/delete", "GET", "", null).statusCode() == 405, "GET mutation");
                    check(request(client, base, "/unknown", "GET", "", null).statusCode() == 404, "routing");
                    check(request(client, base, "/save", "POST", fields.replace("version=0", "version=1"), base)
                            .statusCode() == 303, "update");
                    check(request(client, base, "/delete", "POST", fields.replace("version=0", "version=2"), base)
                            .statusCode() == 303 && c.list("").isEmpty(), "delete");
                }
            });
            test("HTTP CSRF, cross-origin, malformed and oversized requests", () -> {
                try (Catalog c = new Catalog(dir.resolve("security.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    check(request(client, base, "/save", "POST", "sku=A", null).statusCode() == 403, "token");
                    check(request(client, base, "/save", "POST", "", "https://example.com").statusCode() == 403, "origin");
                    check(request(client, base, "/save", "POST", "x".repeat(8193), null).statusCode() == 413, "size");
                    check(request(client, base, "/?q=A&q=B", "GET", "", null).statusCode() == 400, "duplicate query");
                    check(request(client, base, "/save", "POST", "q=%ZZ", null).statusCode() == 400, "malformed form");
                    check(c.list("").isEmpty(), "rejected requests mutated state");
                }
            });
            test("pagination matches independent ordering oracle and survives restart", () -> {
                Path file = dir.resolve("pages.tsv");
                List<Catalog.Product> expected = new ArrayList<>();
                try (Catalog c = new Catalog(file)) {
                    Random random = new Random(20261103);
                    for (int i = 0; i < 37; i++) {
                        String sku = String.format(Locale.ROOT, "P-%03d", i);
                        String name = i % 2 == 0 ? "书 & Paper" : "Other";
                        int price = random.nextInt(4);
                        c.save(sku, name, "" + price, i, 0);
                        if (i % 2 == 0) expected.add(new Catalog.Product(sku, name, price * 100L, i, i + 1));
                    }
                }
                expected.sort(Comparator.comparingLong(Catalog.Product::cents).thenComparing(Catalog.Product::sku));
                try (Catalog c = new Catalog(file)) {
                    List<Catalog.Product> actual = new ArrayList<>();
                    Catalog.Page first = c.query("书 &", "price", 0, 3, -1);
                    for (int offset = 0; offset < first.total(); offset += 3) {
                        Catalog.Page page = c.query("书 &", "price", offset, 3, first.revision());
                        check(page.total() == expected.size() && page.items().size() <= 3, "page bounds/count");
                        actual.addAll(page.items());
                    }
                    check(actual.equals(expected), "missing, duplicate or misordered rows");
                    check(first.revision() == 37, "revision after restart");
                    rejects(UnsupportedOperationException.class, () -> first.items().clear());
                    check(c.query("absent", "sku", 0, 20, -1).total() == 0, "no matches");
                    check(c.query("", "sku", 1000, 100, -1).items().isEmpty(), "beyond end");
                    check(c.query("p-00", "sku", 0, 100, -1).total() == 10, "case insensitive SKU");
                }
            });
            test("query bounds and successful mutations invalidate traversal", () -> {
                try (Catalog c = new Catalog(dir.resolve("query-validation.tsv"))) {
                    c.save("A", "First", "1", 0, 0);
                    long revision = c.query("", "sku", 0, 1, -1).revision();
                    rejects(IllegalArgumentException.class, () -> c.query("", "sku", -1, 1, -1));
                    rejects(IllegalArgumentException.class, () -> c.query("", "sku", 1001, 1, -1));
                    for (int limit : new int[]{0, 101, Integer.MAX_VALUE})
                        rejects(IllegalArgumentException.class, () -> c.query("", "sku", 0, limit, -1));
                    rejects(IllegalArgumentException.class, () -> c.query("", "unknown", 0, 1, -1));
                    rejects(IllegalArgumentException.class, () -> c.query("x".repeat(201), "sku", 0, 1, -1));
                    rejects(IllegalArgumentException.class, () -> c.query("", "sku", 0, 1, -2));
                    rejects(IllegalArgumentException.class, () -> c.save("B", "Bad", "-1", 0, 0));
                    check(c.query("", "sku", 0, 1, revision).total() == 1, "rejected write invalidates page");
                    c.save("A", "Edited", "2", 0, 1);
                    rejects(Catalog.Conflict.class, () -> c.query("", "sku", 0, 1, revision));
                    c.delete("A", 2);
                    rejects(Catalog.Conflict.class, () -> c.query("", "sku", 0, 1, 2));
                    c.save("A", "Recreated", "3", 0, 0);
                    rejects(Catalog.Conflict.class, () -> c.query("", "sku", 0, 1, 3));
                }
            });
            test("HTTP page links preserve filters and reject stale or invalid continuations", () -> {
                try (Catalog c = new Catalog(dir.resolve("http-pages.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    c.save("A", "书 & <one>", "2", 0, 0);
                    c.save("B", "书 & two", "1", 0, 0);
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    String start = "/?q=%E4%B9%A6+%26&sort=price&limit=1";
                    var first = request(client, base, start, "GET", "", null);
                    check(first.statusCode() == 200 && first.body().contains("<h3>B")
                            && !first.body().contains("<h3>A"), "bounded sorted render");
                    var link = Pattern.compile("href='([^']+)'>Next").matcher(first.body());
                    check(link.find(), "next link missing");
                    String next = link.group(1).replace("&amp;", "&");
                    var second = request(client, base, next, "GET", "", null);
                    check(second.statusCode() == 200 && second.body().contains("<h3>A")
                            && second.body().contains("&lt;one&gt;") && !second.body().contains(">Next</a>"), "last page");
                    for (String bad : List.of("?offset=1", "?limit=101", "?offset=2147483648",
                            "?sort=bad", "?revision=-2", "?limit=1&limit=2"))
                        check(request(client, base, "/" + bad, "GET", "", null).statusCode() == 400, bad);
                    c.save("C", "书 & three", "0", 0, 0);
                    check(request(client, base, next, "GET", "", null).statusCode() == 409, "stale page");
                    check(request(client, base, start, "GET", "", null).statusCode() == 200, "fresh search");
                }
            });
            test("strict form parsing", () -> {
                rejects(IllegalArgumentException.class, () -> CatalogServer.form("sku=A&sku=B"));
                rejects(IllegalArgumentException.class, () -> CatalogServer.form("q=%ZZ"));
                rejects(IllegalArgumentException.class, () -> CatalogServer.form("q"));
                check(CatalogServer.form("q=%E4%B9%A6").get("q").equals("书"), "UTF-8");
            });
            test("snapshot v2 checksum rejects every truncation and bit flip; legacy v1 loads and upgrades", () -> {
                Path file = dir.resolve("format.tsv");
                try (Catalog c = new Catalog(file)) {
                    c.save("A", "Alpha", "1.50", 3, 0);
                    c.save("B", "Beta 书", "2", 4, 0);
                }
                byte[] good = Files.readAllBytes(file);
                check(new String(good, StandardCharsets.UTF_8).startsWith("CATALOG-2\t2\t2\t"), "v2 header");
                int rejected = 0;
                for (int cut = 0; cut < good.length; cut++) {
                    byte[] torn = Arrays.copyOf(good, cut);
                    Files.write(file, torn);
                    rejects(IOException.class, () -> new Catalog(file));
                    check(Arrays.equals(Files.readAllBytes(file), torn), "torn bytes overwritten");
                    rejected++;
                }
                for (int i = 0; i < good.length; i++) {
                    byte[] flipped = good.clone();
                    flipped[i] ^= 1;
                    Files.write(file, flipped);
                    rejects(IOException.class, () -> new Catalog(file));
                    rejected++;
                }
                info("rejected " + rejected + " damaged variants of a " + good.length + "-byte snapshot");
                Files.write(file, good);
                try (Catalog c = new Catalog(file)) { check(c.revision() == 2 && c.size() == 2, "restored"); }
                Files.writeString(file, "CATALOG-1\t5\nOLD-1\tLegacy\t100\t1\t5\n");
                try (Catalog c = new Catalog(file)) {
                    check(c.loadedFormat().equals("CATALOG-1") && c.revision() == 5, "legacy load");
                    c.save("OLD-1", "Upgraded", "1", 1, 5);
                }
                try (Catalog c = new Catalog(file)) {
                    check(c.loadedFormat().equals("CATALOG-2") && c.get("OLD-1").orElseThrow().version() == 6, "upgrade");
                }
                for (String bad : List.of("CATALOG-1\t1\nA\tN\t1\t0\t1\n\n", "CATALOG-1\t1\nA\tN\t1\t0\t1"))
                    rejects(IOException.class, () -> Catalog.decode(bad.getBytes(StandardCharsets.UTF_8)));
                rejects(IOException.class, () -> Catalog.decode(new byte[]{'C', (byte) 0xC3, '\n'}));
            });
            test("interrupted commit before rename keeps disk, memory and directory unchanged", () -> {
                Path sub = Files.createDirectory(dir.resolve("interrupt"));
                Path file = sub.resolve("cat.tsv");
                try (Catalog c = new Catalog(file)) {
                    c.save("A", "Kept", "1", 1, 0);
                    byte[] before = Files.readAllBytes(file);
                    c.commitHook(t -> { throw new IOException("simulated crash before rename"); });
                    rejects(IOException.class, () -> c.save("A", "Lost", "2", 2, 1));
                    rejects(IOException.class, () -> c.delete("A", 1));
                    check(Arrays.equals(before, Files.readAllBytes(file)), "disk changed");
                    check(c.revision() == 1 && c.get("A").orElseThrow().name().equals("Kept"), "memory published");
                    try (var s = Files.list(sub)) { check(s.count() == 2, "temporary file leaked"); }
                    c.commitHook(null);
                    c.save("A", "Next", "2", 2, 1);
                    check(c.revision() == 2, "recovered writer");
                }
            });
            test("orphaned temporaries from a killed writer are removed on open; other files kept", () -> {
                Path sub = Files.createDirectory(dir.resolve("orphans"));
                Files.writeString(sub.resolve(".cat.tsv.123.tmp"), "partial");
                Files.writeString(sub.resolve(".cat.tsv.456.tmp"), "");
                Files.writeString(sub.resolve(".other.tsv.1.tmp"), "belongs to another catalog");
                Files.writeString(sub.resolve("cat.tsv.backup"), "user file");
                try (Catalog c = new Catalog(sub.resolve("cat.tsv"))) {
                    check(c.removedTempFiles() == 2, "orphans removed: " + c.removedTempFiles());
                }
                check(Files.exists(sub.resolve(".other.tsv.1.tmp")) && Files.exists(sub.resolve("cat.tsv.backup")),
                        "foreign files deleted");
            });
            test("separate JVM killed during writes recovers the acknowledged prefix", () -> {
                Random random = new Random(20261112);
                String javaBin = ProcessHandle.current().info().command().orElse("java");
                int inFlightCommitted = 0, orphans = 0, rounds = 8;
                for (int round = 0; round < rounds; round++) {
                    Path file = dir.resolve("crash-" + round + ".tsv");
                    int target = 5 + random.nextInt(40);
                    Process child = new ProcessBuilder(javaBin, "-cp", System.getProperty("java.class.path"),
                            "CatalogTest", "crash-child", file.toString()).redirectErrorStream(true).start();
                    long maxAck = 0;
                    try (BufferedReader out = new BufferedReader(
                            new InputStreamReader(child.getInputStream(), StandardCharsets.UTF_8))) {
                        for (String line; (line = out.readLine()) != null; ) {
                            if (!line.startsWith("ACK ")) throw new AssertionError("child: " + line);
                            maxAck = Math.max(maxAck, Long.parseLong(line.substring(4)));
                            if (maxAck >= target && child.isAlive()) child.destroyForcibly();
                        }
                    }
                    check(child.waitFor(30, TimeUnit.SECONDS) && child.exitValue() != 0, "child was not killed");
                    try (Catalog c = new Catalog(file)) {
                        long r = c.revision();
                        check(r == maxAck || r == maxAck + 1, "revision " + r + " vs ack " + maxAck);
                        check(c.get("K").orElseThrow().stock() == r && c.get("K").orElseThrow().version() == r,
                                "row does not match revision");
                        if (r == maxAck + 1) inFlightCommitted++;
                        orphans += c.removedTempFiles();
                    }
                }
                info(rounds + " forced kills; in-flight write durable in " + inFlightCommitted
                        + "; orphaned temporaries removed: " + orphans);
            });            test("8 writers with optimistic retry lose no update; readers see atomic snapshots", () -> {
                try (Catalog c = new Catalog(dir.resolve("stress.tsv"))) {
                    for (int i = 0; i < 4; i++) c.save("C-" + i, "Counter " + i, "1", 0, 0);
                    long base = c.revision();
                    int writers = 8, perWriter = 25;
                    AtomicInteger conflicts = new AtomicInteger(), snapshots = new AtomicInteger();
                    AtomicBoolean done = new AtomicBoolean();
                    ExecutorService pool = Executors.newFixedThreadPool(writers + 2);
                    CountDownLatch gate = new CountDownLatch(1);
                    List<Future<?>> futures = new ArrayList<>();
                    try {
                        for (int w = 0; w < writers; w++) {
                            Random r = new Random(1000 + w);
                            futures.add(pool.submit(() -> {
                                gate.await();
                                for (int ok = 0; ok < perWriter; ) {
                                    String sku = "C-" + r.nextInt(4);
                                    Catalog.Product p = c.get(sku).orElseThrow();
                                    try { c.save(sku, p.name(), "1", p.stock() + 1, p.version()); ok++; }
                                    catch (Catalog.Conflict e) { conflicts.incrementAndGet(); }
                                }
                                return null;
                            }));
                        }
                        for (int k = 0; k < 2; k++) futures.add(pool.submit(() -> {
                            gate.await();
                            while (!done.get()) {
                                Catalog.Page page = c.query("C-", "sku", 0, 100, -1);
                                long sum = page.items().stream().mapToLong(Catalog.Product::stock).sum();
                                if (sum != page.revision() - base) throw new AssertionError("torn snapshot");
                                snapshots.incrementAndGet();
                            }
                            return null;
                        }));
                        gate.countDown();
                        for (int i = 0; i < writers; i++) futures.get(i).get(120, TimeUnit.SECONDS);
                        done.set(true);
                        for (Future<?> f : futures) f.get(10, TimeUnit.SECONDS);
                    } finally { pool.shutdownNow(); }
                    long sum = c.list("C-").stream().mapToLong(Catalog.Product::stock).sum();
                    check(sum == writers * perWriter && c.revision() == base + writers * perWriter, "lost update");
                    info(writers * perWriter + " committed increments, " + conflicts.get()
                            + " conflicts retried, " + snapshots.get() + " reader snapshots checked");
                }
            });
            test("randomized model test against a TreeMap oracle with restarts (seed 20261112)", () -> {
                Path file = dir.resolve("model.tsv");
                Random r = new Random(20261112);
                TreeMap<String, Catalog.Product> model = new TreeMap<>();
                long rev = 0;
                int[] outcome = new int[5]; // ok, conflict, invalid, queries, restarts
                List<String> names = List.of("Pen", "书 & Paper", "<b>Bold</b>", "Café", "Notebook A5", "pen refill");
                List<String> badPrices = List.of("-1", "1.234", "1e3", "", "1000000.01");
                Catalog c = new Catalog(file);
                try {
                    for (int op = 0; op < 500; op++) {
                        int kind = r.nextInt(100);
                        String sku = "R-" + r.nextInt(25);
                        Catalog.Product old = model.get(sku);
                        long current = old == null ? 0 : old.version();
                        if (kind < 3) {
                            c.close(); c = new Catalog(file); outcome[4]++;
                            check(c.revision() == rev && c.list("").equals(new ArrayList<>(model.values())), "restart");
                        } else if (kind < 50) {
                            boolean stale = r.nextInt(5) == 0, invalid = !stale && r.nextInt(8) == 0;
                            long expected = stale ? current + 1 + r.nextInt(3) : current;
                            String name = names.get(r.nextInt(names.size()));
                            int cents = r.nextInt(5000);
                            String price = invalid ? badPrices.get(r.nextInt(badPrices.size()))
                                    : (cents / 100) + "." + String.format(Locale.ROOT, "%02d", cents % 100);
                            int stock = r.nextInt(50);
                            final Catalog cc = c;
                            if (stale) { rejects(Catalog.Conflict.class, () -> cc.save(sku, name, price, stock, expected)); outcome[1]++; }
                            else if (invalid) {
                                try { cc.save(sku, name, price, stock, expected); throw new AssertionError("accepted " + price); }
                                catch (Catalog.Conflict e) { throw new AssertionError("wrong error", e); }
                                catch (IllegalArgumentException e) { outcome[2]++; }
                            } else {
                                c.save(sku, name, price, stock, expected);
                                model.put(sku, new Catalog.Product(sku, name, cents, stock, ++rev)); outcome[0]++;
                            }
                        } else if (kind < 65) {
                            boolean stale = old == null || r.nextInt(4) == 0;
                            final Catalog cc = c;
                            if (stale) { rejects(Catalog.Conflict.class, () -> cc.delete(sku, current + 1)); outcome[1]++; }
                            else { c.delete(sku, current); model.remove(sku); rev++; outcome[0]++; }
                        } else {
                            String q = List.of("", "r-1", "PEN", "书", "&", "<b>", "café", "zzz").get(r.nextInt(8));
                            String sort = r.nextBoolean() ? "sku" : "price";
                            int limit = 1 + r.nextInt(7);
                            List<Catalog.Product> expect = new ArrayList<>(model.values().stream()
                                    .filter(p -> Catalog.matches(p, q.toLowerCase(Locale.ROOT))).toList());
                            expect.sort(Catalog.order(sort));
                            List<Catalog.Product> got = new ArrayList<>();
                            Catalog.Page first = c.query(q, sort, 0, limit, -1);
                            for (int off = 0; off < Math.max(1, first.total()); off += limit) {
                                Catalog.Page page = c.query(q, sort, off, limit, first.revision());
                                check(page.total() == expect.size() && page.revision() == rev, "count/revision");
                                got.addAll(page.items());
                            }
                            check(got.equals(expect), "page traversal differs from oracle for q=" + q);
                            outcome[3]++;
                        }
                    }
                    check(c.revision() == rev && c.list("").equals(new ArrayList<>(model.values())), "final state");
                } finally { c.close(); }
                info("500 ops: " + outcome[0] + " commits, " + outcome[1] + " conflicts, " + outcome[2]
                        + " invalid inputs, " + outcome[3] + " paged queries, " + outcome[4] + " restarts");
            });            test("JSON API matches core query, escapes untrusted text and returns JSON errors", () -> {
                try (Catalog c = new Catalog(dir.resolve("api.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    c.save("B", "q\"<x>&\\ 书", "2.50", 1, 0);
                    c.save("A", "Plain", "9", 2, 0);
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    var ok = request(client, base, "/api/products?sort=price&limit=1", "GET", "", null);
                    check(ok.statusCode() == 200 && ok.headers().firstValue("Content-Type").orElse("")
                            .startsWith("application/json"), "json type");
                    check(ok.body().equals("{\"revision\":2,\"total\":2,\"offset\":0,\"limit\":1,\"items\":[{\"sku\":\"B\","
                            + "\"name\":\"q\\\"\\u003cx\\u003e\\u0026\\\\ 书\",\"cents\":250,\"price\":\"2.50\",\"stock\":1,"
                            + "\"version\":1}]}"), ok.body());
                    var next = request(client, base, "/api/products?sort=price&limit=1&offset=1&revision=2", "GET", "", null);
                    check(next.body().contains("\"sku\":\"A\"") && next.body().contains("\"price\":\"9.00\""), "page 2");
                    for (String bad : List.of("?limit=0", "?sort=x", "?offset=1", "?extra=1", "?limit=1&limit=2")) {
                        var e = request(client, base, "/api/products" + bad, "GET", "", null);
                        check(e.statusCode() == 400 && e.body().startsWith("{\"error\":")
                                && e.body().endsWith("\"status\":400}"), bad + " -> " + e.body());
                    }
                    check(request(client, base, "/?extra=1", "GET", "", null).statusCode() == 200, "HTML ignores extras");
                    c.save("C", "New", "1", 0, 0);
                    check(request(client, base, "/api/products?offset=1&revision=2", "GET", "", null).statusCode() == 409, "stale");
                    var post = request(client, base, "/api/products", "POST", "", base);
                    check(post.statusCode() == 405 && post.headers().firstValue("Allow").orElse("").equals("GET"), "405");
                    check(request(client, base, "/api/other", "GET", "", null).body().contains("\"status\":404"), "404 json");
                }
            });
            test("token bucket refill on a fake clock; HTTP 429 with Retry-After and no state change", () -> {
                long[] now = {0};
                CatalogServer.RateLimiter r = new CatalogServer.RateLimiter(2, 1.0, () -> now[0]);
                check(r.acquire() == 0 && r.acquire() == 0 && r.acquire() == 1, "burst");
                now[0] += 500_000_000L;
                check(r.acquire() == 1, "half token");
                now[0] += 500_000_000L;
                check(r.acquire() == 0 && r.acquire() == 1, "refill");
                now[0] += 10_000_000_000L;
                check(r.acquire() == 0 && r.acquire() == 0 && r.acquire() == 1, "capacity cap");
                rejects(IllegalArgumentException.class, () -> new CatalogServer.RateLimiter(0, 1));
                rejects(IllegalArgumentException.class, () -> new CatalogServer.RateLimiter(1, Double.NaN));
                try (Catalog c = new Catalog(dir.resolve("limit.tsv"));
                     CatalogServer server = new CatalogServer(c, 0, new CatalogServer.RateLimiter(3, 0))) {
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    for (int i = 0; i < 3; i++) check(request(client, base, "/", "GET", "", null).statusCode() == 200, "allowed");
                    var limited = request(client, base, "/save", "POST", "sku=A", base);
                    check(limited.statusCode() == 429 && limited.headers().firstValue("Retry-After").orElse("").equals("60"), "429");
                    check(request(client, base, "/api/products", "GET", "", null).body().contains("\"status\":429"), "json 429");
                    check(c.size() == 0, "limited request mutated state");
                }
            });
            test("form size boundary: 8192 bytes parsed, declared 8193+ rejected before reading", () -> {
                try (Catalog c = new Catalog(dir.resolve("size.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    String exact = "a=" + "b".repeat(8190);
                    check(request(client, base, "/save", "POST", exact, base).statusCode() == 403, "8192 bytes parsed");
                    check(request(client, base, "/save", "POST", exact + "b", base).statusCode() == 413, "8193 bytes");
                    check(request(client, base, "/save", "POST", "a=" + "b".repeat(200_000), base).statusCode() == 413, "200 KB");
                }
            });
            test("8 concurrent HTTP submissions of one stale form: exactly one 303, seven 409", () -> {
                try (Catalog c = new Catalog(dir.resolve("http-race.tsv"));
                     CatalogServer server = new CatalogServer(c, 0)) {
                    HttpClient client = HttpClient.newHttpClient();
                    String base = "http://127.0.0.1:" + server.port();
                    var m = Pattern.compile("name='token' value='([^']+)'").matcher(request(client, base, "/", "GET", "", null).body());
                    check(m.find(), "token");
                    c.save("A", "Before", "1", 0, 0);
                    ExecutorService pool = Executors.newFixedThreadPool(8);
                    CountDownLatch gate = new CountDownLatch(1);
                    List<Future<Integer>> results = new ArrayList<>();
                    try {
                        for (int i = 0; i < 8; i++) {
                            String body = "token=" + m.group(1) + "&sku=A&name=Writer" + i + "&price=2&stock=" + i + "&version=1";
                            results.add(pool.submit(() -> { gate.await(); return request(client, base, "/save", "POST", body, base).statusCode(); }));
                        }
                        gate.countDown();
                        Map<Integer, Integer> counts = new TreeMap<>();
                        for (Future<Integer> f : results) counts.merge(f.get(30, TimeUnit.SECONDS), 1, Integer::sum);
                        check(counts.equals(Map.of(303, 1, 409, 7)), "status counts " + counts);
                    } finally { pool.shutdownNow(); }
                    check(c.revision() == 2 && c.get("A").orElseThrow().version() == 2, "single commit");
                }
            });            System.out.println("RESULT: " + passed + " tests passed, 0 failed");
        } finally {
            try (var paths = Files.walk(dir)) {
                for (Path p : paths.sorted(Comparator.reverseOrder()).toList()) Files.delete(p);
            }
        }
    }
}
