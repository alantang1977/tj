package com.fongmi.android.tv.update;

import com.fongmi.android.tv.App;
import com.fongmi.android.tv.utils.Task;
import com.github.catvod.utils.Path;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.CompletionService;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicLong;

import okhttp3.Call;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * CNB throttles a single connection much more aggressively than several Range requests.
 * Keep the original transfer for every other source and use four verified ranges only here.
 */
public final class CnbUpdateTransfer implements UpdateTransfer {

    private static final int CONNECTIONS = 4;
    private static final int BUFFER_SIZE = 16384;

    private final String url;
    private final File file;
    private final long expectedSize;
    private final Set<Call> calls = ConcurrentHashMap.newKeySet();
    private final AtomicLong downloaded = new AtomicLong();
    private final Object progressLock = new Object();

    private volatile boolean canceled;
    private volatile ExecutorService executor;
    private volatile Future<?> future;
    private volatile HttpUpdateTransfer fallback;

    private long startTime;
    private long progressTime;
    private long progressBytes;

    public CnbUpdateTransfer(String url, File file, long expectedSize) {
        this.url = UpdateUrl.requireHttpsUrl(url);
        if (!this.url.startsWith("https://cnb.cool/")) throw new IllegalArgumentException("Not a CNB URL");
        this.file = file;
        this.expectedSize = Math.max(0, expectedSize);
    }

    @Override
    public void start(Callback callback) {
        canceled = false;
        if (expectedSize <= 0) {
            startFallback(callback);
            return;
        }
        future = Task.submit(() -> download(callback));
    }

    @Override
    public void cancel() {
        canceled = true;
        if (fallback != null) fallback.cancel();
        if (future != null) future.cancel(true);
        if (executor != null) executor.shutdownNow();
        cancelCalls();
        Path.clear(file);
    }

    private void startFallback(Callback callback) {
        HttpUpdateTransfer transfer = new HttpUpdateTransfer(url, file, expectedSize);
        fallback = transfer;
        transfer.start(callback);
    }

    private void download(Callback callback) {
        try {
            // A server without Range support keeps the proven single-stream implementation.
            if (!supportsRanges()) {
                if (!canceled) startFallback(callback);
                return;
            }
            Path.clear(file);
            try (RandomAccessFile output = new RandomAccessFile(Path.create(file), "rw")) {
                output.setLength(expectedSize);
            }

            downloaded.set(0);
            startTime = System.currentTimeMillis();
            progressTime = startTime;
            progressBytes = 0;
            postProgress(callback, 0, true);

            ExecutorService pool = Executors.newFixedThreadPool(CONNECTIONS);
            executor = pool;
            CompletionService<Void> completion = new ExecutorCompletionService<>(pool);
            List<Future<Void>> tasks = new ArrayList<>();
            try {
                for (int i = 0; i < CONNECTIONS; i++) {
                    long start = expectedSize * i / CONNECTIONS;
                    long end = expectedSize * (i + 1) / CONNECTIONS - 1;
                    tasks.add(completion.submit(newRangeTask(callback, start, end)));
                }
                for (int i = 0; i < CONNECTIONS; i++) {
                    try {
                        completion.take().get();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        throw new IOException("Download interrupted", e);
                    } catch (ExecutionException e) {
                        Throwable cause = e.getCause();
                        if (cause instanceof Exception) throw (Exception) cause;
                        throw e;
                    }
                }
            } catch (Exception e) {
                for (Future<Void> task : tasks) task.cancel(true);
                cancelCalls();
                throw e;
            } finally {
                pool.shutdownNow();
                executor = null;
            }

            if (canceled) return;
            if (downloaded.get() != expectedSize) throw new IOException("Download size mismatch");
            postProgress(callback, downloaded.get(), true);
            App.post(() -> {
                if (!canceled) callback.success(file);
            });
        } catch (Exception e) {
            Path.clear(file);
            if (canceled) return;
            App.post(() -> callback.error(message(e)));
        } finally {
            future = null;
        }
    }

    private Callable<Void> newRangeTask(Callback callback, long start, long end) {
        return () -> {
            downloadRange(callback, start, end);
            return null;
        };
    }

    private boolean supportsRanges() throws IOException {
        Request request = request("bytes=0-0");
        Call call = UpdateHttp.client().newCall(request);
        calls.add(call);
        try (Response response = call.execute()) {
            if (response.code() == 200) return false;
            if (response.code() != 206) throw new IOException("Download failed: HTTP " + response.code());
            String expected = "bytes 0-0/" + expectedSize;
            if (!expected.equals(response.header("Content-Range"))) throw new IOException("Invalid CNB Content-Range");
            return true;
        } finally {
            calls.remove(call);
        }
    }

    private void downloadRange(Callback callback, long start, long end) throws IOException {
        long rangeSize = end - start + 1;
        Request request = request("bytes=" + start + "-" + end);
        Call call = UpdateHttp.client().newCall(request);
        calls.add(call);
        try (Response response = call.execute()) {
            if (response.code() != 206) throw new IOException("Range download failed: HTTP " + response.code());
            String expected = "bytes " + start + "-" + end + "/" + expectedSize;
            if (!expected.equals(response.header("Content-Range"))) throw new IOException("Invalid CNB range response");
            ResponseBody body = response.body();
            if (body == null) throw new IOException("Range download failed: empty response");
            if (body.contentLength() > 0 && body.contentLength() != rangeSize) throw new IOException("Range size mismatch");
            streamRange(callback, body.byteStream(), start, rangeSize);
        } finally {
            calls.remove(call);
        }
    }

    private void streamRange(Callback callback, InputStream source, long start, long rangeSize) throws IOException {
        try (BufferedInputStream input = new BufferedInputStream(source); RandomAccessFile output = new RandomAccessFile(file, "rw")) {
            output.seek(start);
            byte[] buffer = new byte[BUFFER_SIZE];
            long rangeBytes = 0;
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (canceled || Thread.currentThread().isInterrupted()) throw new IOException("Canceled");
                if (rangeBytes + count > rangeSize) throw new IOException("Range exceeds expected size");
                output.write(buffer, 0, count);
                rangeBytes += count;
                postProgress(callback, downloaded.addAndGet(count), false);
            }
            if (rangeBytes != rangeSize) throw new IOException("Range download incomplete");
        }
    }

    private Request request(String range) {
        return new Request.Builder().url(url).header("Accept-Encoding", "identity").header("Range", range).build();
    }

    private void postProgress(Callback callback, long bytes, boolean force) {
        long now = System.currentTimeMillis();
        int progress;
        long speed;
        long elapsed;
        synchronized (progressLock) {
            if (!force && now - progressTime < 500) return;
            progress = (int) (bytes * 100 / expectedSize);
            speed = (bytes - progressBytes) * 1000 / Math.max(1, now - progressTime);
            elapsed = now - startTime;
            progressTime = now;
            progressBytes = bytes;
        }
        App.post(() -> {
            if (!canceled) callback.progress(progress, bytes, expectedSize, speed, elapsed);
        });
    }

    private void cancelCalls() {
        for (Call call : calls) call.cancel();
    }

    private String message(Exception e) {
        return e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
    }
}
