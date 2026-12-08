from github_engineering_intelligence.coverage.verified import (
    calculate_verified_coverage,
)

from github_engineering_intelligence.coverage.fingerprint import (
    calculate_coverage_fingerprint,
    get_published_coverage_fingerprint,
)

from github_engineering_intelligence.coverage.publisher import (
    publish_coverage,
)


def synchronize_coverage() -> dict:

    calculated = calculate_coverage_fingerprint(
        calculate_verified_coverage()
    )

    published = get_published_coverage_fingerprint()

    if calculated == published:

        return {
            "status": "unchanged",
            "coverage_fingerprint": calculated,
            "published": False,
        }

    publish_coverage()

    actual = get_published_coverage_fingerprint()

    if calculated != actual:

        raise RuntimeError(
            "Published coverage fingerprint "
            "does not match calculated coverage."
        )

    latest = calculate_coverage_fingerprint(
        calculate_verified_coverage()
    )

    if latest != actual:

        raise RuntimeError(
            "Coverage changed during publication."
        )

    return {
        "status": "updated",
        "coverage_fingerprint": actual,
        "published": True,
    }


def main():

    result = synchronize_coverage()

    print("\nCoverage synchronization")
    print("------------------------")

    print(
        f"Status: {result['status']}"
    )

    print(
        f"Published: {result['published']}"
    )

    print(
        f"Fingerprint: "
        f"{result['coverage_fingerprint']}"
    )


if __name__ == "__main__":
    main()