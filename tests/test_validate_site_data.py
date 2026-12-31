from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.validate_site_data import validate_site_data


def write_index(root: Path, counts: list[int]) -> None:
    districts = []
    for index, count in enumerate(counts):
        relative = f"districts/{index}.json"
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps([{"id": f"{index}-{item}"} for item in range(count)]),
            encoding="utf-8",
        )
        districts.append({"name": f"第{index}區", "count": count, "file": relative})
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 3,
                "total_count": sum(counts),
                "district_count": len(counts),
                "type_counts": {"park": 0, "protected": 0, "street": sum(counts)},
                "schedule_count": 0,
                "schedule_source_status": {"street": "unknown", "park": "unknown"},
                "schedule_file": "schedules.json",
                "schedule_matches_file": "schedule_matches.json",
                "species_profile_file": "species_profiles.json",
                "species_profile_count": 0,
                "protected_detail_coverage": {
                    "total": 0,
                    "available": 0,
                    "pending": 0,
                    "with_age": 0,
                    "with_photo": 0,
                    "with_story": 0,
                },
                "districts": districts,
            }
        ),
        encoding="utf-8",
    )
    (root / "schedules.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "retrieved_at": None,
                "source_status": {"street": "unknown", "park": "unknown"},
                "schedules": [],
            }
        ),
        encoding="utf-8",
    )
    (root / "schedule_matches.json").write_text(
        json.dumps({"schema_version": 1, "matches": []}), encoding="utf-8"
    )
    (root / "species_profiles.json").write_text(
        json.dumps({"schema_version": 1, "updated_at": None, "profiles": []}),
        encoding="utf-8",
    )
    (root / "species_images.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "total_species": 0,
                "available": 0,
                "records": {},
                "errors": [],
            }
        ),
        encoding="utf-8",
    )


def test_validate_site_data_accepts_consistent_nonempty_index(tmp_path: Path) -> None:
    write_index(tmp_path, [2, 1])

    validate_site_data(tmp_path, minimum_total=3, expected_districts=2)


@pytest.mark.parametrize("missing,available", [("street", "park"), ("park", "street")])
def test_validate_site_data_accepts_explicit_partial_schedule_sources(
    tmp_path: Path, missing: str, available: str
) -> None:
    write_index(tmp_path, [1])
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    manifest["schedule_count"] = 1
    manifest["schedule_source_status"] = {missing: "not_listed", available: "available"}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "schedules.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "retrieved_at": "2026-08-01T00:00:00+00:00",
                "source_status": {missing: "not_listed", available: "available"},
                "schedules": [{"schedule_id": f"{available}-1", "category": available}],
            }
        ),
        encoding="utf-8",
    )

    validate_site_data(tmp_path, minimum_total=1, expected_districts=1)


@pytest.mark.parametrize("counts", [[], [0, 0], [2, 0]])
def test_validate_site_data_rejects_empty_or_truncated_index(
    tmp_path: Path, counts: list[int]
) -> None:
    write_index(tmp_path, counts)

    with pytest.raises(ValueError):
        validate_site_data(tmp_path, minimum_total=3, expected_districts=2)


def test_validate_site_data_rejects_partition_count_mismatch(tmp_path: Path) -> None:
    write_index(tmp_path, [2, 1])
    (tmp_path / "districts" / "0.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="count"):
        validate_site_data(tmp_path, minimum_total=3, expected_districts=2)


def test_validate_site_data_rejects_unknown_schedule_reference(tmp_path: Path) -> None:
    write_index(tmp_path, [1])
    (tmp_path / "schedule_matches.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "matches": [
                    {
                        "schedule_id": "missing",
                        "tree_id": "0",
                        "match_method": "street_location_phrase",
                        "explanation": "candidate",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="schedule"):
        validate_site_data(tmp_path, minimum_total=1, expected_districts=1)


def test_validate_site_data_enforces_minimum_protected_count(tmp_path: Path) -> None:
    write_index(tmp_path, [3])

    with pytest.raises(ValueError, match="protected"):
        validate_site_data(tmp_path, minimum_total=3, expected_districts=1, minimum_protected=1)


def test_validate_site_data_rejects_unsafe_species_photo_url(tmp_path: Path) -> None:
    write_index(tmp_path, [1])
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    manifest["species_profile_count"] = 1
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "species_profiles.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": None,
                "profiles": [
                    {
                        "species": "榕",
                        "tree_count": 1,
                        "authoritative_links": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "species_images.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "total_species": 1,
                "available": 1,
                "records": {
                    "榕": {
                        "species": "榕",
                        "status": "available",
                        "image_url": "https://evil.example/tree.jpg",
                        "source_page_url": "https://commons.wikimedia.org/wiki/File:Tree.jpg",
                    }
                },
                "errors": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="species image"):
        validate_site_data(tmp_path, minimum_total=1, expected_districts=1)


@pytest.mark.parametrize(
    "source_status",
    [
        {"street": "not_listed", "park": "not_listed"},
        {"street": "unknown", "park": "not_listed"},
        {"street": "not_listed", "park": "unknown"},
    ],
)
def test_validate_rejects_unlisted_source_without_available_category(
    tmp_path: Path, source_status: dict[str, str]
) -> None:
    write_index(tmp_path, [1])
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["schedule_source_status"] = source_status
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    schedule_path = tmp_path / "schedules.json"
    document = json.loads(schedule_path.read_text(encoding="utf-8"))
    document["source_status"] = source_status
    schedule_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="schedule source status"):
        validate_site_data(tmp_path, minimum_total=1, expected_districts=1)
