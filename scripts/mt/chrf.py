"""chrF: character n-gram F-score for machine translation (stdlib only).

Why this metric: Harari has no fixed orthography yet and its morphology is
rich, so word-level metrics (BLEU) punish valid spelling and affix variants.
chrF scores overlapping character n-grams instead, which tolerates those
variations while still rewarding the right content.

The implementation follows Popovic (2015): count character n-grams of order
1..6 on the space-free strings, compute precision and recall per order, turn
each into an F_beta score, and average the orders that exist in the pair.
``beta`` weights recall more heavily (the sacrebleu default is 2). Passing
``word_order`` > 0 appends word n-grams (chrF++); the default is plain chrF.

The module exposes statistics-level functions on purpose: corpus scores must
aggregate n-gram counts over all sentences before computing F. Averaging
sentence scores gives a different, less stable number.
"""
from __future__ import annotations

import argparse
from collections import Counter
from typing import Iterable, Sequence

# A statistics triple is (hypothesis n-grams, reference n-grams, matches).
Stats = tuple[int, int, int]


def _ngrams(tokens: Sequence[str], n: int) -> Counter:
    """Count every contiguous n-gram of ``tokens``."""
    return Counter(tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1))


def _order_stats(hyp: Sequence[str], ref: Sequence[str], n: int) -> Stats:
    h = _ngrams(hyp, n)
    r = _ngrams(ref, n)
    # Clipped matches: a repeated n-gram cannot match more often than the
    # reference contains it (same clipping rule as BLEU).
    matches = sum(min(count, r[gram]) for gram, count in h.items())
    return (sum(h.values()), sum(r.values()), matches)


def chrf_stats(
    hypothesis: str,
    reference: str,
    char_order: int = 6,
    word_order: int = 0,
) -> list[Stats]:
    """Per-order statistics for one hypothesis/reference pair.

    WHY spaces are removed for character n-grams: tokenisation of Harari is
    unsettled, so spacing differences should not change the score. Word
    n-grams (chrF++) use normal whitespace tokenisation.
    """
    stats: list[Stats] = []
    hyp_chars = hypothesis.replace(" ", "")
    ref_chars = reference.replace(" ", "")
    for n in range(1, char_order + 1):
        stats.append(_order_stats(hyp_chars, ref_chars, n))
    if word_order:
        hyp_words = hypothesis.split()
        ref_words = reference.split()
        for n in range(1, word_order + 1):
            stats.append(_order_stats(hyp_words, ref_words, n))
    return stats


def add_stats(left: Iterable[Stats], right: Iterable[Stats]) -> list[Stats]:
    """Element-wise sum of two statistics lists (corpus aggregation)."""
    a = list(left)
    b = list(right)
    if not a:
        return b
    if not b:
        return a
    if len(a) != len(b):
        raise ValueError(f"statistics length mismatch: {len(a)} vs {len(b)}")
    return [(x[0] + y[0], x[1] + y[1], x[2] + y[2]) for x, y in zip(a, b)]


def chrf_score(stats: Sequence[Stats], beta: float = 2.0) -> float:
    """Turn aggregated statistics into a chrF score in [0, 100].

    Orders where either side has no n-grams are skipped (short sentences),
    matching sacrebleu. If nothing is left the score is 0.
    """
    factor = beta * beta
    total = 0.0
    effective = 0
    for hyp_count, ref_count, matches in stats:
        if hyp_count == 0 or ref_count == 0:
            continue
        precision = matches / hyp_count
        recall = matches / ref_count
        denom = factor * precision + recall
        if denom > 0:
            total += (1.0 + factor) * precision * recall / denom
        effective += 1
    if effective == 0:
        return 0.0
    return 100.0 * total / effective


def chrf(
    hypothesis: str,
    reference: str,
    beta: float = 2.0,
    char_order: int = 6,
    word_order: int = 0,
) -> float:
    """Sentence-level chrF (convenience wrapper)."""
    return chrf_score(chrf_stats(hypothesis, reference, char_order, word_order), beta)


def corpus_chrf(
    hypotheses: Iterable[str],
    references: Iterable[str],
    beta: float = 2.0,
    char_order: int = 6,
    word_order: int = 0,
) -> float:
    """Corpus-level chrF: sum counts over sentences, then compute F once."""
    stats: list[Stats] = []
    for hyp, ref in zip(hypotheses, references):
        stats = add_stats(stats, chrf_stats(hyp, ref, char_order, word_order))
    return chrf_score(stats, beta)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score two text files with chrF")
    parser.add_argument("hypothesis", help="file with one hypothesis per line")
    parser.add_argument("reference", help="file with one reference per line")
    parser.add_argument("--beta", type=float, default=2.0)
    parser.add_argument("--char-order", type=int, default=6)
    parser.add_argument("--word-order", type=int, default=0)
    args = parser.parse_args(argv)
    hyps = open(args.hypothesis, encoding="utf-8").read().splitlines()
    refs = open(args.reference, encoding="utf-8").read().splitlines()
    if len(hyps) != len(refs):
        parser.error(f"line count mismatch: {len(hyps)} hypotheses vs {len(refs)} references")
    print(f"{corpus_chrf(hyps, refs, args.beta, args.char_order, args.word_order):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
