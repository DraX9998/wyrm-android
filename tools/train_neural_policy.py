#!/usr/bin/env python3
"""Small, deterministic training sandbox for the Wyrm neural-agent prototype.

This is deliberately an isolated top-down snake-like simulator, not the live
Wyrm engine. It evolves a tiny neural policy and exports portable JSON weights.
The exported model is a research artifact until a separate C inference adapter
is integrated and validated against real Wyrm game state.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

INPUTS, HIDDEN, OUTPUTS = 8, 12, 3
RADIUS = 100.0
STEP = 0.075
MAX_STEPS = 700


def new_policy(rng: random.Random) -> dict:
    return {
        "w1": [[rng.uniform(-0.35, 0.35) for _ in range(INPUTS)] for _ in range(HIDDEN)],
        "b1": [0.0] * HIDDEN,
        "w2": [[rng.uniform(-0.35, 0.35) for _ in range(HIDDEN)] for _ in range(OUTPUTS)],
        "b2": [0.0] * OUTPUTS,
    }


def mutate(policy: dict, rng: random.Random, scale: float) -> dict:
    child = {k: [row[:] for row in v] if v and isinstance(v[0], list) else v[:]
             for k, v in policy.items()}
    for key in ("w1", "b1", "w2", "b2"):
        rows = child[key] if child[key] and isinstance(child[key][0], list) else [child[key]]
        for row in rows:
            for i in range(len(row)):
                if rng.random() < 0.85:
                    row[i] += rng.gauss(0.0, scale)
    return child


def forward(policy: dict, obs: list[float]) -> list[float]:
    hidden = [math.tanh(sum(w*x for w, x in zip(row, obs)) + b)
              for row, b in zip(policy["w1"], policy["b1"])]
    return [sum(w*x for w, x in zip(row, hidden)) + b
            for row, b in zip(policy["w2"], policy["b2"])]


def wrap_angle(a: float) -> float:
    return (a + math.pi) % (2.0 * math.pi) - math.pi


def episode(policy: dict, seed: int) -> tuple[float, int, int]:
    rng = random.Random(seed)
    x = y = 0.0
    heading = rng.uniform(-math.pi, math.pi)
    food_angle = rng.uniform(-math.pi, math.pi)
    food_dist = rng.uniform(20.0, 75.0)
    food_x, food_y = food_dist*math.cos(food_angle), food_dist*math.sin(food_angle)
    obstacles = [(rng.uniform(-65, 65), rng.uniform(-65, 65), 8.0) for _ in range(5)]
    score, eaten, steps = 0.0, 0, 0

    for steps in range(1, MAX_STEPS + 1):
        dx, dy = food_x-x, food_y-y
        food_bearing = wrap_angle(math.atan2(dy, dx)-heading)
        wall_distance = max(0.0, RADIUS-math.hypot(x, y))
        left_danger = right_danger = 0.0
        for ox, oy, rad in obstacles:
            rel = wrap_angle(math.atan2(oy-y, ox-x)-heading)
            dist = math.hypot(ox-x, oy-y)-rad
            danger = max(0.0, 1.0-min(1.0, dist/28.0))
            if -1.2 < rel < 0: left_danger = max(left_danger, danger)
            if 0 < rel < 1.2: right_danger = max(right_danger, danger)
        obs = [
            math.sin(food_bearing), math.cos(food_bearing),
            min(1.0, math.hypot(dx, dy)/100.0),
            min(1.0, wall_distance/40.0),
            math.sin(heading), math.cos(heading),
            left_danger, right_danger,
        ]
        logits = forward(policy, obs)
        action = max(range(OUTPUTS), key=lambda i: logits[i])
        heading = wrap_angle(heading + (action-1)*0.23)
        x += math.cos(heading)*STEP*18.0
        y += math.sin(heading)*STEP*18.0
        score += 0.006

        if math.hypot(x, y) >= RADIUS-2.0:
            score -= 2.0
            break
        if any(math.hypot(x-ox, y-oy) <= rad+2.0 for ox, oy, rad in obstacles):
            score -= 1.5
            break
        if math.hypot(x-food_x, y-food_y) < 5.5:
            eaten += 1
            score += 4.0
            food_angle = rng.uniform(-math.pi, math.pi)
            food_dist = rng.uniform(18.0, 78.0)
            food_x, food_y = food_dist*math.cos(food_angle), food_dist*math.sin(food_angle)
    return score, eaten, steps


def evaluate(policy: dict, seed: int, episodes: int = 8) -> tuple[float, float, float]:
    results = [episode(policy, seed+i) for i in range(episodes)]
    return (sum(r[0] for r in results)/episodes,
            sum(r[1] for r in results)/episodes,
            sum(r[2] for r in results)/episodes)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--generations", type=int, default=40)
    parser.add_argument("--population", type=int, default=24)
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--output", default="artifacts/wyrm-neural-policy.json")
    args = parser.parse_args()
    rng = random.Random(args.seed)
    best = new_policy(rng)
    best_fitness = float("-inf")

    for generation in range(1, args.generations+1):
        candidates = [best] + [mutate(best, rng, max(0.04, 0.22*(1-generation/(args.generations+2))))
                               for _ in range(args.population-1)]
        ranked = sorted(((evaluate(p, args.seed+generation*1000+i)[0], p)
                         for i, p in enumerate(candidates)), key=lambda item: item[0], reverse=True)
        if ranked[0][0] > best_fitness:
            best_fitness, best = ranked[0]
        if generation == 1 or generation % 5 == 0 or generation == args.generations:
            avg_score, avg_food, avg_steps = evaluate(best, args.seed+900000+generation)
            print(f"generation={generation} best={best_fitness:.3f} "
                  f"eval_score={avg_score:.3f} food={avg_food:.2f} steps={avg_steps:.1f}")

    avg_score, avg_food, avg_steps = evaluate(best, args.seed+990000, episodes=32)
    payload = {
        "format": "wyrm-neural-policy-v1",
        "description": "Experimental policy trained in an isolated snake-like simulator; not yet wired into live Wyrm.",
        "inputs": INPUTS, "hidden": HIDDEN, "outputs": OUTPUTS,
        "training": {"seed": args.seed, "generations": args.generations,
                     "population": args.population, "best_fitness": best_fitness},
        "evaluation": {"episodes": 32, "average_score": avg_score,
                       "average_food": avg_food, "average_steps": avg_steps},
        "weights": best,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, separators=(",", ":"))+"\n", encoding="utf-8")
    print(f"saved={out}")


if __name__ == "__main__":
    main()
