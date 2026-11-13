import java.io.IOException;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;

/**
 * Small single-process catalog with copy-on-write snapshots.
 * Readers take one immutable State without locking; writers are serialized and
 * publish a new State only after the checksummed snapshot file has been renamed.
 */
public final class Catalog implements AutoCloseable {
    public record Product(String sku, String name, long cents, int stock, long version) {
        public Product {
            if (sku == null || !sku.matches("[A-Z0-9-]{1,24}"))
                throw new IllegalArgumentException("SKU: 1-24 uppercase letters, digits or hyphens");
            if (name == null || name.isBlank() || name.length() > 100
                    || name.codePoints().anyMatch(Character::isISOControl))
                throw new IllegalArgumentException("Name: 1-100 characters, no control characters");
            if (cents < 0 || cents > 100_000_000 || stock < 0 || stock > 1_000_000 || version < 1)
                throw new IllegalArgumentException("Price, stock or version out of range");
        }
    }
    public static final class Conflict extends IllegalArgumentException {
        public Conflict() { super("Catalog changed. Reload before editing."); }
    }
    public record Page(List<Product> items, int total, int offset, int limit, long revision) {
        public Page { items = List.copyOf(items); }
    }
    /** Test seam: runs after the temporary snapshot is durable and before the rename. */
    interface CommitHook { void beforeReplace(Path temp) throws IOException; }

    static final int MAX_PRODUCTS = 1000;
    static final String V1 = "CATALOG-1", V2 = "CATALOG-2";
    private record State(SortedMap<String, Product> products, long revision) { }

    private final Path file;
    private final String tempPrefix;
    private final FileChannel lockChannel;
    private final FileLock lock;
    private final int removedTempFiles;
    private final String loadedFormat;
    private volatile CommitHook hook = t -> { };
    // Global revision prevents stale forms from matching a deleted/recreated SKU.
    private volatile State state = new State(Collections.emptySortedMap(), 0);

    public Catalog(Path file) throws IOException {
        this.file = file.toAbsolutePath();
        this.tempPrefix = "." + this.file.getFileName() + ".";
        Files.createDirectories(this.file.getParent());
        lockChannel = FileChannel.open(Path.of(this.file + ".lock"),
                StandardOpenOption.CREATE, StandardOpenOption.WRITE);
        FileLock acquired;
        try {
            acquired = lockChannel.tryLock();
            if (acquired == null) throw new IOException("Catalog is already open");
        } catch (IOException | RuntimeException e) {
            lockChannel.close();
            throw e;
        }
        lock = acquired;
        int removed = 0;
        String format = "none";
        try {
            // Holding the lock means no live writer owns these temporaries.
            removed = removeOrphanTemps();
            if (Files.exists(this.file)) {
                Loaded loaded = decode(Files.readAllBytes(this.file));
                state = new State(Collections.unmodifiableSortedMap(loaded.products()), loaded.revision());
                format = loaded.format();
            }
        } catch (IOException | RuntimeException e) {
            close();
            throw new IOException("Cannot load catalog; original file retained", e);
        }
        removedTempFiles = removed;
        loadedFormat = format;
    }

    private int removeOrphanTemps() throws IOException {
        int removed = 0;
        try (DirectoryStream<Path> dir = Files.newDirectoryStream(file.getParent())) {
            for (Path p : dir) {
                String n = p.getFileName().toString();
                if (n.startsWith(tempPrefix) && n.endsWith(".tmp") && Files.isRegularFile(p)) {
                    Files.delete(p);
                    removed++;
                }
            }
        }
        return removed;
    }
    record Loaded(SortedMap<String, Product> products, long revision, String format) { }

    /** Parses a snapshot; v2 requires matching row count and SHA-256, v1 is legacy. */
    static Loaded decode(byte[] bytes) throws IOException {
        String text;
        try {
            text = StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString();
        } catch (CharacterCodingException e) { throw new IOException("Snapshot is not valid UTF-8", e); }
        int newline = text.indexOf('\n');
        if (newline < 0) throw new IOException("Missing header");
        String[] header = text.substring(0, newline).split("\t", -1);
        String body = text.substring(newline + 1);
        String format = header[0];
        if (format.equals(V2)) {
            if (header.length != 4) throw new IOException("Invalid v2 header");
            if (!sha256(header[1] + "\t" + header[2] + "\n" + body).equals(header[3]))
                throw new IOException("Checksum mismatch (torn or edited file)");
        } else if (!format.equals(V1) || header.length != 2) throw new IOException("Invalid header");
        long revision = Long.parseLong(header[1]);
        if (revision < 0) throw new IOException("Invalid revision");
        if (!body.isEmpty() && !body.endsWith("\n")) throw new IOException("Truncated final row");
        SortedMap<String, Product> products = new TreeMap<>();
        // Drop only the final newline; any blank line inside the body is an invalid row.
        String[] rows = body.isEmpty() ? new String[0] : body.substring(0, body.length() - 1).split("\n", -1);
        for (String line : rows) {
            String[] f = line.split("\t", -1);
            if (f.length != 5) throw new IOException("Invalid row");
            Product p = new Product(f[0], f[1], Long.parseLong(f[2]),
                    Integer.parseInt(f[3]), Long.parseLong(f[4]));
            if (p.version() > revision || products.put(p.sku(), p) != null)
                throw new IOException("Invalid or duplicate versioned row");
        }
        if (format.equals(V2) && products.size() != Integer.parseInt(header[2]))
            throw new IOException("Row count mismatch");
        if (products.size() > MAX_PRODUCTS) throw new IOException("Too many rows");
        return new Loaded(products, revision, format);
    }

    static String encode(SortedMap<String, Product> products, long revision) {
        StringBuilder body = new StringBuilder();
        for (Product p : products.values()) body.append(p.sku()).append('\t').append(p.name())
                .append('\t').append(p.cents()).append('\t').append(p.stock())
                .append('\t').append(p.version()).append('\n');
        String covered = revision + "\t" + products.size() + "\n" + body;
        // The digest covers revision, row count and every row byte; only the digest field itself is outside it.
        return V2 + "\t" + revision + "\t" + products.size() + "\t" + sha256(covered) + "\n" + body;
    }

    static String sha256(String s) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(s.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }

    public static long price(String input) {
        if (input == null || !input.matches("[0-9]{1,7}(\\.[0-9]{1,2})?"))
            throw new IllegalArgumentException("Price must be a nonnegative decimal with at most two places");
        long cents = new BigDecimal(input).movePointRight(2).longValueExact();
        if (cents > 100_000_000) throw new IllegalArgumentException("Price exceeds 1000000.00");
        return cents;
    }
    static boolean matches(Product p, String lowerQuery) {
        return p.sku().toLowerCase(Locale.ROOT).contains(lowerQuery)
                || p.name().toLowerCase(Locale.ROOT).contains(lowerQuery);
    }
    public List<Product> list(String query) {
        String q = query.toLowerCase(Locale.ROOT);
        return state.products().values().stream().filter(p -> matches(p, q)).toList();
    }
    public Optional<Product> get(String sku) { return Optional.ofNullable(state.products().get(sku)); }
    public long revision() { return state.revision(); }
    public int size() { return state.products().size(); }
    /** Number of orphaned temporary snapshots deleted while opening (left by a killed writer). */
    public int removedTempFiles() { return removedTempFiles; }
    /** Snapshot format found on disk at open: none, CATALOG-1 (legacy) or CATALOG-2. */
    public String loadedFormat() { return loadedFormat; }
    void commitHook(CommitHook h) { hook = h == null ? t -> { } : h; }

    static Comparator<Product> order(String sort) {
        if ("sku".equals(sort)) return Comparator.comparing(Product::sku);
        if ("price".equals(sort)) return Comparator.comparingLong(Product::cents).thenComparing(Product::sku);
        throw new IllegalArgumentException("Unknown sort");
    }

    /** One volatile read binds rows, count and revision to the same committed snapshot.
     * expectedRevision=-1 starts a new traversal; subsequent pages must reuse the revision.
     * No historical snapshots are retained: any successful write invalidates a traversal.
     */
    public Page query(String query, String sort, int offset, int limit, long expectedRevision) {
        if (query == null || query.length() > 200 || offset < 0 || offset > 1000
                || limit < 1 || limit > 100 || expectedRevision < -1)
            throw new IllegalArgumentException("Invalid query bounds");
        Comparator<Product> order = order(sort);
        State s = state;
        if (expectedRevision != -1 && expectedRevision != s.revision()) throw new Conflict();
        String q = query.toLowerCase(Locale.ROOT);
        List<Product> matches = new ArrayList<>();
        for (Product p : s.products().values()) if (matches(p, q)) matches.add(p);
        matches.sort(order);
        int from = Math.min(offset, matches.size());
        int to = Math.min(from + limit, matches.size());
        return new Page(matches.subList(from, to), matches.size(), offset, limit, s.revision());
    }
    public synchronized void save(String sku, String name, String price, int stock, long expected)
            throws IOException {
        if (sku == null) throw new IllegalArgumentException("SKU required");
        State s = state;
        Product old = s.products().get(sku);
        if ((old == null && expected != 0) || (old != null && expected != old.version()))
            throw new Conflict();
        if (old == null && s.products().size() >= MAX_PRODUCTS)
            throw new IllegalArgumentException("Limit: 1000 products");
        long next = Math.incrementExact(s.revision());
        Product p = new Product(sku, name, price(price), stock, next);
        SortedMap<String, Product> copy = new TreeMap<>(s.products());
        copy.put(sku, p);
        commit(copy, next);
    }
    public synchronized void delete(String sku, long expected) throws IOException {
        if (sku == null) throw new IllegalArgumentException("SKU required");
        State s = state;
        Product old = s.products().get(sku);
        if (old == null || expected != old.version()) throw new Conflict();
        SortedMap<String, Product> copy = new TreeMap<>(s.products());
        copy.remove(sku);
        commit(copy, Math.incrementExact(s.revision()));
    }
    private void commit(SortedMap<String, Product> next, long nextRevision) throws IOException {
        Path temp = Files.createTempFile(file.getParent(), tempPrefix, ".tmp");
        try {
            Files.writeString(temp, encode(next, nextRevision), StandardCharsets.UTF_8);
            try (FileChannel channel = FileChannel.open(temp, StandardOpenOption.WRITE)) { channel.force(true); }
            hook.beforeReplace(temp);
            // No non-atomic fallback: unsupported filesystems fail without publishing new memory.
            Files.move(temp, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            syncDirectory();
            state = new State(Collections.unmodifiableSortedMap(next), nextRevision);
        } finally { Files.deleteIfExists(temp); }
    }
    /** Best effort: POSIX can fsync a directory to persist the rename; Windows refuses to open one. */
    private void syncDirectory() {
        try (FileChannel dir = FileChannel.open(file.getParent(), StandardOpenOption.READ)) { dir.force(true); }
        catch (IOException | UnsupportedOperationException ignored) { }
    }
    @Override public void close() throws IOException {
        try { lock.release(); } finally { lockChannel.close(); }
    }
}