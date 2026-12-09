# Metric definitions

Every metric describes **public events observed in GH Archive**. These are not complete
GitHub activity and not the authoritative state of a repository. The dashboards show these
definitions as tooltips; the source text is `DEFINITIONS` in `gold/exporter.py`.

## General rules

- **Time:** UTC everywhere. A day is a UTC date.
- **Weeks:** a week starts on Monday 00:00 UTC and has 168 hourly archives.
  - `complete` means all 168 hours are verified: ingested, transformed, and their Silver
    partitions were consumed by the published Gold build.
  - `partial` means some hours are verified; `missing` means none.
  - The coverage warning lists the weeks that are not complete.
- **Missing is not zero:** a day without data is drawn as a gap unless its week is complete.
  Metrics that need complete coverage are `null` and shown as "—" with the reason.
- **Bot heuristic:** an actor is a bot if the lowercased login ends with `[bot]`. "Human"
  means not detected as a bot, so bots without the suffix count as human.
- **Qualifying contribution:** an event by a non-bot actor of these types:
  - PushEvent, PullRequestEvent, PullRequestReviewEvent, PullRequestReviewCommentEvent;
  - IssuesEvent, IssueCommentEvent, ReleaseEvent.

  PushEvent does not appear in the current GH Archive sample (docs/data-quality.md).
- **Newly observed contributor:** an actor's first contribution within the data GEI holds,
  not their first contribution on GitHub.
- **Rounding:** percentages and ratios are rounded to 2 decimals.

## Overview

| Metric | Definition |
|---|---|
| Events | Observed public events |
| Active repositories / actors | Distinct repositories or actors with at least one event that day |
| Active human actors | Distinct actors with an event, not detected as bot |
| Bot events | Events by logins ending in `[bot]` |
| PRs opened | PullRequestEvent with action `opened` |
| PRs merged | PullRequestEvent with action `merged` (current payloads carry no `merged` flag; see data-quality.md) |
| Issues opened / issue closures | IssuesEvent with action `opened` / `closed` (repeated closures count) |
| Stars | **Observed star acquisitions**: WatchEvent with action `started`. Not total stars, and unstars are not visible. |
| Forks, releases | Observed ForkEvent and ReleaseEvent |

## Contributors

| Metric | Definition | Caveat |
|---|---|---|
| Contributors | Distinct non-bot actors with a qualifying contribution | per day or per week |
| Retention | Share of the previous week's contributors who contribute again this week | `null` unless both weeks are complete |
| Contributor growth | Change in weekly contributors versus the previous week | `null` unless both weeks are complete; `no_previous_contributors` when the base is 0 |
| Top contributors | Ranked by qualifying contribution events, with active days and repositories | top 100 |

## Pull requests and issues

| Metric | Definition | Caveat |
|---|---|---|
| Time to merge | Seconds from the earliest observed `opened` to the earliest `merged` event | Only when both are observed. Others are counted under `not_measurable` by reason. |
| Issue resolution time | Seconds from the issue's `created_at` to the latest observed closure | Elapsed time, not work time |
| p50 / p90 | `quantile_disc(0.5)` and `quantile_disc(0.9)`: discrete percentiles over measurable items | Shown with the sample size |
| Observed PR status | merged, closed (without merge), open_observed or unknown, from observed events | Not authoritative current status |

## Technology

- Repositories are classified by explicit regex rules in config/technology_rules.yml, on
  the repository name or the owner. The first match by priority wins; unmatched
  repositories are `other`.
- Share is the category's share of all events in the window.
- Trending lists the momentum signals described under Training, as information only.

## Repository health

- Computed over the **complete weeks** of the last 4 weeks, for the top 200 repositories by
  events.

| Component | Definition |
|---|---|
| merge_ratio | PRs merged / PRs opened, capped at 1 |
| review_intensity | (review + review-comment events) / PRs opened. For the score, divided by the cap 2.0 and capped at 1. |
| issue_closure_ratio | issue closures / issues opened, capped at 1 |
| contributor_breadth | distinct qualifying contributors. For the score, divided by the cap 20 and capped at 1. |
| human_share | non-bot events / events |
| top_contributor_share (concentration, shown only) | the top contributor's share of qualifying contributions |
| activity_growth_pct, active_week_ratio (shown only) | recent half versus earlier half of the complete weeks; active weeks / complete weeks |

- **Score:** 100 × Σ(weight × component) / Σ(weights of measurable components).
  - Weights: merge 0.30, review 0.25, issue closure 0.20, breadth 0.15, human share 0.10.
- **Eligibility:** at least 1 complete week, 50 events and 5 opened PRs. Otherwise the
  status is `insufficient_evidence`, the score is `null`, and `reasons` explain why.

## Training (momentum candidates)

Ranks technology categories and repositories worth investigating for upskilling, using
momentum over the complete weeks of a 4-week window. Each component is normalized to 0..1:

| Component (weight) | Definition |
|---|---|
| contributor_growth (0.25) | average weekly qualifying contributors, recent half versus earlier half of the complete weeks, in % |
| contribution_growth (0.20) | the same for qualifying contribution events |
| star_trend (0.15), fork_trend (0.10) | the same for observed stars and forks |
| pr_activity_growth (0.10) | the same for opened PRs |
| activity_consistency (0.10) | complete weeks with qualifying contributions / complete weeks |
| sustained_momentum (0.10) | share of consecutive complete-week transitions where qualifying contributions were > 0 and did not decline |

- **Normalization:** growth values are clamped to ±100% (`growth_cap_pct`). −100% maps to
  0, no change to 0.5, and +100% to 1.
- **Score:** 100 × weighted mean of the measurable components. Rank 1..n is assigned among
  `ok` candidates of each type.
- **Eligibility:** at least 2 complete weeks, 3 qualifying contributors and 20 qualifying
  contributions. Otherwise the status is `insufficient_evidence`, and the score and rank
  are `null`.
- **Caveat** (shipped with the data): momentum in public activity only shows where
  observable community activity is growing. Business relevance, maturity and fit must be
  assessed separately.

## Pipeline

- Quarantined: rows rejected by Silver quality rules, first match.
- Duplicates: rows dropped by event_id dedup.
- Layer sizes, budget level, dbt results, archive statuses at snapshot time, plus live run
  history from D1.
