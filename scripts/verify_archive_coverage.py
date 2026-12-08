import json

from github_engineering_intelligence.coverage.verified import (
    calculate_verified_coverage,
)

from plan_gold_refresh import (
    get_current_state,
    read_checkpoint,
    plan_refresh,
    REFRESH_MARKER_PATH,
)


def main():

    current = get_current_state()

    previous = read_checkpoint()

    plan = plan_refresh(
        current,
        previous,
    )

    gold_checkpoint_current = (
        plan["strategy"] == "no_refresh"
        and not REFRESH_MARKER_PATH.exists()
    )

    results = calculate_verified_coverage(
        gold_checkpoint_current=gold_checkpoint_current,
    )

    print("Archive coverage verification")
    print("-----------------------------")

    print(
        f"Gold refresh strategy: "
        f"{plan['strategy']}"
    )

    print(
        f"Gold refresh reason: "
        f"{plan['reason']}"
    )

    print(
        json.dumps(
            results,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()