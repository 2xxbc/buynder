"""Wait for a page to show something instead of looking once. A browser test that counts rows right after networkidle can be early on a busy machine.
eventually(fn) calls fn() again and again for up to `seconds` and returns the LAST value: a check on it is exactly as strict as before, it only gets time to be true."""
import time


def eventually(fn, seconds=5.0, every=0.1):
    end = time.time() + seconds
    val = fn()
    while not val and time.time() < end:
        time.sleep(every)
        val = fn()
    return val
