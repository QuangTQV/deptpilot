"""Marketing: brand-rule precision/recall per rule on generated drafts (spec 9)."""

from collections import Counter

from eval.generators import drafts as gen


def run(seed: int) -> str:
    from app.modules.marketing import brand

    data = gen.generate(seed)
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    clean_flagged = 0
    for d in data:
        found = {v.code for v in brand.validate(d.body, d.channel)}
        if d.expected is None:
            clean_flagged += bool(found)
        for code in found:
            (tp if code == d.expected else fp)[code] += 1
        if d.expected and d.expected not in found:
            fn[d.expected] += 1
    codes = sorted(set(tp) | set(fp) | set(fn))
    lines = [
        "## Marketing brand rules",
        "",
        f"{len(data)} drafts (seed {seed}), {sum(1 for d in data if d.expected)} with one "
        f"seeded violation; clean drafts flagged: {clean_flagged}.",
        "",
        "| Rule | TP | FP | FN | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for code in codes:
        p = tp[code] / (tp[code] + fp[code]) if tp[code] + fp[code] else 0.0
        r = tp[code] / (tp[code] + fn[code]) if tp[code] + fn[code] else 0.0
        lines.append(f"| {code} | {tp[code]} | {fp[code]} | {fn[code]} | {p:.2f} | {r:.2f} |")
    lines += [
        "",
        "Caveat: drafts come from the same templates the rules were written for, so "
        "these numbers show the rules work as specified, not how they do on real copy.",
    ]
    return "\n".join(lines)
