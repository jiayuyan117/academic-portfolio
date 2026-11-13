import com.sun.net.httpserver.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.LongSupplier;

/** Loopback-only teaching server; deliberately not an authenticated deployment. */
public final class CatalogServer implements AutoCloseable {
    static final int MAX_FORM_BYTES = 8192, MAX_QUERY_CHARS = 2048;

    /** Token bucket shared by all clients of this loopback server; a clock seam keeps tests deterministic. */
    public static final class RateLimiter {
        private final double capacity, perSecond;
        private final LongSupplier clock;
        private double tokens;
        private long last;
        public RateLimiter(int capacity, double perSecond, LongSupplier nanoClock) {
            if (capacity < 1 || !(perSecond >= 0)) throw new IllegalArgumentException("Invalid rate limit");
            this.capacity = capacity;
            this.perSecond = perSecond;
            this.clock = nanoClock;
            this.tokens = capacity;
            this.last = nanoClock.getAsLong();
        }
        public RateLimiter(int capacity, double perSecond) { this(capacity, perSecond, System::nanoTime); }
        /** Returns 0 if a token was taken, otherwise whole seconds until one is available. */
        public synchronized long acquire() {
            long now = clock.getAsLong();
            tokens = Math.min(capacity, tokens + (now - last) * perSecond / 1e9);
            last = now;
            if (tokens >= 1) { tokens -= 1; return 0; }
            if (perSecond == 0) return 60;
            return Math.max(1, (long) Math.ceil((1 - tokens) / perSecond));
        }
    }

    private final Catalog catalog;
    private final HttpServer server;
    private final ExecutorService workers = Executors.newFixedThreadPool(4);
    private final String token = UUID.randomUUID().toString();
    private final RateLimiter limiter;

    /** Default: bursts of 200 requests, refilled at 100 requests per second. */
    public CatalogServer(Catalog catalog, int port) throws IOException {
        this(catalog, port, new RateLimiter(200, 100));
    }
    /** limiter == null disables rate limiting (used only by the local benchmark). */
    public CatalogServer(Catalog catalog, int port, RateLimiter limiter) throws IOException {
        this.catalog = catalog;
        this.limiter = limiter;
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 16);
        server.createContext("/", this::handle);
        server.setExecutor(workers);
        server.start();
    }
    public int port() { return server.getAddress().getPort(); }
    static String escape(String s) {
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("\"", "&quot;").replace("'", "&#39;");
    }
    /** JSON string literal; escapes quotes, backslashes, controls and HTML-significant characters. */
    static String json(String s) {
        StringBuilder out = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\n' -> out.append("\\n");
                default -> {
                    if (c < 0x20 || c == '<' || c == '>' || c == '&' || c == 0x2028 || c == 0x2029)
                        out.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
                    else out.append(c);
                }
            }
        }
        return out.append('"').toString();
    }
    static Map<String, String> form(String body) {
        Map<String, String> fields = new HashMap<>();
        if (body.isEmpty()) return fields;
        for (String part : body.split("&", -1)) {
            String[] pair = part.split("=", 2);
            if (pair.length != 2) throw new IllegalArgumentException("Malformed form");
            String key = URLDecoder.decode(pair[0], StandardCharsets.UTF_8);
            String value = URLDecoder.decode(pair[1], StandardCharsets.UTF_8);
            if (fields.put(key, value) != null) throw new IllegalArgumentException("Duplicate field");
        }
        return fields;
    }
    private Catalog.Page search(HttpExchange x, boolean api) {
        String query = x.getRequestURI().getRawQuery();
        Map<String, String> f = form(query == null ? "" : query);
        Set<String> allowed = Set.of("q", "sort", "offset", "limit", "revision");
        if (api && !allowed.containsAll(f.keySet())) throw new IllegalArgumentException("Unknown parameter");
        String q = f.getOrDefault("q", ""), sort = f.getOrDefault("sort", "sku");
        int offset = Integer.parseInt(f.getOrDefault("offset", "0"));
        int limit = Integer.parseInt(f.getOrDefault("limit", "20"));
        long revision = Long.parseLong(f.getOrDefault("revision", "-1"));
        if (offset > 0 && revision < 0)
            throw new IllegalArgumentException("Continuation requires revision");
        return catalog.query(q, sort, offset, limit, revision);
    }    static String toJson(Catalog.Page page) {
        StringBuilder out = new StringBuilder("{\"revision\":").append(page.revision())
                .append(",\"total\":").append(page.total()).append(",\"offset\":").append(page.offset())
                .append(",\"limit\":").append(page.limit()).append(",\"items\":[");
        for (int i = 0; i < page.items().size(); i++) {
            Catalog.Product p = page.items().get(i);
            if (i > 0) out.append(',');
            out.append("{\"sku\":").append(json(p.sku())).append(",\"name\":").append(json(p.name()))
                    .append(",\"cents\":").append(p.cents()).append(",\"price\":\"")
                    .append(java.math.BigDecimal.valueOf(p.cents(), 2).toPlainString())
                    .append("\",\"stock\":").append(p.stock()).append(",\"version\":").append(p.version()).append('}');
        }
        return out.append("]}").toString();
    }
    private void handle(HttpExchange x) throws IOException {
        boolean api = x.getRequestURI().getPath().startsWith("/api/");
        try {
            long wait = limiter == null ? 0 : limiter.acquire();
            if (wait > 0) {
                x.getResponseHeaders().set("Retry-After", Long.toString(wait));
                fail(x, api, 429, "Too many requests"); return;
            }
            String host = "127.0.0.1:" + port();
            if (!host.equals(x.getRequestHeaders().getFirst("Host"))) {
                fail(x, api, 403, "Use http://" + host); return;
            }
            String path = x.getRequestURI().getPath();
            if (!Set.of("/", "/save", "/delete", "/api/products").contains(path)) { fail(x, api, 404, "Not found"); return; }
            boolean read = path.equals("/") || api;
            String rawQuery = x.getRequestURI().getRawQuery();
            if (rawQuery != null && rawQuery.length() > MAX_QUERY_CHARS) { fail(x, api, 414, "Query too long"); return; }
            if (read && x.getRequestMethod().equals("GET")) {
                Catalog.Page result = search(x, api);
                if (api) { respond(x, 200, toJson(result), "application/json"); return; }
                Map<String, String> f = form(rawQuery == null ? "" : rawQuery);
                respond(x, 200, page(f.getOrDefault("q", ""), f.getOrDefault("sort", "sku"), result), "text/html");
                return;
            }
            if (read || !x.getRequestMethod().equals("POST")) {
                x.getResponseHeaders().set("Allow", read ? "GET" : "POST");
                fail(x, api, 405, "Method not allowed"); return;
            }
            String origin = x.getRequestHeaders().getFirst("Origin");
            if (origin != null && !origin.equals("http://" + host)) { fail(x, false, 403, "Origin rejected"); return; }
            String type = x.getRequestHeaders().getFirst("Content-Type");
            if (type == null || !type.split(";")[0].trim().equalsIgnoreCase("application/x-www-form-urlencoded")) {
                fail(x, false, 415, "Use form encoding"); return;
            }
            // Reject a declared oversized body before reading it; chunked bodies are capped while reading.
            String declared = x.getRequestHeaders().getFirst("Content-Length");
            if (declared != null && declared.matches("[0-9]{1,18}") && Long.parseLong(declared) > MAX_FORM_BYTES) {
                fail(x, false, 413, "Form too large"); return;
            }
            byte[] body = x.getRequestBody().readNBytes(MAX_FORM_BYTES + 1);
            if (body.length > MAX_FORM_BYTES) { fail(x, false, 413, "Form too large"); return; }
            Map<String, String> f = form(new String(body, StandardCharsets.UTF_8));
            if (!token.equals(f.get("token"))) { fail(x, false, 403, "Form token rejected"); return; }
            long version = Long.parseLong(f.getOrDefault("version", ""));
            if (path.equals("/save")) catalog.save(f.get("sku"), f.get("name"), f.get("price"),
                    Integer.parseInt(f.getOrDefault("stock", "")), version);
            else catalog.delete(f.get("sku"), version);
            x.getResponseHeaders().set("Location", "/");
            respond(x, 303, "Saved. Reload the catalog.", "text/html");
        } catch (Catalog.Conflict e) {
            fail(x, api, 409, e.getMessage());
        } catch (IllegalArgumentException e) {
            fail(x, api, 400, "Invalid input. Check SKU, name, price, stock, version and query parameters.");
        } catch (IOException e) {
            fail(x, api, 503, "Storage unavailable; change not acknowledged.");
        } finally { x.close(); }
    }
    private void fail(HttpExchange x, boolean api, int status, String message) throws IOException {
        if (api) respond(x, status, "{\"error\":" + json(message) + ",\"status\":" + status + "}", "application/json");
        else respond(x, status, escape(message) + (status >= 400 ? " <a href='/'>Reload</a>" : ""), "text/html");
    }    private String hidden(String name, String value) {
        return "<input type='hidden' name='" + name + "' value='" + escape(value) + "'>";
    }
    private String fields(Catalog.Product p) {
        return hidden("token", token) + hidden("version", p == null ? "0" : "" + p.version())
                + "<label>SKU <input name='sku' required maxlength='24' pattern='[A-Z0-9-]{1,24}' "
                + (p == null ? "" : "readonly ") + "value='" + (p == null ? "" : escape(p.sku())) + "'></label>"
                + "<label>Name <input name='name' required maxlength='100' value='"
                + (p == null ? "" : escape(p.name())) + "'></label>"
                + "<label>Price (CNY) <input name='price' required inputmode='decimal' value='"
                + (p == null ? "0.00" : java.math.BigDecimal.valueOf(p.cents(), 2).toPlainString()) + "'></label>"
                + "<label>Stock <input name='stock' type='number' min='0' max='1000000' required value='"
                + (p == null ? "0" : p.stock()) + "'></label><button>Save</button>";
    }
    private String pageLink(String query, String sort, Catalog.Page page, int offset, String label) {
        String url = "/?q=" + URLEncoder.encode(query, StandardCharsets.UTF_8)
                + "&sort=" + sort + "&offset=" + offset + "&limit=" + page.limit()
                + "&revision=" + page.revision();
        return "<a href='" + escape(url) + "'>" + label + "</a> ";
    }
    private String page(String query, String sort, Catalog.Page result) {
        StringBuilder html = new StringBuilder("""
                <!doctype html><html lang="en"><meta charset="utf-8">
                <meta name="viewport" content="width=device-width,initial-scale=1">
                <title>Local product catalog</title><style>
                body{font:16px/1.6 system-ui;max-width:960px;margin:40px auto;padding:0 20px;background:#f6f5f0;color:#14252c}
                section{background:white;padding:20px;margin:16px 0;border:1px solid #d2ddd9;border-radius:8px}
                label{display:inline-block;margin:8px}input,button{font:inherit;padding:7px;max-width:100%;box-sizing:border-box}
                button{background:#146964;color:white;border:0;cursor:pointer}a{color:#146964}
                </style><h1>Product catalog</h1>
                <p>Local engineering exercise · CNY prices · No real customer data. Changes persist on this machine.</p>
                <form method="get"><label>Search SKU or name <input name="q" value="
                """);
        html.append(escape(query)).append("\"></label><label>Sort <select name='sort'>")
                .append("<option value='sku'").append(sort.equals("sku") ? " selected" : "").append(">SKU</option>")
                .append("<option value='price'").append(sort.equals("price") ? " selected" : "").append(">Price, then SKU</option>")
                .append("</select></label><label>Page size <input name='limit' type='number' min='1' max='100' value='")
                .append(result.limit()).append("'></label><button>Search</button></form>")
                .append("<section><h2>Create product</h2><form method='post' action='/save'>")
                .append(fields(null)).append("</form></section><h2>Catalog results</h2>");
        html.append("<p>Total: ").append(result.total()).append(" · Revision: ").append(result.revision())
                .append(" · Offset: ").append(result.offset()).append("</p><nav aria-label='Result pages'>");
        if (result.offset() > 0)
            html.append(pageLink(query, sort, result, Math.max(0, result.offset() - result.limit()), "Previous"));
        if (result.offset() + result.limit() < result.total())
            html.append(pageLink(query, sort, result, result.offset() + result.limit(), "Next"));
        html.append("</nav><p>Catalog changes invalidate page links. Search again after a conflict.</p>");
        List<Catalog.Product> results = result.items();
        if (results.isEmpty()) html.append("<p>No matching products.</p>");
        for (Catalog.Product p : results) {
            html.append("<section><h3>").append(escape(p.sku())).append(" · version ").append(p.version())
                    .append("</h3><form method='post' action='/save'>").append(fields(p))
                    .append("</form><form method='post' action='/delete'>").append(hidden("token", token))
                    .append(hidden("sku", p.sku())).append(hidden("version", "" + p.version()))
                    .append("<button>Delete ").append(escape(p.sku())).append("</button></form></section>");
        }
        return html.append("</html>").toString();
    }
    private void respond(HttpExchange x, int status, String text, String type) throws IOException {
        x.getResponseHeaders().set("Content-Type", type + "; charset=utf-8");
        x.getResponseHeaders().set("Cache-Control", "no-store");
        x.getResponseHeaders().set("X-Content-Type-Options", "nosniff");
        x.getResponseHeaders().set("Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");
        byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
        x.sendResponseHeaders(status, bytes.length);
        x.getResponseBody().write(bytes);
    }
    @Override public void close() { server.stop(0); workers.shutdownNow(); }
    public static void main(String[] args) throws Exception {
        Catalog catalog = new Catalog(Path.of(args.length > 0 ? args[0] : "data/catalog.tsv"));
        CatalogServer app = new CatalogServer(catalog, args.length > 1 ? Integer.parseInt(args[1]) : 8080);
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            app.close();
            try { catalog.close(); } catch (IOException ignored) { }
        }));
        if (catalog.removedTempFiles() > 0)
            System.out.println("Recovery: removed " + catalog.removedTempFiles() + " orphaned temporary snapshot(s)");
        System.out.println("Local catalog: http://127.0.0.1:" + app.port()
                + " (JSON: /api/products, format " + catalog.loadedFormat() + ")");
    }
}