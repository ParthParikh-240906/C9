# Strategies plan — from per-ability “setups” to team-comp strategies

**Status: SUPERSEDED (team strategies removed by coach feedback).** The miner, strategy cards,
and instance mode were removed; results are now filtered in-page by **Match** (with that match's
comp shown) and **Agent**, ability strategies are capped at 5, and the anti-strat card was
replaced by a top-2 summary. “Setups” terminology remains renamed to “strategies” in the UI.
Original plan below for reference.

## 1. The problem with the current “setups”

Today a *setup* is a spatial cluster of **one ability** (e.g. all `trapwire` casts near one spot),
pooled across every match the team played on that map. Two confusions result:

1. **It fragments coordination.** A real defensive scheme is Cypher wire + cam *plus* Killjoy
   turret/*alarmbot* *plus* Viper wall working together on the same site. Per-ability clusters
   show three disconnected facts instead of one scheme.
2. **It mixes compositions.** The same cluster pools rounds from different matches where the team
   ran different comps (different agents entirely). A coach can't tell *which* match/comp a
   setup belongs to — and counter-prep is comp-specific.

## 2. New unit: the Strategy

> **Strategy = a coordinated, multi-agent placeable scheme, anchored to a team composition,
> on one map + side.**

A strategy has 1+ agents (usually the sentinel core + one support). Example card title:

> **Cypher + Killjoy nest — A Site** · Comp: Cypher, Killjoy, Viper, Omen, Yoru ·
> seen in 3 matches · 41/58 defence rounds (71%)

Clicking a strategy shows **all utilities of all agents in that strategy for a particular
match + comp** on the map (logos/shapes colour-coded by agent), with a match picker when the
strategy recurs across matches.

### Two levels

| Level | What it is | Why |
|---|---|---|
| **Strategy template** (ranked list, **max 5**) | A recurring multi-agent pattern aggregated across matches *with the same comp signature* on that map+side | Coaches prep against recurring schemes; frequency = evidence strength |
| **Strategy instance** (inside a template) | The deployments of that scheme in *one specific match/game* (exact comp played that game) | Clicking a strategy must show a concrete match, not a pooled blur — that's what you VOD-review |

### Comp definition (from existing data)

Per `(team_id, game_id)`, comp = the 5 distinct agents in `meta/rosters.csv` for that team in
that game (`character_name`, active participants). Comp signature = sorted 5-agent tuple.
Subs/stand-ins naturally produce different signatures — handled, not special-cased.

## 3. Mining algorithm (builds on existing pipeline, no new data needed)

Reuses the current extractor/cache (placeable casts with team/player/agent/ability/round/map/side)
plus two new assignments:

1. **Zone tokens.** Reuse the existing per-ability DBSCAN clusters (per team+map+side query, or
   league-wide per ability+map+side for stability) as a zone vocabulary. Each cast gets a token
   `(agent, ability, zoneId)` — e.g. `(cypher, trapwire, Z3)`. Casts far from any centroid are
   `unzoned` and ignored for strategy mining (still shown as raw logos).
2. **Round signatures.** Per `(team, game, side, comp)`, each round becomes a set of tokens
   deployed that round (placeables go down in buy/freeze, so a round's token set *is* its setup).
3. **Frequent itemsets (Apriori-style, deliberately small).**
   - Keep tokens with support ≥ max(5 rounds, 3% of the team's rounds on that map+side).
   - Enumerate token combinations of size 2–5 spanning **≥2 distinct agents**, requiring
     support ≥ max(8 rounds, 10% of comp rounds). Round token sets are small (~5–15), so this
     is cheap: roughly O(rounds × tokens²) worst case on the query slice only.
   - Keep **maximal** itemsets (drop any pattern fully contained in a stronger one), score by
     support rounds desc, then distinctiveness (support within comp ÷ support overall).
   - Take **top 5**. If fewer than 5 pass thresholds, return fewer (never pad with junk) and
     fall back to per-match instances (below).
4. **Instances.** For each template, list `(series, game)` where the pattern occurs, with the
   comp actually played that game and that game's deployments. Note comp drift: an instance may
   differ by one agent from the template comp — surface the instance's real comp on click.

Fallback (small samples / new comp): rank **match instances directly** — group one game's
defence rounds into its scheme (same itemset mining scoped to that game) and present those as
strategies with their match comp. This guarantees the “click → this match's full picture” flow
always works, even with one match of data.

Title generation: agents by deployment share + nearest callout zone name (maps.json callouts
already in repo), e.g. “Cypher + Killjoy — A Link nest”.

## 4. API shape (additive — existing setups stay for drill-down)

`POST /api/utility` gains:

```json
"strategies": [{
  "rank": 1, "title": "Cypher + Killjoy nest — A Link",
  "comp": ["cypher","killjoy","viper","omen","yoru"],
  "agents": [
    {"agent":"cypher","player":"Zellsis","abilities":[
      {"ability":"trapwire","zone":"A Link","u":0.31,"v":0.44,"pct":71},
      {"ability":"spycam","zone":"A Main","u":0.28,"v":0.40,"pct":64}]},
    {"agent":"killjoy","player":"…","abilities":[{"ability":"turret","zone":"A Link","u":0.33,"v":0.47,"pct":58}]}
  ],
  "support": {"roundsHit":41,"roundsTotal":58,"matches":["2748766","2773181"]},
  "instances": [{"seriesId":"2748766","gameId":"…","comp":[…5 agents…],"default":true}]
}],
"points": [ … + "strategyIds":[1] membership … ]
```

Points/shapes already carry ability+player+round+series, so an instance view is a filter, not a
new extraction. Cache addition: `comps(game_id, team_id, signature)` computed from rosters at
index load (20k rows, trivial) — no extractor change needed for casts.

## 5. UI changes (when implemented)

- **Strategy cards (max 5) replace/augment setup cards** at the top of results:
  title, comp badges (agent icons/names), support evidence, match list.
- **Click strategy → map switches to instance mode:** minimap shows only that match's
  deployments for the strategy's agents (logos + shapes, colour/icon per agent), pins become
  per-agent-ability zone markers, match-picker chips switch instances (comp shown per match).
- **Inside a strategy**, per-agent setup clusters remain available as drill-down (today's view,
  scoped to the strategy) — so nothing coaches liked is lost.
- Existing toggles (heat off by default, labels, clusters/raw) apply unchanged in both modes.
- Self-scout (Cloud9) reuses strategies verbatim: “our top-5 schemes vs theirs”.

## 6. Build phases

| Phase | Work | Acceptance |
|---|---|---|
| S1 | Comp signatures from rosters; zone-token assignment on cached casts; offline mining script on 2–3 team/map slices | Printed top-5 patterns look like real schemes a coach recognises; supports sane |
| S2 | `/api/utility` returns `strategies` + point membership; unit checks vs raw rounds | Template support % reproducible by hand from round signatures |
| S3 | Strategy cards + instance click-through map (agent-coloured logos, match picker) | Click strategy → only that match+comp utilities on map |
| S4 | Self-scout compare with strategies; tune thresholds (min support, maximality) | Cloud9 vs opponent top-5 side-by-side works |

## 7. Risks / open decisions

- **Sparse comps:** many comps appear in few matches → templates thin. Mitigation: instance
  fallback (§3) and relaxing comp to “core agents” (sentinel pair) as a grouping option.
- **Zone stability:** DBSCAN zones recomputed per query can drift between filters. Mitigation:
  league-wide zones per ability+map+side for mining; team-scoped zones only for display pins.
- **Ranking:** frequency-first is proposed. Alternative: recency-weighted (last patch/matches
  count more). — **decision needed**
- **Primary level:** templates-across-matches (proposed) vs match-instances only. — **decision needed**
- Naming/UX wording for comp badges and titles needs your review once S1 prints real examples.

## 8. What does *not* change

Extractor, cache schema for casts, geometry shapes, heatmap/label toggles, and the placeable-only
scope all stay as-is. Strategies are an aggregation + presentation layer on top.
