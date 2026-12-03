
import gzip
import json

from collections import Counter
from pathlib import Path


BRONZE_PATH = Path("data/bronze")


def main():
    archives = sorted(
        BRONZE_PATH.glob("*.json.gz")
    )

    event_types = Counter()
    pr_actions = Counter()
    pr_fields = Counter()
    issue_fields = Counter()

    pr_samples = {}

    total_events = 0

    for archive in archives:
        with gzip.open(
            archive,
            "rt",
            encoding="utf-8",
        ) as source:
            for line in source:
                event = json.loads(line)

                total_events += 1

                event_type = event.get("type")
                event_types[event_type] += 1

                payload = event.get("payload") or {}

                if event_type == "PullRequestEvent":
                    action = payload.get("action")

                    pr_actions[action] += 1

                    pull_request = (
                        payload.get("pull_request") or {}
                    )

                    pr_fields.update(
                        key
                        for key, value
                        in pull_request.items()
                        if value is not None
                    )

                    if action not in pr_samples:
                        pr_samples[action] = {
                            "event_id": event.get("id"),
                            "created_at": event.get(
                                "created_at"
                            ),
                            "payload": payload,
                        }

                if event_type == "IssuesEvent":
                    issue = payload.get("issue") or {}

                    issue_fields.update(
                        key
                        for key, value in issue.items()
                        if value is not None
                    )

    print("Bronze dataset")
    print("--------------")
    print(f"Archives: {len(archives):,}")
    print(f"Total events: {total_events:,}")

    print("\nEvent types")
    print("-----------")

    for name, count in event_types.most_common():
        print(f"{name}: {count:,}")

    print("\nPull request actions")
    print("--------------------")

    for name, count in pr_actions.most_common():
        print(f"{name}: {count:,}")

    print("\nNon-null pull request fields")
    print("----------------------------")

    for name, count in pr_fields.most_common():
        print(f"{name}: {count:,}")

    print("\nNon-null issue fields")
    print("---------------------")

    for name, count in issue_fields.most_common():
        print(f"{name}: {count:,}")

    for action in ["opened", "merged", "closed"]:
        print(f"\nSample PR event: {action}")
        print("----------------------------")

        sample = pr_samples.get(action)

        print(json.dumps(sample, indent=2))


if __name__ == "__main__":
    main()
