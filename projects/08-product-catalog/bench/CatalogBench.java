import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.OffsetDateTime;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/** Local micro-benchmark. Numbers describe one machine and run; they are not production capacity. */
public final class CatalogBench {
    static final StringBuilder json = new StringBuilder();
    static double pct(long[] nanos, double p) {
        long[] s = nanos.clone(); Arrays.sort(s);
        return s[Math.min(s.length - 1, (int) Math.ceil(p * s.length) - 1)] / 1e6;
    }
    static String stats(long[] nanos) {
        return String.format(Locale.ROOT, "{\"n\":%d,\"p50_ms\":%.4f,\"p95_ms\":%.4f,\"p99_ms\":%.4f,\"max_ms\":%.4f}",
                nanos.length, pct(nanos, .5), pct(nanos, .95), pct(nanos, .99), pct(nanos, 1));
    }
    static void put(String key, String value) {
        json.append(json.length() == 0 ? "{\n" : ",\n").append("  \"").append(key).append("\": ").append(value);
        System.out.println(key + ": " + value);
    }
    static String str(String s) { return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""; }

    public static void main(String[] args) throws Exception {
        String cpu = args.length > 0 ? args[0] : "unknown";
        Path out = Path.of(args.length > 1 ? args[1] : "results/benchmark.json");
        Path dir = Files.createTempDirectory("catalog-bench-");
        put("measured_at", str(OffsetDateTime.now().withNano(0).toString()));
        put("environment", "{\"cpu\":" + str(cpu) + ",\"logical_processors\":" + Runtime.getRuntime().availableProcessors()
                + ",\"os\":" + str(System.getProperty("os.name") + " " + System.getProperty("os.version") + " " + System.getProperty("os.arch"))
                + ",\"java\":" + str(System.getProperty("java.vendor") + " " + System.getProperty("java.runtime.version"))
                + ",\"max_heap_mb\":" + Runtime.getRuntime().maxMemory() / 1048576
                + ",\"storage\":\"temporary directory on the local system drive\"}");
        try (Catalog c = new Catalog(dir.resolve("bench.tsv"))) {
            String[] names = {"Notebook A5", "书 & Paper", "Gel pen", "Café mug", "Desk lamp"};
            long[] create = new long[Catalog.MAX_PRODUCTS];
            Random r = new Random(7);
            for (int i = 0; i < create.length; i++) {
                long t = System.nanoTime();
                c.save(String.format(Locale.ROOT, "SKU-%04d", i), names[i % names.length] + " " + i,
                        r.nextInt(100000) / 100 + "." + String.format(Locale.ROOT, "%02d", r.nextInt(100)), r.nextInt(500), 0);
                create[i] = System.nanoTime() - t;
            }
            put("durable_create_0_to_1000_rows", stats(create));
            long[] update = new long[200];
            for (int i = 0; i < update.length; i++) {
                String sku = String.format(Locale.ROOT, "SKU-%04d", r.nextInt(1000));
                Catalog.Product p = c.get(sku).orElseThrow();
                long t = System.nanoTime();
                c.save(sku, p.name(), "1.00", p.stock(), p.version());
                update[i] = System.nanoTime() - t;
            }
            put("durable_update_at_1000_rows", stats(update));
            put("snapshot_bytes_at_1000_rows", "" + Files.size(dir.resolve("bench.tsv")));
            for (String[] q : new String[][]{{"", "price"}, {"书", "sku"}, {"zzz", "sku"}}) {
                for (int i = 0; i < 3000; i++) c.query(q[0], q[1], 0, 20, -1); // warm-up
                long[] lat = new long[5000];
                for (int i = 0; i < lat.length; i++) {
                    long t = System.nanoTime(); c.query(q[0], q[1], 0, 20, -1); lat[i] = System.nanoTime() - t;
                }
                put("query_1000_rows_q=" + (q[0].isEmpty() ? "all" : q[0].equals("书") ? "cjk" : "none") + "_sort=" + q[1], stats(lat));
            }
            StringBuilder scaling = new StringBuilder("[");
            for (int threads : new int[]{1, 2, 4, Runtime.getRuntime().availableProcessors()}) {
                ExecutorService pool = Executors.newFixedThreadPool(threads);
                AtomicLong ops = new AtomicLong();
                AtomicBoolean stop = new AtomicBoolean();
                for (int k = 0; k < threads; k++) pool.submit(() -> {
                    long n = 0; while (!stop.get()) { c.query("", "price", 0, 20, -1); n++; } ops.addAndGet(n);
                });
                Thread.sleep(500); ops.set(0); // discard warm-up interval
                long start = System.nanoTime(); Thread.sleep(2000); stop.set(true);
                pool.shutdown(); pool.awaitTermination(10, TimeUnit.SECONDS);
                double perSec = ops.get() / ((System.nanoTime() - start) / 1e9);
                if (scaling.length() > 1) scaling.append(',');
                scaling.append(String.format(Locale.ROOT, "{\"threads\":%d,\"queries_per_s\":%.0f}", threads, perSec));
            }
            put("reader_scaling_full_scan_sort_1000_rows", scaling.append(']').toString());
            // Reads during continuous durable writes: readers never wait for the writer's fsync.
            AtomicBoolean stop = new AtomicBoolean();
            AtomicInteger writes = new AtomicInteger();
            Thread writer = new Thread(() -> {
                try {
                    while (!stop.get()) {
                        Catalog.Product p = c.get("SKU-0001").orElseThrow();
                        c.save(p.sku(), p.name(), "2.00", (p.stock() + 1) % 1000, p.version()); writes.incrementAndGet();
                    }
                } catch (Exception e) { throw new RuntimeException(e); }
            });
            writer.start();
            long[] during = new long[5000];
            for (int i = 0; i < during.length; i++) {
                long t = System.nanoTime(); c.query("", "price", 0, 20, -1); during[i] = System.nanoTime() - t;
            }
            stop.set(true); writer.join();
            put("query_during_continuous_writes", stats(during).replace("}", ",\"concurrent_commits\":" + writes.get() + "}"));
            try (CatalogServer server = new CatalogServer(c, 0, null)) {
                HttpClient client = HttpClient.newHttpClient();
                HttpRequest req = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + server.port()
                        + "/api/products?sort=price&limit=20")).build();
                for (int i = 0; i < 500; i++) client.send(req, HttpResponse.BodyHandlers.discarding());
                long[] lat = new long[2000];
                for (int i = 0; i < lat.length; i++) {
                    long t = System.nanoTime();
                    if (client.send(req, HttpResponse.BodyHandlers.ofString()).statusCode() != 200) throw new AssertionError();
                    lat[i] = System.nanoTime() - t;
                }
                put("http_json_get_sequential_keepalive", stats(lat));
            }
        } finally {
            try (var paths = Files.walk(dir)) { for (Path p : paths.sorted(Comparator.reverseOrder()).toList()) Files.delete(p); }
        }
        Files.createDirectories(out.toAbsolutePath().getParent());
        Files.writeString(out, json.append("\n}\n").toString(), StandardCharsets.UTF_8);
        System.out.println("Wrote " + out);
    }
}