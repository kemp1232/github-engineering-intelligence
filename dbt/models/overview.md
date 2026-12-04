{% docs __overview__ %}

# GitHub Engineering Intelligence

An open-source engineering intelligence platform
that transforms public GitHub activity into
repository, contributor and maintenance insights.

## Business objectives

- Compare open-source repository activity.
- Understand community engagement.
- Measure observed pull request lifecycle durations.
- Analyze issue closure durations.
- Distinguish detected bot activity from other activity.
- Support informed technology adoption decisions.

## Data architecture

GH Archive → Bronze JSON → PySpark → Silver Parquet
→ ClickHouse Silver → dbt Gold → Metabase

## Analytical models

| Model                  | Grain                          |
| ---------------------- | ------------------------------ |
| stg_github_events      | One GitHub event               |
| mart_repository_daily  | Repository and UTC date        |
| mart_contributor_daily | Repository, actor and UTC date |
| mart_pr_lifecycle      | Repository and pull request    |
| mart_issue_lifecycle   | Repository and issue           |

## Processing strategy

- Daily marts use incremental partition replacement.
- Lifecycle marts use full historical rebuilds.
- Source and model fingerprints determine refresh requirements.
- Checkpoints advance only after successful validation.
- Interrupted refreshes trigger full recovery builds.

## Metric limitations

- GitHub activity represents observed public events.
- Observed lifecycle status is not authoritative current status.
- Pull request duration coverage depends on observed events.
- Issue closure duration is elapsed time, not engineering work time.
- Star events represent observed acquisitions, not total stars.
- Bot detection uses the [bot] username suffix heuristic.
- Active actors are not necessarily human contributors.
- Partial archive coverage may affect trend comparisons.

## Data quality

Validation includes event identity, uniqueness, required fields,
analytical grain, metric consistency, source reconciliation,
and cross-model reconciliation.

{% enddocs %}
