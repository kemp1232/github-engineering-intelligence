
def plan_partitions(
    changes: dict,
    processed_archives: dict,
    current_event_dates: dict,
) -> dict:

    affected_dates = set()

    # Include previous dates for modified or removed files.
    for name in changes["modified"] + changes["removed"]:
        affected_dates.update(
            processed_archives[name]["event_dates"]
        )

    # Include actual event dates from new or modified files.
    for name in changes["new"] + changes["modified"]:
        affected_dates.update(
            current_event_dates[name]
        )

    # Combine existing and newly discovered archive mappings.
    archive_dates = {
        name: metadata["event_dates"]
        for name, metadata in processed_archives.items()
        if name not in changes["removed"]
    }

    archive_dates.update(current_event_dates)

    # Select every archive contributing to affected dates.
    archives_to_process = sorted(
        name
        for name, dates in archive_dates.items()
        if affected_dates.intersection(dates)
    )

    return {
        "affected_dates": sorted(affected_dates),
        "archives_to_process": archives_to_process,
    }
