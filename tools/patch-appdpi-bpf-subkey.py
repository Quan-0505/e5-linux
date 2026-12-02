#!/usr/bin/env python3
"""Split BPF subkey_scan into 16-entry tail-call chunks so Linux 6.18 verifier stays well below 1M insns."""
import sys
from pathlib import Path

path = Path(sys.argv[1])
src = path.read_text(encoding="utf-8")

MARKER = "APPDFI_SUBKEY_CHUNK"
if MARKER in src:
    print("appdpi_tc.c already patched for chunked subkey_scan")
    sys.exit(0)

old_scan = """static __attribute__((always_inline)) inline __u32 subkey_scan(
    const unsigned char *w, __u32 wl, __u32 g)
{
    if (!g || wl == 0 || wl > APPDFI_SUBKEY_WIN)
        return 0;
    for (int i = 0; i < APPDFI_SUBKEY_K; i++) {
        __u32 key = g * APPDFI_SUBKEY_K + (__u32)i;
        const struct appdpi_subkey_pat *p;
        __u32 pl, off;

        p = bpf_map_lookup_elem(&subkey_pat, &key);
        if (!p || !p->len)
            break;                 /* 组内结束标记（= i >= n）：早退，不按条数展开 */
        pl = p->len;
        if (pl > APPDFI_SUBKEY_PAT_MAX || pl > wl)
            continue;
        switch (p->kind) {
        case APPDFI_SK_PREFIX:
            off = 0;
            break;
        case APPDFI_SK_SUFFIX:
            off = wl - pl;
            break;
        case APPDFI_SK_DOT_SUFFIX:
            off = wl - pl;
            /* 窗口比模式长时，模式前一位必须是点（窗口长度相等时直接算命中）。
             * 下标写 `(off - 1) & 63`：off >= 1 时它是恒等变换，但写成
             * `off - 1` 会被 verifier 当成可能回绕的标量减。 */
            if (wl > pl &&
                w[(off + (APPDFI_SUBKEY_WIN - 1)) & (APPDFI_SUBKEY_WIN - 1)] != '.')
                continue;
            break;
        default:
            continue;
        }
        if (subkey_cmp(w, off, p, pl))
            return ((__u32)(p->rank + 1) << 16) | p->app_id;
    }
    return 0;
}"""

new_scan = """#define APPDFI_SUBKEY_CHUNK 16u
#define APPDFI_SUBKEY_CHUNKS (APPDFI_SUBKEY_K / APPDFI_SUBKEY_CHUNK)

static __attribute__((always_inline)) inline __u32 subkey_scan(
    const unsigned char *w, __u32 wl, __u32 g, __u32 base, int *done)
{
    *done = 1;
    if (!g || wl == 0 || wl > APPDFI_SUBKEY_WIN)
        return 0;
    for (int i = 0; i < (int)APPDFI_SUBKEY_CHUNK; i++) {
        __u32 key = g * APPDFI_SUBKEY_K + base + (__u32)i;
        const struct appdpi_subkey_pat *p;
        __u32 pl, off;

        p = bpf_map_lookup_elem(&subkey_pat, &key);
        if (!p || !p->len)
            return 0;              /* 组内结束标记（= i >= n）：早退，不再继续后续分片 */
        pl = p->len;
        if (pl > APPDFI_SUBKEY_PAT_MAX || pl > wl)
            continue;
        switch (p->kind) {
        case APPDFI_SK_PREFIX:
            off = 0;
            break;
        case APPDFI_SK_SUFFIX:
            off = wl - pl;
            break;
        case APPDFI_SK_DOT_SUFFIX:
            off = wl - pl;
            /* 窗口比模式长时，模式前一位必须是点（窗口长度相等时直接算命中）。
             * 下标写 `(off - 1) & 63`：off >= 1 时它是恒等变换，但写成
             * `off - 1` 会被 verifier 当成可能回绕的标量减。 */
            if (wl > pl &&
                w[(off + (APPDFI_SUBKEY_WIN - 1)) & (APPDFI_SUBKEY_WIN - 1)] != '.')
                continue;
            break;
        default:
            continue;
        }
        if (subkey_cmp(w, off, p, pl))
            return ((__u32)(p->rank + 1) << 16) | p->app_id;
    }
    if (base + APPDFI_SUBKEY_CHUNK < APPDFI_SUBKEY_K)
        *done = 0;
    return 0;
}"""

old_call = """    cur = win->cur & (APPDFI_SUBKEY_CANDS - 1);
    if (cur < n) {
        st = bpf_map_lookup_elem(&subkey_stats, &zero);
        /* group_hit 的口径是"每个包一次"：自尾调用回来时 cur>0，不再计数 */
        if (st && cur == 0)
            st->group_hit++;

        r = subkey_scan(win->w, win->wl[cur],
                        win->grp[cur] & APPDFI_SUBKEY_GROUP_MASK);
        if (r) {
            __u32 app = r & 0xffffu;
            __u32 rank = (r >> 16) - 1;

            /* 数组序靠前的那条赢：后试到的候选即使命中，rank 更大也不覆盖 */
            if (win->best_app == 0 || rank < win->best_rank) {
                win->best_app = app;
                win->best_rank = rank;
            }
        }
        win->cur = cur + 1;
        if (win->cur < n)
            bpf_tail_call(skb, &progs_map, APPDFI_SUBKEY_IDX);
    }"""

new_call = """    __u32 slot = win->cur & (APPDFI_SUBKEY_CHUNKS - 1);
    cur = (win->cur >> 2) & (APPDFI_SUBKEY_CANDS - 1);
    if (cur < n) {
        int done = 1;
        st = bpf_map_lookup_elem(&subkey_stats, &zero);
        /* group_hit 的口径是"每个包一次"：自尾调用回来时 cur/slot 非 0，不再计数 */
        if (st && cur == 0 && slot == 0)
            st->group_hit++;

        r = subkey_scan(win->w, win->wl[cur],
                        win->grp[cur] & APPDFI_SUBKEY_GROUP_MASK,
                        slot * APPDFI_SUBKEY_CHUNK, &done);
        if (r) {
            __u32 app = r & 0xffffu;
            __u32 rank = (r >> 16) - 1;

            /* 数组序靠前的那条赢：后试到的候选即使命中，rank 更大也不覆盖 */
            if (win->best_app == 0 || rank < win->best_rank) {
                win->best_app = app;
                win->best_rank = rank;
            }
        }
        if (!done && slot + 1 < APPDFI_SUBKEY_CHUNKS) {
            win->cur = (cur << 2) | (slot + 1);
            bpf_tail_call(skb, &progs_map, APPDFI_SUBKEY_IDX);
        }
        win->cur = (cur + 1) << 2;
        if (cur + 1 < n)
            bpf_tail_call(skb, &progs_map, APPDFI_SUBKEY_IDX);
    }"""

assert old_scan in src, "subkey_scan block not found"
assert old_call in src, "appdpi_subkey loop block not found"
src = src.replace(old_scan, new_scan, 1).replace(old_call, new_call, 1)
path.write_text(src, encoding="utf-8")
print("patched appdpi_tc.c successfully")
