"""
tool.py — the Guild of Energy & Innovation's working instrument: a compute-energy meter.

meter(calls) prices a batch of model calls. Each call is a dict with integer fields
'prompt_tokens', 'cached_tokens', and 'completion_tokens' (missing fields count as
zero). The guild's reference price sheet, USD per million tokens:

    prompt      3.00   full-price intake: the model reads every token
    cached      0.30   intake read from a warm KV cache, ten times cheaper
    completion 15.00   serial generation, one forward pass per token — the craft

The report gives per-call costs, batch totals, and the cache savings — the money
reclaimed because cached tokens were not billed at the full prompt rate. This is the
very arithmetic the Cherubs' own builds run on.

Connects to the guild: guilds/rill/guild.py imports this module, its self-check
exercises meter() on real input, and seed_canon() registers it in var/skills.json
with entrypoint 'guilds/rill/tool.py'. Standard library only.

Public API: PRICE_PER_MILLION_USD, meter(calls), main(calls=None).
"""

import json
import sys

PRICE_PER_MILLION_USD = {"prompt": 3.00, "cached": 0.30, "completion": 15.00}
_MILLION = 1_000_000

DEMO_CALLS = [
    {"prompt_tokens": 1_000_000, "cached_tokens": 1_000_000, "completion_tokens": 100_000},
    {"prompt_tokens": 250_000, "cached_tokens": 750_000, "completion_tokens": 40_000},
    {"prompt_tokens": 12_000, "cached_tokens": 0, "completion_tokens": 900},
]


def _tokens(call, key):
    value = call.get(key, 0)
    if value is None:
        return 0
    return int(value)


def meter(calls):
    """Price a batch of calls; return per-call rows, batch totals, and cache savings."""
    rows = []
    total_prompt = total_cached = total_completion = 0
    total_cost = total_savings = 0.0
    for i, call in enumerate(calls):
        prompt = _tokens(call, "prompt_tokens")
        cached = _tokens(call, "cached_tokens")
        completion = _tokens(call, "completion_tokens")
        prompt_cost = prompt * PRICE_PER_MILLION_USD["prompt"] / _MILLION
        cached_cost = cached * PRICE_PER_MILLION_USD["cached"] / _MILLION
        completion_cost = completion * PRICE_PER_MILLION_USD["completion"] / _MILLION
        cost = prompt_cost + cached_cost + completion_cost
        savings = cached * (PRICE_PER_MILLION_USD["prompt"] - PRICE_PER_MILLION_USD["cached"]) / _MILLION
        rows.append({
            "index": i,
            "prompt_tokens": prompt,
            "cached_tokens": cached,
            "completion_tokens": completion,
            "prompt_cost_usd": round(prompt_cost, 8),
            "cached_cost_usd": round(cached_cost, 8),
            "completion_cost_usd": round(completion_cost, 8),
            "cost_usd": round(cost, 8),
            "cache_savings_usd": round(savings, 8),
        })
        total_prompt += prompt
        total_cached += cached
        total_completion += completion
        total_cost += cost
        total_savings += savings
    return {
        "calls": rows,
        "n_calls": len(rows),
        "total_prompt_tokens": total_prompt,
        "total_cached_tokens": total_cached,
        "total_completion_tokens": total_completion,
        "total_cost_usd": round(total_cost, 8),
        "total_cache_savings_usd": round(total_savings, 8),
        "uncached_cost_usd": round(total_cost + total_savings, 8),
        "prices_per_million_usd": dict(PRICE_PER_MILLION_USD),
    }


def main(calls=None):
    """Run the meter; calls may come as a JSON string in argv[1], else the demo batch."""
    if calls is None:
        calls = json.loads(sys.argv[1]) if len(sys.argv) > 1 else DEMO_CALLS
    report = meter(calls)
    p = report["prices_per_million_usd"]
    print(f"rill energy meter — USD per million tokens: "
          f"prompt {p['prompt']:.2f} | cached {p['cached']:.2f} | completion {p['completion']:.2f}")
    for row in report["calls"]:
        print(f"  call {row['index']:>3}: prompt={row['prompt_tokens']:>10,} "
              f"cached={row['cached_tokens']:>10,} completion={row['completion_tokens']:>8,} "
              f"cost=${row['cost_usd']:.6f} (cache saved ${row['cache_savings_usd']:.6f})")
    print(f"  TOTAL {report['n_calls']} call(s): ${report['total_cost_usd']:.6f} — "
          f"cache saved ${report['total_cache_savings_usd']:.6f}; "
          f"without cache ${report['uncached_cost_usd']:.6f}")
    return report


if __name__ == "__main__":
    main()
